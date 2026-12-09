//============================================================================
// Name        : main.cpp
// Author      : Artak Avetyan
// Version     :
// Copyright   : (c) 2021-2026 Aregtech (Artak Avetyan).
// Description : Log source of the logging benchmark. It writes log messages
//               and measures how long one LOG_DBG call takes. The messages
//               go to the log collector, where 35_logsink receives them.
//               By default each thread writes as fast as it can; with -p each
//               thread writes -b messages per period, paced by a timer.
//               With -f the results are also appended to a CSV file.
//============================================================================

#include "areg/base/areg_global.h"
#include "areg/appbase/Application.hpp"
#include "areg/base/SyncPrimitives.hpp"
#include "areg/base/Thread.hpp"
#include "areg/base/ThreadConsumer.hpp"
#include "areg/logging/areg_log.h"
#include "common/result_file.hpp"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <string>
#include <thread>
#include <vector>

#ifdef _MSC_VER
    #pragma comment(lib, "areg")
#endif // _MSC_VER

DEF_LOG_SCOPE(examples_35_logsource_LogThread, generate);
DEF_LOG_SCOPE(examples_35_logsource_PacedThread, generate);

namespace
{
    using Clock = std::chrono::steady_clock;

    //!< The most strings and the most numbers one message can carry.
    constexpr uint32_t  MAX_ARGS        { 5u };
    //!< Milliseconds the source waits for the log collector before it gives up.
    constexpr uint32_t  CONNECT_MS      { 5'000u };
    //!< The header line of the result file.
    constexpr std::string_view  RESULT_HEADER
    {
        "timestamp,label,cookie,threads,strings,numbers,period_ms,burst,count,warmup,written,measured,"
        "begin_us,end_us,clock_ns,p50_ns,p90_ns,p99_ns,p999_ns,max_ns,mean_ns,rate_msg_s\n"
    };

    //!< The options of a run.
    struct Options
    {
        uint32_t    count   { 100'000u };   //!< Messages each thread measures.
        uint32_t    warmup  { 1'000u };     //!< Messages each thread writes before it measures.
        uint32_t    threads { 1u };         //!< Threads that write logs at the same time.
        uint32_t    strings { 3u };         //!< Strings in one message, 0 to 5.
        uint32_t    numbers { 3u };         //!< Numbers in one message, 0 to 5.
        uint32_t    period  { 0u };         //!< Milliseconds of one pacing period, 0 for no pause.
        uint32_t    burst   { 1u };         //!< Messages each thread writes per period.
        uint64_t    startAt { 0u };         //!< Milliseconds since 1 January 1970 when the threads start, 0 to start at once.
        bool        toFile  { false };      //!< True to append the results to a file.
        std::string file    { };            //!< Name of the result file, empty for the default name.
        std::string label   { };            //!< Text written into the label column of the result file.
    };

    //!< Reads the value of an option like "-c=1000". Returns false if the argument is another option.
    bool read_option(const char * arg, const char * name, uint32_t & value)
    {
        const std::size_t len{ std::strlen(name) };
        if ((std::strncmp(arg, name, len) != 0) || (arg[len] != '='))
            return false;

        value = static_cast<uint32_t>(std::strtoul(arg + len + 1, nullptr, 10));
        return true;
    }

    //!< Reads the text of an option like "-l=run1". Returns false if the argument is another option.
    bool read_text(const char * arg, const char * name, std::string & value)
    {
        const std::size_t len{ std::strlen(name) };
        if ((std::strncmp(arg, name, len) != 0) || (arg[len] != '=') || (arg[len + 1] == '\0'))
            return false;

        value = arg + len + 1;
        return true;
    }

    bool parse_options(int argc, char ** argv, Options & opt)
    {
        for (int i = 1; i < argc; ++i)
        {
            const char * arg{ argv[i] };
            if (std::strcmp(arg, "-f") == 0)
            {
                opt.toFile = true;
            }
            else if (read_text(arg, "-f", opt.file))
            {
                opt.toFile = true;
            }
            else if (std::strncmp(arg, "-a=", 3) == 0)
            {
                opt.startAt = std::strtoull(arg + 3, nullptr, 10);
            }
            else if ( (!read_text(arg, "-l", opt.label) || !loglatency::is_csv_field(opt.label.c_str()))
                   && !read_option(arg, "-c", opt.count)   && !read_option(arg, "-w", opt.warmup)
                   && !read_option(arg, "-t", opt.threads) && !read_option(arg, "-s", opt.strings)
                   && !read_option(arg, "-n", opt.numbers) && !read_option(arg, "-p", opt.period)
                   && !read_option(arg, "-b", opt.burst) )
            {
                std::printf("Usage: 35_logsource [-c=<count>] [-w=<warmup>] [-t=<threads>] [-s=<strings 0..5>] [-n=<numbers 0..5>]\n"
                            "                    [-p=<period ms>] [-b=<messages per period>] [-a=<start time, ms since 1970>]\n"
                            "                    [-f[=<result file>]] [-l=<label, no comma or quote>]\n");
                return false;
            }
        }

        opt.threads = std::max(opt.threads, 1u);
        opt.strings = std::min(opt.strings, MAX_ARGS);
        opt.numbers = std::min(opt.numbers, MAX_ARGS);
        opt.burst   = std::max(opt.burst, 1u);
        return (opt.count != 0u);
    }

    //!< Builds the format of a message with the given number of strings and numbers.
    std::string make_format(uint32_t strings, uint32_t numbers)
    {
        std::string result{ "msg" };
        for (uint32_t i = 0u; i < MAX_ARGS; ++i)
        {
            result += (i < strings) ? " %s" : "%.0s";
        }

        for (uint32_t i = 0u; i < MAX_ARGS; ++i)
        {
            result += (i < numbers) ? " %u" : "%.0u";
        }

        return result;
    }

    //!< The samples of one writer: the nanoseconds of each measured call and of the whole run.
    class LogSamples
    {
    public:
        LogSamples(const Options & opt, const std::string & format)
            : mFormat       ( format )
            , mSamples      ( opt.count, 0u )
            , mStep         ( opt.numbers != 0u ? 1u : 0u )
            , mSequence     ( 0u )
            , mDurationNs   ( 0u )
            , mBeginUs      ( 0u )
            , mEndUs        ( 0u )
        {
            constexpr uint32_t values[MAX_ARGS]{ 0u, 1024u, 65535u, 7u, 42u };
            for (uint32_t i = 0u; i < MAX_ARGS; ++i)
            {
                mNumbers[i] = (i < opt.numbers) ? values[i] : 0u;
            }
        }

        const std::vector<uint32_t> & samples() const noexcept
        {
            return mSamples;
        }

        uint64_t duration_ns() const noexcept
        {
            return mDurationNs;
        }

        uint64_t begin_us() const noexcept
        {
            return mBeginUs;
        }

        uint64_t end_us() const noexcept
        {
            return mEndUs;
        }

    protected:
        //!< Returns the nanoseconds since the given time.
        static uint32_t elapsed_ns(const Clock::time_point & start)
        {
            return static_cast<uint32_t>(std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - start).count());
        }

        //!< Advances the number that changes in every message.
        uint32_t next_sequence() noexcept
        {
            mSequence += mStep;
            return mSequence;
        }

        const std::string       mFormat;            //!< The format of every message.
        std::vector<uint32_t>   mSamples;           //!< Nanoseconds of each measured call.
        uint32_t                mNumbers[MAX_ARGS]; //!< The numbers of a message, 0 where not used.
        const uint32_t          mStep;              //!< 1 if the message has numbers, otherwise 0.
        uint32_t                mSequence;          //!< The number that changes in every message.
        uint64_t                mDurationNs;        //!< Nanoseconds of the measured part.
        uint64_t                mBeginUs;           //!< Wall clock time when the measured part began.
        uint64_t                mEndUs;             //!< Wall clock time when the measured part ended.
    };

    //!< A thread that writes the log messages as fast as it can.
    class LogThread final : public areg::Thread, protected areg::ThreadConsumer, public LogSamples
    {
    public:
        LogThread(const std::string & name, const Options & opt, const std::string & format)
            : areg::Thread  ( *this, name.c_str() )
            , LogSamples    ( opt, format )
            , mWarmup       ( opt.warmup )
        {
        }

    protected:
        void on_run() override
        {
            LOG_SCOPE(examples_35_logsource_LogThread, generate);
            [[maybe_unused]] const char * format{ mFormat.c_str() };
            for (uint32_t i = 0u; i < mWarmup; ++i)
            {
                [[maybe_unused]] const uint32_t seq{ next_sequence() };
                LOG_DBG(format, "alpha", "bravo", "charlie", "delta", "echo", seq, mNumbers[1], mNumbers[2], mNumbers[3], mNumbers[4]);
            }

            mBeginUs = loglatency::now_us();
            const Clock::time_point begin{ Clock::now() };
            for (uint32_t & sample : mSamples)
            {
                [[maybe_unused]] const uint32_t seq{ next_sequence() };
                const Clock::time_point start{ Clock::now() };
                LOG_DBG(format, "alpha", "bravo", "charlie", "delta", "echo", seq, mNumbers[1], mNumbers[2], mNumbers[3], mNumbers[4]);
                sample = elapsed_ns(start);
            }

            mDurationNs = static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - begin).count());
            mEndUs = loglatency::now_us();
        }

    private:
        const uint32_t  mWarmup;    //!< Messages written before the measured part.
    };

