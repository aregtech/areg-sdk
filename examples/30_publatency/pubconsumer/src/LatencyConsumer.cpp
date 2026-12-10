/************************************************************************
 * \file        pubconsumer/src/LatencyConsumer.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit examples
 * \author      Artak Avetyan
 * \brief       Collection of Areg SDK examples.
 *              Latency benchmark service consumer component implementation.
 ************************************************************************/

/************************************************************************
 * Include files.
 ************************************************************************/
#include "pubconsumer/src/LatencyConsumer.hpp"
#include "common/headless.hpp"
#include "common/latency_common.hpp"

#include "areg/appbase/Application.hpp"
#include "areg/base/DateTime.hpp"
#include "areg/base/File.hpp"
#include "areg/base/String.hpp"
#include "areg/component/ComponentThread.hpp"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <vector>

//////////////////////////////////////////////////////////////////////////
// LatencyConsumer::CmdConsumer implementation
//////////////////////////////////////////////////////////////////////////

namespace
{
    //!< Set when a headless run ends badly. Read by main() to pick the exit code.
    std::atomic_bool _theFailed{ false };

    //!< Every mode in the order `-m=all` runs them: one-way first, then the round trips.
    constexpr Latency::LatencyMode ALL_MODES[LATENCY_MODE_COUNT]
    {
          Latency::LatencyMode::Broadcast0,   Latency::LatencyMode::Broadcast8,    Latency::LatencyMode::Broadcast16
        , Latency::LatencyMode::Broadcast32,  Latency::LatencyMode::Broadcast64,   Latency::LatencyMode::Broadcast128
        , Latency::LatencyMode::Broadcast256, Latency::LatencyMode::Broadcast512,  Latency::LatencyMode::Broadcast1024
        , Latency::LatencyMode::Broadcast4096, Latency::LatencyMode::Broadcast65536
        , Latency::LatencyMode::Request0,     Latency::LatencyMode::Request8,      Latency::LatencyMode::Request16
        , Latency::LatencyMode::Request32,    Latency::LatencyMode::Request64,     Latency::LatencyMode::Request128
        , Latency::LatencyMode::Request256,   Latency::LatencyMode::Request512,    Latency::LatencyMode::Request1024
        , Latency::LatencyMode::Request4096,  Latency::LatencyMode::Request65536
    };
}

bool LatencyConsumer::has_failed() noexcept
{
    return _theFailed.load(std::memory_order_relaxed);
}

void LatencyConsumer::CmdConsumer::process_event(const CmdData & data)
{
    mOwner._on_cmd_event(data);
}

//////////////////////////////////////////////////////////////////////////
// LatencyConsumer implementation
//////////////////////////////////////////////////////////////////////////

LatencyConsumer::LatencyConsumer(const areg::ComponentEntry & entry, areg::ComponentThread & owner)
    : areg::Component       ( entry, owner )
    , LatencyConsumerBase   ( entry.mDependencyServices[0].mRoleName, static_cast<areg::Component &>(*this) )
    , areg::TimerConsumer   ( )
    , areg::ThreadConsumer  ( )

    , mHeadless     ( Latency::is_headless() )
    , mStartupCmd   ( )
    , mStartupCmdSent( false )
    , mInputThread  ( static_cast<areg::ThreadConsumer &>(*this), THREAD_INPUT )
    , mQuit         ( false )
    , mCmdConsumer  ( *this )
    , mDisplayConsumer( *this )
    , mDisplayThread( static_cast<areg::ThreadConsumer &>(mDisplayConsumer), THREAD_DISPLAY )

    , mMode         ( Latency::LatencyMode::Broadcast64 )
    , mCount        ( DEFAULT_COUNT )
    , mWarmup       ( DEFAULT_WARMUP )
    , mDurationNs   ( DEFAULT_DURATION_NS )
    , mStopMode     ( StopMode::ByCount )
    , mPacingIntervalNs( 0u )
    , mPauseMs      ( DEFAULT_PAUSE_MS )
    , mBatchRunsLeft( 0u )
    , mRunsPerMode  ( 1u )
    , mModeList     { }
    , mModeCount    ( 0u )
    , mModeNext     ( 0u )
    , mFileMode     ( FileMode::Off )
    , mRawEnabled   ( false )
    , mLabel        (       )
    , mFileBase     ( )
    , mResultPath   ( )
    , mSamplesPath  ( )
    , mResultFile   ( )
    , mSamplesFile  ( )
    , mTextBuffer   ( )

    , mCurrentSeq   ( 0u )
    , mMeasureStartNs( 0u )
    , mTestRunning  ( false )
    , mTotalRuns    ( 0u )
    , mSamples      ( )
    , mSampleCount  ( 0u )

    , mRunMin       ( INT64_MAX )
    , mRunMax       ( 0 )
    , mRunSum       ( 0 )
    , mLastRateCount( 0u )
    , mLiveRunNo    ( 0u )
    , mLiveDoneNo   ( 0u )
    , mLiveBatchRun ( 0u )
    , mLiveBatchSize( 0u )
    , mStatusText   ( )

    , mPaceTimer    ( static_cast<areg::TimerConsumer &>(*this), TIMER_PACE )
    , mBatchTimer   ( static_cast<areg::TimerConsumer &>(*this), TIMER_BATCH )

    , mResults      { }
{
}

void LatencyConsumer::startup_component(areg::ComponentThread & /* comThread */)
{
    mQuit.store(false, std::memory_order_relaxed);
    mTestRunning    = false;
    mFileMode       = FileMode::Off;
    mRawEnabled     = false;
    mCurrentSeq     = 0u;
    mMeasureStartNs = 0u;
    mPacingIntervalNs = 0u;
    mPauseMs       = DEFAULT_PAUSE_MS;
    mBatchRunsLeft = 0u;
    mRunsPerMode   = 1u;
    mModeCount     = 0u;
    mModeNext      = 0u;
    mTotalRuns      = 0u;
    mSamples.clear();
    mRunMin         = INT64_MAX;
    mRunMax         = 0;
    mRunSum         = 0;
    mLastRateCount  = 0u;
    mStatusText.clear();
    mLiveRunNo.store(0u, std::memory_order_relaxed);
    mLiveDoneNo.store(0u, std::memory_order_relaxed);
    mLiveBatchRun.store(0u, std::memory_order_relaxed);
    mLiveBatchSize.store(0u, std::memory_order_relaxed);

    for (uint32_t i = 0u; i < MAX_RESULT_ROWS; ++i)
        mResults[i] = ResultEntry {};

    mSampleCount.store(0u, std::memory_order_relaxed);
    mStartupCmdSent.store(false, std::memory_order_relaxed);

    if (mHeadless == false)
    {
        areg::ext::Console & console = areg::ext::Console::instance();
        console.enable_console_input(true);
        _redraw_layout();
        console.set_resize_callback([this](areg::ext::Console::Coord)
        {
            CmdData redraw;
            redraw.help = true;
            EventCommand::send_event(redraw, static_cast<CmdConsumerBase &>(mCmdConsumer), master_thread());
        });
        mDisplayThread.start(areg::WAIT_INFINITE);
        mInputThread.start(areg::WAIT_INFINITE);
        return;
    }

    // Headless: the command waits here until the provider is reachable, because a
    // measurement cannot be started before there is somebody to measure against.
    if (_parse_command(Latency::startup_command(), mStartupCmd) == false)
        mStartupCmd.error = true;

    if (mStartupCmd.error)
    {
        _on_cmd_event(mStartupCmd);
        return;
    }

    mInputThread.start(areg::WAIT_INFINITE);   // runs the watchdog, not the console reader
}

