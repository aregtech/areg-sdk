//============================================================================
// Name        : main.cpp
// Author      : Artak Avetyan
// Version     :
// Copyright   : (c) 2021-2026 Aregtech (Artak Avetyan).
// Description : Log sink of the logging benchmark. It is a log observer: it
//               receives the messages of 35_logsource through the log
//               collector, counts them and measures the time from the
//               LOG_DBG call in the source until the message arrives here.
//               The numbers are given for all sources together and for each
//               source. With -d it also saves every message in a database
//               file, as logobserver does. With -f the results are also
//               appended to a CSV file.
//============================================================================

#include "areg/base/areg_global.h"
#include "areg/base/DateTime.hpp"
#include "areg/logging/LoggingDefs.hpp"
#include "areglogger/client/LogObserverApi.h"
#include "common/result_file.hpp"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <string>
#include <vector>

#ifdef _MSC_VER
    #pragma comment(lib, "areg")
    #pragma comment(lib, "areglogger")
#endif // _MSC_VER

namespace
{
    //!< Milliseconds without a message after which the run is over.
    constexpr uint32_t  IDLE_MS         { 3'000u };
    //!< Milliseconds the sink waits for the first message.
    constexpr uint32_t  FIRST_MS        { 60'000u };
    //!< The most sources that get numbers of their own. Messages of further sources count only in the total.
    constexpr uint8_t   MAX_SOURCES     { 64u };
    //!< The source index of a message whose source has no numbers of its own.
    constexpr uint8_t   OTHER_SOURCE    { MAX_SOURCES };
    //!< The header line of the result file.
    constexpr std::string_view  RESULT_HEADER
    {
        "timestamp,label,source,received,expected,lost,rate_msg_s,first_us,last_us,"
        "p50_us,p90_us,p99_us,p999_us,max_us,mean_us,sources,dropped_notices,dropped_msgs,scope_rows_lost,"
        "database,queue_dropped,queue_peak_mb,disconnect_ms\n"
    };

    //!< The messages of one source.
    struct Source
    {
        ITEM_ID     cookie      { 0u };     //!< The cookie the log collector gave the source.
        uint32_t    received    { 0u };     //!< Messages received.
        uint64_t    firstUs     { 0u };     //!< Arrival of the first message.
        uint64_t    lastUs      { 0u };     //!< Arrival of the last message.
    };

    //!< The state of a run, written by the receive thread of the observer.
    struct Run
    {
        std::vector<uint32_t>   latencies   { };            //!< Microseconds from the call to the arrival.
        std::vector<uint8_t>    origins     { };            //!< Source index of each latency.
        std::atomic<uint32_t>   received    { 0u };         //!< Messages received.
        uint64_t                firstUs     { 0u };         //!< Arrival of the first message.
        uint64_t                lastUs      { 0u };         //!< Arrival of the last message.
        uint32_t                expected    { 0u };         //!< Messages that end the run, 0 for no limit.
        std::mutex              lock        { };            //!< Guards the wake-up of the main thread.
        std::condition_variable changed     { };            //!< Signalled for every message and at the end.
        bool                    connected   { false };      //!< True when the observer is connected to the log collector.
        uint32_t                notices     { 0u };         //!< Rows of the source or the collector that report dropped messages.
        uint64_t                dropped     { 0u };         //!< Messages the source or the collector reported as dropped.
        uint32_t                enters      { 0u };         //!< Scope enter rows of the source.
        uint32_t                exits       { 0u };         //!< Scope exit rows of the source.
        Source                  sources[MAX_SOURCES]{ };    //!< The sources in the order their first message arrived.
        uint8_t                 sourceCount { 0u };         //!< Entries used in 'sources'.
        uint8_t                 lastSource  { 0u };         //!< Index of the source of the previous message.
        uint32_t                others      { 0u };         //!< Messages of sources beyond MAX_SOURCES.
    };

    Run _run;

    //!< The options of the sink.
    struct Options
    {
        uint32_t        expected    { 0u };         //!< Messages that end the run, 0 for no limit.
        const char *    database    { nullptr };    //!< Database file to save the messages, nullptr for none.
        bool            toFile      { false };      //!< True to append the results to a file.
        std::string     file        { };            //!< Name of the result file, empty for the default name.
        std::string     label       { };            //!< Text written into the label column of the result file.
    };

    //!< The latency statistics of a set of messages.
    struct Stats
    {
        uint32_t    count   { 0u };
        double      p50     { 0.0 };
        double      p90     { 0.0 };
        double      p99     { 0.0 };
        double      p999    { 0.0 };
        double      max     { 0.0 };
        double      mean    { 0.0 };
    };

    //!< Reads the decimal number that follows 'prefix' at the start of 'text'. Returns false if there is none.
    bool read_number(const char * text, const char * prefix, unsigned long long & number)
    {
        const size_t length{ std::strlen(prefix) };
        if (std::strncmp(text, prefix, length) != 0)
            return false;

        char * end{ nullptr };
        number = std::strtoull(text + length, &end, 10);
        return (end != text + length);
    }

    //!< Returns the index of the source with the given cookie, adding the source if it is new.
    uint8_t source_index(ITEM_ID cookie, uint64_t now)
    {
        if ((_run.sourceCount != 0u) && (_run.sources[_run.lastSource].cookie == cookie))
            return _run.lastSource;

        for (uint8_t i = 0u; i < _run.sourceCount; ++i)
        {
            if (_run.sources[i].cookie == cookie)
            {
                _run.lastSource = i;
                return i;
            }
        }

        if (_run.sourceCount == MAX_SOURCES)
            return OTHER_SOURCE;

        Source & source{ _run.sources[_run.sourceCount] };
        source.cookie   = cookie;
        source.firstUs  = now;
        _run.lastSource = _run.sourceCount++;
        return _run.lastSource;
    }

    void on_log_message(const unsigned char * logBuffer, uint32_t size)
    {
        if ((logBuffer == nullptr) || (size < areg::log_entry_head()))
            return;

        const areg::LogEntry & entry{ *reinterpret_cast<const areg::LogEntry *>(logBuffer) };
        if (entry.logDataType != areg::LogDataType::Remote)
            return;

        // A scope row of the source passes the same logging queue as its messages.
        if (entry.logMsgType != areg::LogMessageType::MessageText)
        {
            if (entry.logScopeId != areg::LOG_SCOPE_ID_NONE)
            {
                _run.enters += (entry.logMsgType == areg::LogMessageType::ScopeEnter) ? 1u : 0u;
                _run.exits  += (entry.logMsgType == areg::LogMessageType::ScopeExit)  ? 1u : 0u;
            }

            return;
        }

        // A row without a scope is a notice of the framework, not a message of the source.
        if (entry.logScopeId == areg::LOG_SCOPE_ID_NONE)
        {
            unsigned long long count{ 0u };
            if (read_number(entry.logMessage, "Dropped [ ", count) ||
                read_number(entry.logMessage, "The log collector dropped ", count))
            {
                ++_run.notices;
                _run.dropped += count;
            }

            return;
        }

        const uint64_t now{ static_cast<uint64_t>(areg::DateTime::now()) };
        const uint64_t sent{ static_cast<uint64_t>(entry.logTimestamp) };
        const uint8_t index{ source_index(entry.logCookie, now) };
        if (_run.latencies.size() < _run.latencies.capacity())
        {
            _run.latencies.push_back(static_cast<uint32_t>(now > sent ? now - sent : 0u));
            _run.origins.push_back(index);
        }

        if (index != OTHER_SOURCE)
        {
            Source & source{ _run.sources[index] };
            ++source.received;
            source.lastUs = now;
        }
        else
        {
            ++_run.others;
        }

        if (_run.firstUs == 0u)
        {
            _run.firstUs = now;
        }

        _run.lastUs = now;
        const uint32_t count{ _run.received.fetch_add(1u) + 1u };
        if ((count == 1u) || (count == _run.expected))
        {
            std::lock_guard<std::mutex> guard(_run.lock);
            _run.changed.notify_all();
        }
    }

    void on_connected(bool isConnected, const char * /* address */, uint16_t /* port */)
    {
        std::lock_guard<std::mutex> guard(_run.lock);
        _run.connected = isConnected;
        _run.changed.notify_all();
    }

    bool parse_options(int argc, char ** argv, Options & opt)
    {
        for (int i = 1; i < argc; ++i)
        {
            const char * arg{ argv[i] };
            if (std::strncmp(arg, "-c=", 3) == 0)
            {
                opt.expected = static_cast<uint32_t>(std::strtoul(arg + 3, nullptr, 10));
            }
            else if ((std::strncmp(arg, "-d=", 3) == 0) && (arg[3] != '\0'))
            {
                opt.database = arg + 3;
            }
            else if (std::strcmp(arg, "-f") == 0)
            {
                opt.toFile = true;
            }
            else if ((std::strncmp(arg, "-f=", 3) == 0) && (arg[3] != '\0'))
            {
                opt.toFile = true;
                opt.file   = arg + 3;
            }
            else if ((std::strncmp(arg, "-l=", 3) == 0) && (arg[3] != '\0') && loglatency::is_csv_field(arg + 3))
            {
                opt.label = arg + 3;
            }
            else
            {
                std::printf("Usage: 35_logsink [-c=<messages that end the run>] [-d=<database file to save the messages>]\n"
                            "                  [-f[=<result file>]] [-l=<label, no comma or quote>]\n");
                return false;
            }
        }

        return true;
    }

    //!< Sorts the latencies and returns their statistics.
    Stats make_stats(std::vector<uint32_t> & latencies)
    {
        Stats result{ };
        if (latencies.empty())
            return result;

        std::sort(latencies.begin(), latencies.end());
        double sum{ 0.0 };
        for (uint32_t sample : latencies)
        {
            sum += sample;
        }

        result.count = static_cast<uint32_t>(latencies.size());
        result.p50   = loglatency::percentile(latencies, 0.50);
        result.p90   = loglatency::percentile(latencies, 0.90);
        result.p99   = loglatency::percentile(latencies, 0.99);
        result.p999  = loglatency::percentile(latencies, 0.999);
        result.max   = static_cast<double>(latencies.back());
        result.mean  = sum / static_cast<double>(latencies.size());
        return result;
    }

    //!< Returns the messages per second received between the first and the last arrival.
    double arrival_rate(uint32_t received, uint64_t firstUs, uint64_t lastUs)
    {
        const uint64_t spanUs{ lastUs > firstUs ? lastUs - firstUs : 1u };
        return static_cast<double>(received) * 1e6 / static_cast<double>(spanUs);
    }

    /**
     * \brief   Returns one line of the result file.
     * \param   prefix      The time stamp and label columns, each followed by a comma.
     * \param   source      "all" for the total, or the cookie of a source.
     * \param   counts      The expected and lost columns, empty fields on a source line.
     * \param   runColumns  The columns from 'sources' to the end, empty fields on a source line.
     **/
    std::string result_line(const std::string & prefix, const std::string & source, uint32_t received, const char * counts
                          , double rate, uint64_t firstUs, uint64_t lastUs, const Stats & stats, const char * runColumns)
    {
        char text[512]{ };
        std::snprintf(text, sizeof(text), "%s%s,%u,%s,%.0f,%llu,%llu,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%s\n"
                     , prefix.c_str(), source.c_str(), received, counts, rate
                     , static_cast<unsigned long long>(firstUs), static_cast<unsigned long long>(lastUs)
                     , stats.p50, stats.p90, stats.p99, stats.p999, stats.max, stats.mean, runColumns);
        return std::string(text);
    }
}

int main(int argc, char ** argv)
{
    Options opt{ };
    if (parse_options(argc, argv, opt) == false)
        return 1;

    const uint32_t expected{ opt.expected };
    const char * database{ opt.database };
    _run.expected = expected;
    _run.latencies.reserve(expected != 0u ? expected : 10'000'000u);
    _run.origins.reserve(_run.latencies.capacity());

    ObserverEvents events{ };
    events.evtLogMessageEx      = &on_log_message;
    events.evtServiceConnected  = &on_connected;
    if (log_observer_initialize(&events, nullptr) == false)
    {
        std::printf("35_logsink: failed to initialize the log observer.\n");
        return 2;
    }

    if (database != nullptr)
    {
        static_cast<void>(std::remove(database));
    }

    static_cast<void>(log_observer_connect_logger(database, nullptr, 0u));
    {
        std::unique_lock<std::mutex> guard(_run.lock);
        if (_run.changed.wait_for(guard, std::chrono::milliseconds(FIRST_MS), [] { return _run.connected; }) == false)
        {
            guard.unlock();
            std::printf("35_logsink: the log collector is not reachable, start logcollector first.\n");
            log_observer_release();
            return 2;
        }

        std::printf("35_logsink: connected, waiting for the messages of 35_logsource.\n");
        std::fflush(stdout);
        _run.changed.wait_for(guard, std::chrono::milliseconds(FIRST_MS), [] { return _run.received.load() != 0u; });
        uint32_t seen{ 0u };
        while ((_run.received.load() != seen) && ((expected == 0u) || (_run.received.load() < expected)))
        {
            seen = _run.received.load();
            _run.changed.wait_for(guard, std::chrono::milliseconds(IDLE_MS), [expected] { return (expected != 0u) && (_run.received.load() >= expected); });
        }
    }

    const auto stopStart{ std::chrono::steady_clock::now() };
    log_observer_disconnect_logger();
    const double stopMs{ std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - stopStart).count() };
    LogQueueState queue{ };
    static_cast<void>(log_observer_queue_state(&queue));
    log_observer_release();

    const uint32_t received{ _run.received.load() };
    if (_run.latencies.empty())
    {
        std::printf("35_logsink: no message received.\n");
        return 3;
    }

    // Split the latencies by source before the total sorts them.
    std::vector<Stats> perSource(_run.sourceCount);
    if (_run.sourceCount > 1u)
    {
        std::vector<uint32_t> part;
        part.reserve(_run.latencies.size());
        for (uint8_t i = 0u; i < _run.sourceCount; ++i)
        {
            part.clear();
            for (std::size_t k = 0u; k < _run.latencies.size(); ++k)
            {
                if (_run.origins[k] == i)
                {
                    part.push_back(_run.latencies[k]);
                }
            }

            perSource[i] = make_stats(part);
        }
    }

    const Stats total{ make_stats(_run.latencies) };
    if (_run.sourceCount == 1u)
    {
        perSource[0] = total;
    }

    const uint32_t lost{ (expected > received) ? expected - received : 0u };
    const double rate{ arrival_rate(received, _run.firstUs, _run.lastUs) };
    const uint32_t scopesLost{ (_run.enters > _run.exits) ? _run.enters - _run.exits : _run.exits - _run.enters };
    std::printf("35 logsink   | received %u | lost %u | rate %.0f msg/s | database %s | sources %u\n"
               , received, lost, rate, (database != nullptr) ? "on" : "off", static_cast<uint32_t>(_run.sourceCount));
    if (_run.notices != 0u)
    {
        // An enter row without its exit row, or the other way round, is a scope row that was dropped.
        std::printf("35 logsink   | dropped notices %u | dropped messages %llu | scope rows lost %u\n"
                   , _run.notices, static_cast<unsigned long long>(_run.dropped), scopesLost);
    }

    std::printf("35 log trip  | P50 %.0f us | P90 %.0f us | P99 %.0f us | P99.9 %.0f us | max %.0f us | mean %.0f us\n"
               , total.p50, total.p90, total.p99, total.p999, total.max, total.mean);
    if (_run.sourceCount > 1u)
    {
        for (uint8_t i = 0u; i < _run.sourceCount; ++i)
        {
            const Source & source{ _run.sources[i] };
            const Stats & stats{ perSource[i] };
            std::printf("35 source    | cookie %u | received %u | rate %.0f msg/s | P50 %.0f us | P90 %.0f us | P99 %.0f us | P99.9 %.0f us | max %.0f us | mean %.0f us\n"
                       , static_cast<uint32_t>(source.cookie), source.received, arrival_rate(source.received, source.firstUs, source.lastUs)
                       , stats.p50, stats.p90, stats.p99, stats.p999, stats.max, stats.mean);
        }
    }

    if (_run.others != 0u)
    {
        std::printf("35 logsink   | %u messages came from more than %u sources and count only in the total\n"
                   , _run.others, static_cast<uint32_t>(MAX_SOURCES));
    }

    if (database != nullptr)
    {
        std::printf("35 log queue | dropped %llu | peak %.1f MB of %.0f MB | disconnect %.0f ms\n"
                   , static_cast<unsigned long long>(queue.lqDropped)
                   , static_cast<double>(queue.lqPeakBytes) / (1024.0 * 1024.0)
                   , static_cast<double>(queue.lqLimitBytes) / (1024.0 * 1024.0)
                   , stopMs);
    }

    int result{ 0 };
    if (opt.toFile)
    {
        const std::string prefix{ std::string(loglatency::timestamp().as_string()) + "," + opt.label + "," };
        char counts[32]{ };
        std::snprintf(counts, sizeof(counts), "%u,%u", expected, lost);
        char runColumns[160]{ };
        if (database != nullptr)
        {
            std::snprintf(runColumns, sizeof(runColumns), "%u,%u,%llu,%u,on,%llu,%.1f,%.0f"
                         , static_cast<uint32_t>(_run.sourceCount), _run.notices, static_cast<unsigned long long>(_run.dropped), scopesLost
                         , static_cast<unsigned long long>(queue.lqDropped), static_cast<double>(queue.lqPeakBytes) / (1024.0 * 1024.0), stopMs);
        }
        else
        {
            std::snprintf(runColumns, sizeof(runColumns), "%u,%u,%llu,%u,off,,,"
                         , static_cast<uint32_t>(_run.sourceCount), _run.notices, static_cast<unsigned long long>(_run.dropped), scopesLost);
        }

        std::string lines{ result_line(prefix, "all", received, counts, rate, _run.firstUs, _run.lastUs, total, runColumns) };
        for (uint8_t i = 0u; i < _run.sourceCount; ++i)
        {
            const Source & source{ _run.sources[i] };
            lines += result_line(prefix, std::to_string(static_cast<uint32_t>(source.cookie)), source.received, ","
                               , arrival_rate(source.received, source.firstUs, source.lastUs), source.firstUs, source.lastUs
                               , perSource[i], ",,,,,,,");
        }

        const areg::String path{ loglatency::result_path(opt.file, "logsink") };
        if (loglatency::append_line(path, RESULT_HEADER, lines))
        {
            std::printf("35 logsink   | results appended to %s\n", path.as_string());
        }
        else
        {
            std::printf("35_logsink: could not write the results into %s\n", path.as_string());
            result = 4;
        }
    }

    std::fflush(stdout);
    return result;
}
