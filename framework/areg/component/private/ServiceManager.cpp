/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2027 Aregtech (Artak Avetyan)
 * \file        areg/component/private/ServiceManager.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit 
 * \author      Artak Avetyan
 * \brief       Areg Platform, Service Manager implementation.
 *
 ************************************************************************/
#include "areg/component/private/ServiceManager.hpp"

#include "areg/base/Process.hpp"
#include "areg/component/ComponentThread.hpp"
#include "areg/component/Model.hpp"
#include "areg/component/private/ServerList.hpp"
#include "areg/component/ProxyBase.hpp"
#include "areg/base/FatalError.hpp"

#include "areg/logging/areg_log.h"
#include "areg/base/private/NeverDestroyed.hpp"

#include <cstdlib>
#include <mutex>
#include <string_view>

namespace
{
    //!< Predefined Service Manager Thread name.
    constexpr std::string_view SERVICE_MANAGER_THREAD_NAME{ "_AREG_SERVICE_MANAGER_THREAD_" };
}

namespace areg {

DEF_LOG_SCOPE(areg_component_private_ServiceManager, process_event);
DEF_LOG_SCOPE(areg_component_private_ServiceManager, _wait_manager_thread);
DEF_LOG_SCOPE(areg_component_private_ServiceManager, request_register_provider);
DEF_LOG_SCOPE(areg_component_private_ServiceManager, request_unregister_provider);
DEF_LOG_SCOPE(areg_component_private_ServiceManager, request_register_consumer);
DEF_LOG_SCOPE(areg_component_private_ServiceManager, request_unregister_consumer);
DEF_LOG_SCOPE(areg_component_private_ServiceManager, request_load_model);
DEF_LOG_SCOPE(areg_component_private_ServiceManager, request_unload_model);
DEF_LOG_SCOPE(areg_component_private_ServiceManager, _process_reconcile);

//////////////////////////////////////////////////////////////////////////
// ServiceManager class Implementation
//////////////////////////////////////////////////////////////////////////

//////////////////////////////////////////////////////////////////////////
// Implement Runtime
//////////////////////////////////////////////////////////////////////////
AREG_IMPLEMENT_RUNTIME(ServiceManager, DispatcherThread)

//////////////////////////////////////////////////////////////////////////
// Static methods
//////////////////////////////////////////////////////////////////////////

ServiceManager & ServiceManager::instance() noexcept
{
    static NeverDestroyed<ServiceManager> _service_manager{ [](void * where) { ::new (where) ServiceManager(); } };
    return _service_manager.object();
}

bool ServiceManager::_start_service_manager()
{
    return instance()._start_manager_thread( );
}

void ServiceManager::_stop_service_manager(bool waitComplete)
{
    instance()._stop_manager_thread(waitComplete);
}

void ServiceManager::_wait_service_manager()
{
    instance()._wait_manager_thread();
}

bool ServiceManager::is_manager_started()
{
    return ServiceManager::instance().is_ready();
}

void ServiceManager::query_data_sent(uint64_t& sizeSent, uint32_t& msgSent) noexcept
{
    ServiceManager::instance().mServiceClient.query_data_sent(sizeSent, msgSent);
}

void ServiceManager::query_data_received(uint64_t& sizeRecv, uint32_t& msgRecv) noexcept
{
    ServiceManager::instance().mServiceClient.query_data_received(sizeRecv, msgRecv);
}

void ServiceManager::enable_data_rate(bool enable) noexcept
{
    ServiceManager::instance().mServiceClient.enable_data_rate(enable);
}

bool ServiceManager::send_raw_message(const MessageEnvelope& msg) noexcept
{
    return ServiceManager::instance().mServiceClient.send_raw_message(msg);
}

const Channel& ServiceManager::connection_channel() noexcept
{
    return ServiceManager::instance().mServiceClient.connection_channel();
}

#if AREG_LOGGING
ITEM_ID ServiceManager::connection_cookie() noexcept
{
    return ServiceManager::instance().mServiceClient.connection_cookie();
}
#endif  // AREG_LOGGING

bool ServiceManager::request_register_provider( const StubAddress & whichServer )
{
    if ( SystemController::is_caller_abandoned( ) )
        return false;

    LOG_SCOPE( areg_component_private_ServiceManager, request_register_provider);
    LOG_DBG("Request to register server [ %s ] of interface [ %s ]", whichServer.role_name().as_string(), whichServer.service_name().as_string());

    ASSERT(whichServer.is_valid());

    ServiceManager & serviceManager = ServiceManager::instance();
    const ServiceManagerEventData data{ ServiceManagerEventData::register_stub(whichServer) };
    const bool posted{ data.is_valid() && ServiceManagerEvent::send_event( data
                                                                         , static_cast<ServiceManagerEventConsumer &>(serviceManager)
                                                                         , static_cast<DispatcherThread &>(serviceManager)) };
    if ( posted == false )
    {
        LOG_ERR("The request to register the provider [ %s ] is not posted", whichServer.role_name().as_string());
    }

    return posted;
}

bool ServiceManager::request_unregister_provider( const StubAddress & whichServer, const areg::DisconnectReason reason )
{
    if ( SystemController::is_caller_abandoned( ) )
        return false;

    LOG_SCOPE( areg_component_private_ServiceManager, request_unregister_provider);
    LOG_DBG( "Request to unregister server [ %s ] of interface [ %s ]", whichServer.role_name( ).as_string( ), whichServer.service_name( ).as_string( ) );
    
    ASSERT(whichServer.is_valid());
    
    ServiceManager & serviceManager = ServiceManager::instance();
    const ServiceManagerEventData data{ ServiceManagerEventData::unregister_stub(whichServer, reason) };
    const bool posted{ data.is_valid() && ServiceManagerEvent::send_event( data
                                                                         , static_cast<ServiceManagerEventConsumer &>(serviceManager)
                                                                         , static_cast<DispatcherThread &>(serviceManager)) };
    if ( posted == false )
    {
        LOG_ERR("The request to unregister the provider [ %s ] is not posted", whichServer.role_name().as_string());
        if ( serviceManager.is_ready( ) )
        {
            serviceManager._defer_unregister( static_cast<uint32_t>(whichServer), whichServer.cookie( ), reason, true );
            return true;
        }
    }

    return posted;
}

bool ServiceManager::request_register_consumer( const ProxyAddress & whichClient )
{
    if ( SystemController::is_caller_abandoned( ) )
        return false;

    LOG_SCOPE( areg_component_private_ServiceManager, request_register_consumer);

    LOG_DBG( "Request to register proxy [ %s ] of interface [ %s ]", whichClient.role_name( ).as_string( ), whichClient.service_name( ).as_string( ) );
    
    ASSERT(whichClient.is_valid());
    
    ServiceManager & serviceManager = ServiceManager::instance();
    const ServiceManagerEventData data{ ServiceManagerEventData::register_proxy(whichClient) };
    const bool posted{ data.is_valid() && ServiceManagerEvent::send_event( data
                                                                         , static_cast<ServiceManagerEventConsumer &>(serviceManager)
                                                                         , static_cast<DispatcherThread &>(serviceManager)) };
    if ( posted == false )
    {
        LOG_ERR("The request to register the consumer [ %s ] is not posted", whichClient.role_name().as_string());
    }

    return posted;
}

void ServiceManager::defer_register_consumer( const std::shared_ptr<ProxyBase> & proxy )
{
    ServiceManager & serviceManager = ServiceManager::instance();
    if ( (proxy.get() == nullptr) || SystemController::is_caller_abandoned( ) || (serviceManager.is_ready( ) == false) )
        return;

    PendingRecord record{ static_cast<uint32_t>(proxy->proxy_address()), proxy->proxy_address().cookie(), areg::DisconnectReason::UndefinedReason, false, true, proxy };
    if ( serviceManager._defer_record( std::move(record) ) == false )
    {
        areg::fatal_error( "out of memory: the registers of service consumers cannot be posted, check the application for a memory leak or the free RAM of the machine" );
    }
}

bool ServiceManager::request_unregister_consumer( const ProxyAddress & whichClient, const areg::DisconnectReason reason )
{
    if ( SystemController::is_caller_abandoned( ) )
        return false;

    LOG_SCOPE( areg_component_private_ServiceManager, request_unregister_consumer);
    LOG_DBG( "Request to unregister proxy [ %s ] of interface [ %s ]", whichClient.role_name( ).as_string( ), whichClient.service_name( ).as_string( ) );
    
    ASSERT(whichClient.is_valid());
    
    ServiceManager & serviceManager = ServiceManager::instance();
    const ServiceManagerEventData data{ ServiceManagerEventData::unregister_proxy(whichClient, reason) };
    const bool posted{ data.is_valid() && ServiceManagerEvent::send_event( data
                                                                         , static_cast<ServiceManagerEventConsumer &>(serviceManager)
                                                                         , static_cast<DispatcherThread &>(serviceManager)) };
    if ( posted == false )
    {
        LOG_ERR("The request to unregister the consumer [ %s ] is not posted", whichClient.role_name().as_string());
        if ( serviceManager.is_ready( ) )
        {
            serviceManager._defer_unregister( static_cast<uint32_t>(whichClient), whichClient.cookie( ), reason, false );
            return true;
        }
    }

    return posted;
}

namespace
{
    //!< True if the start of this component thread was marked as failed.
    thread_local bool _startupFailed{ false };
}

void ServiceManager::report_startup_failure() noexcept
{
    _startupFailed = true;
}

bool ServiceManager::take_startup_failure() noexcept
{
    const bool result{ _startupFailed };
    _startupFailed = false;
    return result;
}

bool ServiceManager::request_load_model( const String & modelName, bool waitComponents )
{
    LOG_SCOPE( areg_component_private_ServiceManager, request_load_model );

    ServiceManager & serviceManager = ServiceManager::instance();
    if ( serviceManager.is_ready( ) == false )
    {
        LOG_ERR( "The service manager does not run, the model [ %s ] is not loaded", modelName.as_string( ) );
        return false;
    }

    const uint32_t modelId{ SystemController::find_model_id( modelName ) };
    if ( (Thread::current_thread( ) == static_cast<Thread *>(&serviceManager)) || SystemController::is_caller_in_model( modelName ) )
    {
        // A caller that belongs to the model does not wait.
        const ServiceManagerEventData data{ ServiceManagerEventData::model_request( true, modelId, 0u ) };
        return data.is_valid( ) && ServiceManager::_post_lifecycle_event( data );
    }

    return ServiceManager::_post_request( true, modelId, waitComponents );
}

bool ServiceManager::request_unload_model( const String & modelName, bool waitComplete )
{
    LOG_SCOPE( areg_component_private_ServiceManager, request_unload_model );

    ServiceManager & serviceManager = ServiceManager::instance();
    if ( serviceManager.is_ready( ) == false )
        return false;

    const uint32_t modelId{ SystemController::find_model_id( modelName ) };
    if ( (waitComplete == false) || (Thread::current_thread( ) == static_cast<Thread *>(&serviceManager)) || SystemController::is_caller_in_model( modelName ) )
    {
        const ServiceManagerEventData data{ ServiceManagerEventData::model_request( false, modelId, 0u ) };
        return data.is_valid( ) && ServiceManager::_post_lifecycle_event( data );
    }

    return ServiceManager::_post_request( false, modelId, false );
}

bool ServiceManager::build_thread_report( bool running, const ComponentThread & whichThread, Event & report )
{
    const ServiceManagerEventData data{ ServiceManagerEventData::thread_report( running, static_cast<uint64_t>(reinterpret_cast<uintptr_t>(&whichThread)) ) };
    if ( data.is_valid( ) == false )
        return false;

    ServiceManager & serviceManager = ServiceManager::instance();
    ServiceManagerEvent event( data, static_cast<ServiceManagerEventConsumer &>(serviceManager) );
    if ( event.is_valid( ) == false )
        return false;

    report = std::move( event );
    return true;
}

bool ServiceManager::post_thread_report( Event & report )
{
    Event event{ std::move( report ) };
    ServiceManager & serviceManager = ServiceManager::instance();
    return event.is_valid( ) && event.register_for_thread( static_cast<DispatcherThread *>(&serviceManager) ) && event.deliver_event( );
}

bool ServiceManager::report_watchdog_expired( uint64_t instance, bool isWorker )
{
    const ServiceManagerEventData data{ ServiceManagerEventData::watchdog_expired( instance, isWorker ) };
    return data.is_valid( ) && ServiceManager::_post_lifecycle_event( data );
}

bool ServiceManager::report_deadline_expired()
{
    return ServiceManager::_post_lifecycle_event( ServiceManagerEventData::deadline_expired( ) );
}

areg::ThreadState ServiceManager::thread_state( const String & threadName )
{
    return ServiceManager::instance( ).mController.thread_state( threadName );
}

bool ServiceManager::request_user_state( uint32_t userState )
{
    if ( ServiceManager::instance( ).is_ready( ) == false )
    {
        SystemController::store_user_state( userState );
        return true;
    }

    const ServiceManagerEventData data{ ServiceManagerEventData::user_state( userState ) };
    return data.is_valid( ) && ServiceManager::_post_lifecycle_event( data );
}

bool ServiceManager::_post_request( bool load, uint32_t modelId, bool waitComponents )
{
    SystemController::Request * request{ SystemController::Request::create( waitComponents ) };
    if ( request == nullptr )
        return false;

    const ServiceManagerEventData data{ ServiceManagerEventData::model_request( load, modelId, static_cast<uint64_t>(reinterpret_cast<uintptr_t>(request)) ) };
    if ( (data.is_valid( ) == false) || (ServiceManager::_post_lifecycle_event( data ) == false) )
    {
        request->release( );
        request->release( );
        return false;
    }

    return request->wait( );
}

bool ServiceManager::_post_lifecycle_event( const ServiceManagerEventData & data )
{
    ServiceManager & serviceManager = ServiceManager::instance();
    return ServiceManagerEvent::send_event( data
                                         , static_cast<ServiceManagerEventConsumer &>(serviceManager)
                                         , static_cast<DispatcherThread &>(serviceManager));
}

bool ServiceManager::_routing_service_start( uint32_t connectTypes )
{
    ServiceManager & serviceManager = ServiceManager::instance();
    ServiceManagerEventData data(ServiceManagerEventData::start_connection(areg::RemoteServiceKind::Router, connectTypes));
    return data.is_valid() && ServiceManagerEvent::send_event( data
                                         , static_cast<ServiceManagerEventConsumer &>(serviceManager)
                                         , static_cast<DispatcherThread &>(serviceManager));
}

void ServiceManager::_routing_service_stop()
{
    ServiceManager & serviceManager = ServiceManager::instance();
    serviceManager.mStopRequests.fetch_add(1u, std::memory_order_acq_rel);
    Event stop{ serviceManager.mStopConnectionEvent };
    const bool posted{ serviceManager.is_ready() && stop.is_valid() && stop.deliver_event() };
    if (posted == false)
    {
        serviceManager.mStopRequests.fetch_sub(1u, std::memory_order_acq_rel);
    }
}

bool ServiceManager::_is_routing_stopping() noexcept
{
    const ServiceManager & serviceManager{ ServiceManager::instance() };
    return (serviceManager.mStopRequests.load(std::memory_order_acquire) != 0u) || serviceManager.mRouterStopping.load(std::memory_order_acquire);
}

bool ServiceManager::_is_routing_started() noexcept
{
    return ServiceManager::instance().service_connection_provider().is_host_connected( );
}

bool ServiceManager::_is_routing_pending() noexcept
{
    ServiceManager & serviceManager{ ServiceManager::instance() };
    return (serviceManager.mRouterStopping.load(std::memory_order_acquire) == false) && serviceManager.service_connection_provider().is_host_pending();
}

//////////////////////////////////////////////////////////////////////////
// Constructor / Destructor
//////////////////////////////////////////////////////////////////////////
ServiceManager::ServiceManager()
    : DispatcherThread           ( SERVICE_MANAGER_THREAD_NAME, areg::SYSTEM_THREAD_STACK_NORMAL, areg::QUEUE_MANAGER_RING_CAPACITY )
    , ServiceManagerEventConsumer( )
    , ConnectionConsumer         ( )
    , RegistrationConsumer       ( )
    , RouterClientOwner          ( )

