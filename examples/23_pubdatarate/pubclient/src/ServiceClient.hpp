#pragma once

/************************************************************************
 * \file        locservice/src/ServiceClient.hpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit examples
 * \author      Artak Avetyan
 * \brief       Collection of Areg SDK examples.
 *              This file contains simple implementation of service client to
 *              request message output
 ************************************************************************/
/************************************************************************
 * Include files.
 ************************************************************************/

#include "areg/base/areg_global.h"
#include "areg/base/Thread.hpp"
#include "areg/base/ThreadConsumer.hpp"
#include "areg/component/Component.hpp"
#include "areg/component/EventTemplate.hpp"
#include "examples/23_pubdatarate/services/LargeDataConsumerBase.hpp"
#include "areg/component/TimerConsumer.hpp"

#include "areg/component/Timer.hpp"
#include "aregextend/console/Console.hpp"

#include "common/LargeDataDefs.hpp"
#include "pubclient/src/RateRecorder.hpp"

#include <array>
#include <atomic>
#include <chrono>
#include <string_view>

//////////////////////////////////////////////////////////////////////////
// ClientCommand structure and event declaration
//////////////////////////////////////////////////////////////////////////
/**
 * \brief   A command of the client, typed in its console or passed on its command line.
 **/
struct ClientCommand
{
    //!< The bits of the command flags.
    enum Flag : uint32_t
    {
          CmdNothing    = 0u    //!< No command.
        , CmdFile       = 1u    //!< Start or stop recording into files.
        , CmdRaw        = 2u    //!< Switch the file with one row per second on or off.
        , CmdQuit       = 4u    //!< Quit the application.
        , CmdHelp       = 8u    //!< Print help.
        , CmdError      = 16u   //!< Unknown command.
    };

    uint32_t                flags   { CmdNothing };                     //!< The commands, a combination of Flag bits.
    RateRecorder::FileMode  mode    { RateRecorder::FileMode::Off };    //!< -f: where the results are written.
    areg::String            name    { };                                //!< -f=<name>, empty for the default name.
    bool                    raw     { false };                          //!< -r: true to write a row per second.

    [[nodiscard]]
    inline bool has(Flag flag) const;
};

inline bool ClientCommand::has(Flag flag) const
{
    return ((flags & static_cast<uint32_t>(flag)) != 0u);
}

AREG_DECLARE_EVENT(ClientCommand, EventClientCommand, ClientCommandConsumerBase);

//////////////////////////////////////////////////////////////////////////
// ServiceClient class declaration
//////////////////////////////////////////////////////////////////////////
/**
 * \brief   Service client, connects to the large data service to receive
 *          generated image data. It outputs the statistics of received
 *          data, item blocks, and frame completeness without rebuilding
 *          the full image payload in the hot path. On request it records
 *          the receive rates into CSV files.
 **/
