/************************************************************************
 * \file        pubservice/src/ServicingComponent.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit examples
 * \author      Artak Avetyan
 * \brief       Collection of Areg SDK examples.
 *              This file contains simple implementation of servicing component
 *              without requests
 ************************************************************************/
/************************************************************************
 * Include files.
 ************************************************************************/

#include "pubservice/src/ServicingComponent.hpp"
#include "areg/appbase/Application.hpp"
#include "areg/component/ComponentThread.hpp"
#include "areg/component/RemoteEventFactory.hpp"
#include "areg/component/ResponseEvents.hpp"
#include "areg/logging/areg_log.h"
#include "aregextend/console/Console.hpp"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstring>

namespace
{
    //!< Set when a run without the console failed.
    std::atomic_bool _theFailed{ false };
}

DEF_LOG_SCOPE(examples_23_pubservice_ServicingComponent, startup_service_interface);
DEF_LOG_SCOPE(examples_23_pubservice_ServicingComponent, shutdown_service_intrface);
DEF_LOG_SCOPE(examples_23_pubservice_ServicingComponent, on_option_event);
DEF_LOG_SCOPE(examples_23_pubservice_ServicingComponent, on_run);
DEF_LOG_SCOPE(examples_23_pubservice_ServicingComponent, run_input_thread);
DEF_LOG_SCOPE(examples_23_pubservice_ServicingComponent, run_image_thread);

//////////////////////////////////////////////////////////////////////////
// ServicingComponent::OptionConsumer class implementation
//////////////////////////////////////////////////////////////////////////

void ServicingComponent::OptionConsumer::process_event(const OptionData& data)
{
    mService.on_option_event( data );
}

//////////////////////////////////////////////////////////////////////////
// ServicingComponent::ServicingTimerConsumer class implementation
//////////////////////////////////////////////////////////////////////////

void ServicingComponent::ServicingTimerConsumer::process_timer(areg::Timer& timer)
{
    if (&timer == &mService.mTimer)
    {
        mService.on_timer_expired();
    }
    else if (&timer == &mService.mDurationTimer)
    {
        mService.on_duration_expired();
    }
}

//////////////////////////////////////////////////////////////////////////
// ServicingComponent class implementation
//////////////////////////////////////////////////////////////////////////

ServicingComponent::ServicingComponent(const areg::ComponentEntry & entry, areg::ComponentThread & owner)
    : areg::Component       ( entry, owner )
    , LargeDataProviderBase ( static_cast<areg::Component &>(*this) )
    , areg::ThreadConsumer  ( )

    , mBitmap           ( )
    , mSendList         ( )
    , mActiveProxies    ( )
    , mPrebuiltMessages ( )
    , mDataRate         (  )
    , mRateStamp        ( std::chrono::steady_clock::now() )
    , mTimer            ( static_cast<areg::TimerConsumer &>(mTimerConsumer) , TIMER_NAME )
    , mInputThread      ( static_cast<areg::ThreadConsumer &>(self()), THREAD_WAITINPUT )
    , mImageThread      ( static_cast<areg::ThreadConsumer &>(self()), THREAD_GENERATE )
    , mOptions          ( )
    , mQuitThread       ( true )
    , mOptionChanged    ( true )
    , mPauseEvent       ( false, false )
    , mClients          ( 0 )
    , mOptionConsumer   ( self() )
    , mTimerConsumer    ( self() )
    , mLock             ( )
    , mDurationTimer    ( static_cast<areg::TimerConsumer &>(mTimerConsumer), TIMER_DURATION )
    , mDurationArmed    ( false )
{
    mOptions.mWidth     = util::IMAGE_WIDTH;
    mOptions.mHeight    = util::IMAGE_HEIGHT;
    mOptions.mLines     = util::LINES_PER_BLOCK;
    mOptions.mPixelTime = util::DWELL_TIME;
    mOptions.mChannels  = util::CHANNELS_SOURCE;
    mOptions.mFlags     = static_cast<uint32_t>(util::OptionFlag::CmdStop);
}


bool ServicingComponent::has_failed() noexcept
{
    return _theFailed.load(std::memory_order_relaxed);
}