void LatencyConsumer::shutdown_component(areg::ComponentThread & /* comThread */) noexcept
{
    mTestRunning = false;
    mPaceTimer.stop_timer();
    mBatchTimer.stop_timer();
    mQuit.store(true, std::memory_order_relaxed);

    if (mHeadless == false)
    {
        areg::ext::Console::instance().set_resize_callback(nullptr);
        areg::ext::Console::instance().enable_console_input(false);
    }

    mInputThread.shutdown(areg::WAIT_INFINITE);

    if (mHeadless == false)
        mDisplayThread.shutdown(areg::WAIT_INFINITE);

    _close_files();
}

bool LatencyConsumer::service_connected(areg::ServiceConnectionState status, areg::ProxyBase & proxy)
{
    const bool result = LatencyConsumerBase::service_connected(status, proxy);

    if (is_connected())
    {
        notify_on_latency_setup_update(true);
        notify_on_broadcast_message_0(true);
        notify_on_broadcast_message_8(true);
        notify_on_broadcast_message_16(true);
        notify_on_broadcast_message_32(true);
        notify_on_broadcast_message_64(true);
        notify_on_broadcast_message_128(true);
        notify_on_broadcast_message_256(true);
        notify_on_broadcast_message_512(true);
        notify_on_broadcast_message_1024(true);
        notify_on_broadcast_message_4096(true);
        notify_on_broadcast_message_65536(true);

        if (mHeadless && (mStartupCmdSent.load(std::memory_order_relaxed) == false))
        {
            mStartupCmdSent.store(true, std::memory_order_relaxed);
            EventCommand::send_event(mStartupCmd, static_cast<CmdConsumerBase &>(mCmdConsumer), master_thread());
        }
    }
    else
    {
        clear_all_notifications();
        mTestRunning = false;
        areg::Application::signal_quit();
    }

    _update_settings();
    return result;
}

void LatencyConsumer::response_start_mode(const Latency::LantencySetup & setup)
{
    const Latency::LatencyMode mode = setup.mode;

    if (mode == Latency::LatencyMode::QuitApp)
    {
        mTestRunning = false;
        return;
    }

    if (mode == Latency::LatencyMode::Stop)
        return;

    // Provider confirmed the test setup -- now activate the test on the consumer side.
    mTestRunning = true;

    const uint16_t val       = static_cast<uint16_t>(mode);
    const bool     is_request = (val >= static_cast<uint16_t>(Latency::LatencyMode::Request0));

    // Kick the loop
    if (is_request)
        _send_next_ping();
    else
        _send_next_oneway();
}

void LatencyConsumer::response_ping_pong_0(uint32_t /* id */, uint64_t start, uint64_t replied)
{
    _record_sample(start, replied, Latency::now_ns());
}

void LatencyConsumer::response_ping_pong_8(uint32_t /* id */, uint64_t begin, uint64_t replied, const Latency::Data8 & /* data8 */)
{
    _record_sample(begin, replied, Latency::now_ns());
}

void LatencyConsumer::response_ping_pong_16(uint32_t /* id */, uint64_t begin, uint64_t replied, const Latency::Data16 & /* data16 */)
{
    _record_sample(begin, replied, Latency::now_ns());
}

void LatencyConsumer::response_ping_pong_32(uint32_t /* id */, uint64_t begin, uint64_t replied, const Latency::Data32 & /* data32 */)
{
    _record_sample(begin, replied, Latency::now_ns());
}

void LatencyConsumer::response_ping_pong_64(uint32_t /* id */, uint64_t begin, uint64_t replied, const Latency::Data64 & /* data64 */)
{
    _record_sample(begin, replied, Latency::now_ns());
}

void LatencyConsumer::response_ping_pong_128(uint32_t /* id */, uint64_t begin, uint64_t replied, const Latency::Data128 & /* data128 */)
{
    _record_sample(begin, replied, Latency::now_ns());
}

void LatencyConsumer::response_ping_pong_256(uint32_t /* id */, uint64_t begin, uint64_t replied, const Latency::Data256 & /* data256 */)
{
    _record_sample(begin, replied, Latency::now_ns());
}

void LatencyConsumer::response_ping_pong_512(uint32_t /* id */, uint64_t begin, uint64_t replied, const Latency::Data512 & /* data512 */)
{
    _record_sample(begin, replied, Latency::now_ns());
}

void LatencyConsumer::response_ping_pong_1024(uint32_t /* id */, uint64_t begin, uint64_t replied, const Latency::Data1024 & /* data1024 */)
{
    _record_sample(begin, replied, Latency::now_ns());
}

void LatencyConsumer::response_ping_pong_4096(uint32_t /* id */, uint64_t begin, uint64_t replied, const Latency::Data4096 & /* data4096 */)
{
    _record_sample(begin, replied, Latency::now_ns());
}

void LatencyConsumer::response_ping_pong_65536(uint32_t /* id */, uint64_t begin, uint64_t replied, const Latency::Data65536 & /* data65536 */)
{
    _record_sample(begin, replied, Latency::now_ns());
}

void LatencyConsumer::broadcast_message_0(uint32_t /* id */, uint64_t begin)
{
    _record_sample(begin, 0u, Latency::now_ns());
}

void LatencyConsumer::broadcast_message_8(uint32_t /* id */, uint64_t begin, const Latency::Data8 & /* data8 */)
{
    _record_sample(begin, 0u, Latency::now_ns());
}

void LatencyConsumer::broadcast_message_16(uint32_t /* id */, uint64_t begin, const Latency::Data16 & /* data16 */)
{
    _record_sample(begin, 0u, Latency::now_ns());
}

void LatencyConsumer::broadcast_message_32(uint32_t /* id */, uint64_t begin, const Latency::Data32 & /* data32 */)
{
    _record_sample(begin, 0u, Latency::now_ns());
}

void LatencyConsumer::broadcast_message_64(uint32_t /* id */, uint64_t begin, const Latency::Data64 & /* data64 */)
{
    _record_sample(begin, 0u, Latency::now_ns());
}

void LatencyConsumer::broadcast_message_128(uint32_t /* id */, uint64_t begin, const Latency::Data128 & /* data128 */)
{
    _record_sample(begin, 0u, Latency::now_ns());
}

void LatencyConsumer::broadcast_message_256(uint32_t /* id */, uint64_t begin, const Latency::Data256 & /* data256 */)
{
    _record_sample(begin, 0u, Latency::now_ns());
}

void LatencyConsumer::broadcast_message_512(uint32_t /* id */, uint64_t begin, const Latency::Data512 & /* data512 */)
{
    _record_sample(begin, 0u, Latency::now_ns());
}

void LatencyConsumer::broadcast_message_1024(uint32_t /* id */, uint64_t begin, const Latency::Data1024 & /* data1024 */)
{
    _record_sample(begin, 0u, Latency::now_ns());
}

void LatencyConsumer::broadcast_message_4096(uint32_t /* id */, uint64_t begin, const Latency::Data4096 & /* data4096 */)
{
    _record_sample(begin, 0u, Latency::now_ns());
}

void LatencyConsumer::broadcast_message_65536(uint32_t /* id */, uint64_t begin, const Latency::Data65536 & /* data65536 */)
{
    _record_sample(begin, 0u, Latency::now_ns());
}

void LatencyConsumer::on_latency_setup_update(const Latency::LantencySetup & setup, areg::DataState /* state */)
{
    if (setup.mode == Latency::LatencyMode::QuitApp)
    {
        mTestRunning = false;
        areg::Application::signal_quit();
        return;
    }
}

void LatencyConsumer::process_timer(areg::Timer & timer)
{
    if (&timer == &mPaceTimer)
    {
        _send_next_paced();
    }
    else if (&timer == &mBatchTimer)
    {
        _start_next_batch_cycle();
    }
}