    //!< A thread that writes -b messages per -p milliseconds. A high resolution timer wakes it,
    //!< and on each tick it writes every message due by then, so a late tick does not lower the rate.
    class PacedThread final : public areg::Thread, protected areg::ThreadConsumer, public LogSamples
    {
    public:
        PacedThread(const std::string & name, const Options & opt, const std::string & format)
            : areg::Thread  ( *this, name.c_str() )
            , LogSamples    ( opt, format )
            , mPeriod       ( opt.period )
            , mWarmup       ( opt.warmup )
            , mBurst        ( opt.burst )
        {
        }

    protected:
        void on_run() override
        {
            LOG_SCOPE(examples_35_logsource_PacedThread, generate);
            [[maybe_unused]] const char * format{ mFormat.c_str() };
            const uint64_t total{ static_cast<uint64_t>(mWarmup) + mSamples.size() };
            const uint64_t periodNs{ static_cast<uint64_t>(mPeriod) * 1'000'000u };
            areg::SyncTimer tick(mPeriod, true);
            if (tick.set_timer() == false)
                return;

            const Clock::time_point begin{ Clock::now() };
            Clock::time_point measured{ begin };
            uint64_t written{ 0u };
            while (written < total)
            {
                static_cast<void>(tick.lock(areg::WAIT_INFINITE));
                const uint64_t elapsed{ static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - begin).count()) };
                const uint64_t due{ std::min(total, elapsed * mBurst / periodNs) };
                for ( ; written < due; ++written)
                {
                    [[maybe_unused]] const uint32_t seq{ next_sequence() };
                    if (written < mWarmup)
                    {
                        LOG_DBG(format, "alpha", "bravo", "charlie", "delta", "echo", seq, mNumbers[1], mNumbers[2], mNumbers[3], mNumbers[4]);
                        continue;
                    }

                    if (written == mWarmup)
                    {
                        mBeginUs = loglatency::now_us();
                    }

                    const Clock::time_point start{ Clock::now() };
                    if (written == mWarmup)
                    {
                        measured = start;
                    }

                    LOG_DBG(format, "alpha", "bravo", "charlie", "delta", "echo", seq, mNumbers[1], mNumbers[2], mNumbers[3], mNumbers[4]);
                    mSamples[static_cast<std::size_t>(written - mWarmup)] = elapsed_ns(start);
                }
            }

