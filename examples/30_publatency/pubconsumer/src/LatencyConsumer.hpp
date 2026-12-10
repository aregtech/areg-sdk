/************************************************************************
 * \file        pubconsumer/src/LatencyConsumer.hpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit examples
 * \author      Artak Avetyan
 * \brief       Collection of Areg SDK examples.
 *              Latency benchmark service consumer component.
 ************************************************************************/

#ifndef EXAMPLES_30_PUBLATENCY_PUBCONSUMER_SRC_LATENCYCONSUMER_HPP
#define EXAMPLES_30_PUBLATENCY_PUBCONSUMER_SRC_LATENCYCONSUMER_HPP

/************************************************************************
 * Include files.
 ************************************************************************/
#include "areg/base/areg_global.h"
#include "areg/base/ArrayList.hpp"
#include "areg/base/File.hpp"
#include "areg/base/String.hpp"
#include "areg/base/Thread.hpp"
#include "areg/base/ThreadConsumer.hpp"
#include "areg/component/Component.hpp"
#include "areg/component/EventTemplate.hpp"
#include "areg/component/Timer.hpp"
#include "areg/component/TimerConsumer.hpp"
#include "aregextend/console/Console.hpp"
#include "aregextend/console/OptionParser.hpp"
#include "examples/30_publatency/services/LatencyConsumerBase.hpp"

#include <atomic>
#include <chrono>
#include <climits>
#include <string_view>
#include <vector>

//////////////////////////////////////////////////////////////////////////
// LatencySample -- one measured round-trip record
//////////////////////////////////////////////////////////////////////////

struct LatencySample
{
    uint32_t    seq     { 0u };     //!< 1-based sequence number of measured sample
    uint64_t    t1_ns   { 0u };     //!< Client send timestamp (ns)
    uint64_t    t2_ns   { 0u };     //!< Service echo timestamp (ns); 0 for broadcast
    uint64_t    t4_ns   { 0u };     //!< Client receive timestamp (ns)
    int64_t     rtt_ns  { 0  };     //!< Round-trip time = t4 - t1 (ns)
};

//////////////////////////////////////////////////////////////////////////
// ResultEntry -- summary statistics for one completed test run
//////////////////////////////////////////////////////////////////////////

struct ResultEntry
{
    uint32_t        run_no  { 0u };
    areg::String    timestamp{    };
    areg::String    mode    {    };
    areg::String    stop    {    };
    uint32_t        count   { 0u };
    uint32_t        warmup  { 0u };
    uint32_t        req_dur_ms { 0u };
    double          target_mps { 0.0 };
    double          min_us  { 0.0 };
    double          p50_us  { 0.0 };
    double          p90_us  { 0.0 };
    double          p95_us  { 0.0 };
    double          p99_us  { 0.0 };
    double          p999_us { 0.0 };
    double          max_us  { 0.0 };
    double          mean_us { 0.0 };
    double          dur_ms  { 0.0 };   //!< Actual measured wall-clock duration of the run (ms)
    double          mps     { 0.0 };   //!< Throughput: measured messages per second
    bool            valid   { false };

    ResultEntry() = default;
    ResultEntry(const ResultEntry &) = default;
    ResultEntry & operator=(const ResultEntry &) = default;
};

//////////////////////////////////////////////////////////////////////////
// FileMode -- where the results of the runs are written
//////////////////////////////////////////////////////////////////////////

enum class FileMode : uint8_t
{
      Off       //!< -f=off: nothing is written.
    , Single    //!< -f or -f=<name>: every run is appended to one file.
    , PerMode   //!< -f=auto: every run is appended to the file of its mode.
};

//!< The number of latency modes, `pp0` to `pp65536` and `bc0` to `bc65536`: the longest list `-m` accepts.
constexpr uint32_t LATENCY_MODE_COUNT { 22u };

//////////////////////////////////////////////////////////////////////////
// CmdData -- carries a parsed console command to the component thread
//////////////////////////////////////////////////////////////////////////