void LatencyConsumer::on_run()
{
    if (mHeadless)
        _run_headless_watchdog();
    else
        _run_input_thread();
}

void LatencyConsumer::DisplayConsumer::on_run()
{
    mOwner._run_display_thread();
}

void LatencyConsumer::_redraw_layout()
{
    if (mHeadless)
        return;

    areg::ext::Console & console = areg::ext::Console::instance();
    console.clear_screen();
    console.output_txt(COORD_TITLE,   MSG_TITLE);
    console.output_txt(COORD_SEP1,    MSG_SEPARATOR);
    console.output_txt(COORD_RUN,     MSG_RUN);
    console.output_txt(COORD_SET,     MSG_SET);
    console.output_txt(COORD_PP,      MSG_PP_MODES);
    console.output_txt(COORD_BC,      MSG_BC_MODES);
    console.output_txt(COORD_EXAMPLE, MSG_EXAMPLE);
    console.output_txt(COORD_SEP2,    MSG_SEPARATOR);
    console.output_msg(COORD_INPUT,   MSG_INPUT.data(), "");
    console.output_msg(COORD_STATUS,  " %-118s", mStatusText.as_string());
    console.output_txt(COORD_SEP3,    MSG_SEPARATOR);
    console.output_txt(COORD_SEP4,    MSG_SEPARATOR);
    _update_settings();
    _redraw_results_table();
}

void LatencyConsumer::_update_live()
{
    if (mHeadless)
        return;

    const uint32_t samples = mSampleCount.load(std::memory_order_relaxed);
    const uint32_t delta   = (samples >= mLastRateCount) ? (samples - mLastRateCount) : 0u;
    mLastRateCount          = samples;

    const uint32_t run_no     = mLiveRunNo.load(std::memory_order_relaxed);
    const uint32_t done_no    = mLiveDoneNo.load(std::memory_order_relaxed);
    const uint32_t batch_run  = mLiveBatchRun.load(std::memory_order_relaxed);
    const uint32_t batch_size = mLiveBatchSize.load(std::memory_order_relaxed);

    char batch[32] { };
    if (batch_size > 1u)
        std::snprintf(batch, sizeof(batch), " (%u of %u)", batch_run, batch_size);

    char line[160] { };
    if (mTestRunning)
    {
        char progress[48] { };
        const uint32_t arrived = mCurrentSeq;
        if (arrived <= mWarmup)
            std::snprintf(progress, sizeof(progress), "warmup %u/%u", arrived, mWarmup);
        else if (mStopMode == StopMode::ByDuration)
            std::snprintf(progress, sizeof(progress), "%u samples, %u ms run", samples, static_cast<uint32_t>(mDurationNs / 1000000ull));
        else
            std::snprintf(progress, sizeof(progress), "%u/%u samples", samples, mCount);

        int len = std::snprintf(line, sizeof(line), " running  %-7s run #%u%s  %-24s %9.0f msg/s"
                              , Latency::mode_as_str(mMode), run_no, batch, progress, static_cast<double>(delta));

        if ((samples != 0u) && (mRunMin != INT64_MAX) && (len > 0) && (static_cast<size_t>(len) < sizeof(line)))
        {
            const double min_us  = static_cast<double>(mRunMin) / 1000.0;
            const double mean_us = static_cast<double>(mRunSum) / static_cast<double>(samples) / 1000.0;
            const double max_us  = static_cast<double>(mRunMax) / 1000.0;
            std::snprintf(line + len, sizeof(line) - static_cast<size_t>(len), "   min %.3f  mean %.3f  max %.3f us", min_us, mean_us, max_us);
        }
    }
    else if (run_no == 0u)
    {
        std::snprintf(line, sizeof(line), " idle     type -s to start a run");
    }
    else if (run_no == done_no)
    {
        std::snprintf(line, sizeof(line), " done     run #%u%s, the results are in the table", run_no, batch);
    }
    else
    {
        std::snprintf(line, sizeof(line), " stopped  run #%u%s collected no samples", run_no, batch);
    }

    areg::ext::Console & console = areg::ext::Console::instance();
    console.save_cursor_position();
    console.output_msg(COORD_LIVE, "%-120s", line);
    console.restore_cursor_position();
    console.refresh_screen();
}

void LatencyConsumer::_update_settings() const
{
    if (mHeadless)
        return;

    areg::ext::Console & console = areg::ext::Console::instance();
    const uint32_t dur_ms = static_cast<uint32_t>(mDurationNs / 1000000ull);
    const char * const stop_str = (mStopMode == StopMode::ByCount)    ? "count"
                                : (mStopMode == StopMode::ByDuration) ? "dur"
                                :                                       "paced";
    console.save_cursor_position();
    console.output_msg(COORD_SETTINGS, MSG_SETTINGS.data()
                     , Latency::mode_as_str(mMode)
                     , stop_str
                     , mCount
                     , dur_ms
                     , mWarmup
                     , mPauseMs
                     , is_connected() ? "yes" : "no"
                     , mLabel.as_string());
    console.restore_cursor_position();
    console.refresh_screen();
}