class ServiceClient final : public    areg::Component
                          , protected LargeDataConsumerBase
                          , protected areg::TimerConsumer
                          , protected areg::ThreadConsumer
{
//////////////////////////////////////////////////////////////////////////
// ServiceClient::CommandConsumer class declaration
//////////////////////////////////////////////////////////////////////////
    //!< Receives the commands on the component thread.
    class CommandConsumer : public ClientCommandConsumerBase
    {
    public:
        explicit CommandConsumer(ServiceClient & client)
            : ClientCommandConsumerBase ( )
            , mClient                   ( client )
        {
        }

        virtual ~CommandConsumer() = default;

    private:
        /**
         * \brief   Triggered when a command event is received.
         * \param   data    The command.
         **/
        void process_event(const ClientCommand & data) final;

    private:
        ServiceClient & mClient;    //!< The client, which handles the commands.

        CommandConsumer() = delete;
        AREG_NOCOPY_NOMOVE(CommandConsumer);
    };

private:

    //!< The coordinates to output client application title / headline.
    static constexpr areg::ext::Console::Coord     COORD_TITLE      { 0, 1 };

    //!< Coordinates to output a long separator line below the title
    static constexpr areg::ext::Console::Coord     COORD_SEP1       { 0, 2 };
    //!< Coordinates to output data rate information of large data client.
    static constexpr areg::ext::Console::Coord     COORD_DATA_RATE  { 0, 4 };
    //!< Coordinates to output the application-level count of received image blocks (always shown).
    static constexpr areg::ext::Console::Coord     COORD_RECV_COUNT { 0, 5 };
    //!< Coordinates to output data rate information of large data client.
    static constexpr areg::ext::Console::Coord     COORD_DATA_STAT  { 0, 6 };
    //!< Coordinates to output per-second miss-type breakdown.
    static constexpr areg::ext::Console::Coord     COORD_MISS_DETAIL{ 0, 7 };
    static constexpr areg::ext::Console::Coord     COORD_SEP2       { 0, 8 };
    //!< Coordinates to output the recording state.
    static constexpr areg::ext::Console::Coord     COORD_RECORD     { 0, 9 };
    //!< Coordinates to input the commands.
    static constexpr areg::ext::Console::Coord     COORD_INPUT      { 0, 11 };
    //!< Coordinates to output messages and help.
    static constexpr areg::ext::Console::Coord     COORD_INFO       { 0, 13 };
    //!< Number of rows reserved for messages and help.
    static constexpr int16_t                       INFO_LINES       { 8 };

    //!< Timer name.
    static constexpr std::string_view   TIMER_NAME      { "DataRateTimer" };
    //!< Name of the timer that ends a run without the console when the service does not appear.
    static constexpr std::string_view   TIMER_CONNECT   { "ConnectTimer" };
    //!< Milliseconds a run without the console waits for the service.
    static constexpr uint32_t           CONNECT_TIMEOUT_MS  { 30'000u };
    //!< The name of the console input thread.
    static constexpr std::string_view   THREAD_INPUT    { "ClientInputThread" };

    //!< Message to output as application title / headline
    static constexpr std::string_view   MSG_APP_TITLE       { " Application to test data rate, Service Consumer part..." };
    //!< Long separator drawn below the title
    static constexpr std::string_view   MSG_SEPARATOR       { " --------------------------------------------------------------------------------------------" };
    //!< The message to output network communication rate.
    static constexpr std::string_view   MSG_NET_RATE_SENT   { " Network receive rate ..: data      [ %8.2f ] %s / sec, message [ %u ] blocks/sec." };
    //!< The message to output the application-level received-block count (proves the broadcast callback fires).
    static constexpr std::string_view   MSG_RECV_COUNT      { " Image blocks received .: total     [ %10u ] blocks, [ %u ] blocks/sec." };
    //!< The message to output frame-assembly statistics (cumulative totals).
    static constexpr std::string_view   MSG_STATS_RATE      { " Frame stats on receive : complete  [ %u ], incomplete [ %u ]." };
    //!< Per-second sequencing-error breakdown; values reset each timer tick.
    static constexpr std::string_view   MSG_MISS_DETAIL     { " Sequencing errors /sec : seqErr=%-7u lineErr=%-7u" };
    //!< The recording state when it is off.
    static constexpr std::string_view   MSG_RECORD_OFF      { " Recording to file .....: off" };
    //!< The recording state when it is on.
    static constexpr std::string_view   MSG_RECORD_ON       { " Recording to file .....: %s, rows per second %s, test [ %u ] %s" };
    //!< The recording state when a file could not be opened.
    static constexpr std::string_view   MSG_RECORD_FAIL     { " Recording to file .....: off, could not open %s" };
    //!< The prompt of the command input.
    static constexpr std::string_view   MSG_INPUT           { " Type '-f' to record, '-f=off' to stop, '-r' for a row per second, '-q' to quit, '-h' for help: " };

    /**
     * \brief   Per-channel frame-assembly state. Fixed-size: zero heap allocation in the
     *          hot path. Uses only block metadata -- no pixel data accessed.
     *
     *          A frame is a contiguous run of blocks covering posY 0 .. height (by imgHeight),
     *          all carrying the same frameSeqId; frameSeqId increases by one for the next frame.
     **/
    struct FrameStats
    {
        uint32_t    height  { 0u };     //!< Expected total frame height in lines.
        uint32_t    curSeq  { 0u };     //!< frameSeqId of the frame currently being assembled.
        uint32_t    nextY   { 0u };     //!< posY expected for the next block of the current frame.
        bool        started { false };  //!< True once locked onto a clean frame start (posY == 0).
    };

    using Stats = std::vector<FrameStats>;

    /**
     * \brief   Per-second sequencing-error breakdown. Reset on every timer tick so the
     *          console shows a rate (errors/sec) rather than a cumulative total.
     **/
    struct MissStats
    {
        uint32_t seqErrors  { 0u }; //!< frameSeqId not contiguous across frames, or changed mid-frame.
        uint32_t lineErrors { 0u }; //!< Block posY gap / overlap / out-of-order within a frame.

        void clear() noexcept { seqErrors = lineErrors = 0u; }
    };
//////////////////////////////////////////////////////////////////////////
// Constructor / destructor
//////////////////////////////////////////////////////////////////////////
public:
    ServiceClient(const areg::ComponentEntry & entry, areg::ComponentThread & owner);

    /**
     * \brief   Returns the commands passed on the command line, executed when the component starts.
     **/
    [[nodiscard]]
    static inline areg::String & startup_command();

    /**
     * \brief   Returns true when the application runs without the console. Set before the model is loaded.
     **/
    [[nodiscard]]
    static inline bool & headless();

    /**
     * \brief   Returns the exit code of the application: 0 when the run ended normally, 1 for an
     *          invalid command, 2 when the service did not appear, 4 when the files could not be opened.
     **/
    [[nodiscard]]
    static int exit_code() noexcept;

protected:

/************************************************************************/
// Component overrides
/************************************************************************/
    /**
     * \brief	This function is triggered by component thread when it 
     *          requires component to start up. Set listeners and make
     *          initialization in this function call.
     * \param	comThread	The component thread, which triggered startup command
     **/
    void startup_component( areg::ComponentThread & comThread ) final;

    /**
     * \brief   Triggered by the component thread when the component shuts down.
     *          Writes a running recording and stops the console input thread.
     * \param   comThread   The component thread, which triggered shutdown command.
     **/
    void shutdown_component( areg::ComponentThread & comThread ) final;

    /**
     * \brief   Server broadcast.
     *          Called to notify all connected clients that new image data is available.
     *          Overwrite, if need to handle Broadcast call of server object.
     *          This call will be automatically triggered, on every appropriate request call
     * \param   imageBlock  Acquired image block.
     **/
    void broadcast_image_block_acquired( const areg::SharedBuffer & imageBlock ) final;

    /**
     * \brief   Server broadcast.
     *          Called to notify all clients that service is shutting down.
     *          Overwrite, if need to handle Broadcast call of server object.
     *          This call will be automatically triggered, on every appropriate request call
     **/
    void broadcast_service_stopping() final;

    /**
     * \brief   Triggered when the ImageGenSetting attribute is updated. Contains the
     *          attribute value and validation flag. When notification is enabled,
     *          override this method in the derived class.
     *          Attribute ImageGenSetting description:
     *          Image Generator Settings.
     * \param   ImageGenSetting The value of the ImageGenSetting attribute.
     * \param   state           The data validation flag.
     **/
    void on_image_gen_setting_update(const LargeData::ImageGenerator& ImageGenSetting, areg::DataState state) final;

/************************************************************************/
// ProxyListener Overrides
/************************************************************************/
    /**
     * \brief   Triggered when receives service provider connected / disconnected event.
     *          When the service provider is connected, the client objects can set the listeners here.
     *          When the service provider is disconnected, the client object should clean the listeners.
     *          Up from connected status, the clients can subscribe and unsubscribe on updates,
     *          responses and broadcasts, can trigger requests. Before connection, the clients cannot
     *          neither trigger requests, nor receive data update messages.
     * \param   status  The service connection status.
     * \param   proxy   The Service Interface Proxy object, which is notifying service connection.
     * \return  Return true if this service connect notification was relevant to client object.
     **/
    bool service_connected( areg::ServiceConnectionState status, areg::ProxyBase & proxy ) final;

/************************************************************************/
// TimerConsumer interface overrides.
/************************************************************************/

    /**
     * \brief   Triggered when Timer is expired. 
     *          The passed Timer parameter is indicating object, which has been expired.
     *          Overwrite method to receive messages.
     * \param   timer   The timer object that is expired.
     **/
    void process_timer( areg::Timer & timer ) final;

/************************************************************************/
// ThreadConsumer interface overrides.
/************************************************************************/

    /**
     * \brief   Runs the console input thread.
     **/
    void on_run() final;

//////////////////////////////////////////////////////////////////////////
// member variables
//////////////////////////////////////////////////////////////////////////
private:
    areg::Timer mTimer;                  //!< Timer to output message.
    areg::Timer mConnectTimer;           //!< Without the console, ends the run when the service does not appear.
    areg::Thread    mInputThread;        //!< The console input thread.
    CommandConsumer mCommandConsumer;    //!< Receives the commands on the component thread.
    RateRecorder    mRecorder;           //!< Records the receive rates into files.
    std::atomic<bool> mInputStop;        //!< Set to stop the console input thread.
    std::chrono::steady_clock::time_point mWindowBegin; //!< The begin of the current measuring window.
    uint64_t    mReceivedBytes;          //!< Bytes of the image blocks received in the current window.
    uint32_t    mReceivedBlocks;         //!< Cumulative count of image blocks delivered to the broadcast callback.
    uint32_t    mLastReceivedBlocks;     //!< Value of mReceivedBlocks at the previous timer tick (used for per-second delta).
    uint32_t    mCompleteFrames;         //!< Cumulative complete frame count.
    uint32_t    mIncompleteFrames;       //!< Cumulative incomplete frame count.
    uint32_t    mLastIncompleteFrames;   //!< Value of mIncompleteFrames at the previous timer tick (used for per-second delta).
    Stats       mFrameStats;             //!< Per-channel frame tracking.
    MissStats   mMissStats;              //!< Per-second sequencing-error breakdown (reset each timer tick).

//////////////////////////////////////////////////////////////////////////
// hidden methods
//////////////////////////////////////////////////////////////////////////
private:
    inline ServiceClient & self();

    /**
     * \brief   Handles a command on the component thread.
     * \param   data    The command.
     **/
    void _on_command(const ClientCommand & data);

    /**
     * \brief   Reads the commands typed in the console and sends them to the component thread.
     **/
    void _run_input_thread();

    /**
     * \brief   Returns the counters of the current measuring window and starts a new window.
     **/
    [[nodiscard]]
    RateRecorder::Tick _take_tick();

    /**
     * \brief   Outputs the recording state.
     **/
    void _print_recording() const;

    /**
     * \brief   Outputs a message in the message area.
     * \param   text    The message.
     **/
    void _print_message(const areg::String & text) const;

    /**
     * \brief   Outputs the help of the commands in the message area.
     **/
    void _print_help() const;

    /**
     * \brief   Clears the message area.
     **/
    void _clear_info() const;

    /**
     * \brief   Parses a line of commands.
     * \param   line    The commands, separated by spaces.
     * \return  Returns the parsed commands, with CmdError set if one of them is unknown.
     **/
    [[nodiscard]]
    static ClientCommand _parse_command(const areg::String & line);

//////////////////////////////////////////////////////////////////////////
// forbidden calls
//////////////////////////////////////////////////////////////////////////
private:
    ServiceClient() = delete;
    AREG_NOCOPY_NOMOVE( ServiceClient );
};

inline ServiceClient & ServiceClient::self()
{
    return (*this);
}

inline areg::String & ServiceClient::startup_command()
{
    static areg::String _command;
    return _command;
}

inline bool & ServiceClient::headless()
{
    static bool _headless{ false };
    return _headless;
}
