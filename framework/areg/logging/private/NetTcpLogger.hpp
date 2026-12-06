#ifndef AREG_LOGGING_PRIVATE_NETTCPLOGGER_HPP
#define AREG_LOGGING_PRIVATE_NETTCPLOGGER_HPP
/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        areg/logging/private/NetTcpLogger.hpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit 
 * \author      Artak Avetyan
 * \brief       Areg Platform, TCP/IP logging object to log message into the
 *              remote object.
 ************************************************************************/

/************************************************************************
 * Include files.
 ************************************************************************/
#include "areg/base/areg_global.h"
#include "areg/logging/private/LoggerBase.hpp"
#include "areg/ipc/ServiceClientConnectionBase.hpp"
#include "areg/ipc/ConnectionConsumer.hpp"
#include "areg/ipc/RemoteMessageHandler.hpp"

#include "areg/base/IOStream.hpp"
#include "areg/base/RingStack.hpp"
#include "areg/base/Thread.hpp"
#include "areg/base/String.hpp"
#include "areg/base/SyncPrimitives.hpp"
#include "areg/ipc/ClientConnection.hpp"

#include <string_view>
#if AREG_LOGGING

/************************************************************************
 * Dependencies
 ************************************************************************/
namespace areg {

    class DispatcherThread;
    class LogConfiguration;
    class ScopeController;
    class SharedBuffer;
} // namespace areg