bool LatencyConsumer::_parse_command(const areg::String & line, CmdData & data)
{
    static const areg::ext::OptionParser::OptionSetup opts[]
    {
          { "-q", "quit",   static_cast<int32_t>(ConsumerCmd::Quit),     areg::ext::OptionParser::FREESTYLE_DATA,   {}, {}, {} }
        , { "-h", "help",   static_cast<int32_t>(ConsumerCmd::Help),     areg::ext::OptionParser::NO_DATA,          {}, {}, {} }
        , { "-s", "start",  static_cast<int32_t>(ConsumerCmd::Start),    areg::ext::OptionParser::FREESTYLE_DATA,   {}, {}, {} }
        , { "-p", "stop",   static_cast<int32_t>(ConsumerCmd::Stop),     areg::ext::OptionParser::FREESTYLE_DATA,   {}, {}, {} }
        , { "-m", "mode",   static_cast<int32_t>(ConsumerCmd::Mode),     areg::ext::OptionParser::STRING_NO_RANGE,  {}, {}, {} }
        , { "-c", "count",  static_cast<int32_t>(ConsumerCmd::Count),    areg::ext::OptionParser::INTEGER_NO_RANGE, {}, {}, {} }
        , { "-w", "warmup", static_cast<int32_t>(ConsumerCmd::Warmup),   areg::ext::OptionParser::INTEGER_NO_RANGE, {}, {}, {} }
        , { "-d", "dur",    static_cast<int32_t>(ConsumerCmd::Duration), areg::ext::OptionParser::INTEGER_NO_RANGE, {}, {}, {} }
        , { "-f", "file",   static_cast<int32_t>(ConsumerCmd::File),     areg::ext::OptionParser::FREESTYLE_DATA,   {}, {}, {} }
        , { "-r", "raw",    static_cast<int32_t>(ConsumerCmd::Raw),      areg::ext::OptionParser::FREESTYLE_DATA,   {}, {}, {} }
        , { "-l", "label",  static_cast<int32_t>(ConsumerCmd::Label),    areg::ext::OptionParser::FREESTYLE_DATA,   {}, {}, {} }
    };

    static areg::ext::OptionParser parser(opts, static_cast<uint32_t>(sizeof(opts) / sizeof(opts[0])));

    areg::String trimmed(line);
    trimmed.trim_all();
    if (trimmed.is_empty())
        return false;

    parser.parse_option_line(trimmed.as_string());

    {
        const areg::ext::OptionParser::InputOptionList & parsed = parser.options();
        for (uint32_t i = 0u; i < parsed.size(); ++i)
        {
            const areg::ext::OptionParser::InputOption & opt = parsed.value_at(i);

            if (areg::ext::OptionParser::has_input_error(opt.inField))
            {
                data.error = true;
                continue;
            }

            switch (static_cast<ConsumerCmd>(opt.inCommand))
            {
            case ConsumerCmd::Quit:
                if (!opt.inString.empty() && opt.inString[0] == "1")
                    data.quit_local = true;
                else
                    data.quit = true;
                break;

            case ConsumerCmd::Help:
                data.help = true;
                break;

            case ConsumerCmd::Start:
                data.start = true;
                if (!opt.inString.empty())
                {
                    const areg::String run_count(opt.inString[0]);
                    if (run_count.is_numeric(false))
                    {
                        const uint32_t runs = run_count.to_uint32();
                        data.start_runs = (runs == 0u ? 1u : runs);
                    }
                    else
                    {
                        data.error = true;
                    }
                }
                break;

            case ConsumerCmd::Stop:
                if (opt.inString.empty())
                {
                    data.stop = true;
                }
                else
                {
                    const areg::String pause(opt.inString[0]);
                    if (pause.is_numeric(false))
                    {
                        data.pause_ms  = pause.to_uint32();
                        data.set_pause = true;
                    }
                    else
                    {
                        data.error = true;
                    }
                }
                break;

            case ConsumerCmd::Mode:
                data.mode_count = 0u;
                for (uint32_t j = 0u; j < static_cast<uint32_t>(opt.inString.size()); ++j)
                {
                    if (_parse_modes(opt.inString[j], data) == false)
                        data.error = true;
                }

                if (data.mode_count == 0u)
                    data.error = true;
                else
                    data.set_mode = true;
                break;

            case ConsumerCmd::Count:
                if (areg::ext::OptionParser::is_integer(opt.inField))
                {
                    data.count     = static_cast<uint32_t>(opt.inValue.valInt);
                    data.set_count = true;
                }
                else { data.error = true; }
                break;

            case ConsumerCmd::Warmup:
                if (areg::ext::OptionParser::is_integer(opt.inField))
                {
                    data.warmup     = static_cast<uint32_t>(opt.inValue.valInt);
                    data.set_warmup = true;
                }
                else { data.error = true; }
                break;

            case ConsumerCmd::Duration:
                if (areg::ext::OptionParser::is_integer(opt.inField))
                {
                    data.duration_ms  = static_cast<uint32_t>(opt.inValue.valInt);
                    data.set_duration = true;
                }
                else { data.error = true; }
                break;

            case ConsumerCmd::File:
                data.set_file  = true;
                data.file_mode = FileMode::Single;
                data.file_name.clear();
                if (!opt.inString.empty())
                {
                    areg::String value(opt.inString[0]);
                    value.trim_all();
                    areg::String key(value);
                    key.make_lower();
                    if (key == "off")
                        data.file_mode = FileMode::Off;
                    else if (key == "auto")
                        data.file_mode = FileMode::PerMode;
                    else
                        data.file_name = value;
                }
                break;

            case ConsumerCmd::Raw:
                data.set_raw = true;
                data.raw_on  = true;
                if (!opt.inString.empty())
                {
                    areg::String value(opt.inString[0]);
                    value.trim_all();
                    value.make_lower();
                    if (value == "off")
                        data.raw_on = false;
                    else if (value != "on")
                        data.error = true;
                }
                break;

            case ConsumerCmd::Label:
                data.set_label = true;
                data.label.clear();
                if (!opt.inString.empty())
                {
                    data.label = opt.inString[0];
                    data.label.trim_all();
                    if ((data.label.length() > static_cast<areg::CharCount>(MAX_LABEL_LENGTH))
                        || data.label.is_valid_position(data.label.find_one_of(",\"\r\n")))
                    {
                        data.error = true;
                    }
                }
                break;

            default:
                data.error = true;
                break;
            }
        }

        if (data.quit || data.quit_local)
            mQuit.store(true, std::memory_order_relaxed);
    }

    return data.quit || data.quit_local || data.help
        || data.start || data.stop || data.set_mode || data.set_count
        || data.set_warmup || data.set_duration || data.set_pause
        || data.set_file || data.set_raw || data.set_label || data.error;
}

bool LatencyConsumer::_parse_modes(const areg::String & value, CmdData & out)
{
    areg::String list(value);
    list.make_lower();
    std::string_view rest{ list.as_string(), static_cast<size_t>(list.length()) };
    while (rest.empty() == false)
    {
        const size_t comma{ rest.find(',') };
        areg::String name(rest.substr(0u, comma));
        rest = (comma == std::string_view::npos) ? std::string_view{ } : rest.substr(comma + 1u);
        name.trim_all();
        if (name.is_empty())
            continue;

        if (name == "all")
        {
            if (out.mode_count + LATENCY_MODE_COUNT > LATENCY_MODE_COUNT)
                return false;

            for (Latency::LatencyMode mode : ALL_MODES)
                out.modes[out.mode_count ++] = mode;
            continue;
        }

        const Latency::LatencyMode mode{ Latency::string_as_mode(name) };
        if ((mode == Latency::LatencyMode::Undefined) || (out.mode_count >= LATENCY_MODE_COUNT))
            return false;

        out.modes[out.mode_count ++] = mode;
    }

    return true;
}

bool LatencyConsumer::_start_next_mode()
{
    if (mModeNext >= mModeCount)
        return false;

    mMode           = mModeList[mModeNext ++];
    mBatchRunsLeft  = mRunsPerMode;
    mLiveBatchSize.store(mRunsPerMode, std::memory_order_relaxed);
    if ((mFileMode == FileMode::PerMode) && (_apply_file_settings() == false))
    {
        if (mHeadless)
            _theFailed.store(true, std::memory_order_relaxed);

        _cancel_batch();
        return false;
    }

    _update_settings();
    return true;
}

void LatencyConsumer::_run_headless_watchdog()
{
    uint32_t waited{ 0u };
    while ((mQuit.load(std::memory_order_relaxed) == false) && (waited < CONNECT_TIMEOUT_MS))
    {
        if (mStartupCmdSent.load(std::memory_order_relaxed))
            break;

        areg::Thread::sleep(WATCHDOG_TICK_MS);
        waited += WATCHDOG_TICK_MS;
    }

    if (mQuit.load(std::memory_order_relaxed))
        return;

    if (mStartupCmdSent.load(std::memory_order_relaxed) == false)
    {
        areg::ext::Console::instance().print_msg("ERROR: the service provider did not become reachable within %u seconds.\n"
                                                 "       Is the message router running, and is 30_pubprovider started?\n"
                                               , CONNECT_TIMEOUT_MS / 1000u);
        _theFailed.store(true, std::memory_order_relaxed);
        areg::Application::signal_quit();
        return;
    }

    uint32_t lastSeen{ mSampleCount.load(std::memory_order_relaxed) };
    uint32_t idle{ 0u };
    while (mQuit.load(std::memory_order_relaxed) == false)
    {
        areg::Thread::sleep(WATCHDOG_TICK_MS);

        const uint32_t seen{ mSampleCount.load(std::memory_order_relaxed) };
        if (seen != lastSeen)
        {
            lastSeen = seen;
            idle     = 0u;
            continue;
        }

        idle += WATCHDOG_TICK_MS;
        if (idle < STALL_TIMEOUT_MS)
            continue;

        if (mQuit.load(std::memory_order_relaxed))
            break;

        areg::ext::Console::instance().print_msg("ERROR: no message arrived for %u seconds -- the benchmark is stuck.\n"
                                               , STALL_TIMEOUT_MS / 1000u);
        _theFailed.store(true, std::memory_order_relaxed);
        areg::Application::signal_quit();
        break;
    }
}

