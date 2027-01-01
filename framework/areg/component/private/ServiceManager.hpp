#ifndef AREG_COMPONENT_PRIVATE_SERVICEMANAGER_HPP
#define AREG_COMPONENT_PRIVATE_SERVICEMANAGER_HPP
/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2027 Aregtech (Artak Avetyan)
 * \file        areg/component/private/ServiceManager.hpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit 
 * \author      Artak Avetyan
 * \brief       Areg Platform, Service Manager declaration.
 *
 ************************************************************************/

/************************************************************************
 * Includes
 ************************************************************************/
#include "areg/base/areg_global.h"

#include "areg/component/DispatcherThread.hpp"
#include "areg/component/private/ServiceManagerEvents.hpp"
#include "areg/ipc/ConnectionConsumer.hpp"
#include "areg/ipc/RegistrationConsumer.hpp"

#include "areg/base/SyncPrimitives.hpp"
#include "areg/component/private/ServiceManagerEventProcessor.hpp"
#include "areg/component/private/SystemController.hpp"
#include "areg/ipc/private/RouterClient.hpp"

#include <atomic>
#include <memory>
#include <optional>

namespace areg {

/************************************************************************
 * Dependencies
 ************************************************************************/
class StubAddress;
class ProxyAddress;
class ProxyBase;
class ServiceRequestEvent;
class ServiceResponseEvent;
class MessageEnvelope;
class Channel;

//////////////////////////////////////////////////////////////////////////
// ServiceManager class declaration
//////////////////////////////////////////////////////////////////////////
/**
 * \brief   Singleton service manager module responsible for service registration, discovery, and
 *          client-server lifecycle management. Automatically registers all system proxies and
 *          servers, generates service availability events, manages connections, and coordinates the
 *          timer service.
 **/
class ServiceManager final  : private   DispatcherThread
                            , private   ServiceManagerEventConsumer
                            , private   ConnectionConsumer
                            , private   RegistrationConsumer
                            , private   RouterClientOwner
{
    friend class Application;
    friend class ServiceManagerEventProcessor;
    friend class SystemController;
//////////////////////////////////////////////////////////////////////////
// Declare Runtime
//////////////////////////////////////////////////////////////////////////
    AREG_DECLARE_RUNTIME(ServiceManager)

//////////////////////////////////////////////////////////////////////////
// Static public methods to access globally
//////////////////////////////////////////////////////////////////////////
public:

/************************************************************************/
// Service Manager Server and Client registration functions
/************************************************************************/

    /**
     * \brief   Registers a Stub server at Service Manager and notifies all proxy clients
     *          of service availability.
     *
     * \param   whichServer     The address of Stub Server object requesting registration.
     * \return  Returns true if the request is posted.
     **/
    static bool request_register_provider( const StubAddress & whichServer );

    /**
     * \brief   Unregisters a Stub server from Service Manager and notifies all proxy clients
     *          of service unavailability.
     *
     * \param   whichServer     The address of Stub Server object requesting unregistration.
     * \param   reason          The reason for service unregistration.
     * \return  Returns true if the request is posted.
     **/
    static bool request_unregister_provider( const StubAddress & whichServer, const areg::DisconnectReason reason );

    /**
     * \brief   Registers a Proxy client at Service Manager and notifies it of available Stub services.
     *
     * \param   whichClient     The address of Proxy client object requesting registration.
     * \return  Returns true if the request is posted.
     **/
    static bool request_register_consumer( const ProxyAddress & whichClient );

    /**
     * \brief   Keeps the register of a consumer whose request could not be posted, and asks the service
     *          manager to apply it in order with the deferred unregisters. A full table ends the process.
     *
     * \param   proxy   The proxy of the consumer.
     **/
    static void defer_register_consumer( const std::shared_ptr<ProxyBase> & proxy );

    /**
     * \brief   Marks the start of the calling component thread as failed.
     **/
    static void report_startup_failure() noexcept;

    /**
     * \brief   Returns true if the start of the calling thread was marked as failed, and clears the mark.
     **/
    static bool take_startup_failure() noexcept;

    /**
     * \brief   Unregisters a Proxy client from Service Manager and notifies the Stub server.
     *
     * \param   whichClient     The address of Proxy client object requesting unregistration.
     * \param   reason          The reason for client unregistration.
     * \return  Returns true if the request is posted.
     **/
    static bool request_unregister_consumer( const ProxyAddress & whichClient, const areg::DisconnectReason reason );

/************************************************************************/
// Lifecycle of the models and of the component threads
/************************************************************************/

    /**
     * \brief   Asks the system controller to load the model, or all models if the name is empty,
     *          and waits for the result. Called from a thread of the model or from the service
     *          manager thread, the request is posted and not waited for.
     * \param   modelName       The name of the model.
     * \param   waitComponents  If true, waits until the components started; otherwise until the threads started.
     * \return  True if the model is loaded, or the request was posted without waiting.
     **/
    static bool request_load_model( const String & modelName, bool waitComponents );

    /**
     * \brief   Asks the system controller to unload the model, or all models if the name is empty.
     * \param   modelName       The name of the model.
     * \param   waitComplete    If true, waits until the model is unloaded. Called from a thread
     *                          of the model or from the service manager thread, it never waits.
     * \return  True if the request was taken and, when waited for, completed.
     **/
    static bool request_unload_model( const String & modelName, bool waitComplete );

    /**
     * \brief   Builds the running or the stopped report of the component thread.
     * \param   running     True for the running report, false for the stopped report.
     * \param   whichThread The component thread.
     * \param   report      Receives the report.
     * \return  True if the report is built.
     **/
    static bool build_thread_report( bool running, const ComponentThread & whichThread, Event & report );

    /**
     * \brief   Posts a report built by build_thread_report() and empties it.
     **/
    static bool post_thread_report( Event & report );

    /**
     * \brief   Reports that the watchdog of a component thread or of one of its workers expired.
     * \param   instance    The address of the component thread object.
     * \param   isWorker    True if a worker of the thread took too long, false if the thread did.
     **/
    static bool report_watchdog_expired( uint64_t instance, bool isWorker );

    /**
     * \brief   Reports that the lifecycle deadline guard expired. Returns false if the report is not posted.
     **/
    static bool report_deadline_expired();

    /**
     * \brief   Returns the state of the component thread of the name.
     **/
    [[nodiscard]]
    static areg::ThreadState thread_state( const String & threadName );

    /**
     * \brief   Asks the system controller to set the user state and to announce it to every
     *          component thread. Without a running service manager the value is only stored.
     * \return  True if the value is stored or the request is posted.
     **/
    static bool request_user_state( uint32_t userState );

    /**
     * \brief   Returns true if Service Manager is running and ready to process events.
     **/
    [[nodiscard]]
    static bool is_manager_started();

    /**
     * \brief   Queries the amount of sent data in bytes and sent messages since the last call, and resets counters.
     *
     * \param[out] sizeSent     On output, contains the size of data in bytes sent since the last call.
     * \param[out] msgSent      On output, contains the size of messages sent since the last call.
     * \note    Accumulate calls to measure total data. Call each second to measure data rate.
     **/
    static void query_data_sent(uint64_t& sizeSent, uint32_t& msgSent) noexcept;

    /**
     * \brief   Queries the amount of received data in bytes and received messages since the last call, and resets counters.
     *
     * \param[out] sizeRecv     On output, contains the size of data in bytes received since the last call.
     * \param[out] msgRecv      On output, contains the size of messages received since the last call.
     * \note    Accumulate calls to measure total data. Call each second to measure data rate.
     **/
    static void query_data_received(uint64_t& sizeRecv, uint32_t& msgRecv) noexcept;

    /**
     * \brief   Enables or disables data and message rate verbosity.
     **/
    static void enable_data_rate(bool enable) noexcept;

    /**
     * \brief   Sends a pre-serialized MessageEnvelope directly to the IPC send thread,
     *          bypassing all event dispatch and serialization overhead.
     *          The caller is responsible for ensuring the message was built while the
     *          connection was valid and the target cookie is still active.
     *
     * \param   msg     The pre-built message to send.
     * \return  Returns true if the message was accepted by the send thread.
     **/
    static bool send_raw_message(const MessageEnvelope& msg) noexcept;

    /**
     * \brief   Returns the active IPC connection channel used to route messages
     *          to the message router.  Valid only after the connection handshake
     *          completes; check is_manager_started() before using.
     *
     * \return  Const reference to the current Channel object.
     **/
    static const Channel& connection_channel() noexcept;

#if AREG_LOGGING
    /**
     * \brief   Returns the cookie of the router connection. The providers of other processes see the
     *          consumers of this process with this cookie. Returns areg::COOKIE_LOCAL or an invalid
     *          cookie if not connected.
     **/
    [[nodiscard]]
    static ITEM_ID connection_cookie() noexcept;
#endif  // AREG_LOGGING

private:
//////////////////////////////////////////////////////////////////////////
// Constructor / Destructor
//////////////////////////////////////////////////////////////////////////

    ServiceManager();

    ~ServiceManager() override = default;   // GCOVR_EXCL_LINE: never deleted

//////////////////////////////////////////////////////////////////////////
// Private static methods
//////////////////////////////////////////////////////////////////////////

    /**
     * \brief   Returns the singleton ServiceManager instance.
     **/
    [[nodiscard]]
    static ServiceManager & instance() noexcept;

/************************************************************************/
// Service Manager start / stop functions
/************************************************************************/

    /**
     * \brief   Starts the Service Manager thread if not already running.
     *
     * \return  Returns true if Service Manager started or was already running and is ready to
     *          receive events.
     **/
    static bool _start_service_manager();

    /**
     * \brief   Stops Service Manager thread and optionally waits for completion.
     *
     * \param   waitComplete    If true, waits for Service Manager to complete jobs and exit.
     *                          Otherwise, triggers stop and returns immediately.
     **/
    static void _stop_service_manager( bool waitComplete);

    /**
     * \brief   Blocks the calling thread until Service Manager thread completes and exits.
     **/
    static void _wait_service_manager();

/************************************************************************/
// Message router client start / stop functions
/************************************************************************/

    /**
     * \brief   Starts the routing service client connection.
     *
     * \return  Returns true if routing service client started successfully.
     **/
    static bool _routing_service_start(uint32_t connectTypes);

    /**
     * \brief   Stops the routing service client.
     **/
    static void _routing_service_stop();

    /**
     * \brief   Returns true if routing service client is started and ready to operate.
     **/
    [[nodiscard]]
    static bool _is_routing_started() noexcept;

    /**
     * \brief   Returns true if routing service client is started but not yet ready to operate.
     **/
    [[nodiscard]]
    static bool _is_routing_pending() noexcept;

    /**
     * \brief   Returns true while a stop of the router connection is requested and not finished.
     **/
    [[nodiscard]]
    static bool _is_routing_stopping() noexcept;


    /**
     * \brief   Posts a lifecycle event to the service manager thread.
     **/
    static bool _post_lifecycle_event( const ServiceManagerEventData & data );

    //!< Posts a load or unload request of the model and waits for its completion; false if it is not posted.
    static bool _post_request( bool load, uint32_t modelId, bool waitComponents );

//////////////////////////////////////////////////////////////////////////
// Overrides
//////////////////////////////////////////////////////////////////////////

/************************************************************************/
// ServiceManagerEventConsumer overrides
/************************************************************************/

    /**
     * \brief   Processes a dispatched service manager event.
     *
     * \param   data    The event data object. Must have default constructor and assignment operator.
     **/
    void process_event( const ServiceManagerEventData & data ) final;

/************************************************************************/
// EventRouter Interface overrides.
/************************************************************************/

    /**
     * \brief   Posts an event for delivery to its target thread or process.
     *
     * \param   eventElem       The event to post.
     * \return  Returns true if the event was delivered to its target successfully; false otherwise.
     **/
    bool post_event( Event & eventElem ) final;

    /**
     * \brief   Enables or disables event dispatching for receiver threads.
     *
     * \param   is_ready    True to enable event dispatching; false to disable.
     **/
    void ready_for_events( bool is_ready ) final;

/************************************************************************/
// ConnectionConsumer overrides
/************************************************************************/

    /**
     * \brief   Called when a remote service connection channel is established.
     *
     * \param   channel     The established communication channel.
     **/
    void on_service_channel_connected( const Channel & channel ) final;

    /**
     * \brief   Called when a remote service connection channel is disconnected.
     *
     * \param   channel     The disconnected communication channel.
     **/
    void on_service_channel_disconnected( const Channel & channel ) final;

    /**
     * \brief   Called when a remote service connection is lost unexpectedly (not explicitly stopped).
     *
     * \param   channel     The lost communication channel.
     **/
    void on_service_channel_lost( const Channel & channel ) final;

/************************************************************************/
// RegistrationConsumer overrides
/************************************************************************/

    /**
     * \brief   Called when a remote service provider is registered in the system.
     *
     * \param   stub    The address of the registered remote service provider.
     **/
    void on_provider_registered( const StubAddress & stub ) final;

    /**
     * \brief   Called when a remote service consumer is registered in the system.
     *
     * \param   proxy       The address of the registered remote service consumer.
     **/
    void on_consumer_registered( const ProxyAddress & proxy ) final;

    /**
     * \brief   Called when a remote service provider is unregistered from the system.
     *
     * \param   stub        The address of the unregistered remote service provider.
     * \param   reason      The reason for unregistration.
     * \param   cookie      The cookie of the initiating source; ignored if areg::COOKIE_ANY.
     **/
    void on_provider_unregistered( const StubAddress & stub, areg::DisconnectReason reason, const ITEM_ID & cookie /*= areg::COOKIE_ANY*/ ) final;

    /**
     * \brief   Called when a remote service consumer is unregistered from the system.
     *
     * \param   proxy       The address of the unregistered remote service consumer.
     * \param   reason      The reason for unregistration.
     * \param   cookie      The cookie of the initiating source; ignored if areg::COOKIE_ANY.
     **/
    void on_consumer_unregistered( const ProxyAddress & proxy, areg::DisconnectReason reason, const ITEM_ID & cookie /*= areg::COOKIE_ANY*/ ) final;

/************************************************************************/
// RouterClientOwner overrides
/************************************************************************/

    /**
     * \brief   Posts the stop report of the router client thread to the service manager thread.
     **/
    void on_router_client_stopped() noexcept final;

//////////////////////////////////////////////////////////////////////////
// Operations and attributes
//////////////////////////////////////////////////////////////////////////

    /**
     * \brief   Returns the remote service connection handler instance.
     **/
    [[nodiscard]]
    inline ConnectionProvider& service_connection_provider() noexcept;

    /**
     * \brief   Returns the remote service registration handler instance.
     **/
    [[nodiscard]]
    inline RegistrationProvider& service_register_provider() noexcept;

    /**
     * \brief   Starts the Service Manager thread and automatically starts the Timer Server.
     *
     * \return  Returns true if Service Manager thread started and is ready to receive events.
     **/
    bool _start_manager_thread();

    /**
     * \brief   Stops the Service Manager thread, Timer Server, and all pending services, optionally
     *          waiting for completion.
     *
     * \param   waitComplete    If true, waits for Service Manager to complete jobs. Otherwise,
     *                          triggers stop and returns immediately.
     **/
    void _stop_manager_thread( bool waitComplete);

    /**
     * \brief   Blocks the calling thread until Service Manager thread completes and exits. A thread
     *          that does not exit within areg::LIFECYCLE_TIMEOUT_DEFAULT ends the process with
     *          areg::LIFECYCLE_FAILURE_EXIT_CODE.
     **/
    void _wait_manager_thread();

    /**
     * \brief   Returns a reference to this ServiceManager instance.
     **/
    [[nodiscard]]
    inline ServiceManager & self() noexcept;

    /**
     * \brief   Handles a connection command of the router client without waiting for its thread.
     *          A start that arrives while the client stops runs after its stop report.
     *
     * \param   data    The event data of the command.
     * \return  Returns true if the command was handled here; false to pass it to the event processor.
     **/
    bool _process_router_command( const ServiceManagerEventData & data );

    /**
     * \brief   Keeps an unregister whose event could not be built and asks the service manager to apply it.
     * \param   number      The number of the address.
     * \param   cookie      The cookie of the address.
     * \param   reason      The reason of the unregister.
     * \param   provider    True for a provider, false for a consumer.
     **/
    void _defer_unregister( uint32_t number, const ITEM_ID & cookie, areg::DisconnectReason reason, bool provider ) noexcept;

    /**
     * \brief   Posts a router connection report to the service manager. A report that cannot be
     *          allocated ends the process: the machine is out of memory.
     * \param   data    The data of the report.
     **/
    void _post_connection_report( ServiceManagerEventData && data );

    /**
     * \brief   Applies the records kept by _defer_unregister() and defer_register_consumer() in their
     *          order. Runs in the service manager thread.
     **/
    void _process_reconcile();

//////////////////////////////////////////////////////////////////////////
// Internal types and constants
//////////////////////////////////////////////////////////////////////////

    /**
     * \brief   An unregister, or a register of a consumer, whose event could not be built.
     **/
    struct PendingRecord
    {
        uint32_t                    mNumber;    //!< The number of the address.
        ITEM_ID                     mCookie;    //!< The cookie of the address.
        areg::DisconnectReason      mReason;    //!< The reason of the unregister.
        bool                        mProvider;  //!< True for a provider, false for a consumer.
        bool                        mRegister;  //!< True for a register of the consumer mProxy.
        std::weak_ptr<ProxyBase>    mProxy;     //!< The proxy of a register.
    };

    //!< The number of records the pending table holds.
    static constexpr uint32_t   PENDING_CAPACITY{ 64u };

    /**
     * \brief   Adds a record to the pending table and asks the service manager to apply it.
     * \param   record  The record to add.
     * \return  Returns true if the record is added; false if the table is full.
     **/
    bool _defer_record( PendingRecord && record ) noexcept;


//////////////////////////////////////////////////////////////////////////
// Member variables
//////////////////////////////////////////////////////////////////////////
private:
    ServiceManagerEventProcessor    mEventProcessor;
    /**
     * \brief   The owner of the models and of the component threads.
     **/
    SystemController                mController;
    /**
     * \brief   The connection service.
     **/
    RouterClient                    mServiceClient;
#if defined(_MSC_VER)
    #pragma warning(push)
    #pragma warning(disable: 4251)
#endif  // _MSC_VER
    /**
     * \brief   True from the stop request of the router client until its stop report.
     **/
    std::atomic_bool                mRouterStopping;
    /**
     * \brief   The number of router stop requests posted and not yet handled.
     **/
    std::atomic_uint32_t            mStopRequests;
    /**
     * \brief   A start of the router client requested while it stops.
     **/
    std::optional<ServiceManagerEventData>  mDeferredStart;
    /**
     * \brief   True while a reconcile event is queued.
     **/
    std::atomic_bool                mReconcilePosted;
#if defined(_MSC_VER)
    #pragma warning(pop)
#endif  // _MSC_VER
    /**
     * \brief   True if the service manager exits once the router client reported its stop.
     **/
    bool                            mExitAfterRouter;
    /**
     * \brief   The shutdown request of the service manager, built when it starts.
     **/
    Event                           mShutdownEvent;
    /**
     * \brief   The stop report of the router client, built when the service manager starts.
     **/
    Event                           mClientStoppedEvent;
    /**
     * \brief   The stop request of the router connection, built when the service manager starts.
     **/
    Event                           mStopConnectionEvent;
    /**
     * \brief   The reconcile request, built when the service manager starts.
     **/
    Event                           mReconcileEvent;
    /**
     * \brief   The unregisters and registers whose events could not be built, in their order.
     **/
    PendingRecord                   mPending[PENDING_CAPACITY];
    /**
     * \brief   The number of records in mPending.
     **/
    uint32_t                        mPendingCount;
    /**
     * \brief   True if an unregister did not fit in mPending.
     **/
    bool                            mPendingOverflow;
    /**
     * \brief   Guards mPending, mPendingCount and mPendingOverflow.
     **/
    PlainSpinLock                   mPendingLock;
    /**
     * \brief   Synchronization object, for multi-threading access.
     **/
    mutable ResourceLock            mLock;

//////////////////////////////////////////////////////////////////////////
// Forbidden method calls
//////////////////////////////////////////////////////////////////////////
private:
    AREG_NOCOPY_NOMOVE( ServiceManager );
};

//////////////////////////////////////////////////////////////////////////
// ServiceManager class inline functions implementation
//////////////////////////////////////////////////////////////////////////

inline ConnectionProvider& ServiceManager::service_connection_provider() noexcept
{
    return static_cast<ConnectionProvider&>(mServiceClient);
}

inline RegistrationProvider& ServiceManager::service_register_provider() noexcept
{
    return static_cast<RegistrationProvider&>(mServiceClient);
}

inline ServiceManager & ServiceManager::self() noexcept
{
    return (*this);
}

} // namespace areg
#endif  // AREG_COMPONENT_PRIVATE_SERVICEMANAGER_HPP
