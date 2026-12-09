/************************************************************************
 * \file        locservice/src/ServiceClient.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit examples
 * \author      Artak Avetyan
 * \brief       Collection of Areg SDK examples.
 *              This file contains simple implementation of service client to
 *              request message output
 ************************************************************************/
/************************************************************************
 * Include files.
 ************************************************************************/
#include "pubclient/src/ServiceClient.hpp"
#include "areg/logging/areg_log.h"
#include "areg/appbase/Application.hpp"
#include "areg/base/Containers.hpp"
#include "areg/component/ComponentThread.hpp"
#include "aregextend/console/Console.hpp"

#include <algorithm>

DEF_LOG_SCOPE(examples_23_clientdatarate_ServiceClient, startup_component);
DEF_LOG_SCOPE(examples_23_clientdatarate_ServiceClient, shutdown_component);
DEF_LOG_SCOPE(examples_23_clientdatarate_ServiceClient, service_connected);
DEF_LOG_SCOPE(examples_23_clientdatarate_ServiceClient, broadcast_service_stopping);

#define DO_STATS    0

//////////////////////////////////////////////////////////////////////////
// ServiceClient::CommandConsumer class implementation
//////////////////////////////////////////////////////////////////////////

namespace
{
    //!< The exit code of the application, see ServiceClient::exit_code().
    std::atomic<int> _theExitCode{ 0 };
}

void ServiceClient::CommandConsumer::process_event(const ClientCommand & data)
{
    mClient._on_command(data);
}

//////////////////////////////////////////////////////////////////////////
// ServiceClient class implementation
//////////////////////////////////////////////////////////////////////////

ServiceClient::ServiceClient(const areg::ComponentEntry & entry, areg::ComponentThread & owner)
    : areg::Component       ( entry, owner )
    , LargeDataConsumerBase ( entry.mDependencyServices[0].mRoleName, static_cast<areg::Component &>(*this) )
    , areg::TimerConsumer   ( )
    , areg::ThreadConsumer  ( )
    , mTimer                    ( static_cast<areg::TimerConsumer&>(self()), TIMER_NAME, areg::INVALID_TIMEOUT, areg::Timer::IGNORE_TIMER_QUEUE, areg::EventPriority::HighPrio )
    , mConnectTimer             ( static_cast<areg::TimerConsumer&>(self()), TIMER_CONNECT )
    , mInputThread              ( static_cast<areg::ThreadConsumer&>(self()), THREAD_INPUT )
    , mCommandConsumer          ( self() )
    , mRecorder                 ( )
    , mInputStop                ( false )
    , mWindowBegin              ( std::chrono::steady_clock::now() )
    , mReceivedBytes            ( 0u )
    , mReceivedBlocks           ( 0u )
    , mLastReceivedBlocks       ( 0u )
    , mCompleteFrames           ( 0u )
    , mIncompleteFrames         ( 0u )
    , mLastIncompleteFrames     ( 0u )
    , mFrameStats               ( )
    , mMissStats                ( )
{
}

int ServiceClient::exit_code() noexcept
{
    return _theExitCode.load(std::memory_order_relaxed);
}

void ServiceClient::startup_component(areg::ComponentThread& /* comThread */)
{
    LOG_SCOPE( examples_23_clientdatarate_ServiceClient, startup_component );
    LOG_WARN("The component [ %s ] has been started", role_name().as_string());

    areg::Application::enable_data_rate(true);
    mFrameStats.clear();
    mMissStats.clear();

    const areg::String & command{ startup_command() };
    if (headless())
    {
        mConnectTimer.start_timer(CONNECT_TIMEOUT_MS, areg::Timer::ONE_TIME);
        areg::ext::Console::instance().print_msg("23_pubclient: running without the console, waiting for 23_pubservice.\n");
        if (command.is_empty() == false)
        {
            EventClientCommand::send_event(_parse_command(command), static_cast<ClientCommandConsumerBase &>(mCommandConsumer), master_thread());
        }

        return;
    }

    areg::DataLiteral dataRate = areg::conv_data_size(0u);
    areg::ext::Console& console = areg::ext::Console::instance();
    console.clear_current_line();
    console.output_txt(COORD_TITLE,      MSG_APP_TITLE);
    console.output_txt(COORD_SEP1,       MSG_SEPARATOR);
    console.output_msg(COORD_DATA_RATE,  MSG_NET_RATE_SENT.data(), dataRate.first, dataRate.second.data(), 0u);
    console.output_msg(COORD_RECV_COUNT, MSG_RECV_COUNT.data(), 0u, 0u);
#if DO_STATS
    console.output_msg(COORD_DATA_STAT,  MSG_STATS_RATE.data(), 0u, 0u);
#ifdef DEBUG
    console.output_msg(COORD_MISS_DETAIL, MSG_MISS_DETAIL.data(), 0u, 0u);
#endif // DEBUG
#endif // DO_STATS
    console.output_txt(COORD_SEP2,       MSG_SEPARATOR);
    _print_recording();
    console.refresh_screen();

    mInputStop.store(false, std::memory_order_relaxed);
    console.enable_console_input(true);
    mInputThread.start(areg::WAIT_INFINITE);

    if (command.is_empty() == false)
    {
        EventClientCommand::send_event(_parse_command(command), static_cast<ClientCommandConsumerBase &>(mCommandConsumer), master_thread());
    }
}