void LatencyConsumer::_run_input_thread()
{
    areg::ext::Console & console = areg::ext::Console::instance();

    while (!mQuit.load(std::memory_order_relaxed))
    {
        console.output_msg(COORD_INPUT, MSG_INPUT.data(), "");
        console.set_cursor_cur_position({ INPUT_COLUMN, COORD_INPUT.posY });
        console.refresh_screen();

        const areg::String line = console.wait_for_input(nullptr);

        // Erase the echoed command and reset cursor, prevents the typed text
        // from drifting down to the next row after Enter.
        console.output_msg(COORD_INPUT, MSG_INPUT.data(), "");
        console.set_cursor_cur_position({ INPUT_COLUMN, COORD_INPUT.posY });
        console.refresh_screen();

        if (mQuit.load(std::memory_order_relaxed))
            break;

        CmdData data;
        if (_parse_command(line, data))
        {
            EventCommand::send_event(data, static_cast<CmdConsumerBase &>(mCmdConsumer), master_thread());
        }
    }
}

void LatencyConsumer::_on_cmd_event(const CmdData & data)
{
    if ((data.help == false) && (mStatusText.is_empty() == false))
        _status(areg::String());

    if (data.error)
    {
        if (mHeadless)
        {
            areg::ext::Console::instance().print_msg("ERROR: unknown command or bad value in '%s'.\n\n", Latency::startup_command().as_string());
            _print_usage();
            _theFailed.store(true, std::memory_order_relaxed);
            _quit_all();
            return;
        }

        _status(areg::String("ERROR: unknown command or bad value. The commands are listed above."));
        return;
    }

    if (data.set_mode)
    {
        for (uint32_t i = 0u; i < data.mode_count; ++i)
            mModeList[i] = data.modes[i];

        mModeCount  = data.mode_count;
        mModeNext   = mModeCount;
        mMode       = mModeList[0];
    }

    // The run regime is chosen from the bounds present on THIS command line:
    //   -c and -d together (both > 0) -> Paced:      send -c messages spread across -d ms.
    //   -c only (> 0)                 -> ByCount:     stop after -c samples, at maximum rate.
    //   -d only (> 0)                 -> ByDuration:  run for -d ms, at maximum rate.
    // A line that (re)sets neither bound leaves the active regime untouched. Stored values are
    // always updated so the unused bound is remembered, but only the selected regime acts on it.
    const bool count_set    = data.set_count    && (data.count       > 0u);
    const bool duration_set = data.set_duration && (data.duration_ms > 0u);
    if (data.set_count)
        mCount = data.count;
    if (data.set_duration)
        mDurationNs = static_cast<uint64_t>(data.duration_ms) * 1000000ull;

    if (count_set && duration_set)
        mStopMode = StopMode::Paced;
    else if (count_set)
        mStopMode = StopMode::ByCount;
    else if (duration_set)
        mStopMode = StopMode::ByDuration;

    if (data.set_warmup)   mWarmup  = data.warmup;
    if (data.set_pause)    mPauseMs = data.pause_ms;
    if (data.set_raw)      mRawEnabled = data.raw_on;
    if (data.set_label)    mLabel = data.label;
    if (data.set_file)
    {
        mFileMode = data.file_mode;
        if (mFileMode == FileMode::Off)
        {
            mFileBase.clear();
        }
        else if (data.file_name.is_empty())
        {
            // The default name carries the date only.
            mFileBase  = areg::File::current_dir();
            mFileBase += areg::File::PATH_SEPARATOR;
            mFileBase += areg::DateTime::now().format_time("%Y%m%d");
            mFileBase += "-";
            mFileBase += FILE_TAG.data();
            if (mFileMode == FileMode::PerMode)
                mFileBase += "-";
        }
        else
        {
            mFileBase = areg::File::file_full_path(data.file_name);
            if (mFileBase.ends_with(FILE_EXT.data(), false))
                mFileBase.substring(0, mFileBase.length() - static_cast<areg::CharCount>(FILE_EXT.size()));
        }
    }

    if ((data.set_file || data.set_raw || (data.set_mode && (mFileMode == FileMode::PerMode))) && !_apply_file_settings())
    {
        if (mHeadless)
        {
            _theFailed.store(true, std::memory_order_relaxed);
            _quit_all();
            return;
        }
    }

    if (data.quit)
    {
        _quit_all();
    }
    else if (data.quit_local)
    {
        _cancel_batch();
        mTestRunning = false;
        _close_files();
        areg::Application::signal_quit();
    }
    else if (data.help)
    {
        if (mHeadless)
        {
            _print_usage();
            _quit_all();
        }
        else
        {
            _redraw_layout();
        }
    }
    else if (data.stop)
    {
        _cancel_batch();
        _stop_test();
    }
    else if (data.start)
    {
        _cancel_batch();
        const uint32_t runs = (data.start_runs > 0u) ? data.start_runs : 1u;
        mRunsPerMode   = runs;
        mBatchRunsLeft = runs - 1u;
        mLiveBatchSize.store(runs, std::memory_order_relaxed);
        if ((mModeCount > 1u) && (mMode != mModeList[0]))
        {
            mMode = mModeList[0];
            if ((mFileMode == FileMode::PerMode) && (_apply_file_settings() == false) && mHeadless)
            {
                _theFailed.store(true, std::memory_order_relaxed);
                _quit_all();
                return;
            }
        }

        mModeNext = (mModeCount > 1u) ? 1u : mModeCount;
        if (_start_test() == false)
        {
            mBatchRunsLeft = 0u;
            if (mHeadless)
            {
                areg::ext::Console::instance().print_txt("ERROR: the measurement could not be started.\n");
                _theFailed.store(true, std::memory_order_relaxed);
                _quit_all();
            }
        }
    }
    else
    {
        _update_settings();
    }
}

bool LatencyConsumer::_start_test()
{
    if (mTestRunning)
    {
        _status(areg::String("ERROR: test is already running."));
        return false;
    }

    if (!is_connected())
    {
        _status(areg::String("ERROR: not connected to service provider."));
        return false;
    }

    const bool need_count = (mStopMode == StopMode::ByCount)    || (mStopMode == StopMode::Paced);
    const bool need_dur   = (mStopMode == StopMode::ByDuration) || (mStopMode == StopMode::Paced);

    if (need_count && mCount == 0u)
    {
        _status(areg::String("ERROR: count must be > 0. Use -c=N or count=N."));
        return false;
    }
    if (need_dur && mDurationNs == 0u)
    {
        _status(areg::String("ERROR: duration must be > 0. Use -d=<ms>."));
        return false;
    }

    uint32_t reserve_hint = mCount;
    if (mStopMode == StopMode::ByDuration)
    {
        // (seconds * per-second estimate) + one extra second to cover sub-second runs.
        const uint64_t est = (mDurationNs / 1000000000ull) * DURATION_RESERVE_PER_SEC
                           + DURATION_RESERVE_PER_SEC;
        reserve_hint = (est > MAX_SAMPLE_RESERVE) ? MAX_SAMPLE_RESERVE : static_cast<uint32_t>(est);
    }

    mSamples.clear();
    mSamples.reserve(reserve_hint);
    mSampleCount.store(0u, std::memory_order_relaxed);
    mCurrentSeq     = 0u;
    mMeasureStartNs = 0u;
    // Paced mode
    mPaceTimer.stop_timer();
    mPacingIntervalNs = (mStopMode == StopMode::Paced) ? (mDurationNs / static_cast<uint64_t>(mCount)) : 0u;
    mTestRunning    = false;    // will be set to true when provider confirms in response_start_mode
    mRunMin         = INT64_MAX;
    mRunMax         = 0;
    mRunSum         = 0;
    mLastRateCount  = 0u;

    request_start_mode(mMode, 0u, mWarmup, reserve_hint);

    mLiveBatchRun.store(mLiveBatchSize.load(std::memory_order_relaxed) - mBatchRunsLeft, std::memory_order_relaxed);
    mLiveRunNo.store(mTotalRuns + 1u, std::memory_order_relaxed);
    _update_settings();
    return true;
}

