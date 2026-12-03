/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        areg/ipc/private/RouterClient.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, Service Connection client implementation
 ************************************************************************/
#include "areg/ipc/private/RouterClient.hpp"

#include "areg/ipc/RegistrationConsumer.hpp"
#include "areg/ipc/private/ConnectionDefs.hpp"

#include "areg/component/RemoteEventFactory.hpp"
#include "areg/component/Event.hpp"
#include "areg/component/ResponseEvents.hpp"
#include "areg/component/RequestEvents.hpp"
#include "areg/component/Channel.hpp"
#include "areg/component/ProxyAddress.hpp"
#include "areg/component/StubAddress.hpp"
#include "areg/component/StubBase.hpp"
#include "areg/component/ServiceDefs.hpp"
#include "areg/appbase/Application.hpp"
#include "areg/base/Process.hpp"
#include "areg/logging/areg_log.h"
namespace areg {

DEF_LOG_SCOPE(areg_ipc_private_RouterClient, failed_send_message);
DEF_LOG_SCOPE(areg_ipc_private_RouterClient, failed_receive_message);
DEF_LOG_SCOPE(areg_ipc_private_RouterClient, failed_process_message);
DEF_LOG_SCOPE(areg_ipc_private_RouterClient, report_duplicate_role);
DEF_LOG_SCOPE(areg_ipc_private_RouterClient, report_invalid_notice);

DEF_LOG_SCOPE(areg_ipc_private_RouterClient, process_request_event);
DEF_LOG_SCOPE(areg_ipc_private_RouterClient, process_response_event);
DEF_LOG_SCOPE(areg_ipc_private_RouterClient, process_notify_request);

DEF_LOG_SCOPE(areg_ipc_private_RouterClient, register_service_provider);
DEF_LOG_SCOPE(areg_ipc_private_RouterClient, unregister_service_provider);
DEF_LOG_SCOPE(areg_ipc_private_RouterClient, register_service_consumer);
DEF_LOG_SCOPE(areg_ipc_private_RouterClient, unregister_service_consumer);
DEF_LOG_SCOPE(areg_ipc_private_RouterClient, _send_registration);

DEBUG_DEF_LOG_SCOPE(areg_ipc_private_RouterClient, process_received_message);

namespace
{
    //!< Returns true if the cookie is one the router gave to a connection.
    inline bool _is_router_source( const ITEM_ID & cookie )
    {
        return (cookie != areg::COOKIE_UNKNOWN) && (cookie != areg::COOKIE_LOCAL);
    }
}

//////////////////////////////////////////////////////////////////////////
// RouterClient class implementation
//////////////////////////////////////////////////////////////////////////

RouterClient::RouterClient(ConnectionConsumer& connectionConsumer, RegistrationConsumer& registerConsumer, RouterClientOwner & owner)
    : ServiceClientConnectionBase   ( areg::COOKIE_ROUTER
                                    , areg::RemoteServiceKind::Router
                                    , static_cast<uint32_t>(areg::ConnectionType::Tcpip)
                                    , areg::MessageSource::SourceClient
                                    , connectionConsumer
                                    , static_cast<RemoteMessageHandler &>(*this)
                                    , static_cast<DispatcherThread &>(*this)
                                    , RouterClient::PREFIX_THREAD)
    , RegistrationProvider  ( )
    , DispatcherThread      (String(RouterClient::PREFIX_THREAD) + areg::CLIENT_DISPATCH_MESSAGE_THREAD, areg::SYSTEM_THREAD_STACK_BIG, areg::QUEUE_DEFAULT_RING_CAPACITY)
    , RemoteEventConsumer   ( )