    , mEventProcessor   ( )
    , mController       ( )
    , mServiceClient    ( static_cast<ConnectionConsumer&>(self()), static_cast<RegistrationConsumer&>(self()), static_cast<RouterClientOwner&>(self()) )
    , mRouterStopping   ( false )
    , mStopRequests     ( 0u )
    , mDeferredStart    ( )
    , mReconcilePosted  ( false )
    , mExitAfterRouter  ( false )
    , mShutdownEvent    ( )
    , mClientStoppedEvent ( )
    , mStopConnectionEvent( )
    , mReconcileEvent   ( )
    , mPending          { }
    , mPendingCount     ( 0u )
    , mPendingOverflow  ( false )
    , mPendingLock      ( )
    , mLock             (  )
{
}

//////////////////////////////////////////////////////////////////////////
// Methods
//////////////////////////////////////////////////////////////////////////

void ServiceManager::process_event( const ServiceManagerEventData & data )
{
    LOG_SCOPE( areg_component_private_ServiceManager, process_event );
    ServiceManagerEventData::ServiceManagerCommand cmdService { data.command( ) };
    LOG_DBG( "Service Manager is going to execute command [ %s ]", ServiceManagerEventData::as_string( cmdService ) );

    if ( _process_router_command( data ) )
        return;

    if ( cmdService == ServiceManagerEventData::ServiceManagerCommand::CMD_Reconcile )
    {
        _process_reconcile( );
        return;
    }

    const InStream & stream{ data.read_stream( ) };
    switch ( cmdService )
    {
    case ServiceManagerEventData::ServiceManagerCommand::CMD_LoadModel:
    case ServiceManagerEventData::ServiceManagerCommand::CMD_UnloadModel:
        {
            uint32_t modelId{ SystemController::MODEL_NONE };
            uint64_t holder{ 0u };
            stream >> modelId;
            stream >> holder;

            SystemController::Request * const request{ reinterpret_cast<SystemController::Request *>(static_cast<uintptr_t>(holder)) };

            if ( cmdService == ServiceManagerEventData::ServiceManagerCommand::CMD_LoadModel )
            {
                mController.load_model( modelId, request );
            }
            else
            {
                mController.unload_model( modelId, request );
            }
        }
        break;

    case ServiceManagerEventData::ServiceManagerCommand::CMD_ThreadRunning:
    case ServiceManagerEventData::ServiceManagerCommand::CMD_ThreadStopped:
        {
            uint64_t instance{ 0u };
            stream >> instance;
            if ( cmdService == ServiceManagerEventData::ServiceManagerCommand::CMD_ThreadRunning )
            {
                mController.thread_running( instance );
            }
            else
            {
                mController.thread_stopped( instance );
            }
        }
        break;

    case ServiceManagerEventData::ServiceManagerCommand::CMD_WatchdogExpired:
        {
            uint64_t instance{ 0u };
            uint32_t isWorker{ 0u };
            stream >> instance;
            stream >> isWorker;
            mController.watchdog_expired( instance, isWorker != 0u );
        }
        break;

    case ServiceManagerEventData::ServiceManagerCommand::CMD_DeadlineExpired:
        mController.deadline_expired( );
        break;

    case ServiceManagerEventData::ServiceManagerCommand::CMD_UserState:
        {
            uint32_t userState{ 0u };
            stream >> userState;
            mController.set_user_state( userState );
        }
        break;

    default:
        mEventProcessor.process_service_event( cmdService, stream, service_connection_provider( ), service_register_provider() );
        break;
    }
}

bool ServiceManager::post_event(Event & eventElem)
{
    return (eventElem.event_id() == ServiceManagerEvent::CLASS_ID) && EventDispatcher::post_event(eventElem);
}

void ServiceManager::ready_for_events( bool is_ready )
{
    if ( is_ready )
    {
        ServiceManagerEvent::add_listener( static_cast<ServiceManagerEventConsumer &>(self( )), static_cast<DispatcherThread &>(self( )) );
    }
    else
    {
        mController.stop( );
        ServiceManagerEvent::remove_listener( static_cast<ServiceManagerEventConsumer &>(self( )), static_cast<DispatcherThread &>(self( )) );
    }

    DispatcherThread::ready_for_events( is_ready );
}

bool ServiceManager::_start_manager_thread()
{
    if (is_ready())
        return true;

    ServiceManagerEvent shutdown( ServiceManagerEventData::shutdown_service_manager( ), static_cast<ServiceManagerEventConsumer &>(self( )) );
    ServiceManagerEvent stopped( ServiceManagerEventData::router_client_stopped( ), static_cast<ServiceManagerEventConsumer &>(self( )), areg::EventPriority::HighPrio );
    ServiceManagerEvent stopConnection( ServiceManagerEventData::stop_connection( ), static_cast<ServiceManagerEventConsumer &>(self( )) );
    ServiceManagerEvent reconcile( ServiceManagerEventData::reconcile( ), static_cast<ServiceManagerEventConsumer &>(self( )) );
    if ((shutdown.is_valid() == false) || (stopped.is_valid() == false) || (stopConnection.is_valid() == false) || (reconcile.is_valid() == false) || (mController.start() == false))
        return false;

    // The target is written once: the copies posted later share this header.
    stopped.set_target_dispatcher(static_cast<DispatcherThread *>(this));
    stopConnection.set_target_dispatcher(static_cast<DispatcherThread *>(this));
    reconcile.set_target_dispatcher(static_cast<DispatcherThread *>(this));

    mExitAfterRouter = false;
    mDeferredStart.reset();
    mRouterStopping.store(false, std::memory_order_release);
    mStopRequests.store(0u, std::memory_order_release);
    do
    {
        std::lock_guard<PlainSpinLock> lock(mPendingLock);
        mPendingCount = 0u;
        mPendingOverflow = false;
    } while (false);
    mReconcilePosted.store(false, std::memory_order_release);
    mShutdownEvent = std::move(shutdown);
    mClientStoppedEvent = std::move(stopped);
    mStopConnectionEvent = std::move(stopConnection);
    mReconcileEvent = std::move(reconcile);
    return (start(areg::DO_NOT_WAIT) && wait_start(areg::WAIT_INFINITE));
}

void ServiceManager::_stop_manager_thread(bool waitComplete)
{
    Event shutdown{ std::move(mShutdownEvent) };
    if (shutdown.is_valid() && shutdown.register_for_thread(static_cast<DispatcherThread *>(this)))
    {
        static_cast<void>(shutdown.deliver_event());
    }

    if (waitComplete)
    {
        _wait_manager_thread();
    }
}

void ServiceManager::_wait_manager_thread()
{
    LOG_SCOPE( areg_component_private_ServiceManager, _wait_manager_thread );
    if (wait_completion(areg::LIFECYCLE_TIMEOUT_DEFAULT) == false)
    {
        LOG_ERR("The service manager did not stop within [ %u ] ms, the process exits with the code [ %d ]"
                    , areg::LIFECYCLE_TIMEOUT_DEFAULT, areg::LIFECYCLE_FAILURE_EXIT_CODE);
        areg::stop_logging(true);
#ifdef _MINGW
        ::_exit(areg::LIFECYCLE_FAILURE_EXIT_CODE);
#else   // _MINGW
        std::_Exit(areg::LIFECYCLE_FAILURE_EXIT_CODE);
#endif  // _MINGW
    }

    shutdown(areg::DO_NOT_WAIT);
}

bool ServiceManager::_process_router_command( const ServiceManagerEventData & data )
{
    switch ( data.command( ) )
    {
    case ServiceManagerEventData::ServiceManagerCommand::CMD_ShutdownService:
        mDeferredStart.reset( );
        mExitAfterRouter = true;
        if ( mRouterStopping.load( std::memory_order_acquire ) )
            return true;

        if ( mServiceClient.is_client_running( ) )
        {
            // The event processor requests the stop; the stop report ends this thread.
            mRouterStopping.store( true, std::memory_order_release );
            return false;
        }

        mEventProcessor.process_service_event( data.command( ), data.read_stream( ), service_connection_provider( ), service_register_provider( ) );
        trigger_exit_drained( );
        return true;

    case ServiceManagerEventData::ServiceManagerCommand::CMD_StopConnection:
        mDeferredStart.reset( );
        if ( mRouterStopping.load( std::memory_order_acquire ) || (mServiceClient.is_client_running( ) == false) )
        {
            mStopRequests.fetch_sub( 1u, std::memory_order_acq_rel );
            return true;
        }

        // The stop is marked before its request is counted off, so a reader never sees neither.
        mRouterStopping.store( true, std::memory_order_release );
        mStopRequests.fetch_sub( 1u, std::memory_order_acq_rel );
        return false;

    case ServiceManagerEventData::ServiceManagerCommand::CMD_StartConnection:
        if ( mRouterStopping.load( std::memory_order_acquire ) == false )
            return false;

        if ( mExitAfterRouter == false )
        {
            mDeferredStart.emplace( data );
        }

        return true;

    case ServiceManagerEventData::ServiceManagerCommand::CMD_RouterClientStopped:
        if ( mServiceClient.is_client_running( ) == false )
        {
            mServiceClient.release_client( );
        }

        mRouterStopping.store( false, std::memory_order_release );
        if ( mExitAfterRouter )
        {
            trigger_exit_drained( );
        }
        else if ( mDeferredStart.has_value( ) )
        {
            const ServiceManagerEventData start{ std::move( *mDeferredStart ) };
            mDeferredStart.reset( );
            process_event( start );
        }

        return true;

    default:
        return false;
    }
}

void ServiceManager::_defer_unregister( uint32_t number, const ITEM_ID & cookie, areg::DisconnectReason reason, bool provider ) noexcept
{
    if ( _defer_record( PendingRecord{ number, cookie, reason, provider, false, std::weak_ptr<ProxyBase>( ) } ) == false )
    {
        std::lock_guard<PlainSpinLock> lock( mPendingLock );
        mPendingOverflow = true;
    }
}

bool ServiceManager::_defer_record( PendingRecord && record ) noexcept
{
    bool added{ false };
    do
    {
        std::lock_guard<PlainSpinLock> lock( mPendingLock );
        if ( mPendingCount < PENDING_CAPACITY )
        {
            mPending[ mPendingCount ++ ] = std::move( record );
            added = true;
        }
    } while ( false );

    if ( mReconcilePosted.exchange( true, std::memory_order_acq_rel ) == false )
    {
        Event reconcile{ mReconcileEvent };
        if ( (reconcile.is_valid( ) == false) || (reconcile.deliver_event( ) == false) )
        {
            mReconcilePosted.store( false, std::memory_order_release );
        }
    }

    return added;
}

void ServiceManager::_process_reconcile()
{
    LOG_SCOPE( areg_component_private_ServiceManager, _process_reconcile );

    // Cleared first: an unregister deferred during the work posts a new request.
    mReconcilePosted.store( false, std::memory_order_release );

    PendingRecord records[ PENDING_CAPACITY ];
    uint32_t count{ 0u };
    bool overflow{ false };
    do
    {
        std::lock_guard<PlainSpinLock> lock( mPendingLock );
        count = mPendingCount;
        overflow = mPendingOverflow;
        for ( uint32_t i = 0u; i < count; ++ i )
        {
            records[ i ] = std::move( mPending[ i ] );
        }

        mPendingCount = 0u;
        mPendingOverflow = false;
    } while ( false );

    LOG_WARN( "Applying [ %u ] registers and unregisters whose events could not be built", count );
    for ( uint32_t i = 0u; i < count; ++ i )
    {
        PendingRecord & record{ records[ i ] };
        if ( record.mRegister )
        {
            // A proxy that is gone has no register to apply.
            const std::shared_ptr<ProxyBase> proxy{ record.mProxy.lock( ) };
            if ( proxy.get() != nullptr )
            {
                ProxyBase::lock_resource( );
                const ProxyAddress address{ proxy->proxy_address( ) };
                ProxyBase::unlock_resource( );
                mEventProcessor.register_local_consumer( address, service_register_provider( ) );
            }

            record.mProxy.reset( );
        }
        else
        {
            mEventProcessor.unregister_by_number( record.mNumber, record.mCookie, record.mReason, record.mProvider, service_register_provider( ) );
        }
    }

    if ( overflow )
    {
        LOG_ERR( "More than [ %u ] unregisters could not be built, the remote ones are lost", PENDING_CAPACITY );
        mEventProcessor.unregister_missing_local( service_register_provider( ) );
    }
}

void ServiceManager::on_provider_registered( const StubAddress & stub )
{
    if ( (ServiceManager::request_register_provider(stub) == false) && is_ready( ) )
    {
        // The router announces it again after the reconnect.
        mServiceClient.drop_connection( );
    }
}

void ServiceManager::on_consumer_registered(const ProxyAddress & proxy)
{
    if ( (ServiceManager::request_register_consumer(proxy) == false) && is_ready( ) )
    {
        // The router announces it again after the reconnect.
        mServiceClient.drop_connection( );
    }
}

void ServiceManager::on_provider_unregistered(const StubAddress & stub, areg::DisconnectReason reason, const ITEM_ID & /*cookie*/ /*= areg::COOKIE_ANY*/ )
{
    static_cast<void>(ServiceManager::request_unregister_provider(stub, reason));
}

void ServiceManager::on_consumer_unregistered(const ProxyAddress & proxy, areg::DisconnectReason reason, const ITEM_ID & /* cookie */ /*= areg::COOKIE_ANY*/ )
{
    static_cast<void>(ServiceManager::request_unregister_consumer(proxy, reason));
}

void ServiceManager::on_service_channel_connected(const Channel & channel)
{
    _post_connection_report( ServiceManagerEventData::register_connection(channel) );
}

void ServiceManager::on_service_channel_disconnected(const Channel & channel)
{
    _post_connection_report( ServiceManagerEventData::unregister_connection(channel) );
}

void ServiceManager::on_service_channel_lost(const Channel & channel)
{
    _post_connection_report( ServiceManagerEventData::lost_connection(channel) );
}

void ServiceManager::_post_connection_report( ServiceManagerEventData && data )
{
    const bool built{ data.is_valid( ) };
    ServiceManagerEvent report( std::move(data), static_cast<ServiceManagerEventConsumer &>(self()), areg::EventPriority::HighPrio );
    if ( (built == false) || (report.is_valid( ) == false) )
    {
        areg::fatal_error( "out of memory: a router connection report cannot be created, check the application for a memory leak or the free RAM of the machine" );
    }

    static_cast<void>( report.register_for_thread( static_cast<DispatcherThread *>(this) ) && report.deliver_event( ) );
}

void ServiceManager::on_router_client_stopped() noexcept
{
    Event stopped{ mClientStoppedEvent };
    static_cast<void>(stopped.is_valid() && stopped.deliver_event());
}

} // namespace areg