void ServiceClient::shutdown_component(areg::ComponentThread & comThread)
{
    LOG_SCOPE( examples_23_clientdatarate_ServiceClient, shutdown_component );

    mTimer.stop_timer();
    mConnectTimer.stop_timer();
    if (mRecorder.is_recording())
    {
        mRecorder.stop(_take_tick());
        LOG_INFO("Saved the receive rates into [ %s ]", mRecorder.summary_path().as_string());
        if (headless())
        {
            areg::ext::Console::instance().print_msg("23_pubclient: saved %s\n", mRecorder.summary_path().as_string());
        }
    }

    if (headless() == false)
    {
        mInputStop.store(true, std::memory_order_relaxed);
        areg::ext::Console::instance().enable_console_input(false);
        mInputThread.shutdown(areg::WAIT_INFINITE);
    }

    areg::Component::shutdown_component(comThread);
}

void ServiceClient::on_run()
{
    _run_input_thread();
}

void ServiceClient::_run_input_thread()
{
    areg::ext::Console & console = areg::ext::Console::instance();
    const areg::ext::Console::Coord prompt
    {
          COORD_INPUT.posX + static_cast<int32_t>(MSG_INPUT.size())
        , COORD_INPUT.posY
    };

    while (mInputStop.load(std::memory_order_relaxed) == false)
    {
        console.output_txt(COORD_INPUT, MSG_INPUT);
        console.set_cursor_cur_position(prompt);
        console.refresh_screen();

        // An empty string means the input was closed or interrupted.
        const areg::String line = console.wait_for_input(nullptr);
        if (line.is_empty() || mInputStop.load(std::memory_order_relaxed))
            break;

        console.lock_console();
        console.clear_line(COORD_INPUT);
        console.output_txt(COORD_INPUT, MSG_INPUT);
        console.set_cursor_cur_position(prompt);
        console.refresh_screen();
        console.unlock_console();

        const ClientCommand data{ _parse_command(line) };
        EventClientCommand::send_event(data, static_cast<ClientCommandConsumerBase &>(mCommandConsumer), master_thread());
        if (data.has(ClientCommand::CmdQuit))
            break;
    }
}

ClientCommand ServiceClient::_parse_command(const areg::String & line)
{
    ClientCommand result;
    const areg::Tokenizer tokens(line, " ", false);
    const areg::StringArray & list{ tokens.list() };
    for (uint32_t i = 0u; i < list.size(); ++i)
    {
        areg::String entry{ list[i] };
        entry.trim_all();
        if (entry.is_empty())
            continue;

        // The key is not case sensitive, the value keeps its case.
        areg::String key{ entry };
        areg::String value;
        const areg::CharPos pos{ entry.find_first('=') };
        if (entry.is_valid_position(pos))
        {
            key.substring(0, pos);
            entry.substring(value, pos + 1);
        }

        key.make_lower();
        areg::String lower{ value };
        lower.make_lower();
        const bool hasValue{ value.is_empty() == false };

        if ((key == "-f") || (key == "--file"))
        {
            result.flags |= ClientCommand::CmdFile;
            result.mode   = RateRecorder::FileMode::Single;
            if (lower == "off")
                result.mode = RateRecorder::FileMode::Off;
            else if (lower == "auto")
                result.mode = RateRecorder::FileMode::PerSettings;
            else
                result.name = value;
        }
        else if ((key == "-r") || (key == "--raw"))
        {
            result.flags |= ClientCommand::CmdRaw;
            result.raw    = (lower != "off");
            if (hasValue && (lower != "on") && (lower != "off"))
                result.flags |= ClientCommand::CmdError;
        }
        else if (((key == "-q") || (key == "--quit")) && !hasValue)
            result.flags |= ClientCommand::CmdQuit;
        else if (((key == "-h") || (key == "--help")) && !hasValue)
            result.flags |= ClientCommand::CmdHelp;
        else
            result.flags |= ClientCommand::CmdError;
    }

    return result;
}