struct CmdData
{
    bool                    quit        { false };
    bool                    quit_local  { false };
    bool                    help        { false };
    bool                    start       { false };
    bool                    stop        { false };
    bool                    set_mode    { false };
    bool                    set_count   { false };
    bool                    set_warmup  { false };
    bool                    set_duration{ false };
    bool                    set_pause   { false };
    bool                    set_file    { false };  //!< -f was given
    bool                    set_raw     { false };  //!< -r was given
    bool                    set_label   { false };  //!< -l was given
    bool                    raw_on      { false };  //!< -r value: true to write every sample
    bool                    error       { false };
    uint32_t                start_runs  { 1u };
    Latency::LatencyMode    modes[LATENCY_MODE_COUNT] { };  //!< -m value: the modes in the order they run
    uint32_t                mode_count  { 0u };  //!< Number of valid entries in `modes`
    uint32_t                count       { 0u };
    uint32_t                warmup      { 0u };
    uint32_t                duration_ms { 0u };  //!< -d value, milliseconds (run duration)
    uint32_t                pause_ms    { 0u };  //!< -p value, milliseconds (pause between batch cycles)
    FileMode                file_mode   { FileMode::Off };
    areg::String            file_name   {    };  //!< name from -f=<name>, empty for the default name
    areg::String            label       {    };  //!< text from -l=<label>, empty to clear it

    CmdData() = default;
    CmdData(const CmdData &) = default;
    CmdData & operator=(const CmdData &) = default;
};

AREG_DECLARE_EVENT(CmdData, EventCommand, CmdConsumerBase);

//////////////////////////////////////////////////////////////////////////
// LatencyConsumer class declaration
//////////////////////////////////////////////////////////////////////////
/**
 * \brief   Service consumer component for the latency benchmark.
 *          Drives ping-pong and broadcast tests, collects samples, shows
 *          live stats, and maintains a circular results table (last 8 runs).
 *          Commands are parsed by OptionParser (both short -m= and long mode= forms).
 **/