void LatencyConsumer::_stop_test()
{
    if (!mTestRunning)
    {
        _status(areg::String("No test is running."));
        return;
    }

    mTestRunning = false;
    mPaceTimer.stop_timer();

    if (is_connected())
        request_start_mode(Latency::LatencyMode::Stop, 0u, 0u, 0u);

    if (!mSamples.is_empty())
        _finish_test();
}

void LatencyConsumer::_quit_all()
{
    _cancel_batch();
    mTestRunning = false;
    _close_files();
    if (is_connected())
        request_start_mode(Latency::LatencyMode::QuitApp, 0u, 0u, 0u);

    areg::Application::signal_quit();
}

void LatencyConsumer::_status(const areg::String & text)
{
    if (mHeadless)
    {
        areg::ext::Console::instance().output_below(text.as_string());
        return;
    }

    areg::ext::Console & console = areg::ext::Console::instance();
    console.save_cursor_position();
    mStatusText = text;
    console.output_msg(COORD_STATUS, " %-118s", text.as_string());
    console.restore_cursor_position();
    console.refresh_screen();
}

void LatencyConsumer::_print_usage() const
{
    areg::ext::Console::instance().print_txt("Usage: 30_pubconsumer [command]\n"
           "\n"
           "Without a command the application draws its console and waits for the user.\n"
           "With a command it runs headless: it draws nothing, runs the command as soon as\n"
           "the service provider is reachable, prints one line per finished run, and then\n"
           "quits. It also asks the provider to quit, so nothing is left running.\n"
           "\n"
           "The command is exactly the text that would be typed into the console:\n"
           "  -m=<mode>     pp0 pp8 pp16 pp32 pp64 pp128 pp256 pp512 pp1024 pp4096 pp65536\n"
           "                bc0 bc8 bc16 bc32 bc64 bc128 bc256 bc512 bc1024 bc4096 bc65536\n"
           "  -m=<m1,m2>    several modes, run one after another in this session\n"
           "  -m=all        every mode, the one-way modes first\n"
           "  -c=<number>   measured messages per run\n"
           "  -w=<number>   messages sent before measuring starts\n"
           "  -d=<ms>       run for this many milliseconds instead of a message count\n"
           "  -s[=<runs>]   start; with a number, run that many times in a row, for every mode\n"
           "  -p=<ms>       pause between the runs of a batch\n"
           "  -f            append the result of every run to <date>-latency.csv\n"
           "  -f=<name>     append the results to <name>.csv\n"
           "  -f=auto       append the results to one file per mode, <date>-latency-<mode>.csv\n"
           "  -f=off        stop writing the results\n"
           "  -r[=off]      also write every measured sample, into <file>-samples.csv\n"
           "  -l=<label>    text written into the label column of the files, at most 32\n"
           "                characters, no comma or quote; -l alone clears it\n"
           "  -h            print this text\n"
           "\n"
           "An existing file is never overwritten, the new runs are appended to it.\n"
           "\n"
           "Example:\n"
           "  30_pubprovider -n &\n"
           "  30_pubconsumer -m=pp64 -c=20000 -w=2000 -s=3 -f\n"
           "  30_pubconsumer -m=all -c=5000 -w=1000 -s=10 -f   (as published: every mode, one session)\n");
}

void LatencyConsumer::_print_result(const ResultEntry & r) const
{
    if (r.valid == false)
        return;

    areg::ext::Console::instance().print_msg("run %-3u mode %-7s samples %-7u min %9.3f p50 %9.3f p95 %9.3f p99 %9.3f"
                                             " max %10.3f mean %9.3f dur %8.0f ms rate %9.0f msg/s\n"
                                           , r.run_no, r.mode.as_string(), r.count
                                           , r.min_us, r.p50_us, r.p95_us, r.p99_us, r.max_us, r.mean_us, r.dur_ms, r.mps);
}

void LatencyConsumer::_cancel_batch()
{
    mBatchRunsLeft = 0u;
    mModeNext      = mModeCount;
    mBatchTimer.stop_timer();
}

void LatencyConsumer::_start_next_batch_cycle()
{
    if (mBatchRunsLeft == 0u)
        return;

    --mBatchRunsLeft;
    if (_start_test() == false)
        _cancel_batch();
}

void LatencyConsumer::_send_next_ping()
{
    if (!is_connected() || !mTestRunning)
        return;

    switch (mMode)
    {
    case Latency::LatencyMode::Request0:
        request_ping_pong_0(mCurrentSeq, Latency::now_ns());
        break;
    case Latency::LatencyMode::Request8:
        request_ping_pong_8(mCurrentSeq, Latency::now_ns(), Latency::latency8());
        break;
    case Latency::LatencyMode::Request16:
        request_ping_pong_16(mCurrentSeq, Latency::now_ns(), Latency::latency16());
        break;
    case Latency::LatencyMode::Request32:
        request_ping_pong_32(mCurrentSeq, Latency::now_ns(), Latency::latency32());
        break;
    case Latency::LatencyMode::Request64:
        request_ping_pong_64(mCurrentSeq, Latency::now_ns(), Latency::latency64());
        break;
    case Latency::LatencyMode::Request128:
        request_ping_pong_128(mCurrentSeq, Latency::now_ns(), Latency::latency128());
        break;
    case Latency::LatencyMode::Request256:
        request_ping_pong_256(mCurrentSeq, Latency::now_ns(), Latency::latency256());
        break;
    case Latency::LatencyMode::Request512:
        request_ping_pong_512(mCurrentSeq, Latency::now_ns(), Latency::latency512());
        break;
    case Latency::LatencyMode::Request1024:
        request_ping_pong_1024(mCurrentSeq, Latency::now_ns(), Latency::latency1024());
        break;
    case Latency::LatencyMode::Request4096:
        request_ping_pong_4096(mCurrentSeq, Latency::now_ns(), Latency::latency4096());
        break;
    case Latency::LatencyMode::Request65536:
        request_ping_pong_65536(mCurrentSeq, Latency::now_ns(), Latency::latency65536());
        break;
    default:
        break;
    }
}

void LatencyConsumer::_send_next_oneway()
{
    if (!is_connected() || !mTestRunning)
        return;

    request_message_next(mCurrentSeq);
}

void LatencyConsumer::_send_next_paced()
{
    const uint16_t val = static_cast<uint16_t>(mMode);
    if (val >= static_cast<uint16_t>(Latency::LatencyMode::Request0))
        _send_next_ping();
    else
        _send_next_oneway();
}