void ServiceClient::_on_command(const ClientCommand & data)
{
    if (data.has(ClientCommand::CmdError))
    {
        if (headless())
        {
            _print_message(areg::String(" invalid command. Usage: 23_pubclient -n [-f[=<name>|auto]] [-r]"));
            _theExitCode.store(1, std::memory_order_relaxed);
            areg::Application::signal_quit();
            return;
        }

        _print_message(areg::String(" Invalid command, type '-h' or '--help' for the commands."));
        return;
    }

    if (data.has(ClientCommand::CmdHelp))
    {
        _print_help();
    }

    areg::String text;
    bool failed{ false };
    if (data.has(ClientCommand::CmdRaw))
    {
        failed = (mRecorder.set_samples(data.raw) == false);
        if (failed)
            text.format(" Could not open %s", mRecorder.failed_path().as_string());
        else if (data.raw && (mRecorder.samples_path().is_empty() == false))
            text.format(" Rows per second into %s", mRecorder.samples_path().as_string());
        else
            text = data.raw ? " Rows per second are written while recording." : " Rows per second are not written.";
    }

    if (data.has(ClientCommand::CmdFile))
    {
        if (data.mode == RateRecorder::FileMode::Off)
        {
            if (mRecorder.is_recording())
            {
                mRecorder.stop(_take_tick());
                text.format(" Stopped recording, saved %s", mRecorder.summary_path().as_string());
            }
            else
            {
                text = " Not recording, type '-f' to start.";
            }
        }
        else
        {
            const areg::String base{ RateRecorder::make_base(data.mode, data.name) };
            if (mRecorder.is_recording() && (mRecorder.file_mode() == data.mode) && (mRecorder.base() == base))
            {
                text = " Already recording into these files.";
            }
            else
            {
                if (mRecorder.is_recording())
                    mRecorder.stop(_take_tick());

                if (mRecorder.start(data.mode, base))
                {
                    // The counters of the running window do not belong to the recording.
                    static_cast<void>(_take_tick());
                    if (data.mode == RateRecorder::FileMode::PerSettings)
                        text.format(" Recording into %s-<settings>.csv", base.as_string());
                    else
                        text.format(" Recording into %s", mRecorder.summary_path().as_string());
                }
                else
                {
                    failed = true;
                    text.format(" Could not open %s", mRecorder.failed_path().as_string());
                }
            }
        }
    }

    if (text.is_empty() == false)
    {
        _print_message(text);
    }

    _print_recording();

    if (data.has(ClientCommand::CmdQuit))
    {
        areg::Application::signal_quit();
    }
    else if (failed && headless())
    {
        _theExitCode.store(4, std::memory_order_relaxed);
        areg::Application::signal_quit();
    }
}

RateRecorder::Tick ServiceClient::_take_tick()
{
    RateRecorder::Tick tick;
    tick.end        = std::chrono::steady_clock::now();
    tick.windowNs   = static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::nanoseconds>(tick.end - mWindowBegin).count());
    mWindowBegin    = tick.end;

    const uint32_t total{ mReceivedBlocks };
    tick.blocks         = total - mLastReceivedBlocks;
    mLastReceivedBlocks = total;
    tick.bytes          = mReceivedBytes;
    mReceivedBytes      = 0u;

    uint32_t netMsgs{ 0u };
    areg::Application::query_data_received(tick.netBytes, netMsgs);
    tick.netMsgs = netMsgs;
    return tick;
}