inline void ServicingComponent::print_rates(areg::ext::Console& console)
{
    mLock.lock(areg::WAIT_INFINITE);

    uint64_t netDataSent{ 0u };
    uint32_t netMsgSent{ 0u };
    DataRate sentData{ mDataRate };

    const uint64_t ns_per_block_0{ mOptions.nsPerBlock() };
    const uint64_t bytes_per_block_0{ mOptions.bytesPerBlock() };
    const uint32_t channels_0{ mOptions.mChannels };

    const std::chrono::steady_clock::time_point now{ std::chrono::steady_clock::now() };
    const uint64_t window_ns{ static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::nanoseconds>(now - mRateStamp).count()) };
    mRateStamp = now;

    mDataRate = DataRate();

    areg::Application::query_data_sent(netDataSent, netMsgSent);

    mLock.unlock();

    const uint64_t span_ns{ sentData.spanNs != 0u ? sentData.spanNs : window_ns };
    const double window_sec{ span_ns != 0u ? (static_cast<double>(span_ns) / static_cast<double>(areg::DURATION_1_SEC)) : 1.0 };
    const double net_sec   { window_ns != 0u ? (static_cast<double>(window_ns) / static_cast<double>(areg::DURATION_1_SEC)) : 1.0 };
    const auto per_sec = [window_sec](uint64_t value) noexcept -> uint64_t
        {
            return static_cast<uint64_t>((static_cast<double>(value) / window_sec) + 0.5);
        };

    const auto net_per_sec = [net_sec](uint64_t value) noexcept -> uint64_t
        {
            return static_cast<uint64_t>((static_cast<double>(value) / net_sec) + 0.5);
        };

    const areg::DataLiteral netRate = areg::conv_data_size(net_per_sec(netDataSent));
    const areg::DataLiteral svcRate = areg::conv_data_size(per_sec(sentData.sentData));

    const double ideal_bps_0 = (ns_per_block_0 > 0u) ? (static_cast<double>(areg::DURATION_1_SEC) / static_cast<double>(ns_per_block_0)) : 0.0;

    const uint64_t ideal_bytes_sec_0   = static_cast<uint64_t>(ideal_bps_0 * static_cast<double>(bytes_per_block_0) * static_cast<double>(channels_0));
    const uint32_t total_blocks_sec_0  = static_cast<uint32_t>(ideal_bps_0 * static_cast<double>(channels_0));
    const areg::DataLiteral idealRate0 = areg::conv_data_size(ideal_bytes_sec_0);

    const double blocked_pct{ span_ns != 0u ? ((static_cast<double>(sentData.blockedNs) * 100.0) / static_cast<double>(span_ns)) : 0.0 };

    console.output_txt(COORD_TITLE, MSG_APP_TITLE);
    console.output_txt(COORD_SEP1, MSG_SEPARATOR);
    console.output_msg(COORD_COMM_RATE, MSG_NET_RATE_SENT.data()    , netRate.first, netRate.second.data(), static_cast<uint32_t>(net_per_sec(netMsgSent)));
    console.output_msg(COORD_DATA_RATE, MSG_QUEUE_RATE_SENT.data()  , svcRate.first, svcRate.second.data(), static_cast<uint32_t>(per_sec(sentData.sentBlocks)));
    console.output_msg(COORD_ITEM_RATE, MSG_SEND_PRESSURE.data()    , blocked_pct, static_cast<uint32_t>(per_sec(sentData.skippedBlocks)));

    if (ns_per_block_0 != 0u)
    {
        console.output_msg(COORD_IDEAL_RATE, MSG_IDEAL_RATE_SENT.data(), idealRate0.first, idealRate0.second.data(), total_blocks_sec_0);
    }
    else
    {
        console.output_txt(COORD_IDEAL_RATE, " Theoretical rate .....: IPC-limited (pixel time = 0).");
    }

    console.output_msg(COORD_STATS, MSG_STATS_RATE.data()
                      , static_cast<uint32_t>(per_sec(sentData.ontimeBlocks))
                      , static_cast<uint32_t>(per_sec(sentData.lateBlocks)));
    console.output_txt(COORD_SEP2, MSG_SEP2);
}