void LatencyConsumer::_record_sample(uint64_t t1, uint64_t t2, uint64_t t4)
{
    if (!mTestRunning)
        return;

    ++mCurrentSeq;
    const int64_t rtt = static_cast<int64_t>(t4) - static_cast<int64_t>(t1);

    if (mCurrentSeq <= mWarmup)
    {
        const uint16_t val = static_cast<uint16_t>(mMode);
        if (val >= static_cast<uint16_t>(Latency::LatencyMode::Request0))
            _send_next_ping();
        else
            _send_next_oneway();    // keep the one-way loop alive through warmup
        return;
    }

    LatencySample s;
    s.seq    = mCurrentSeq - mWarmup;
    s.t1_ns  = t1;
    s.t2_ns  = t2;
    s.t4_ns  = t4;
    s.rtt_ns = rtt;
    mSamples.add(s);
    const uint32_t measured = mSamples.size();
    if (measured == 1u)
        mMeasureStartNs = t1;       // measured window opens at the first measured send
    mSampleCount.fetch_add(1u, std::memory_order_relaxed);

    if (rtt < mRunMin) mRunMin = rtt;
    if (rtt > mRunMax) mRunMax = rtt;
    mRunSum += rtt;

    // Stop decision
    bool test_done;
    if (mStopMode == StopMode::ByDuration)
        test_done = (t4 - mMeasureStartNs) >= mDurationNs;
    else
        test_done = (mCount > 0u) && (measured >= mCount);   // ByCount and Paced

    const uint16_t val             = static_cast<uint16_t>(mMode);
    const bool     is_request_mode = (val >= static_cast<uint16_t>(Latency::LatencyMode::Request0));

    if (test_done)
    {
        // Stop goes out first: with no pause, _finish_test() already starts the next run.
        const bool last_run{ (mBatchRunsLeft == 0u) && (mModeNext >= mModeCount) };
        mTestRunning = false;
        if (is_connected())
            request_start_mode(Latency::LatencyMode::Stop, 0u, 0u, 0u);

        _finish_test();

        // Headless has nobody to type the next command, so the last run of the last mode ends
        // the whole benchmark, this application and the provider with it.
        if (mHeadless && (last_run || has_failed()))
            _quit_all();
    }
    else if (mStopMode == StopMode::Paced)
    {
        const uint64_t target = mMeasureStartNs + static_cast<uint64_t>(measured) * mPacingIntervalNs;
        if (target > t4)
        {
            const uint64_t delay_ns = target - t4;
            const uint32_t delay_ms = static_cast<uint32_t>((delay_ns + 500000ull) / 1000000ull);
            if (delay_ms == 0u)
                _send_next_paced();
            else
                mPaceTimer.start_timer(delay_ms, areg::Timer::ONE_TIME);
        }
        else
        {
            _send_next_paced();
        }
    }
    else if (is_request_mode)
    {
        _send_next_ping();
    }
    else
    {
        _send_next_oneway();    // pull the next one-way message
    }
}

void LatencyConsumer::_finish_test()
{
    const uint32_t N = mSamples.size();
    if (N == 0u)
    {
        _status(areg::String("No samples collected."));
        return;
    }

    mSortBuffer.clear();
    if (mSortBuffer.capacity() < N)
        mSortBuffer.reserve(N);
    for (uint32_t i = 0u; i < N; ++i)
        mSortBuffer.push_back(mSamples.value_at(i).rtt_ns);

    std::sort(mSortBuffer.begin(), mSortBuffer.end());

    int64_t sum = 0;
    for (int64_t v : mSortBuffer) sum += v;
    const double mean_ns = static_cast<double>(sum) / static_cast<double>(N);

    // Nearest rank: the smallest sample that at least permille / 1000 of the samples do not exceed.
    auto percentile = [&](uint64_t permille) -> int64_t
    {
        const uint64_t rank = (permille * N + 999u) / 1000u;
        return mSortBuffer[static_cast<size_t>(rank > 0u ? rank - 1u : 0u)];
    };

    const double min_us  = static_cast<double>(mSortBuffer.front()) / 1000.0;
    const double p50_us  = static_cast<double>(percentile(500u)) / 1000.0;
    const double p90_us  = static_cast<double>(percentile(900u)) / 1000.0;
    const double p95_us  = static_cast<double>(percentile(950u)) / 1000.0;
    const double p99_us  = static_cast<double>(percentile(990u)) / 1000.0;
    const double p999_us = static_cast<double>(percentile(999u)) / 1000.0;
    const double max_us  = static_cast<double>(mSortBuffer.back())  / 1000.0;
    const double mean_us = mean_ns / 1000.0;

    const uint64_t startNs = mSamples.value_at(0u).t1_ns;
    const uint64_t endNs   = mSamples.value_at(N - 1u).t4_ns;
    const double   dur_ms  = (endNs > startNs) ? static_cast<double>(endNs - startNs) / 1.0e6 : 0.0;
    const double   mps     = (dur_ms > 0.0)    ? (static_cast<double>(N) * 1000.0 / dur_ms)  : 0.0;

    ++mTotalRuns;
    mLiveDoneNo.store(mTotalRuns, std::memory_order_relaxed);
    const uint32_t slot = (mTotalRuns - 1u) % MAX_RESULT_ROWS;
    const uint32_t req_dur_ms = static_cast<uint32_t>(mDurationNs / 1000000ull);
    const char * const stop_str = (mStopMode == StopMode::ByCount)    ? "count"
                                : (mStopMode == StopMode::ByDuration) ? "dur"
                                :                                       "paced";
    const double target_mps = (mStopMode == StopMode::Paced && mDurationNs > 0u)
                            ? (static_cast<double>(mCount) * 1.0e9 / static_cast<double>(mDurationNs))
                            : 0.0;
    // The timestamp is only written into the files.
    const areg::String timestamp = mResultFile.is_opened()
                                 ? areg::DateTime::now().format_time(TIMESTAMP_FORMAT)
                                 : areg::String();

    ResultEntry & r = mResults[slot];
    r.run_no      = mTotalRuns;
    r.timestamp   = timestamp;
    r.mode        = Latency::mode_as_str(mMode);
    r.stop        = stop_str;
    r.count       = N;
    r.warmup      = mWarmup;
    r.req_dur_ms  = req_dur_ms;
    r.target_mps  = target_mps;
    r.min_us      = min_us;
    r.p50_us      = p50_us;
    r.p90_us      = p90_us;
    r.p95_us      = p95_us;
    r.p99_us      = p99_us;
    r.p999_us     = p999_us;
    r.max_us      = max_us;
    r.mean_us     = mean_us;
    r.dur_ms      = dur_ms;
    r.mps         = mps;
    r.valid       = true;

    _draw_result_row(slot);
    if (mResultFile.is_opened())
        _write_result(r);
    if (mSamplesFile.is_opened())
        _write_samples(r);

    if (mBatchRunsLeft == 0u)
        _start_next_mode();

    if (mBatchRunsLeft > 0u)
    {
        if (mPauseMs == 0u)
            _start_next_batch_cycle();
        else
            mBatchTimer.start_timer(mPauseMs, areg::Timer::ONE_TIME);
    }
}

void LatencyConsumer::_draw_result_row(uint32_t slot) const
{
    if (mHeadless)
    {
        _print_result(mResults[slot]);
        return;
    }

    const areg::ext::Console::Coord coord
    {
          COORD_TBL_ROW0.posX
        , static_cast<int16_t>(COORD_TBL_ROW0.posY + static_cast<int16_t>(slot))
    };

    areg::ext::Console & console = areg::ext::Console::instance();
    console.save_cursor_position();

    const ResultEntry & r = mResults[slot];
    if (r.valid)
    {
        console.output_msg(coord, MSG_TBL_ROW.data()
                         , r.run_no, r.mode.as_string(), r.count
                         , r.min_us, r.p50_us, r.p95_us, r.p99_us, r.max_us, r.mean_us
                         , r.dur_ms, r.mps);
    }
    else
    {
        console.output_txt(coord, MSG_TBL_EMPTY);
    }

    console.restore_cursor_position();
    console.refresh_screen();
}