void ServiceClient::_print_recording() const
{
    if (headless())
        return;

    areg::ext::Console & console = areg::ext::Console::instance();
    console.save_cursor_position();
    console.clear_line(COORD_RECORD);
    if (mRecorder.is_recording())
    {
        const areg::String & path{ mRecorder.summary_path() };
        const areg::String file{ path.is_empty() ? areg::String("auto, opens with the data") : areg::File::name_with_extension(path) };
        console.output_msg(COORD_RECORD, MSG_RECORD_ON.data()
                         , file.as_string()
                         , mRecorder.samples_enabled() ? "on" : "off"
                         , mRecorder.test_id()
                         , mRecorder.is_test_active() ? "running" : "waiting for data");
    }
    else if (mRecorder.failed_path().is_empty() == false)
    {
        console.output_msg(COORD_RECORD, MSG_RECORD_FAIL.data(), mRecorder.failed_path().as_string());
    }
    else
    {
        console.output_txt(COORD_RECORD, MSG_RECORD_OFF);
    }

    console.restore_cursor_position();
    console.refresh_screen();
}

void ServiceClient::_print_message(const areg::String & text) const
{
    areg::ext::Console & console = areg::ext::Console::instance();
    if (headless())
    {
        console.print_msg("23_pubclient:%s\n", text.as_string());
        return;
    }

    console.save_cursor_position();
    _clear_info();
    console.output_str(COORD_INFO, text);
    console.restore_cursor_position();
    console.refresh_screen();
}

void ServiceClient::_print_help() const
{
    if (headless())
        return;

    areg::ext::Console & console = areg::ext::Console::instance();
    console.save_cursor_position();
    _clear_info();

    int32_t row{ COORD_INFO.posY };
    console.output_txt({ 0, row++ }, " Commands, also accepted on the command line:");
    console.output_txt({ 0, row++ }, " -f  or --file ...: Append one row per test to <date>-datarate.csv beside the executable.");
    console.output_txt({ 0, row++ }, " -f=<name> .......: Append to <name>.csv. An existing file is never overwritten.");
    console.output_txt({ 0, row++ }, " -f=auto .........: Append to one file per settings, <date>-datarate-<settings>.csv.");
    console.output_txt({ 0, row++ }, " -f=off ..........: Stop recording and write the files.");
    console.output_txt({ 0, row++ }, " -r[=off] or --raw: Also write one row per second, into <file>-samples.csv.");
    console.output_txt({ 0, row++ }, " -q  or --quit ...: Quit the application. A running recording is written first.");
    console.output_txt({ 0, row   }, " -h  or --help ...: Print this help.");

    console.restore_cursor_position();
    console.refresh_screen();
}

void ServiceClient::_clear_info() const
{
    if (headless())
        return;

    areg::ext::Console & console = areg::ext::Console::instance();
    for (int32_t i = 0; i < INFO_LINES; ++i)
    {
        console.clear_line({ COORD_INFO.posX, COORD_INFO.posY + i });
    }
}