class LatencyConsumer final : public    areg::Component
                            , protected LatencyConsumerBase
                            , protected areg::TimerConsumer
                            , protected areg::ThreadConsumer
{
    friend class areg::Component;
    friend class CmdConsumer;
    friend class DisplayConsumer;

//////////////////////////////////////////////////////////////////////////
// Nested command consumer -- forwards events to the component thread
//////////////////////////////////////////////////////////////////////////
    class CmdConsumer : public CmdConsumerBase
    {
    public:
        explicit CmdConsumer(LatencyConsumer & owner)
            : CmdConsumerBase ( )
            , mOwner        ( owner )
        { }

        virtual ~CmdConsumer() = default;

    private:
        void process_event(const CmdData & data) final;

    private:
        LatencyConsumer & mOwner;
        AREG_NOCOPY_NOMOVE(CmdConsumer);
    };

//////////////////////////////////////////////////////////////////////////
// Nested display consumer -- drives the 1-second console refresh thread
//////////////////////////////////////////////////////////////////////////
    class DisplayConsumer : public areg::ThreadConsumer
    {
    public:
        explicit DisplayConsumer(LatencyConsumer & owner)
            : areg::ThreadConsumer( )
            , mOwner              ( owner )
        { }

        virtual ~DisplayConsumer() = default;

    private:
        void on_run() final;

    private:
        LatencyConsumer & mOwner;
        AREG_NOCOPY_NOMOVE(DisplayConsumer);
    };

    enum class ConsumerCmd : int32_t
    {
          Quit     = 1
        , Help     = 2
        , Start    = 4
        , Stop     = 5
        , Mode     = 6
        , Count    = 7
        , Warmup   = 8
        , Duration = 9
        , File     = 10
        , Raw      = 11
        , Label    = 12
    };

    //!< Selects how a measured run is bounded and (optionally) paced, chosen from the bounds given
    //!< on the start command line: `-c` only, `-d` only, or both `-c` and `-d` together.
    enum class StopMode : uint8_t
    {
          ByCount       //!< `-c` only: stop after mCount measured samples; messages sent at max rate.
        , ByDuration    //!< `-d` only: stop after mDurationNs of measured wall-clock; messages at max rate.
        , Paced         //!< `-c` and `-d`: send exactly mCount messages spread across mDurationNs
                        //!< (target rate = mCount / mDurationNs). Stops by count; rate is best-effort.
    };

//////////////////////////////////////////////////////////////////////////
// Internal constants
//////////////////////////////////////////////////////////////////////////
private:
    static constexpr uint32_t MAX_RESULT_ROWS { 10u };

    static constexpr std::string_view THREAD_INPUT   { "LatencyConsumerInputThread" };
    static constexpr std::string_view THREAD_DISPLAY { "LatencyConsumerDisplayThread" };
    static constexpr std::string_view TIMER_PACE     { "LatencyConsumerPaceTimer" };
    static constexpr std::string_view TIMER_BATCH    { "LatencyConsumerBatchTimer" };
    //!< Headless only: how long to wait for the service provider to become reachable before
    //!< giving up. Without this an unattended run would wait for ever when the provider or
    //!< the message router is missing.
    static constexpr uint32_t CONNECT_TIMEOUT_MS    { 30000u };
    //!< Headless only: how long the benchmark may make no progress at all before it is
    //!< declared stuck. Keep it larger than the pause between batch cycles (`-p`).
    static constexpr uint32_t STALL_TIMEOUT_MS      { 60000u };
    //!< How often the headless watchdog looks at the progress.
    static constexpr uint32_t WATCHDOG_TICK_MS      { 250u };

    static constexpr uint32_t DEFAULT_COUNT         { 5000u };
    static constexpr uint32_t DEFAULT_WARMUP        { 1000u };
    static constexpr uint32_t DEFAULT_PAUSE_MS      { 1000u };
    static constexpr uint64_t DEFAULT_DURATION_NS   { 0u };
    //!< Pre-reservation estimate for duration runs
    static constexpr uint32_t DURATION_RESERVE_PER_SEC { 200000u };
    //!< Upper bound on pre-reserved samples, to keep memory bounded for long duration runs.
    static constexpr uint32_t MAX_SAMPLE_RESERVE    { 4000000u };
    //!< Size of the buffer the samples are formatted into before they are written.
    static constexpr uint32_t TEXT_BUFFER_SIZE      { 256u * 1024u };
    //!< Longest line of a result or a sample, the line end included.
    static constexpr uint32_t MAX_TEXT_LINE         { 256u };

    //!< Name of the result files without the date and the extension.
    static constexpr std::string_view FILE_TAG      { "latency" };
    static constexpr std::string_view FILE_EXT      { ".csv" };
    static constexpr std::string_view SAMPLES_EXT   { "-samples.csv" };
    static constexpr std::string_view RESULT_HEADER { "timestamp,label,run,mode,stop,samples,warmup,req_dur_ms,target_msg_s,min_us,p50_us,p90_us,p95_us,p99_us,p999_us,max_us,mean_us,duration_ms,msg_per_sec\n" };
    static constexpr std::string_view SAMPLES_HEADER{ "timestamp,label,run,mode,seq,t1_ns,t2_ns,t4_ns,rtt_ns,rtt_us\n" };
    //!< The format of the timestamp column, local time with milliseconds.
    static constexpr std::string_view TIMESTAMP_FORMAT{ "%Y-%m-%d %H:%M:%S.%l" };
    //!< The longest label accepted by -l.
    static constexpr uint32_t MAX_LABEL_LENGTH      { 32u };

//////////////////////////////////////////////////////////////////////////
// Console layout coordinates
//////////////////////////////////////////////////////////////////////////
private:
    static constexpr areg::ext::Console::Coord COORD_TITLE    { 0,  0 };
    static constexpr areg::ext::Console::Coord COORD_LIVE     { 0,  1 };
    static constexpr areg::ext::Console::Coord COORD_SEP1     { 0,  2 };
    static constexpr areg::ext::Console::Coord COORD_RUN      { 0,  3 };
    static constexpr areg::ext::Console::Coord COORD_SET      { 0,  4 };
    static constexpr areg::ext::Console::Coord COORD_PP       { 0,  5 };
    static constexpr areg::ext::Console::Coord COORD_BC       { 0,  6 };
    static constexpr areg::ext::Console::Coord COORD_EXAMPLE  { 0,  7 };
    static constexpr areg::ext::Console::Coord COORD_SEP2     { 0,  8 };
    static constexpr areg::ext::Console::Coord COORD_INPUT    { 0,  9 };
    static constexpr areg::ext::Console::Coord COORD_STATUS   { 0, 10 };
    static constexpr areg::ext::Console::Coord COORD_SEP3     { 0, 11 };
    static constexpr areg::ext::Console::Coord COORD_SETTINGS { 0, 12 };
    static constexpr areg::ext::Console::Coord COORD_SEP4     { 0, 13 };
    static constexpr areg::ext::Console::Coord COORD_RES_HDR  { 0, 14 };
    static constexpr areg::ext::Console::Coord COORD_TBL_TOP  { 0, 15 };
    static constexpr areg::ext::Console::Coord COORD_TBL_HDR  { 0, 16 };
    static constexpr areg::ext::Console::Coord COORD_TBL_SEP  { 0, 17 };
    static constexpr areg::ext::Console::Coord COORD_TBL_ROW0 { 0, 18 };  //!< First data row
    static constexpr areg::ext::Console::Coord COORD_TBL_BOT  { 0, COORD_TBL_ROW0.posY + MAX_RESULT_ROWS };
    //!< Column where the typed command starts, right after the label of MSG_INPUT.
    static constexpr int16_t                   INPUT_COLUMN   { 11 };

//////////////////////////////////////////////////////////////////////////
// Console message strings
//////////////////////////////////////////////////////////////////////////
private:
    static constexpr std::string_view MSG_TITLE     { " Latency Benchmark -- Service Consumer (example #30)" };
    static constexpr std::string_view MSG_SEPARATOR { " --------------------------------------------------------------------------------------------------------------" };
    static constexpr std::string_view MSG_RUN       { " Run:     -s[=runs] start | -p stop | -q quit both | -q=1 quit consumer | -h redraw" };
    static constexpr std::string_view MSG_SET       { " Set:     -m=modes  -c=count  -w=warmup  -d=ms  -p=ms pause  -f[=name|auto|off] file  -r[=off] samples  -l=label" };
    static constexpr std::string_view MSG_PP_MODES  { " Round trip: pp0 | pp8 | pp16 | pp32 | pp64 | pp128 | pp256 | pp512 | pp1024 | pp4096 | pp65536" };
    static constexpr std::string_view MSG_BC_MODES  { " One way:    bc0 | bc8 | bc16 | bc32 | bc64 | bc128 | bc256 | bc512 | bc1024 | bc4096 | bc65536" };
    static constexpr std::string_view MSG_EXAMPLE   { " Example: -m=all -c=5000 -w=1000 -s=10 -f      (as published: every mode, 10 runs of 5000 each, one CSV file)" };
    static constexpr std::string_view MSG_INPUT     { " Command > %-100s" };
    static constexpr std::string_view MSG_SETTINGS  { " mode=%-6s stop=%-5s count=%-6u dur=%-6u warmup=%-3u pause=%-5u connected=%-3s label=%-32s" };
    static constexpr std::string_view MSG_RES_HDR   { " Test Results (last %u runs)    File: %-40s    Samples: %s" };
    // Table strings -- all 115 chars wide (1 leading space + 114 table chars)
    static constexpr std::string_view MSG_TBL_SEP   { " +-----+---------+--------+----------+----------+----------+----------+----------+----------+----------+----------+" };
    static constexpr std::string_view MSG_TBL_HDR   { " |  #  |    Mode |  Count |  Min(us) |  P50(us) |  P95(us) |  P99(us) |  Max(us) | Mean(us) |  Dur(ms) |    Msg/s |" };
    static constexpr std::string_view MSG_TBL_EMPTY { " |     |         |        |          |          |          |          |          |          |          |          |" };
    static constexpr std::string_view MSG_TBL_ROW   { " | %3u | %-7s | %6u | %8.2f | %8.2f | %8.2f | %8.2f | %8.2f | %8.2f | %8.0f | %8.0f |" };

//////////////////////////////////////////////////////////////////////////
// Constructor / Destructor
//////////////////////////////////////////////////////////////////////////
public:
    LatencyConsumer(const areg::ComponentEntry & entry, areg::ComponentThread & owner);
    ~LatencyConsumer() = default;

    /**
     * \brief   Tells whether a headless run ended badly: the provider never became
     *          reachable, the command line was wrong, or the benchmark got stuck.
     *          `main()` uses it to choose the exit code, so a script notices the problem.
     **/
    [[nodiscard]]
    static bool has_failed() noexcept;

//////////////////////////////////////////////////////////////////////////
// Component lifecycle overrides
//////////////////////////////////////////////////////////////////////////
protected:
    void startup_component(areg::ComponentThread & comThread) final;
    void shutdown_component(areg::ComponentThread & comThread) noexcept final;

//////////////////////////////////////////////////////////////////////////
// LatencyConsumerBase overrides
//////////////////////////////////////////////////////////////////////////
protected:
    /**
     * \brief   Triggered when the service provider connects or disconnects.
     * \param   status  The service connection status.
     * \param   proxy   The Service Interface Proxy object reporting the connection.
     * \return  Returns true if this service connection notification was relevant to this consumer.
     **/
    bool service_connected(areg::ServiceConnectionState status, areg::ProxyBase & proxy) final;

    /**
     * \brief   Response callback.
     *          Response of latency benchmark test request
     *          Override this method to handle the Response call from the service provider.
     *          This call is automatically triggered on every appropriate request call.
     * \param   mode    The latency test mode that was setup
     * \see     request_start_mode
     **/
    void response_start_mode(const Latency::LantencySetup& mode) final;

    /**
     * \brief   Response callback.
     *          Response with id and timestamp, and without extra data
     *          Override this method to handle the Response call from the service provider.
     *          This call is automatically triggered on every appropriate request call.
     * \see     request_ping_pong_0
     **/
    void response_ping_pong_0(uint32_t id, uint64_t start, uint64_t replied) final;

    /**
     * \brief   Response callback.
     *          Response with id and timestamp, and with 8 Bytes extra data
     *          Override this method to handle the Response call from the service provider.
     *          This call is automatically triggered on every appropriate request call.
     * \see     request_ping_pong_8
     **/
    void response_ping_pong_8(uint32_t id, uint64_t begin, uint64_t replied, const Latency::Data8& data8) final;

    /**
     * \brief   Response callback.
     *          Response with id and timestamp, and with 16 Bytes extra data
     *          Override this method to handle the Response call from the service provider.
     *          This call is automatically triggered on every appropriate request call.
     * \see     request_ping_pong_16
     **/
    void response_ping_pong_16(uint32_t id, uint64_t begin, uint64_t replied, const Latency::Data16& data16) final;

    /**
     * \brief   Response callback.
     *          Response with id and timestamp, and with 32 Bytes extra data
     *          Override this method to handle the Response call from the service provider.
     *          This call is automatically triggered on every appropriate request call.
     * \see     request_ping_pong_32
     **/
    void response_ping_pong_32(uint32_t id, uint64_t begin, uint64_t replied, const Latency::Data32& data32) final;

    /**
     * \brief   Response callback.
     *          Response with id and timestamp, and with 64 Bytes extra data
     *          Override this method to handle the Response call from the service provider.
     *          This call is automatically triggered on every appropriate request call.
     * \see     request_ping_pong_64
     **/
    void response_ping_pong_64(uint32_t id, uint64_t begin, uint64_t replied, const Latency::Data64& data64) final;

    /**
     * \brief   Response callback.
     *          Response with id and timestamp, and with 128 Bytes extra data
     *          Override this method to handle the Response call from the service provider.
     *          This call is automatically triggered on every appropriate request call.
     * \see     request_ping_pong_128
     **/
    void response_ping_pong_128(uint32_t id, uint64_t begin, uint64_t replied, const Latency::Data128& data128) final;

    /**
     * \brief   Response callback.
     *          Response with id and timestamp, and with 256 Bytes extra data
     *          Override this method to handle the Response call from the service provider.
     *          This call is automatically triggered on every appropriate request call.
     * \see     request_ping_pong_256
     **/
    void response_ping_pong_256(uint32_t id, uint64_t begin, uint64_t replied, const Latency::Data256& data256) final;

    /**
     * \brief   Response callback.
     *          Response with id and timestamp, and with 512 Bytes extra data
     *          Override this method to handle the Response call from the service provider.
     *          This call is automatically triggered on every appropriate request call.
     * \see     request_ping_pong_512
     **/
    void response_ping_pong_512(uint32_t id, uint64_t begin, uint64_t replied, const Latency::Data512& data512) final;

    /**
     * \brief   Response callback.
     *          Response with id and timestamp, and with 1024 Bytes extra data
     *          Override this method to handle the Response call from the service provider.
     *          This call is automatically triggered on every appropriate request call.
     * \see     request_ping_pong_1024
     **/
    void response_ping_pong_1024(uint32_t id, uint64_t begin, uint64_t replied, const Latency::Data1024& data1024) final;

    /**
     * \brief   Response callback.
     *          Response with id and timestamp, and with 4096 Bytes extra data
     *          Override this method to handle the Response call from the service provider.
     *          This call is automatically triggered on every appropriate request call.
     * \see     request_ping_pong_4096
     **/
    void response_ping_pong_4096(uint32_t id, uint64_t begin, uint64_t replied, const Latency::Data4096& data4096) final;

    /**
     * \brief   Response callback.
     *          Response with id and timestamp, and with 65536 Bytes extra data
     *          Override this method to handle the Response call from the service provider.
     *          This call is automatically triggered on every appropriate request call.
     * \see     request_ping_pong_65536
     **/
    void response_ping_pong_65536(uint32_t id, uint64_t begin, uint64_t replied, const Latency::Data65536& data65536) final;

    /**
     * \brief   Service provider broadcast.
     *          Broadcast message with id and timestamp without extra data
     *          Override this method to handle the Broadcast call from the service provider.
     *          This call is automatically triggered on every appropriate broadcast event.
     **/
    void broadcast_message_0(uint32_t id, uint64_t begin) final;

    /**
     * \brief   Service provider broadcast.
     *          Broadcast message with id and timestamp with extra 8 Bytes data
     *          Override this method to handle the Broadcast call from the service provider.
     *          This call is automatically triggered on every appropriate broadcast event.
     **/
    void broadcast_message_8(uint32_t id, uint64_t begin, const Latency::Data8 & data8) final;

    /**
     * \brief   Service provider broadcast.
     *          Broadcast message with id and timestamp with extra 16 Bytes data
     *          Override this method to handle the Broadcast call from the service provider.
     *          This call is automatically triggered on every appropriate broadcast event.
     **/
    void broadcast_message_16(uint32_t id, uint64_t begin, const Latency::Data16 & data16) final;

    /**
     * \brief   Service provider broadcast.
     *          Broadcast message with id and timestamp with extra 32 Bytes data
     *          Override this method to handle the Broadcast call from the service provider.
     *          This call is automatically triggered on every appropriate broadcast event.
     **/
    void broadcast_message_32(uint32_t id, uint64_t begin, const Latency::Data32 & data32) final;

    /**
     * \brief   Service provider broadcast.
     *          Broadcast message with id and timestamp with extra 64 Bytes data
     *          Override this method to handle the Broadcast call from the service provider.
     *          This call is automatically triggered on every appropriate broadcast event.
     **/
    void broadcast_message_64(uint32_t id, uint64_t begin, const Latency::Data64 & data64) final;

    /**
     * \brief   Service provider broadcast.
     *          Broadcast message with id and timestamp with extra 128 Bytes data
     *          Override this method to handle the Broadcast call from the service provider.
     *          This call is automatically triggered on every appropriate broadcast event.
     **/
    void broadcast_message_128(uint32_t id, uint64_t begin, const Latency::Data128 & data128) final;

    /**
     * \brief   Service provider broadcast.
     *          Broadcast message with id and timestamp with extra 256 Bytes data
     *          Override this method to handle the Broadcast call from the service provider.
     *          This call is automatically triggered on every appropriate broadcast event.
     **/
    void broadcast_message_256(uint32_t id, uint64_t begin, const Latency::Data256 & data256) final;

    /**
     * \brief   Service provider broadcast.
     *          Broadcast message with id and timestamp with extra 512 Bytes data
     *          Override this method to handle the Broadcast call from the service provider.
     *          This call is automatically triggered on every appropriate broadcast event.
     **/
    void broadcast_message_512(uint32_t id, uint64_t begin, const Latency::Data512 & data512) final;

    /**
     * \brief   Service provider broadcast.
     *          Broadcast message with id and timestamp with extra 1024 Bytes data
     *          Override this method to handle the Broadcast call from the service provider.
     *          This call is automatically triggered on every appropriate broadcast event.
     **/
    void broadcast_message_1024(uint32_t id, uint64_t begin, const Latency::Data1024 & data1024) final;

    /**
     * \brief   Service provider broadcast.
     *          Broadcast message with id and timestamp with extra 4096 Bytes data
     *          Override this method to handle the Broadcast call from the service provider.
     *          This call is automatically triggered on every appropriate broadcast event.
     **/
    void broadcast_message_4096(uint32_t id, uint64_t begin, const Latency::Data4096 & data4096) final;

    /**
     * \brief   Service provider broadcast.
     *          Broadcast message with id and timestamp with extra 655336 Bytes data
     *          Override this method to handle the Broadcast call from the service provider.
     *          This call is automatically triggered on every appropriate broadcast event.
     **/
    void broadcast_message_65536(uint32_t id, uint64_t begin, const Latency::Data65536 & data65536) final;

    /**
     * \brief   Triggered when the latency_setup attribute is updated. Contains the
     *          attribute value and validation flag. When notification is enabled,
     *          override this method in the derived class.
     *          Attribute latency_setup description:
     *          Current latency benchmark setup
     * \param   latency_setup   The value of the latency_setup attribute.
     * \param   state           The data validation flag.
     **/
    void on_latency_setup_update(const Latency::LantencySetup & latency_setup, areg::DataState state) final;

//////////////////////////////////////////////////////////////////////////
// TimerConsumer override
//////////////////////////////////////////////////////////////////////////
protected:
    void process_timer(areg::Timer & timer) final;

//////////////////////////////////////////////////////////////////////////
// ThreadConsumer override
//////////////////////////////////////////////////////////////////////////
protected:
    void on_run() final;

//////////////////////////////////////////////////////////////////////////
// Private methods
//////////////////////////////////////////////////////////////////////////
private:
    void _redraw_layout();
    void _update_live();
    void _update_settings() const;
    void _run_input_thread();

    /**
     * \brief   Body of the watchdog that guards a headless run.
     *
     *          It runs on the thread that reads the console when there is one. First it waits
     *          for the service provider to appear; then it watches that the benchmark keeps
     *          making progress. If either fails it prints the reason and ends the
     *          application, so an unattended run can never wait for ever.
     **/
    void _run_headless_watchdog();

    /**
     * \brief   Turns one typed or given command line into a command record.
     *
     *          The same text is accepted from the console and from the command line of the
     *          process, so both ways behave exactly alike. Called only from the input thread,
     *          or once from the component thread when the process runs headless; never from
     *          both at the same time.
     *
     * \param   line    The command line, for example "-m=pp64 -c=10000 -w=1000".
     * \param   out     Receives the parsed command.
     * \return  Returns true when the line asked for at least one thing. A line that asked
     *          for nothing is ignored by the caller.
     **/
    bool _parse_command(const areg::String & line, CmdData & out);

    /**
     * \brief   Reads the value of `-m`: one mode, a comma separated list of modes, or `all`
     *          for every mode, one-way modes first. The modes run in the order given.
     *
     * \param   value   The value of the option, for example "bc0,bc64,pp64" or "all".
     * \param   out     Receives the modes in `modes` and their number in `mode_count`.
     * \return  Returns false if a name is unknown or the list has more than
     *          LATENCY_MODE_COUNT entries.
     **/
    static bool _parse_modes(const areg::String & value, CmdData & out);

    /**
     * \brief   Moves on to the next mode of the list given with `-m`, after the last run of
     *          the current mode. The next batch of `-s` runs then measures that mode, in the
     *          same session, with the same processes.
     * \return  Returns true if there was a next mode. Returns false when the list is done,
     *          or when the result file of the next mode could not be opened.
     **/
    bool _start_next_mode();

    /**
     * \brief   Shows one short status line, for example "Saved: result.csv".
     *
     *          With the console it is written into the status row under the command line and
     *          stays there until the next command. Without the console it is written as a plain
     *          line to the standard output, so that a script sees it too. Every status message
     *          of this component goes through here, so neither mode can be forgotten.
     *
     * \param   text    The message. Format it before calling if it needs values.
     **/
    void _status(const areg::String & text);

    /**
     * \brief   Prints the usage text of the command line to the standard output.
     *          Used in headless mode, where there is no console to draw the help into.
     **/
    void _print_usage() const;

    /**
     * \brief   Prints one finished run as a single line of plain text.
     *          Used in headless mode instead of the result table of the console.
     **/
    void _print_result(const ResultEntry & result) const;

    /**
     * \brief   Ends the whole benchmark: stops the batch, closes the result files,
     *          asks the service provider to quit as well, and quits this application.
     *          This is what the console command `-q` does, and what headless mode does by
     *          itself once the last run is finished.
     **/
    void _quit_all();
    void _run_display_thread();
    void _on_cmd_event(const CmdData & data);
    bool _start_test();
    void _stop_test();
    void _cancel_batch();
    void _start_next_batch_cycle();
    void _send_next_ping();
    void _send_next_oneway();   //!< Broadcast/one-way: pull the next message from the provider.
    void _send_next_paced();    //!< Dispatch the next ping/one-way send (used by the pacing timer).
    void _record_sample(uint64_t t1, uint64_t t2, uint64_t t4);

    /**
     * \brief   Computes final stats, updates the live display with the final summary,
     *          stores a ResultEntry in the circular buffer, draws the table row, and
     *          appends the run to the open result files. Called when a test completes.
     **/
    void _finish_test();

    void _draw_result_row(uint32_t slot) const;
    void _redraw_results_table() const;

    //!< Draws the results header with the names of the files the runs are written to.
    void _draw_file_info() const;

    /**
     * \brief   Opens, switches or closes the result and the sample files to match the
     *          file mode, the file name, the mode of the test and the `-r` switch.
     *          A file that is already open stays open.
     * \return  Returns false if a file could not be opened. Writing is then switched off.
     **/
    bool _apply_file_settings();

    //!< Closes the result and the sample files.
    void _close_files();

    /**
     * \brief   Opens a file for appending. A new or empty file gets the header line first.
     * \param   file    The file object to open.
     * \param   path    The path of the file.
     * \param   header  The header line, with its line end.
     * \return  Returns true if the file is open for appending.
     **/
    static bool _open_append(areg::File & file, const areg::String & path, std::string_view header);

    //!< Appends one line with the result of a run to the result file.
    void _write_result(const ResultEntry & result);

    //!< Appends every measured sample of the run to the sample file.
    void _write_samples(const ResultEntry & result);

//////////////////////////////////////////////////////////////////////////
// Member variables
//////////////////////////////////////////////////////////////////////////
private:
    /**
     * \brief   True when the application was started with a command line, so it runs without
     *          the full screen console. In that mode nothing is drawn, no key is read, the
     *          given command is executed as soon as the provider is reachable, every finished
     *          run is printed as one line of plain text, and the application quits by itself
     *          when the last run is done. See common/headless.hpp.
     **/
    const bool              mHeadless;

    //!< The command taken from the command line, waiting for the provider to become
    //!< reachable. Only used in headless mode.
    CmdData                 mStartupCmd;

    //!< Set once the start-up command has been handed over, so that a reconnect cannot start
    //!< the same measurement a second time. Also read by the watchdog thread.
    std::atomic_bool        mStartupCmdSent;

    areg::Thread            mInputThread;   //!< Console input thread
    std::atomic_bool        mQuit;          //!< Set to true to stop input and display threads
    CmdConsumer             mCmdConsumer;   //!< Receives EventCommand on component thread
    DisplayConsumer         mDisplayConsumer;   //!< Must be declared before mDisplayThread
    areg::Thread            mDisplayThread;     //!< 1-second console refresh thread

    Latency::LatencyMode    mMode;
    uint32_t                mCount;
    uint32_t                mWarmup;
    uint64_t                mDurationNs;    //!< -d run duration in nanoseconds (0 = unset)
    StopMode                mStopMode;      //!< Active run regime: count-, duration-bounded, or paced
    uint64_t                mPacingIntervalNs;  //!< Paced mode: target ns between measured sends (mDurationNs/mCount)
    uint32_t                mPauseMs;       //!< -p run pause in milliseconds for batch execution
    uint32_t                mBatchRunsLeft; //!< Remaining batch cycles to execute after the current run
    uint32_t                mRunsPerMode;   //!< Runs of every mode of the list, set by -s
    Latency::LatencyMode    mModeList[LATENCY_MODE_COUNT];  //!< The modes set by -m, in the order they run
    uint32_t                mModeCount;     //!< Number of valid entries in mModeList
    uint32_t                mModeNext;      //!< Index of the mode that runs after the current one

    FileMode                mFileMode;      //!< Where the results are written, set by -f
    bool                    mRawEnabled;    //!< True if every sample is written as well, set by -r
    areg::String            mLabel;         //!< Text written into the label column of the files, set by -l
    areg::String            mFileBase;      //!< File path without extension; with -f=auto without the mode
    areg::String            mResultPath;    //!< Path of the open result file
    areg::String            mSamplesPath;   //!< Path of the open sample file
    areg::File              mResultFile;    //!< One line per run
    areg::File              mSamplesFile;   //!< One line per measured sample
    std::vector<char>       mTextBuffer;    //!< Samples are formatted here and written in large blocks

    uint32_t                mCurrentSeq;    //!< Total arrivals since test start (warmup + measured)
    uint64_t                mMeasureStartNs;//!< Send timestamp (t1) of the first measured sample; window origin
    bool                    mTestRunning;
    uint32_t                mTotalRuns;     //!< Completed test runs since startup

    areg::ArrayList<LatencySample>  mSamples;
    std::atomic<uint32_t>   mSampleCount;   //!< Atomic count of mSamples; safe to read from display thread
    std::vector<int64_t>    mSortBuffer;    //!< Reused rtt scratch buffer for percentile sort (no per-run alloc)

    int64_t                 mRunMin;
    int64_t                 mRunMax;
    int64_t                 mRunSum;
    uint32_t                mLastRateCount;

    std::atomic<uint32_t>   mLiveRunNo;     //!< Number of the run started last, 0 if none
    std::atomic<uint32_t>   mLiveDoneNo;    //!< Number of the run finished last, 0 if none
    std::atomic<uint32_t>   mLiveBatchRun;  //!< Position of the current run in its batch
    std::atomic<uint32_t>   mLiveBatchSize; //!< Runs in the current batch
    areg::String            mStatusText;    //!< Text of the status row, redrawn with the layout

    areg::Timer             mPaceTimer;     //!< One-shot timer gating the next paced send (no CPU spin)
    areg::Timer             mBatchTimer;    //!< One-shot timer to start the next batch cycle

    ResultEntry             mResults[MAX_RESULT_ROWS];  //!< Circular results buffer

//////////////////////////////////////////////////////////////////////////
// Forbidden calls
//////////////////////////////////////////////////////////////////////////
private:
    AREG_NOCOPY_NOMOVE(LatencyConsumer);
};

//////////////////////////////////////////////////////////////////////////
// LatencyConsumer inline methods
//////////////////////////////////////////////////////////////////////////

#endif  // EXAMPLES_30_PUBLATENCY_PUBCONSUMER_SRC_LATENCYCONSUMER_HPP