void LatencyConsumer::_redraw_results_table() const
{
    if (mHeadless)
        return;

    _draw_file_info();

    areg::ext::Console & console = areg::ext::Console::instance();
    console.save_cursor_position();

    console.output_txt(COORD_TBL_TOP, MSG_TBL_SEP);
    console.output_txt(COORD_TBL_HDR, MSG_TBL_HDR);
    console.output_txt(COORD_TBL_SEP, MSG_TBL_SEP);

    for (uint32_t i = 0u; i < MAX_RESULT_ROWS; ++i)
    {
        const areg::ext::Console::Coord coord
        {
              COORD_TBL_ROW0.posX
            , static_cast<int16_t>(COORD_TBL_ROW0.posY + static_cast<int16_t>(i))
        };

        const ResultEntry & r = mResults[i];
        if (r.valid)
        {
            console.output_msg(coord, MSG_TBL_ROW.data()
                             , r.run_no, r.mode.as_string(), r.count
                             , r.min_us, r.p50_us, r.p95_us, r.p99_us, r.max_us, r.mean_us
                             , r.dur_ms, r.mps);
        }
        else
        {
            console.output_txt(coord, MSG_TBL_EMPTY);
        }
    }

    console.output_txt(COORD_TBL_BOT, MSG_TBL_SEP);
    console.restore_cursor_position();
    console.refresh_screen();
}

void LatencyConsumer::_draw_file_info() const
{
    if (mHeadless)
        return;

    const areg::String name = mResultFile.is_opened() ? areg::File::name_with_extension(mResultPath) : areg::String("off");
    const char * const samples = mSamplesFile.is_opened() ? "on" : (mRawEnabled ? "on, needs -f" : "off");

    areg::ext::Console & console = areg::ext::Console::instance();
    console.save_cursor_position();
    console.output_msg(COORD_RES_HDR, "%-120s", "");
    console.output_msg(COORD_RES_HDR, MSG_RES_HDR.data(), MAX_RESULT_ROWS, name.as_string(), samples);
    console.restore_cursor_position();
    console.refresh_screen();
}

bool LatencyConsumer::_open_append(areg::File & file, const areg::String & path, std::string_view header)
{
    const uint32_t mode = static_cast<uint32_t>(areg::FileBase::OpenMode::Write)
                        | static_cast<uint32_t>(areg::FileBase::OpenMode::Text)
                        | static_cast<uint32_t>(areg::FileBase::OpenMode::OpenAlways);

    if (!file.open(path, mode))
        return false;

    if (file.length() == 0u)
    {
        const uint32_t size = static_cast<uint32_t>(header.size());
        if (file.write(reinterpret_cast<const uint8_t *>(header.data()), size) != size)
        {
            file.close();
            return false;
        }
    }
    else if (!file.move_to_end())
    {
        file.close();
        return false;
    }

    return true;
}

void LatencyConsumer::_close_files()
{
    mResultFile.close();
    mSamplesFile.close();
    mResultPath.clear();
    mSamplesPath.clear();
}

bool LatencyConsumer::_apply_file_settings()
{
    if (mFileMode == FileMode::Off)
    {
        if (mResultFile.is_opened())
            _status(areg::String("Stopped writing the results."));

        _close_files();
        _draw_file_info();
        return true;
    }

    areg::String base(mFileBase);
    if (mFileMode == FileMode::PerMode)
        base += Latency::mode_as_str(mMode);

    areg::String note;
    const areg::String result_path = base + FILE_EXT.data();
    if ((result_path != mResultPath) || !mResultFile.is_opened())
    {
        mResultFile.close();
        mResultPath = result_path;
        if (!_open_append(mResultFile, mResultPath, RESULT_HEADER))
        {
            note.format("ERROR: could not open '%s', the results are not written.", mResultPath.as_string());
            mFileMode = FileMode::Off;
            _close_files();
            _status(note);
            _draw_file_info();
            return false;
        }

        note.format("Results: %s", mResultPath.as_string());
    }

    const areg::String samples_path = mRawEnabled ? base + SAMPLES_EXT.data() : areg::String();
    if ((samples_path != mSamplesPath) || (mRawEnabled && !mSamplesFile.is_opened()))
    {
        mSamplesFile.close();
        mSamplesPath = samples_path;
        if (mRawEnabled)
        {
            if (mTextBuffer.size() < TEXT_BUFFER_SIZE)
                mTextBuffer.resize(TEXT_BUFFER_SIZE);

            if (!_open_append(mSamplesFile, mSamplesPath, SAMPLES_HEADER))
            {
                note.format("ERROR: could not open '%s', the samples are not written.", mSamplesPath.as_string());
                mRawEnabled = false;
                mSamplesPath.clear();
                _status(note);
                _draw_file_info();
                return false;
            }

            if (note.is_empty())
                note.format("Samples: %s", mSamplesPath.as_string());
            else
                note += ", with the samples";
        }
    }

    if (!note.is_empty())
        _status(note);

    _draw_file_info();
    return true;
}

void LatencyConsumer::_write_result(const ResultEntry & r)
{
    char line[MAX_TEXT_LINE];
    const int len = std::snprintf(line, sizeof(line), "%s,%s,%u,%s,%s,%u,%u,%u,%.0f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.0f\n"
                                , r.timestamp.as_string()
                                , mLabel.as_string()
                                , r.run_no
                                , r.mode.as_string()
                                , r.stop.as_string()
                                , r.count
                                , r.warmup
                                , r.req_dur_ms
                                , r.target_mps
                                , r.min_us
                                , r.p50_us
                                , r.p90_us
                                , r.p95_us
                                , r.p99_us
                                , r.p999_us
                                , r.max_us
                                , r.mean_us
                                , r.dur_ms
                                , r.mps);
    if (len <= 0)
        return;

    const uint32_t size = std::min(static_cast<uint32_t>(len), MAX_TEXT_LINE - 1u);
    if (mResultFile.write(reinterpret_cast<const uint8_t *>(line), size) != size)
    {
        areg::String note;
        note.format("ERROR: could not write into '%s'.", mResultPath.as_string());
        _status(note);
    }
}

void LatencyConsumer::_write_samples(const ResultEntry & r)
{
    const uint32_t count = mSamples.size();
    char * const buffer  = mTextBuffer.data();
    const uint32_t space = static_cast<uint32_t>(mTextBuffer.size());
    const char * const stamp = r.timestamp.as_string();
    const char * const label = mLabel.as_string();
    const char * const mode  = r.mode.as_string();
    uint32_t used  = 0u;
    bool     error = false;

    for (uint32_t i = 0u; (i < count) && !error; ++i)
    {
        if ((space - used) < MAX_TEXT_LINE)
        {
            error = (mSamplesFile.write(reinterpret_cast<const uint8_t *>(buffer), used) != used);
            used  = 0u;
        }

        const LatencySample & s = mSamples.value_at(i);
        const int len = std::snprintf(buffer + used, MAX_TEXT_LINE, "%s,%s,%u,%s,%u,%llu,%llu,%llu,%lld,%.3f\n"
                                    , stamp
                                    , label
                                    , r.run_no
                                    , mode
                                    , s.seq
                                    , static_cast<unsigned long long>(s.t1_ns)
                                    , static_cast<unsigned long long>(s.t2_ns)
                                    , static_cast<unsigned long long>(s.t4_ns)
                                    , static_cast<long long>(s.rtt_ns)
                                    , static_cast<double>(s.rtt_ns) / 1000.0);
        if (len > 0)
            used += std::min(static_cast<uint32_t>(len), MAX_TEXT_LINE - 1u);
    }

    if (!error && (used != 0u))
        error = (mSamplesFile.write(reinterpret_cast<const uint8_t *>(buffer), used) != used);

    if (error)
    {
        areg::String note;
        note.format("ERROR: could not write into '%s'.", mSamplesPath.as_string());
        _status(note);
    }
}

void LatencyConsumer::_run_display_thread()
{
    while (!mQuit.load(std::memory_order_relaxed))
    {
        areg::Thread::sleep(1000u);
        if (mQuit.load(std::memory_order_relaxed))
            break;

        // Only the live stats change second-to-second. While a test is running the settings row
        // is static, so it is not redrawn on every tick
        _update_live();
        if (!mTestRunning)
            _update_settings();
    }
}