void ServicingComponent::startup_service_interface( areg::Component & holder )
{
    LOG_SCOPE( examples_23_pubservice_ServicingComponent, startup_service_interface );

    mQuitThread     = false;
    mOptionChanged  = false;
    mPauseEvent.reset();
    mDurationArmed  = false;
    areg::Application::enable_data_rate(true);

    _init_block_list();
    if (util::g_headless)
    {
        mImageThread.start(areg::WAIT_INFINITE);
        mDurationTimer.start_timer(CONNECT_TIMEOUT_MS, component_thread(), areg::Timer::ONE_TIME);
        areg::ext::Console::instance().print_msg("23_pubservice: running without the console, waiting for 23_pubclient.\n");
    }
    else
    {
        areg::ext::Console& console = areg::ext::Console::instance();
        print_rates(console);
        _print_info();

        mInputThread.start(areg::WAIT_INFINITE);
        mImageThread.start(areg::WAIT_INFINITE);

        console.enable_console_input(true);
        console.set_resize_callback([this](areg::ext::Console::Coord)
        {
            OptionData redraw;
            redraw.mFlags = static_cast<uint32_t>(util::OptionFlag::CmdRedraw);
            EventOption::send_event(redraw, static_cast<OptionConsumerBase&>(mOptionConsumer), component_thread());
        });
    }

    // If command-line args were parsed (e.g. `-s -t=0 -l=1 -c=10`), fire the initial
    // event now so the benchmark starts without waiting for user input.
    if ((util::g_startup_options.mFlags != static_cast<uint32_t>(util::OptionFlag::CmdNothing)) &&
        (util::g_startup_options.hasError() == false))
    {
        EventOption::send_event( util::g_startup_options
                               , static_cast<OptionConsumerBase&>(mOptionConsumer)
                               , component_thread() );
    }

    LargeDataProviderBase::startup_service_interface(holder);
}

void ServicingComponent::shutdown_service_interface(areg::Component& holder) noexcept
{
    LOG_SCOPE( examples_23_pubservice_ServicingComponent, shutdown_service_intrface );

    areg::ext::Console::instance().set_resize_callback(nullptr);
    mQuitThread.store(true, std::memory_order_relaxed);
    mOptionChanged.store(true, std::memory_order_relaxed);
    mTimer.stop_timer();
    mDurationTimer.stop_timer();
    mPauseEvent.set_signaled();

    // The worker threads are joined first to release memory.
    if (util::g_headless == false)
    {
        areg::ext::Console::instance().enable_console_input(false);
        mInputThread.shutdown(areg::WAIT_INFINITE);
    }

    mImageThread.shutdown(areg::WAIT_INFINITE);

    mPrebuiltMessages.clear();
    mBitmap.release();

    LargeDataProviderBase::shutdown_service_interface(holder);
}

bool ServicingComponent::consumer_connected(const areg::ProxyAddress& client, areg::ServiceConnectionState connectionStatus )
{
    bool result = LargeDataProviderBase::consumer_connected(client, connectionStatus );

    do
    {
        areg::Lock lock(mLock);
        if (areg::is_service_connected(connectionStatus))
        {
            ++mClients;
            mActiveProxies.push_back(client);
            set_image_gen_setting({ mOptions.mWidth, mOptions.mHeight, mOptions.mLines, mOptions.mPixelTime, mOptions.mChannels });
        }
        else
        {
            --mClients;
            auto it = std::find(mActiveProxies.begin(), mActiveProxies.end(), client);
            if (it != mActiveProxies.end())
                mActiveProxies.erase(it);
        }

        // Immediately invalidate the pool and rebuild the pool
        mOptionChanged.store(true, std::memory_order_relaxed);
    } while (false);

    _print_info();
    _arm_duration();

    return result;
}

void ServicingComponent::on_timer_expired()
{
    if (util::g_headless)
        return;

    areg::ext::Console& console = areg::ext::Console::instance();
    console.save_cursor_position();
    print_rates(console);
    console.restore_cursor_position();
    console.refresh_screen();
}