DEBUG_DEF_LOG_SCOPE(examples_23_clientdatarate_ServiceClient, broadcast_image_block_acquired);
void ServiceClient::broadcast_image_block_acquired(const areg::SharedBuffer& imageBlock)
{
    // Always count every delivered block, independent of DO_STATS. A non-zero per-second rate
    // here proves the wire envelope is correctly addressed and the broadcast callback fires.
    ++mReceivedBlocks;
    mReceivedBytes += imageBlock.size_used();

#if DO_STATS
    DEBUG_LOG_SCOPE(examples_23_clientdatarate_ServiceClient, broadcast_image_block_acquired);

    const uint8_t* raw = imageBlock.buffer();
    if ((raw == nullptr) || (imageBlock.size_used() < sizeof(LargeData::RawImageBlock)) || mFrameStats.empty())
    {
        DEBUG_LOG_ERR("Discarding block: invalid buffer or uninitialized statistics");
        return;
    }

    const LargeData::RawImageBlock* block = reinterpret_cast<const LargeData::RawImageBlock*>(raw);
    if (block->channelId >= mFrameStats.size())
    {
        DEBUG_LOG_ERR("Invalid channel ID [ %u ], max allowed [ %zu ]", block->channelId, mFrameStats.size() - 1u);
        return;
    }

    FrameStats& stat = mFrameStats[block->channelId];
    const uint32_t seq  { block->frameSeqId };
    const uint32_t posY { static_cast<uint32_t>(block->imageData.imgStartPos.posY) };
    const uint32_t hgt  { block->imageData.imgHeight };

    // The frame geometry must match the announced ImageGenSetting; otherwise resynchronise.
    if (block->frameHeight != stat.height)
    {
        ++mMissStats.seqErrors;
        DEBUG_LOG_ERR("ch=%u height: exp=%u got=%u", block->channelId, stat.height, block->frameHeight);
        stat.started = false;
        return;
    }

    if (!stat.started)
    {
        // Lock onto the first clean frame start (posY == 0); skip a leading partial frame.
        if (posY != 0u)
            return;

        stat.started = true;
        stat.curSeq  = seq;
        stat.nextY   = hgt;
    }
    else if (posY == 0u)
    {
        // A new frame begins: judge the frame that just ended.
        if (stat.nextY == stat.height)
        {
            ++mCompleteFrames;
        }
        else
        {
            ++mIncompleteFrames;
            DEBUG_LOG_ERR("ch=%u seqNr=%u: frame incomplete, assembled %u of %u lines", block->channelId, stat.curSeq, stat.nextY, stat.height);
        }

        // frameSeqId must increase by exactly one from one frame to the next.
        if (seq != stat.curSeq + 1u)
        {
            ++mMissStats.seqErrors;
            DEBUG_LOG_ERR("ch=%u seqN: exp=%u got=%u", block->channelId, stat.curSeq + 1u, seq);
        }

        stat.curSeq = seq;
        stat.nextY  = hgt;
    }
    else
    {
        // Continuation block of the current frame.
        if (seq != stat.curSeq)
        {
            ++mMissStats.seqErrors;     // frame id changed without a posY == 0 start
            DEBUG_LOG_ERR("ch=%u seqN mid-frame: exp=%u got=%u", block->channelId, stat.curSeq, seq);
            stat.curSeq = seq;
        }

        if (posY != stat.nextY)
        {
            ++mMissStats.lineErrors;    // gap, overlap or out-of-order block
            DEBUG_LOG_ERR("ch=%u line: exp=%u got=%u seqNr=%u", block->channelId, stat.nextY, posY, seq);
        }

        stat.nextY = posY + hgt;        // resync to the actual position to avoid cascading errors
    }
#endif  // DO_STATS
}

void ServiceClient::broadcast_service_stopping()
{
    LOG_SCOPE( examples_23_clientdatarate_ServiceClient, broadcast_service_stopping );
    LOG_WARN("Service stopped, quit application");

    mTimer.stop_timer();
    areg::Application::signal_quit();
}

DEF_LOG_SCOPE(examples_23_clientdatarate_ServiceClient, on_image_gen_setting_update);
void ServiceClient::on_image_gen_setting_update(const LargeData::ImageGenerator& ImageGenSetting, areg::DataState state)
{
    LOG_SCOPE(examples_23_clientdatarate_ServiceClient, on_image_gen_setting_update);

    // New settings end the running test; the window so far belongs to the old settings.
    const RateRecorder::Tick tick{ _take_tick() };
    mRecorder.end_test(tick);
    if (state == areg::DataState::DataIsOK)
    {
        mRecorder.set_settings({ ImageGenSetting.width, ImageGenSetting.height, ImageGenSetting.linesBlock, ImageGenSetting.pixelTime, ImageGenSetting.channels });
    }
    else
    {
        mRecorder.set_settings(RateRecorder::Settings{});
    }

    _print_recording();

    if (state != areg::DataState::DataIsOK)
    {
        mFrameStats.clear();
        return;
    }

    if (ImageGenSetting.channels > LargeData::MAX_CHANNELS)
    {
        LOG_WARN("Ignoring image settings with invalid channel count [ %u ], max allowed [ %u ]", ImageGenSetting.channels, LargeData::MAX_CHANNELS);
        return;
    }
    else if (ImageGenSetting.channels == 0)
    {
        LOG_WARN("Release frame statistics");
        mFrameStats.clear();
        return;
    }

    mFrameStats.clear();
    mFrameStats.resize(ImageGenSetting.channels);
    for (uint32_t i = 0; i < ImageGenSetting.channels; ++i)
    {
        mFrameStats[i] = FrameStats{ ImageGenSetting.height, 0u, 0u, false };
    }

    mReceivedBlocks         = 0u;
    mLastReceivedBlocks     = 0u;
    mCompleteFrames         = 0u;
    mIncompleteFrames       = 0u;
    mLastIncompleteFrames   = 0u;
    mMissStats.clear();
    if (mTimer.is_stopped())
    {
        mTimer.start_timer(LargeData::TIMER_TIMEOUT, areg::Timer::CONTINUOUSLY);
    }
}