            static_cast<void>(tick.cancel_timer());
            mDurationNs = static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - measured).count());
            mEndUs = loglatency::now_us();
        }

    private:
        const uint32_t  mPeriod;    //!< Milliseconds of one pacing period.
        const uint32_t  mWarmup;    //!< Messages written before the measured part.
        const uint32_t  mBurst;     //!< Messages written per period.
    };

    //!< Measures the cost of one clock reading, which every sample contains.
    double clock_cost_ns()
    {
        constexpr uint32_t rounds{ 100'000u };
        const Clock::time_point begin{ Clock::now() };
        for (uint32_t i = 0u; i < rounds; ++i)
        {
            static_cast<void>(Clock::now());
        }

        return static_cast<double>(std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - begin).count()) / rounds;
    }

    //!< Waits until the log collector gave this source its cookie.
    bool wait_connected()
    {
        for (uint32_t waited = 0u; waited < CONNECT_MS; waited += 10u)
        {
            if (areg::cookie() != areg::COOKIE_UNKNOWN)
                return true;

            std::this_thread::sleep_for(std::chrono::milliseconds(10));
        }

        return false;
    }

    //!< Writes the messages from the given number of threads of type WriterThread.
    //!< The measured part of all threads together.
    struct Window
    {
        uint64_t    durationNs  { 0u };     //!< Nanoseconds of the longest measured part.
        uint64_t    beginUs     { 0u };     //!< Wall clock time when the first thread began measuring.
        uint64_t    endUs       { 0u };     //!< Wall clock time when the last thread ended.
    };

    template<class WriterThread>
    void run_threads(const Options & opt, const std::string & format, std::vector<uint32_t> & all, Window & window)
    {
        std::vector<std::unique_ptr<WriterThread>> threads;
        for (uint32_t i = 0u; i < opt.threads; ++i)
        {
            threads.emplace_back(std::make_unique<WriterThread>("LogSource_" + std::to_string(i), opt, format));
        }

        for (auto & thread : threads)
        {
            thread->start(areg::WAIT_INFINITE);
        }

        for (auto & thread : threads)
        {
            static_cast<void>(thread->shutdown(areg::WAIT_INFINITE));
            all.insert(all.end(), thread->samples().begin(), thread->samples().end());
            window.durationNs = std::max(window.durationNs, thread->duration_ns());
            window.endUs      = std::max(window.endUs, thread->end_us());
            if ((thread->begin_us() != 0u) && ((window.beginUs == 0u) || (thread->begin_us() < window.beginUs)))
            {
                window.beginUs = thread->begin_us();
            }
        }
    }
}