void ServicingComponent::on_option_event(const OptionData& data)
{
    LOG_SCOPE( examples_23_pubservice_ServicingComponent, on_option_event );

    if (data.hasRedraw())
    {
        if (util::g_headless)
            return;

        areg::ext::Console& console = areg::ext::Console::instance();
        console.lock_console();
        console.clear_screen();
        print_rates(console);
        _print_info();
        console.output_txt(COORD_OPTIONS, MSG_INPUT_OPTION);
        console.set_cursor_cur_position({ COORD_OPTIONS.posX + static_cast<int32_t>(MSG_INPUT_OPTION.size()), COORD_OPTIONS.posY });
        console.unlock_console();
    }
    else if (data.hasError())
    {
        LOG_WARN("Error input of command");
        areg::ext::Console& console = areg::ext::Console::instance();
        console.save_cursor_position();
        console.output_txt(COORD_ERROR_INFO, MSG_INVALID_CMD);
        console.restore_cursor_position();
        console.refresh_screen();
    }
    else if (data.hasQuit())
    {
        LOG_WARN("Requested to quit application");

        mQuitThread.store(true, std::memory_order_relaxed);
        mOptionChanged.store(true, std::memory_order_relaxed);
        mOptions.update(data);
        mTimer.stop_timer();
        mDurationTimer.stop_timer();
        mDurationArmed = false;
        // Unblock the image thread so it can exit its wait.
        mPauseEvent.set_signaled();

        broadcast_service_stopping();
        areg::Application::signal_quit();
    }
    else if (data.hasStart())
    {
        LOG_INFO("Requested to start generating data");

        mQuitThread.store(false, std::memory_order_relaxed);
        mOptions.update(data);
        mOptionChanged.store(true, std::memory_order_relaxed);
        if (util::g_headless == false)
        {
            mTimer.start_timer(LargeData::TIMER_TIMEOUT, component_thread(), areg::Timer::CONTINUOUSLY);
        }

        // Signal the image thread to wake up.
        mPauseEvent.set_signaled();
        _print_info();
        _arm_duration();
    }
    else if (data.hasStop())
    {
        LOG_INFO("Requested to stop generating data");

        mOptionChanged.store(true, std::memory_order_relaxed);
        mOptions.update(data);
        // Pause the image thread: it will exit the inner loop and block on mPauseEvent again.
        mPauseEvent.reset();
        if (mDurationArmed)
        {
            mDurationTimer.stop_timer();
            mDurationArmed = false;
        }

        _print_info();
    }
    else if (data.hasPrintHelp())
    {
        LOG_INFO("Requested to print help");
        _print_help();
    }
    else if (data.hasPrintInfo())
    {
        LOG_INFO("Requested to print info");
        _print_info();
    }
    else
    {
        LOG_INFO("Requested to change generating data parameter(s)");

        const bool was_running = mOptions.hasStart();

        mLock.lock(areg::WAIT_INFINITE);
        mOptions.update(data);
        mLock.unlock();

        _print_info();

        // Signal the image thread to reload params. It will call set_image_gen_setting()
        // after stopping the current frame stream and rebuilding the pool.
        mOptionChanged.store(true, std::memory_order_relaxed);

        if (was_running)
        {
            // Keep running: signal mPauseEvent so the thread re-enters the frame loop.
            mPauseEvent.set_signaled();
            _arm_duration();
        }
        else
        {
            // Service was stopped; keep mPauseEvent non-signaled so the thread stays paused.
            mPauseEvent.reset();
        }
    }
}

void ServicingComponent::on_duration_expired()
{
    areg::ext::Console & console = areg::ext::Console::instance();
    if (mDurationArmed)
    {
        if (util::g_headless)
        {
            console.print_msg("23_pubservice: ran for %u seconds, quitting.\n", mOptions.mDuration);
        }
    }
    else
    {
        console.print_msg("23_pubservice: no client connected within %u seconds. Is the message router running, and is 23_pubclient started?\n"
                         , CONNECT_TIMEOUT_MS / 1000u);
        _theFailed.store(true, std::memory_order_relaxed);
    }

    OptionData quit;
    quit.mFlags = static_cast<uint32_t>(util::OptionFlag::CmdQuit);
    on_option_event(quit);
}

void ServicingComponent::_arm_duration()
{
    if (mDurationArmed || (mOptions.mDuration == 0u) || (mOptions.hasStart() == false) || (mClients <= 0))
        return;

    mDurationArmed = true;
    mDurationTimer.stop_timer();
    mDurationTimer.start_timer(mOptions.mDuration * 1000u, component_thread(), areg::Timer::ONE_TIME);
    if (util::g_headless)
    {
        areg::ext::Console::instance().print_msg("23_pubservice: 23_pubclient connected, running for %u seconds.\n", mOptions.mDuration);
    }
}

void ServicingComponent::on_run()
{
    LOG_SCOPE( examples_23_pubservice_ServicingComponent, on_run );

    const areg::String& threadName = areg::Thread::current_thread_name();
    if (threadName == THREAD_WAITINPUT )
    {
        LOG_DBG("Started console input thread.");
        _run_input_thread();
    }
    else if (threadName == THREAD_GENERATE )
    {
        LOG_DBG("Started generate image thread.");
        _run_image_thread();
    }
}

void ServicingComponent::_run_input_thread()
{
    areg::ext::Console& console = areg::ext::Console::instance();
    const areg::ext::Console::Coord prompt_pos
    {
          static_cast<int16_t>(COORD_OPTIONS.posX + static_cast<int16_t>(MSG_INPUT_OPTION.size()))
        , COORD_OPTIONS.posY
    };

    bool cmdQuit{ false };
    while ((cmdQuit == false) && (mQuitThread == false))
    {
        LOG_SCOPE( examples_23_pubservice_ServicingComponent, run_input_thread );
        LOG_DBG("Waiting to enter option command ...");

        console.output_txt(COORD_OPTIONS, MSG_INPUT_OPTION);
        console.set_cursor_cur_position(prompt_pos);
        console.refresh_screen();
        areg::String cmd = console.wait_for_input(nullptr);

        console.lock_console();
        console.clear_line(COORD_OPTIONS);
        console.clear_line(COORD_ERROR_INFO);
        console.output_txt(COORD_OPTIONS, MSG_INPUT_OPTION);
        console.set_cursor_cur_position(prompt_pos);
        console.refresh_screen();
        console.unlock_console();

        cmd.make_lower();
        OptionData newData;
        newData.parseCommand(cmd);
        cmdQuit = newData.hasQuit();
        EventOption::send_event(newData, static_cast<OptionConsumerBase&>(mOptionConsumer), component_thread());

        LOG_DBG("Received option command [ %s ]", cmd.as_string());
    }
}