namespace areg {

//////////////////////////////////////////////////////////////////////////
// NetTcpLogger class declaration
//////////////////////////////////////////////////////////////////////////
/**
 * \brief   Network TCP/IP logging object to log messages to remote device.
 *          The object uses TCP/IP connection to the remote log collector service
 *          and forwards log messages to the remote service.
 **/
class NetTcpLogger final    : public    LoggerBase
                            , public    ServiceClientConnectionBase
                            , private   ConnectionConsumer
                            , private   RemoteMessageHandler
{
//////////////////////////////////////////////////////////////////////////
// Internal types and constants.
//////////////////////////////////////////////////////////////////////////
private:
    //!< The ring buffer of logging message to queue if logging service is not available.
    using PendingQueue = RingStack<MessageEnvelope>;

    //!< The state of the network logger, held as bits of a single atomic word.
    //!< Neither enabled nor paused.
    static constexpr uint32_t           FLAG_NONE       { 0u };
    //!< The TCP/IP network logging is enabled.
    static constexpr uint32_t           FLAG_ENABLED    { 1u };
    //!< The source drops the logs it produces instead of sending them.
    static constexpr uint32_t           FLAG_PAUSED     { 2u };
    //!< The bits that decide whether a produced log is sent.
    static constexpr uint32_t           FLAGS_STATE_MASK{ FLAG_ENABLED | FLAG_PAUSED };
    //!< The value of the masked bits when the source sends its logs.
    static constexpr uint32_t           FLAGS_SENDING   { FLAG_ENABLED };

    //!< A prefix to add in front of thread and timer names.
    static constexpr std::string_view   PREFIX_THREAD{ "logger_" };

//////////////////////////////////////////////////////////////////////////
// Constructor / Destructor
//////////////////////////////////////////////////////////////////////////
public:
    /**
     * \brief   Initializes the network logging client object to forward logs to the log collector service.
     *
     * \param   logConfig           The log configuration object, which contains information about log state.
     * \param   scopeController     The scope controller object, which contains and controls the scopes in application.
     * \param   dispatchThread      The dispatcher thread to dispatch events and messages.
     **/
    NetTcpLogger(LogConfiguration & logConfig, ScopeController & scopeController, DispatcherThread & dispatchThread);

    ~NetTcpLogger() override = default;   // GCOVR_EXCL_LINE: never deleted

//////////////////////////////////////////////////////////////////////////
// Override operations and attribute
//////////////////////////////////////////////////////////////////////////
public:

/************************************************************************/
// LoggerBase overrides
/************************************************************************/

    /**
     * \brief   Initializes and opens the logger. If this method returns true, the log manager will
     *          start forwarding messages for logging. If it returns false, the log manager assumes
     *          the logger is not initialized and will not send messages for logging. The logger
     *          must be opened before any messages can be logged.
     *
     * \return  Returns true if the logger was successfully initialized and opened.
     **/
    bool open_logger() final;

    /**
     * \brief   Closes the logger and stops logging.
     **/
    void close_logger() final;

    /**
     * \brief   Forwards a pre-built event envelope to the log collector without re-constructing it.
     *
     * \param   msg     Pre-built event envelope; must have is_valid() == true.
     **/
    void forward_message(areg::MessageEnvelope&& msg);

    /**
     * \brief   Returns true if logger is initialized (opened).
     **/
    [[nodiscard]]
    bool is_logger_opened() const noexcept final;

    /**
     * \brief   Returns true if the source is paused, so that the produced log messages are
     *          dropped instead of being sent to the log collector.
     **/
    [[nodiscard]]
    inline bool is_paused() const noexcept;

    /**
     * \brief   Returns true if the logger is opened for remote logging, so that messages are
     *          finalized as remote messages.
     **/
    [[nodiscard]]
    inline bool is_remote_enabled() const noexcept;

    /**
     * \brief   Sets or clears the paused state and keeps the other states untouched.
     *
     * \param   paused  If true, the produced log messages are dropped instead of being sent.
     **/
    inline void set_paused(bool paused) noexcept;

//////////////////////////////////////////////////////////////////////////
// Overrides
//////////////////////////////////////////////////////////////////////////
private:

/************************************************************************/
// ConnectionConsumer overrides
/************************************************************************/

    /**
     * \brief   Triggered when remote service connection and communication channel is established.
     *
     * \param   channel     The connection and communication channel of remote service.
     **/
    void on_service_channel_connected(const Channel& channel) final;

    /**
     * \brief   Triggered when disconnected remote service connection and communication channel.
     *
     * \param   channel     The connection and communication channel of remote service.
     **/
    void on_service_channel_disconnected(const Channel& channel) final;

    /**
     * \brief   Triggered when remote service connection and communication channel is lost.
     *          The connection is considered lost if it not possible to read or receive data, and it was
     *          not stopped by API call.
     *
     * \param   channel     The connection and communication channel of remote service.
     **/
    void on_service_channel_lost(const Channel& channel) final;

/************************************************************************/
// RemoteMessageHandler interface overrides
/************************************************************************/

    /**
     * \brief   Triggered when failed to send message.
     *
     * \param   msgFailed       The message, which failed to send.
     * \param   whichTarget     The target socket to send message.
     **/
    void failed_send_message( const MessageEnvelope & msgFailed, Socket & whichTarget ) final;

    /**
     * \brief   Triggered when failed to receive message.
     *
     * \param   whichSource     Indicates the failed source socket to receive message.
     **/
    void failed_receive_message( Socket & whichSource ) final;

    /**
     * \brief   Triggered when failed to process message, i.e. the target for message processing was
     *          not found. In case of request message processing, the source should receive error notification.
     *
     * \param   msgUnprocessed      Unprocessed message data.
     **/
    void failed_process_message( const MessageEnvelope & msgUnprocessed ) final;

    /**
     * \brief   Triggered when need to process received message.
     *
     * \param   msgReceived     Received message to process.
     * \param   whichSource     The source socket, which received message.
     **/
    void process_received_message( MessageEnvelope & msgReceived, Socket & whichSource ) final;

//////////////////////////////////////////////////////////////////////////
// Hidden methods
//////////////////////////////////////////////////////////////////////////
private:
/************************************************************************/
// Internal methods
/************************************************************************/

    //!< Wrapper of 'this' pointer.
    inline NetTcpLogger& self();

    //!< Returns true if the network logging is enabled.
    inline bool is_enabled() const noexcept;

    //!< Returns true if the network logging is enabled and the source is not paused.
    inline bool is_sending() const noexcept;

    //!< Returns the cookie the router gave the connection, or COOKIE_UNKNOWN if it is not connected.
    inline ITEM_ID connected_cookie() const noexcept;

    /**
     * \brief   Sends the state of the log source to the observers if it differs from the given one.
     *
     * \param   previous    The state the source was in before the operation.
     * \param   byObserver  The ID of the observer that triggered the operation.
     **/
    void notify_source_state(areg::LogSourceState previous, const ITEM_ID & byObserver);

    /**
     * \brief   Queues a log message in the ring stack and counts the oldest one it overwrites.
     *          A message that cannot be queued, because the ring stack has no capacity, is counted as lost.
     *          Safe to call from any thread.
     *
     * \param   msg     The log message to queue.
     **/
    void queue_pending(areg::MessageEnvelope && msg);

    /**
     * \brief   Takes the oldest queued log message out of the ring stack. Safe to call from any thread.
     *
     * \param[out]   msg     On output, the oldest queued log message.
     * \return  Returns true if a message was taken, false if the ring stack is empty.
     **/
    bool pop_pending(areg::MessageEnvelope & msg);

    /**
     * \brief   Returns the number of log messages queued in the ring stack. Safe to call from any thread.
     **/
    [[nodiscard]]
    uint32_t pending_count() const;

    /**
     * \brief   Frees the ring stack and resets the count of lost log messages. Safe to call from any thread.
     **/
    void release_pending();

    /**
     * \brief   Returns the count of lost log messages and resets it. Safe to call from any thread.
     **/
    uint64_t take_dropped();

    /**
     * \brief   Sends one log row with the number of log messages lost before the connection, and resets the count.
     *
     * \param   cookie  The cookie of the connection.
     **/
    void send_dropped_notice(const ITEM_ID & cookie);

//////////////////////////////////////////////////////////////////////////
// Member variables
//////////////////////////////////////////////////////////////////////////
private:
    //!< The instance of scope controller
    ScopeController &   mScopeController;
    //!< The state of the network logger, held as NetTcpLogger::FLAG_* bits.
    std::atomic<uint32_t> mFlags;
    //!< Guards the ring stack and the count of lost log messages.
    mutable ResourceLock mRingLock;
    //!< The ring stack to queue log messages while not connected or after a failed send.
    PendingQueue        mRingStack;
    //!< The log messages lost while not connected: overwritten in the ring stack or not queued.
    uint64_t            mRingDropped;

//////////////////////////////////////////////////////////////////////////
// Forbidden calls.
//////////////////////////////////////////////////////////////////////////
private:
    NetTcpLogger() = delete;
    AREG_NOCOPY_NOMOVE(NetTcpLogger);
};

//////////////////////////////////////////////////////////////////////////
// NetTcpLogger inline methods.
//////////////////////////////////////////////////////////////////////////

inline NetTcpLogger& NetTcpLogger::self()
{
    return (*this);
}

inline bool NetTcpLogger::is_enabled() const noexcept
{
    return (mFlags.load(std::memory_order_acquire) & NetTcpLogger::FLAG_ENABLED) != 0u;
}

inline bool NetTcpLogger::is_remote_enabled() const noexcept
{
    return is_enabled();
}

inline bool NetTcpLogger::is_paused() const noexcept
{
    return (mFlags.load(std::memory_order_acquire) & NetTcpLogger::FLAG_PAUSED) != 0u;
}

inline bool NetTcpLogger::is_sending() const noexcept
{
    // The acquire pairs with the release store in open_logger(), which publishes the ring stack.
    return (mFlags.load(std::memory_order_acquire) & NetTcpLogger::FLAGS_STATE_MASK) == NetTcpLogger::FLAGS_SENDING;
}

inline ITEM_ID NetTcpLogger::connected_cookie() const noexcept
{
    // The state is read first: its acquire makes the cookie of the same connection visible.
    if (!is_connected_state())
        return areg::COOKIE_UNKNOWN;

    const ITEM_ID cookie{ connection_cookie() };
    return (cookie >= areg::COOKIE_REMOTE_SERVICE ? cookie : areg::COOKIE_UNKNOWN);
}

inline void NetTcpLogger::set_paused(bool paused) noexcept
{
    if (paused)
    {
        mFlags.fetch_or(NetTcpLogger::FLAG_PAUSED, std::memory_order_acq_rel);
    }
    else
    {
        mFlags.fetch_and(~NetTcpLogger::FLAG_PAUSED, std::memory_order_acq_rel);
    }
}

} // namespace areg

#endif  // AREG_LOGGING
#endif  // AREG_LOGGING_PRIVATE_NETTCPLOGGER_HPP