int main(int argc, char ** argv)
{
    Options opt;
    if (parse_options(argc, argv, opt) == false)
        return 1;

    areg::Application::setup(true, false, false, true, false);
    if (wait_connected() == false)
    {
        std::printf("35_logsource: the log collector is not reachable, start logcollector first.\n");
        areg::Application::release();
        return 2;
    }

    if (opt.startAt != 0u)
    {
        std::this_thread::sleep_until(std::chrono::system_clock::time_point(std::chrono::milliseconds(opt.startAt)));
    }

    const std::string format{ make_format(opt.strings, opt.numbers) };
    std::vector<uint32_t> all;
    all.reserve(static_cast<std::size_t>(opt.count) * opt.threads);
    Window window{ };
    if (opt.period != 0u)
    {
        run_threads<PacedThread>(opt, format, all, window);
    }
    else
    {
        run_threads<LogThread>(opt, format, all, window);
    }

    if (all.empty())
    {
        std::printf("35_logsource: no message written.\n");
        areg::Application::release();
        return 3;
    }

    std::sort(all.begin(), all.end());
    double sum{ 0.0 };
    for (uint32_t sample : all)
    {
        sum += sample;
    }

    const uint32_t cookie{ static_cast<uint32_t>(areg::cookie()) };
    const uint32_t measured{ static_cast<uint32_t>(all.size()) };
    const uint64_t written{ (static_cast<uint64_t>(opt.count) + opt.warmup) * opt.threads };
    const double clockNs{ clock_cost_ns() };
    const double p50{ loglatency::percentile(all, 0.50) };
    const double p90{ loglatency::percentile(all, 0.90) };
    const double p99{ loglatency::percentile(all, 0.99) };
    const double p999{ loglatency::percentile(all, 0.999) };
    const double maxNs{ static_cast<double>(all.back()) };
    const double mean{ sum / static_cast<double>(measured) };
    const double rate{ window.durationNs != 0u ? static_cast<double>(measured) * 1e9 / static_cast<double>(window.durationNs) : 0.0 };
    std::printf("35 logsource | threads %u | strings %u | numbers %u | period %u ms | burst %u | messages %u | clock %.1f ns | cookie %u\n"
               , opt.threads, opt.strings, opt.numbers, opt.period, opt.burst, measured, clockNs, cookie);
    std::printf("35 log call  | P50 %.0f ns | P90 %.0f ns | P99 %.0f ns | P99.9 %.0f ns | max %.0f ns | mean %.0f ns | rate %.0f msg/s\n"
               , p50, p90, p99, p999, maxNs, mean, rate);

    int result{ 0 };
    if (opt.toFile)
    {
        char line[512]{ };
        std::snprintf(line, sizeof(line), "%s,%s,%u,%u,%u,%u,%u,%u,%u,%u,%llu,%u,%llu,%llu,%.1f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f\n"
                     , loglatency::timestamp().as_string(), opt.label.c_str(), cookie
                     , opt.threads, opt.strings, opt.numbers, opt.period, opt.burst, opt.count, opt.warmup
                     , static_cast<unsigned long long>(written), measured
                     , static_cast<unsigned long long>(window.beginUs), static_cast<unsigned long long>(window.endUs)
                     , clockNs, p50, p90, p99, p999, maxNs, mean, rate);

        const areg::String path{ loglatency::result_path(opt.file, "logsource") };
        if (loglatency::append_line(path, RESULT_HEADER, line))
        {
            std::printf("35 logsource | results appended to %s\n", path.as_string());
        }
        else
        {
            std::printf("35_logsource: could not write the results into %s\n", path.as_string());
            result = 4;
        }
    }

    std::fflush(stdout);
    areg::Application::release();
    return result;
}