bool ServiceClient::service_connected( areg::ServiceConnectionState status, areg::ProxyBase & proxy)
{
    LOG_SCOPE( examples_23_clientdatarate_ServiceClient, service_connected );
    bool result = LargeDataConsumerBase::service_connected(status, proxy);

    bool isConnected{ is_connected() };
    notify_on_image_gen_setting_update(isConnected);
    notify_on_broadcast_service_stopping(isConnected);
    notify_on_broadcast_image_block_acquired(isConnected);

    if (isConnected)
    {
        mReceivedBlocks         = 0u;
        mLastReceivedBlocks     = 0u;
        mCompleteFrames         = 0u;
        mIncompleteFrames       = 0u;
        mLastIncompleteFrames   = 0u;
        mFrameStats.clear();
        mMissStats.clear();
        static_cast<void>(_take_tick());
        mTimer.start_timer(LargeData::TIMER_TIMEOUT, areg::Timer::CONTINUOUSLY);
        if (headless() && (mConnectTimer.is_stopped() == false))
        {
            mConnectTimer.stop_timer();
            areg::ext::Console::instance().print_msg("23_pubclient: connected to 23_pubservice.\n");
        }
    }
    else
    {
        mTimer.stop_timer();
        areg::Application::signal_quit();
    }

    return result;
}

DEBUG_DEF_LOG_SCOPE(examples_23_clientdatarate_ServiceClient, process_timer);
void ServiceClient::process_timer(areg::Timer& timer)
{
    DEBUG_LOG_SCOPE(examples_23_clientdatarate_ServiceClient, process_timer);

    if (&timer == &mConnectTimer)
    {
        areg::ext::Console::instance().print_msg("23_pubclient: 23_pubservice did not appear within %u seconds. Is the message router running, and is 23_pubservice started?\n"
                                               , CONNECT_TIMEOUT_MS / 1000u);
        _theExitCode.store(2, std::memory_order_relaxed);
        areg::Application::signal_quit();
        return;
    }

    const RateRecorder::Tick tick{ _take_tick() };
    const uint32_t totalRecv = mReceivedBlocks;
    const uint32_t deltaRecv = static_cast<uint32_t>(tick.blocks);
    const bool recording{ mRecorder.is_recording() };
    mRecorder.add_tick(tick);

#if DO_STATS
    const uint32_t snapOk   = mCompleteFrames;
    const uint32_t snapMiss = mIncompleteFrames;
    const MissStats snapMs  = mMissStats;

    const uint32_t deltaMiss = snapMiss - mLastIncompleteFrames;
    mLastIncompleteFrames = snapMiss;
    mMissStats.clear();

    if ((deltaMiss > 0u) || (snapMs.seqErrors > 0u) || (snapMs.lineErrors > 0u))
    {
        DEBUG_LOG_WARN("Frame stats/sec: complete=%u incomplete=%u (new=%u) | seqErr=%u lineErr=%u",
                            snapOk, snapMiss, deltaMiss,
                            snapMs.seqErrors, snapMs.lineErrors);
    }
#endif  // DO_STATS

    if (headless())
        return;

    areg::ext::Console& console = areg::ext::Console::instance();
    areg::DataLiteral dataRate = areg::conv_data_size( tick.netBytes );

    console.save_cursor_position();
    console.output_msg(COORD_DATA_RATE,   MSG_NET_RATE_SENT.data(), dataRate.first, dataRate.second.data(), static_cast<uint32_t>(tick.netMsgs));
    console.output_msg(COORD_RECV_COUNT,  MSG_RECV_COUNT.data(), totalRecv, deltaRecv);
#if DO_STATS
    console.output_msg(COORD_DATA_STAT,   MSG_STATS_RATE.data(),   snapOk, snapMiss);
#ifdef DEBUG
    console.output_msg(COORD_MISS_DETAIL, MSG_MISS_DETAIL.data(), snapMs.seqErrors, snapMs.lineErrors);
#endif // DEBUG
#endif  // DO_STATS
    console.restore_cursor_position();
    console.refresh_screen();

    if (recording)
    {
        _print_recording();
    }
}