void ServicingComponent::_init_block_list()
{
    const uint32_t blocks = mOptions.blocksCount();

    mBitmap.create_bitmap(mOptions.mWidth, mOptions.mHeight);
    mSendList.clear();
    mSendList.resize(blocks);

    for (uint32_t i = 0; i < blocks; ++i)
    {
        ImageBlock& entry = mSendList[i];
        mBitmap.block(entry, i * mOptions.mLines, mOptions.mLines);
    }
}

uint32_t ServicingComponent::_build_prebuilt_messages()
{
    constexpr uint32_t message_id{ LargeData::message_id(LargeData::BroadcastIDs::MsgId_broadcast_image_block_acquired) };

    const uint32_t channels { mOptions.mChannels };
    const uint64_t frame_ns { mOptions.nsPerImage() };
    const uint32_t blocks   { mOptions.blocksCount() };
    const uint64_t slots    { std::max<uint64_t>(static_cast<uint64_t>(blocks) * channels, 1u) };

    // The pool covers the time window and everything the send queue can hold, in whole frames.
    const uint64_t window   { frame_ns != 0u ? (util::POOL_WINDOW_NS + frame_ns - 1u) / frame_ns : 0u };
    const uint64_t safe     { (util::SAFE_POOL_MESSAGES + slots - 1u) / slots };
    uint32_t depth{ static_cast<uint32_t>(std::min<uint64_t>(std::max(window, safe), util::MAX_PREBUILT_DEPTH)) };
    depth = std::max(depth, util::MIN_PREBUILT_DEPTH);

    const uint64_t bytesPerGeneration{ static_cast<uint64_t>(blocks) * channels * mOptions.bytesPerBlock() };
    while ((depth > util::MIN_PREBUILT_DEPTH) && ((depth * bytesPerGeneration) > util::MAX_PREBUILT_BYTES))
    {
        --depth;
    }

    const areg::Channel& channel = areg::connection_channel();
    const std::vector<areg::ProxyAddress> proxies{ mActiveProxies };
    const size_t msgSize{ static_cast<size_t>(depth) * static_cast<size_t>(blocks) * static_cast<size_t>(channels) };

    mPrebuiltMessages.clear();

    for (const areg::ProxyAddress& proxy : proxies)
    {
        mPrebuiltMessages.push_back(ProxyPool());
        ProxyPool& pool = mPrebuiltMessages.back();

        pool.proxyId = static_cast<uint32_t>(proxy);
        pool.frameId = 0u;
        pool.depth = depth;
        pool.channels = channels;
        pool.loop = 0u;
        pool.messages.clear();
        pool.messages.resize(msgSize);

        uint32_t index{ 0u };
        for (uint32_t generation = 0u; generation < depth; ++generation)
        {
            const uint32_t shift{ generation * blocks * channels };
            for (uint32_t block_index = 0u; block_index < blocks; ++block_index)
            {
                ImageBlock& entry = mSendList[block_index];
                for (uint32_t ch = 0; ch < channels; ++ ch, ++index)
                {
                    areg::SharedBuffer buf, data;
                    Remote& remote = pool.messages[shift + block_index * channels + ch];
                    entry.set_ids(ch, 0u);
                    buf << entry;
                    data << buf;

                    // Pre-build the wire envelope exactly as a normal broadcast would: create the
                    // response event (sets consumer endpoint, message id, class id), then stamp the
                    // wire routing cookies (source = this process, target = proxy). The payload is a
                    // raw copy of `data`, i.e. [uint32 length][serialized ImageBlock]; the patchable
                    // RawImageBlock starts right after the length prefix.
                    areg::ServiceResponseEvent respEvent{ create_response(proxy, message_id, areg::CallType::Broadcast, areg::ResultType::RequestOK, data) };
                    [[maybe_unused]] const bool routed{ areg::RemoteEventFactory::route_outgoing_message(respEvent, channel) };
                    remote.message = respEvent.envelope();
                    remote.offset  = static_cast<uint32_t>(sizeof(uint32_t));

                    // The envelope is only delivered if it is fully addressed: a remote response
                    // routed to a non-zero target cookie, carrying the broadcast message id, with the
                    // patchable RawImageBlock fully inside the payload. A failure here means the message
                    // would silently go nowhere, so catch it at build time rather than on the wire.
                    ASSERT(routed && respEvent.is_valid());
                    ASSERT(remote.message.message_id() == message_id);
                    ASSERT(remote.message.target() != 0u);
                    ASSERT(remote.message.buffer() != nullptr);
                    ASSERT(remote.offset + sizeof(RawImageBlock) <= remote.message.size_used());
                }

                ASSERT(index == shift + (block_index + 1) * channels);
            }

            ASSERT(index == (generation + 1) * blocks * channels);
        }

        ASSERT(index == msgSize);
    }

    return depth;
}