    , mRegisterConsumer     (registerConsumer)
    , mOwner                (owner)
    , mExitEvent            ( )
    , mLostEvent            ( )
{
    ServiceClientEvent exitEvent( ServiceEventData( ServiceEventData::ServiceCommand::CMD_ServiceExit )
                                , static_cast<ServiceClientEventConsumer &>(mEventConsumer)
                                , areg::EventPriority::CriticalPrio );
    if ( exitEvent.is_valid() )
    {
        // The target is written once: the copies posted later share this header.
        exitEvent.set_target_dispatcher( static_cast<DispatcherThread *>(this) );
        mExitEvent = std::move( exitEvent );
    }

    ServiceClientEvent lostEvent( ServiceEventData( ServiceEventData::ServiceCommand::CMD_ServiceLost )
                                , static_cast<ServiceClientEventConsumer &>(mEventConsumer)
                                , areg::EventPriority::HighPrio );
    if ( lostEvent.is_valid() )
    {
        lostEvent.set_target_dispatcher( static_cast<DispatcherThread *>(this) );
        mLostEvent = std::move( lostEvent );
    }
}

bool RouterClient::connect_service_host()
{
    bool result{ true };
    if (!is_running())
    {
        if (start(areg::WAIT_INFINITE) && wait_start(areg::WAIT_INFINITE))
        {
            result = ServiceClientConnectionBase::connect_service_host();
        }
        else
        {
            shutdown(areg::WAIT_INFINITE);
        }
    }
    else if (!mClientConnection.is_valid())
    {
        result = ServiceClientConnectionBase::connect_service_host();
    }
    else
    {
        result = false;
    }

    return result;
}

void RouterClient::disconnect_service_host()
{
    if (is_running())
    {
        Event exitEvent{ mExitEvent };
        if ( (exitEvent.is_valid() == false) || (exitEvent.deliver_event() == false) )
        {
            ServiceClientConnectionBase::disconnect_service_host();
        }
    }
}

void RouterClient::release_client()
{
    shutdown(areg::WAIT_INFINITE);
}

void RouterClient::drop_connection()
{
    cancel_connection();
    Event lostEvent{ mLostEvent };
    if ( (lostEvent.is_valid() == false) || (lostEvent.deliver_event() == false) )
    {
        send_command( ServiceEventData::ServiceCommand::CMD_ServiceLost );
    }
}

bool RouterClient::_send_registration( MessageEnvelope && msgRegister )
{
    LOG_SCOPE( areg_ipc_private_RouterClient, _send_registration );
    if ( msgRegister.is_valid() && send_message( std::move(msgRegister), areg::EventPriority::HighPrio ) )
        return true;

    LOG_ERR( "A registration message to the router cannot be built or queued, the connection is dropped to register again" );
    drop_connection();
    return false;
}

void RouterClient::on_service_exit()
{
    ServiceClientConnectionBase::on_service_exit();
    trigger_exit();
}

bool RouterClient::is_host_pending() const
{
    Lock lock(mLock);
    return (is_running() && ((mClientConnection.is_valid() == false) || (connection_state() == ServiceClientConnectionBase::ConnectionPhase::ConnectionStarting)));
}

bool RouterClient::register_service_provider( const StubAddress & stubService )
{
    LOG_SCOPE( areg_ipc_private_RouterClient, register_service_provider );
    Lock lock( mLock );
    const ITEM_ID cookie{ mClientConnection.cookie() };
    if ( (is_connection_started() == false) || (_is_router_source(cookie) == false) || (stubService.is_service_public() == false) )
        return false;

    LOG_DBG("Queuing to send register [ %s ] service message by connection [ %d ]"
               , StubAddress::to_path(stubService).as_string()
               , cookie);

    return _send_registration( areg::router_register_service(stubService, cookie, areg::COOKIE_ROUTER) );
}

void RouterClient::unregister_service_provider(const StubAddress & stubService, const areg::DisconnectReason reason )
{
    LOG_SCOPE( areg_ipc_private_RouterClient, unregister_service_provider );

    Lock lock( mLock );
    const ITEM_ID cookie{ mClientConnection.cookie() };
    if ( is_connection_started() && _is_router_source(cookie) && stubService.is_service_public() )
    {
        LOG_DBG("Queuing to send unregister [ %s ] service message by connection [ %d ]"
                   , StubAddress::to_path(stubService).as_string()
                   , cookie);

        // HighPrio, the same lane as register_service_provider(): a register / unregister
        // pair split across two lanes reaches the peer swapped.
        static_cast<void>(_send_registration( areg::router_unregister_service(stubService, reason, cookie, areg::COOKIE_ROUTER) ));
    }
}

bool RouterClient::register_service_consumer(const ProxyAddress & proxyService)
{
    LOG_SCOPE( areg_ipc_private_RouterClient, register_service_consumer );
    Lock lock( mLock );
    const ITEM_ID cookie{ mClientConnection.cookie() };
    if ( (is_connection_started() == false) || (_is_router_source(cookie) == false) || (proxyService.is_service_public() == false) )
        return false;

    LOG_DBG("Queuing to send register [ %s ] service client message by connection [ %d ]"
               , ProxyAddress::to_path(proxyService).as_string()
               , cookie);

    return _send_registration( areg::router_register_consumer(proxyService, cookie, areg::COOKIE_ROUTER) );
}

void RouterClient::unregister_service_consumer(const ProxyAddress & proxyService, const areg::DisconnectReason reason )
{
    LOG_SCOPE( areg_ipc_private_RouterClient, unregister_service_consumer );

    Lock lock( mLock );
    const ITEM_ID cookie{ mClientConnection.cookie() };
    if ( is_connection_started() && _is_router_source(cookie) && proxyService.is_service_public() )
    {
        LOG_DBG("Queuing to send unregister [ %s ] service client message by connection [ %d ]"
                   , ProxyAddress::to_path(proxyService).as_string()
                   , cookie);

        // HighPrio, the same lane as register_service_consumer().
        static_cast<void>(_send_registration( areg::router_unregister_consumer(proxyService, reason, cookie, areg::COOKIE_ROUTER) ));
    }
}

void RouterClient::failed_send_message(const MessageEnvelope & msgFailed, Socket & whichTarget )
{
    LOG_SCOPE( areg_ipc_private_RouterClient, failed_send_message );

    if (Application::is_servicing_ready())
    {
        uint32_t msgId{ msgFailed.message_id() };
        if ( areg::is_interface_call(msgFailed.call_type()) || (msgId == static_cast<uint32_t>(areg::FuncIdRange::ResponseServiceProviderConnection)) )
        {
            LOG_WARN("Failed to send message [ %u ] to target [ %u ], source is [ %u ], the target socket [ %u ] is [ %s : %s ]"
                       , msgId
                       , msgFailed.target()
                       , msgFailed.source()
                       , static_cast<uint32_t>(whichTarget.handle())
                       , whichTarget.is_valid() ? "VALID" : "INVALID"
                       , whichTarget.is_alive() ? "ALIVE" : "DEAD");

            msgFailed.move_to_begin();
            ServiceResponseEvent evtError{ RemoteEventFactory::create_request_failed_event(msgFailed, mChannel) };
            if ( evtError.is_valid() )
            {
                LOG_DBG("Replying with failure event [ %u ]", evtError.event_id());
                evtError.deliver_event();
            }

        }
        else
        {
            LOG_WARN("The failed message, it is neither executable, nor connection notification. Ignoring to generate request failed event.");
        }

        // A part of a message may be on the wire: nothing more may follow it on this connection.
        if ( whichTarget.is_valid() )
        {
            LOG_DBG("Closing the connection and reconnecting");
            drop_connection( );
        }
    }
    else
    {
        LOG_WARN("Ignore send message failure, the application is closing");
    }
}

void RouterClient::failed_receive_message( [[maybe_unused]] Socket & whichSource )
{
    LOG_SCOPE( areg_ipc_private_RouterClient, failed_receive_message );

    if (Application::is_servicing_ready())
    {
        // Triggered by either a connect failure (socket already closed) or a receive error.
        LOG_WARN("Failed to receive/connect on socket [ %lu ] [ %s : %s ], going to reconnect"
                   , static_cast<uint32_t>(whichSource.handle())
                   , whichSource.is_valid() ? "VALID" : "INVALID"
                   , whichSource.is_alive() ? "ALIVE" : "DEAD");
        drop_connection();
    }
    else
    {
        LOG_WARN("Ignore receive message failure, the application is closing");
    }
}

void RouterClient::failed_process_message( const MessageEnvelope & msgUnprocessed )
{
    LOG_SCOPE( areg_ipc_private_RouterClient, failed_process_message );

    if (Application::is_servicing_ready())
    {
        if ( areg::is_interface_call(msgUnprocessed.call_type()) )
        {
            LOG_DBG("The message [ %u ] for target [ %u ] and from source [ %u ] is unprocessed, replying with failed message"
                      , msgUnprocessed.message_id()
                      , msgUnprocessed.target()
                      , msgUnprocessed.source());

            msgUnprocessed.move_to_begin();
            ServiceResponseEvent evtError{ RemoteEventFactory::create_request_failed_event(msgUnprocessed, mChannel) };
            if ( evtError.is_valid() && RemoteEventFactory::route_outgoing_message( evtError, connection_cookie()) )
            {
                send_message(evtError.envelope());
            }
        }
        else
        {
            LOG_WARN("The unprocessed message is neither executable, nor connection notification. Ignoring to generate request failed event.");
        }
    }
    else
    {
        LOG_WARN("Ignore processing failure message, the application is closing");
    }
}

namespace
{
    // Logs that a public role name of this process is also registered by another process.
    void _report_duplicate_role(const MessageEnvelope & msgReceived)
    {
        LOG_SCOPE( areg_ipc_private_RouterClient, report_duplicate_role );

        StubAddress stub(*msgReceived.header());
        stub.set_name_check(msgReceived.header()->reserved);
        areg::ConnectedInstance other{ };
        msgReceived >> other;
#if AREG_LOGGING
        const StubAddress named{ StubBase::registered_address(stub) };
        if (named.has_name_conflict(stub))
        {
            LOG_ERR("Role name [ %s ] of service [ %s ] has the number of another role name of process [ %s ] (%s). Rename one of them; only the first registration is served"
                        , named.role_name().as_string()
                        , named.service_name().as_string()
                        , other.ciInstance.c_str()
                        , other.ciLocation.c_str());
        }
        else
        {
            LOG_ERR("Duplicate role name [ %s ] of service [ %s ]: process [ %s ] (%s) registers the same public role name. A role name is unique in the network; only the first registration is served"
                        , named.role_name().as_string()
                        , named.service_name().as_string()
                        , other.ciInstance.c_str()
                        , other.ciLocation.c_str());
        }
#endif  // AREG_LOGGING
    }