void ServicingComponent::_run_image_thread()
{
    LOG_SCOPE(examples_23_pubservice_ServicingComponent, run_image_thread);

    using Clock = std::chrono::steady_clock;
    using Nanoseconds = std::chrono::nanoseconds;

    areg::Wait wait;

    while (!mQuitThread.load(std::memory_order_relaxed))
    {
        mPauseEvent.lock();
        if (mQuitThread.load(std::memory_order_relaxed))
        {
            break;
        }

        mLock.lock(areg::WAIT_INFINITE);

        mOptionChanged.store(false, std::memory_order_relaxed);
        _init_block_list();

        const uint64_t block_time_ns    { mOptions.nsPerBlock() };
        const uint32_t blocks_per_frame { mOptions.blocksCount() };
        const uint32_t channel_count    { mOptions.mChannels };
        const uint32_t depth            { _build_prebuilt_messages() };

        mLock.unlock();

        if (mPrebuiltMessages.empty() || (blocks_per_frame == 0u) || (channel_count == 0u))
        {
            while (_can_loop())
                wait.wait(1u);

            continue;
        }

        set_image_gen_setting({ mOptions.mWidth, mOptions.mHeight, mOptions.mLines, mOptions.mPixelTime, mOptions.mChannels });

        // One slot is one message: one image block of one channel.
        const uint64_t slots_per_frame{ static_cast<uint64_t>(blocks_per_frame) * channel_count };

        // A backlog older than this is dropped, instead of being sent out as a burst.
        const uint64_t catchup_limit{ channel_count };

        DataRate stats{};

        const Clock::time_point time_begin{ Clock::now() };
        Clock::time_point stats_begin{ time_begin };

        auto flush_stats = [&]()
            {
                if ((stats.sentBlocks == 0u) && (stats.skippedBlocks == 0u))
                {
                    return;
                }

                const Clock::time_point flushed{ Clock::now() };
                stats.spanNs = static_cast<uint64_t>(std::chrono::duration_cast<Nanoseconds>(flushed - stats_begin).count());
                _update_data(stats);

                stats = DataRate();
                stats_begin = flushed;
            };

        auto send_slot = [&](uint64_t slot)
            {
                const uint32_t frame_id    { static_cast<uint32_t>(slot / slots_per_frame) + 1u };
                const uint32_t block_index { static_cast<uint32_t>((slot / channel_count) % blocks_per_frame) };
                const uint32_t channel     { static_cast<uint32_t>(slot % channel_count) };
                const uint32_t generation  { frame_id % depth };
                const uint32_t index       { ((generation * blocks_per_frame) + block_index) * channel_count + channel };

                const Clock::time_point send_begin{ Clock::now() };

                for (auto& pool : mPrebuiltMessages)
                {
                    Remote& remote = pool.messages[index];
                    areg::MessageEnvelope& message = remote.message;

                    // A block still in flight stays with its send; this send gets its own copy.
                    if (message.is_shared())
                    {
                        message = message.clone();
                    }

                    uint8_t* buffer = message.buffer();
                    ASSERT(buffer != nullptr);
                    RawImageBlock* block = reinterpret_cast<RawImageBlock*>(buffer + remote.offset);
                    block->frameSeqId = frame_id;
                    stats.sentData += areg::send_raw_message(message) ? message.size_used() : 0u;
                    ++stats.sentBlocks;
                }

                // The send queue is bounded, so send_raw_message() holds a producer that
                // outruns the socket.
                stats.blockedNs += static_cast<uint64_t>(std::chrono::duration_cast<Nanoseconds>(Clock::now() - send_begin).count());
            };

        uint64_t slot{ 0u };

        while (_can_loop())
        {
            if (time_passed(stats_begin) >= STATS_FLUSH_NS)
            {
                flush_stats();
            }

            if (block_time_ns == 0u)
            {
                // Pixel time 0 means "as fast as the pipe takes it": there is no schedule.
                send_slot(slot);
                stats.ontimeBlocks += static_cast<uint32_t>(mPrebuiltMessages.size());
                ++slot;
                continue;
            }

            const uint64_t now_ns{ time_passed(time_begin) };
            const uint64_t due_ns{ _slot_due_ns(slot, block_time_ns, channel_count) };

            if (now_ns < due_ns)
            {
                int64_t remaining{ static_cast<int64_t>(due_ns - now_ns) };
                if (remaining > MAX_WAIT_CHUNK_NS)
                {
                    remaining = MAX_WAIT_CHUNK_NS;
                }

                // A wait below areg::Wait::MIN_WAIT yields instead of parking the thread.
                wait.wait_for(Nanoseconds{ remaining });
                continue;
            }

            const uint64_t slot_now{ _slot_at_ns(now_ns, block_time_ns, channel_count) };
            if (slot_now > (slot + catchup_limit))
            {
                const uint64_t dropped{ slot_now - slot - catchup_limit };
                slot += dropped;
                stats.skippedBlocks += static_cast<uint32_t>(dropped * mPrebuiltMessages.size());
                continue;
            }

            send_slot(slot);

            const uint64_t slot_end_ns{ _slot_due_ns(slot + 1u, block_time_ns, channel_count) };
            if (time_passed(time_begin) <= slot_end_ns)
            {
                stats.ontimeBlocks += static_cast<uint32_t>(mPrebuiltMessages.size());
            }
            else
            {
                stats.lateBlocks += static_cast<uint32_t>(mPrebuiltMessages.size());
            }

            ++slot;
        }

        flush_stats();
    }
}