    // Logs a registration notice of the router whose service address is not valid.
    void _report_invalid_notice([[maybe_unused]] const MessageEnvelope & msgReceived, [[maybe_unused]] areg::CallType action)
    {
        LOG_SCOPE( areg_ipc_private_RouterClient, report_invalid_notice );
        LOG_WARN("Ignoring the registration notice [ %s ] from source [ %u ]: its service address is not valid"
                    , areg::as_string(action)
                    , static_cast<uint32_t>(msgReceived.source()));
    }
}

void RouterClient::process_received_message( MessageEnvelope & msgReceived, Socket & whichSource )
{
    DEBUG_LOG_SCOPE( areg_ipc_private_RouterClient, process_received_message );
    if (!msgReceived.is_valid() || !whichSource.is_valid())
    {
        // GCOVR_EXCL_START: the receive loop passes only valid messages from a valid socket
        DEBUG_LOG_WARN("Invalid message from host [ %s : %u ], ignore processing"
                        , whichSource.address().host_address().as_string()
                        , whichSource.address().host_port( ) );
        return;
        // GCOVR_EXCL_STOP
    }

    if ( areg::is_interface_call(msgReceived.call_type()) )
    {
        // Route directly on the receive thread
        if ( !RemoteEventFactory::route_incoming_message(msgReceived, mChannel) )
        {
            failed_process_message(msgReceived);
        }

        return;
    }

    areg::FuncIdRange msgId{ static_cast<areg::FuncIdRange>(msgReceived.message_id()) };
    DEBUG_LOG_DBG("Processing received valid message [ %u ]", msgId);

    switch ( msgId )
    {
    case areg::FuncIdRange::SystemServiceNotifyConnection:
        service_connection_event(msgReceived);
        break;

    case areg::FuncIdRange::SystemServiceNotifyDuplicate:
        _report_duplicate_role(msgReceived);
        break;

    case areg::FuncIdRange::SystemServiceNotifyRegister:
    {
        const ITEM_ID cookie{ mClientConnection.cookie() };
        if ( (static_cast<uint32_t>(cookie) != msgReceived.target()) || (connection_state() == ConnectionPhase::ConnectionStopping) )
        {
            // A notification for a stopping, a cancelled or a previous connection is ignored.
            DEBUG_LOG_WARN("Ignore registration notification for target [ %u ], the connection cookie is [ %u ]", msgReceived.target(), static_cast<uint32_t>(cookie));
            break;
        }

        // The channel source of a connected client is the number of its dispatcher thread.
        const ITEM_ID source{ mMessageDispatcher.number() };
        const areg::CallType reqType{ static_cast<areg::CallType>(msgReceived.call_type()) };
        const areg::DisconnectReason reason{ static_cast<areg::DisconnectReason>(msgReceived.result()) };
        DEBUG_LOG_DBG("Remote routing service registration notification of type [ %s ]", areg::as_string(reqType));

        switch ( reqType )
        {
        case areg::CallType::RegisterConsumer:
        {
            ProxyAddress proxy(*msgReceived.header());
            proxy.set_source( source );
            proxy.set_name_check( msgReceived.header()->reserved );
            if ( proxy.is_valid() )
                mRegisterConsumer.on_consumer_registered(proxy);
            else
                _report_invalid_notice(msgReceived, reqType);
        }
        break;

        case areg::CallType::RegisterProvider:
        {
            StubAddress stub(*msgReceived.header());
            stub.set_source( source );
            stub.set_name_check( msgReceived.header()->reserved );
            if ( stub.is_valid() )
                mRegisterConsumer.on_provider_registered( stub );
            else
                _report_invalid_notice(msgReceived, reqType);
        }
        break;

        case areg::CallType::UnregisterConsumer:
        {
            ProxyAddress proxy(*msgReceived.header());
            proxy.set_source( source );
            if ( proxy.is_valid() )
                mRegisterConsumer.on_consumer_unregistered(proxy, reason, areg::COOKIE_ANY);
            else
                _report_invalid_notice(msgReceived, reqType);
        }
        break;

        case areg::CallType::UnregisterProvider:
        {
            StubAddress stub(*msgReceived.header());
            stub.set_source( source );
            if ( (reason == areg::DisconnectReason::ProviderRejected) && (stub.cookie() == cookie) )
            {
                // The rejected provider is one of this process.
                stub.set_cookie( areg::COOKIE_LOCAL );
            }

            if ( stub.is_valid() )
                mRegisterConsumer.on_provider_unregistered(stub, reason, areg::COOKIE_ANY);
            else
                _report_invalid_notice(msgReceived, reqType);
        }
        break;

        default:
            DEBUG_LOG_WARN("Ignoring registration notification of unknown type [ %u ] from source [ %u ]", static_cast<uint32_t>(reqType), static_cast<uint32_t>(source));
            break;
        }
    }
    break;

    case areg::FuncIdRange::SystemServiceQueryInstances:        // fall through
    case areg::FuncIdRange::SystemServiceRequestRegister:       // fall through
    case areg::FuncIdRange::SystemServiceDisconnect:            // fall through
    case areg::FuncIdRange::SystemServiceConnect:               // fall through
    case areg::FuncIdRange::ResponseServiceProviderConnection:  // fall through
    case areg::FuncIdRange::SystemServiceNotifyInstances:       // fall through
    case areg::FuncIdRange::ServiceLogRegisterScopes:           // fall through
    case areg::FuncIdRange::ServiceLogUpdateScopes:             // fall through
    case areg::FuncIdRange::ServiceLogQueryScopes:              // fall through
    case areg::FuncIdRange::ServiceLogScopesUpdated:            // fall through
    case areg::FuncIdRange::ServiceSaveLogConfiguration:        // fall through
    case areg::FuncIdRange::ServiceLogConfigurationSaved:       // fall through
    case areg::FuncIdRange::ServiceLogMessage:                  // fall through
    case areg::FuncIdRange::ServiceLogUpdateSourceState:        // fall through
    case areg::FuncIdRange::ServiceLogSourceStateUpdated:       // fall through
    case areg::FuncIdRange::ServiceLogRestoreConfiguration:     // fall through
    case areg::FuncIdRange::ServiceLogConfigurationRestored:    // fall through
        break;

    case areg::FuncIdRange::EmptyFunctionId:          // fall through
    default:
        DEBUG_LOG_WARN("The message [ %u ] was not processed on client service side", msgId);
        break;
    }
}

namespace
{
    // Answers a request that cannot be sent with MessageUndelivered to its caller.
    void _reply_undelivered(const ServiceRequestEvent & reqEvent, const Channel & channel)
    {
        ServiceResponseEvent evtError{ RemoteEventFactory::create_request_failed_event(reqEvent.envelope(), channel) };
        if ( evtError.is_valid() )
        {
            evtError.deliver_event();
        }
    }
}

void RouterClient::process_request_event(ServiceRequestEvent& reqEvent)
{
    LOG_SCOPE( areg_ipc_private_RouterClient, process_request_event );

    if ( reqEvent.is_remote() && (is_connection_started() == false) )
    {
        LOG_WARN("The router did not confirm the connection, request [ %u ] fails", reqEvent.request_id());
        _reply_undelivered(reqEvent, mChannel);
    }
    else if ( reqEvent.is_remote() )
    {
        if ( RemoteEventFactory::route_outgoing_message( reqEvent, connection_cookie()) )
        {
            LOG_DBG("Sending [ %u ] event: remote message [ %u ] from source [ %u ] to target [ %u ]"
                      , reqEvent.event_id()
                      , reqEvent.message_id()
                      , reqEvent.header()->source
                      , reqEvent.header()->target);

            send_message(reqEvent.envelope());
        }
        else
        {
            LOG_ERR("Failed to create remote request data with message [ %u ]", reqEvent.request_id() );
        }
    }
    else
    {
        LOG_WARN("Request event with message [ %u ] is not remote, ignoring sending event", reqEvent.request_id());
    }
}

void RouterClient::process_notify_request(ServiceRequestEvent& reqNotifyEvent )
{
    LOG_SCOPE( areg_ipc_private_RouterClient, process_notify_request );

    if ( reqNotifyEvent.is_remote() && (is_connection_started() == false) )
    {
        LOG_WARN("The router did not confirm the connection, notify request [ %u ] fails", reqNotifyEvent.request_id());
        _reply_undelivered(reqNotifyEvent, mChannel);
    }
    else if ( reqNotifyEvent.is_remote() )
    {
        if ( RemoteEventFactory::route_outgoing_message( reqNotifyEvent, connection_cookie()) )
        {
            LOG_DBG("Send [ %u ] event: remote message [ %u ] from source [ %u ] to target [ %u ]"
                      , reqNotifyEvent.event_id()
                      , reqNotifyEvent.message_id()
                      , reqNotifyEvent.header()->source
                      , reqNotifyEvent.header()->target);

            send_message(reqNotifyEvent.envelope());
        }
        else
        {
            LOG_ERR("Failed to create remote notify request message [ %u ]", reqNotifyEvent.request_id() );
        }
    }
    else
    {
        LOG_WARN("Notify request [ %u ] is not remote, ignoring sending event", reqNotifyEvent.request_id());
    }
}


void RouterClient::process_response_event(ServiceResponseEvent& respEvent)
{
    LOG_SCOPE( areg_ipc_private_RouterClient, process_response_event );

    if ( respEvent.is_remote() && (is_connection_started() == false) )
    {
        LOG_WARN("The router did not confirm the connection, response [ %u ] is dropped", respEvent.response_id());
    }
    else if ( respEvent.is_remote() )
    {
        if ( RemoteEventFactory::route_outgoing_message( respEvent, connection_cookie()) )
        {
            LOG_DBG("Forwarding [ %u ] message [ %u ] from source [ %u ] to target [ %u ]"
                      , respEvent.event_id()
                      , respEvent.message_id()
                      , respEvent.header()->source
                      , respEvent.header()->target);

            send_message(respEvent.envelope());
        }
        else
        {
            LOG_ERR("Failed to create remote response message [ %u ]", respEvent.response_id() );
        }
    }
    else
    {
        LOG_WARN("Response event with message [ %u ] is not remote, ignoring", respEvent.response_id());
    }
}

bool RouterClient::post_event(Event & eventElem)
{
    if ( eventElem.is_remote() )
    {
        if ( is_connection_started() )
        {
            return RemoteEventFactory::route_outgoing_message(eventElem, connection_cookie()) && send_message(eventElem.envelope());
        }

        eventElem.set_event_consumer( static_cast<RemoteEventConsumer *>(this) );
    }

    return EventDispatcher::post_event(eventElem);
}

void RouterClient::on_post_exit()
{
    DispatcherThread::on_post_exit();
    mOwner.on_router_client_stopped();
}

void RouterClient::ready_for_events(bool is_ready)
{
    if (is_ready)
    {
        register_consumer_commands();
        DispatcherThread::ready_for_events(true);
        set_connection_state(ServiceClientConnectionBase::ConnectionPhase::DisconnectState);
    }
    else
    {
        DispatcherThread::ready_for_events(false);
        set_connection_state(ServiceClientConnectionBase::ConnectionPhase::ConnectionStopped);
        unregister_consumer_commands();
    }
}

} // namespace areg