void ServicingComponent::_update_data(const DataRate & sample)
{
    areg::Lock lock(mLock);
    mDataRate.sentData      += sample.sentData;
    mDataRate.sentBlocks    += sample.sentBlocks;
    mDataRate.ontimeBlocks  += sample.ontimeBlocks;
    mDataRate.lateBlocks    += sample.lateBlocks;
    mDataRate.skippedBlocks += sample.skippedBlocks;
    mDataRate.blockedNs     += sample.blockedNs;
    mDataRate.spanNs        += sample.spanNs;
}

void ServicingComponent::_print_info() const
{
    if (util::g_headless)
        return;

    areg::ext::Console& console = areg::ext::Console::instance();
    console.save_cursor_position();

    _clear_opt_info();

    uint64_t bytes_per_block = mOptions.bytesPerBlock();
    uint64_t ns_per_block    = mOptions.nsPerBlock();

    // Blocks per second per channel.
    double block_rate = (ns_per_block > 0)
                        ? (static_cast<double>(areg::DURATION_1_SEC) / static_cast<double>(ns_per_block))
                        : 0.0;

    // Per-channel and total theoretical rates.
    uint64_t per_ch_bytes_sec = static_cast<uint64_t>(block_rate * static_cast<double>(bytes_per_block));
    uint64_t total_bytes_sec  = per_ch_bytes_sec * static_cast<uint64_t>(mOptions.mChannels);
    uint32_t total_blocks_sec = static_cast<uint32_t>(block_rate * static_cast<double>(mOptions.mChannels));

    areg::DataLiteral per_ch_rate = areg::conv_data_size(per_ch_bytes_sec);
    areg::DataLiteral total_rate  = areg::conv_data_size(total_bytes_sec);
    areg::DataLiteral block_size  = areg::conv_data_size(bytes_per_block);
    areg::DataLiteral time_rate   = areg::conv_duration(ns_per_block);

    // All label colons are aligned at column 26 (0-indexed: 25).  Format:
    //   8-space indent + label + fill-to-col-25 + ":" + " " + value
    int16_t row = static_cast<int16_t>(COORD_OPT_INFO.posY);
    console.output_txt ({ 0, row++ }, " ---------------------------------------" );
    console.output_txt ({ 0, row++ }, " Printing image current options:" );
    console.output_msg ({ 0, row++ }, " The large data state is : %s"             , mOptions.state().as_string());
    console.output_msg ({ 0, row++ }, "        Width ...........: %7u pix."       , mOptions.mWidth);
    console.output_msg ({ 0, row++ }, "        Height ..........: %7u pix."       , mOptions.mHeight);
    console.output_msg ({ 0, row++ }, "        Lines per Block .: %7u lns."       , mOptions.mLines);
    if (mOptions.mPixelTime == 0)
    {
        console.output_txt ({ 0, row++ }, "        Pixel Time ......:       0 ns (full speed).");
    }
    else
    {
        console.output_msg ({ 0, row++ }, "        Pixel Time ......: %7u ns."    , mOptions.mPixelTime);
    }

    console.output_msg ({ 0, row++ }, "        Channels ........: %7u ch."        , mOptions.mChannels);
    if (ns_per_block == 0)
    {
        console.output_txt ({ 0, row++ }, "        Time per Block ..:    Full Speed (IPC-limited).");
        console.output_msg ({ 0, row++ }, "        Block Size ......: %7.2f %s."  , static_cast<double>(block_size.first), block_size.second.data());
        console.output_txt ({ 0, row++ }, "        Block Rate ......:    IPC-limited (see client stats).");
        console.output_txt ({ 0, row++ }, "        Theoretical rate.:    N/A (pixel time = 0, rate is IPC-bound).");
        console.output_txt ({ 0, row++ }, "        Total Block Rate :    N/A");
        console.output_txt ({ 0, row++ }, "        Total rate ......:    N/A (IPC-limited).");
    }
    else
    {
        console.output_msg ({ 0, row++ }, "        Time per Block ..: %7.2f %s."  , static_cast<double>(time_rate.first),    time_rate.second.data());
        console.output_msg ({ 0, row++ }, "        Block Size ......: %7.2f %s."  , static_cast<double>(block_size.first),   block_size.second.data());
        console.output_msg ({ 0, row++ }, "        Block Rate ......: %7u blocks/sec/ch.", static_cast<uint32_t>(block_rate));
        console.output_msg ({ 0, row++ }, "        Theoretical rate.: %7.2f %s / sec (per channel)"
                        , static_cast<double>(per_ch_rate.first), per_ch_rate.second.data());
        console.output_msg ({ 0, row++ }, "        Total Block Rate : %7u blocks/sec" , total_blocks_sec);
        console.output_msg ({ 0, row++ }, "        Total rate ......: %7.2f %s / sec (all channels)"
                        , static_cast<double>(total_rate.first), total_rate.second.data());
    }

    console.output_msg ({ 0, row++ }, "        Connected client : %7d clients."   , mClients);
    console.output_txt ({ 0, row   }, " ---------------------------------------" );

    console.restore_cursor_position();
    console.refresh_screen();
}

void ServicingComponent::_print_help() const
{
    if (util::g_headless)
        return;

    areg::ext::Console& console = areg::ext::Console::instance();
    console.save_cursor_position();

    // Clear the entire info/help region before writing.
    _clear_opt_info();

    int16_t row = static_cast<int16_t>(COORD_OPT_INFO.posY);
    console.output_txt ({ 0, row++ }, "---------------------------------------" );
    console.output_txt ({ 0, row++ }, "Commands (use short or long form, combine with spaces):" );
    console.output_txt ({ 0, row++ }, "-w=<value> or --width=<value> ....: Image width. Range [32 .. 32768]" );
    console.output_txt ({ 0, row++ }, "-h=<value> or --height=<value> ...: Image height. Range [32 .. 32768]" );
    console.output_txt ({ 0, row++ }, "-l=<value> or --lines=<value> ....: Lines per block, not larger than height." );
    console.output_txt ({ 0, row++ }, "-t=<value> or --time=<value> .....: Pixel dwell time in nanoseconds. Range [10 .. 100000], 0 = full speed." );
    console.output_txt ({ 0, row++ }, "-c=<value> or --channels=<value> .: Data source channels. Range [1 .. 64]." );
    console.output_txt ({ 0, row++ }, "-i         or --info .............: Print current option values." );
    console.output_txt ({ 0, row++ }, "-h         or --help .............: Print this help." );
    console.output_txt ({ 0, row++ }, "-s         or --start ............: Start generating and sending data." );
    console.output_txt ({ 0, row++ }, "-p         or --stop .............: Stop generating data." );
    console.output_txt ({ 0, row++ }, "-q         or --quit .............: Stop service and quit application." );
    console.output_txt ({ 0, row   }, "---------------------------------------" );

    console.restore_cursor_position();
    console.refresh_screen();
}

void ServicingComponent::_clear_opt_info() const
{
    if (util::g_headless)
        return;

    areg::ext::Console& console = areg::ext::Console::instance();
    for (int16_t i = 0; i < OPT_INFO_LINES; ++i)
    {
        console.clear_line({ COORD_OPT_INFO.posX, COORD_OPT_INFO.posY + i });
    }
}
