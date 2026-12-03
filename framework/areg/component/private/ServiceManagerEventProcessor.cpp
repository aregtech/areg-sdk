/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        areg/component/private/ServiceManagerEventProcessor.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, The Service Manager processing helper class.
 *
 ************************************************************************/

/************************************************************************
 * Includes
 ************************************************************************/
#include "areg/component/private/ServiceManagerEventProcessor.hpp"

#include "areg/base/FatalError.hpp"
#include "areg/base/IOStream.hpp"
#include "areg/component/ComponentThread.hpp"
#include "areg/component/ComponentLoader.hpp"
#include "areg/component/ProxyAddress.hpp"
#include "areg/component/ProxyBase.hpp"
#include "areg/component/StubAddress.hpp"
#include "areg/component/StubBase.hpp"
#include "areg/component/private/ProxyConnectEvent.hpp"
#include "areg/component/private/StubConnectEvent.hpp"
#include "areg/component/private/ServiceManager.hpp"
#include "areg/ipc/ConnectionConsumer.hpp"
#include "areg/ipc/RegistrationProvider.hpp"

#include "areg/logging/areg_log.h"

DEF_LOG_SCOPE(areg_component_private_ServiceManagerEventProcessor, _register_provider);
DEF_LOG_SCOPE(areg_component_private_ServiceManagerEventProcessor, _unregister_provider);
DEF_LOG_SCOPE(areg_component_private_ServiceManagerEventProcessor, _register_consumer);
DEF_LOG_SCOPE(areg_component_private_ServiceManagerEventProcessor, _unregister_consumer);
DEF_LOG_SCOPE(areg_component_private_ServiceManagerEventProcessor, _send_connected);
DEF_LOG_SCOPE(areg_component_private_ServiceManagerEventProcessor, _send_disconnected);
DEF_LOG_SCOPE(areg_component_private_ServiceManagerEventProcessor, _send_provider_disconnected);
DEF_LOG_SCOPE(areg_component_private_ServiceManagerEventProcessor, unregister_thread_services);
DEF_LOG_SCOPE(areg_component_private_ServiceManagerEventProcessor, unregister_missing_local);

namespace
{
    //!< Ends the process when a service connection notice could not be allocated.
    inline void _check_notice( const areg::Event & notice )
    {
        if ( notice.is_valid( ) == false )
        {
            areg::fatal_error( "out of memory: a service connection notice cannot be created, check the application for a memory leak or the free RAM of the machine" );
        }
    }
}

namespace areg {

ServiceManagerEventProcessor::ServiceManagerEventProcessor()
    : mServerList       ( )
{
}

void ServiceManagerEventProcessor::process_service_event( ServiceManagerEventData::ServiceManagerCommand cmdService
                                                        , const InStream& stream
                                                        , ConnectionProvider& connectProvider
                                                        , RegistrationProvider& registerProvider )
{
    switch ( cmdService )
    {
    case ServiceManagerEventData::ServiceManagerCommand::CMD_ShutdownService:
        {
            mServerList.clear( );
            connectProvider.disconnect_service_host( );
        }
        break;

    case ServiceManagerEventData::ServiceManagerCommand::CMD_RegisterProxy:
        {
            ProxyAddress  addrProxy;
            Channel       channel;
            addrProxy.from_stream(stream) >> channel;
            addrProxy.set_channel( channel );
            if ( addrProxy.is_valid( ) )
            {
                _register_consumer( addrProxy, registerProvider);
            }
        }
        break;

    case ServiceManagerEventData::ServiceManagerCommand::CMD_UnregisterProxy:
        {
            ProxyAddress  addrProxy;
            Channel       channel;
            areg::DisconnectReason reason{areg::DisconnectReason::UndefinedReason};
            addrProxy.from_stream(stream) >> channel >> reason;
            addrProxy.set_channel( channel );
            if ( addrProxy.is_valid( ) )
            {
                _unregister_consumer( addrProxy, reason, registerProvider);
            }
        }
        break;

    case ServiceManagerEventData::ServiceManagerCommand::CMD_RegisterProvider:
        {
            StubAddress   addrstub;
            Channel       channel;
            addrstub.from_stream(stream) >> channel;
            addrstub.set_channel( channel );
            if ( addrstub.is_valid( ) )
            {
                _register_provider( addrstub, registerProvider);
            }
        }
        break;

    case ServiceManagerEventData::ServiceManagerCommand::CMD_UnregisterProvider:
        {
            StubAddress   addrstub;
            Channel       channel;
            areg::DisconnectReason reason{areg::DisconnectReason::UndefinedReason};
            addrstub.from_stream(stream) >> channel >> reason;
            addrstub.set_channel( channel );
            if ( addrstub.is_valid( ) )
            {
                _unregister_provider( addrstub, reason, registerProvider);
            }
        }
        break;

    case ServiceManagerEventData::ServiceManagerCommand::CMD_StartConnection:
        {
            areg::RemoteServiceKind service{ areg::RemoteServiceKind::Unknown };
            uint32_t connectTypes{ static_cast<uint32_t>(areg::ConnectionType::Undefined) };
            stream >> service;
            stream >> connectTypes;

            if (connectProvider.setup_connection_data(service, connectTypes))
            {
                connectProvider.connect_service_host();
            }
        }
        break;

    case ServiceManagerEventData::ServiceManagerCommand::CMD_StopConnection:
        {
            connectProvider.disconnect_service_host( );
        }
        break;

    case ServiceManagerEventData::ServiceManagerCommand::CMD_RegisterConnection:
        {
            for ( ServerList::MAPPOS posMap = mServerList.first_position( ); mServerList.is_valid_position( posMap ); posMap = mServerList.next_position( posMap ) )
            {
                const StubAddress & server = mServerList.key_at( posMap ).address( );
                const ClientList & clientList = mServerList.value_at( posMap );

                if ( server.is_service_public( ) && server.is_local_address( ) && server.is_valid( ) )
                {
                    registerProvider.register_service_provider( server );
                }

                for ( ClientList::LISTPOS pos = clientList.first_position( ); clientList.is_valid_position( pos ); pos = clientList.next_position( pos ) )
                {
                    const ProxyAddress & proxy = clientList.value_at( pos ).address( );
                    if ( proxy.is_service_public( ) && (proxy.is_target_local( ) == false) && proxy.is_valid( ) )
                    {
                        registerProvider.register_service_consumer( proxy );
                    }
                }
            }
        }
        break;

    case ServiceManagerEventData::ServiceManagerCommand::CMD_UnregisterConnection:
    case ServiceManagerEventData::ServiceManagerCommand::CMD_LostConnection:
        {
            // Snapshot to copies; removing from live lists would invalidate iterators.
            ArrayList<StubAddress> stubList;
            ArrayList<ProxyAddress> proxyList;
            for ( ServerList::MAPPOS posMap = mServerList.first_position( ); mServerList.is_valid_position( posMap ); posMap = mServerList.next_position( posMap ) )
            {
                const StubAddress & server = mServerList.key_at( posMap ).address( );
                const ClientList & clientList = mServerList.value_at( posMap );

                if ( server.is_service_public( ) && server.is_remote_address( ) && server.is_valid( ) )
                {
                    stubList.add( server );
                }

                for ( ClientList::LISTPOS pos = clientList.first_position( ); clientList.is_valid_position( pos ); pos = clientList.next_position( pos ) )
                {
                    const ProxyAddress & proxy = clientList.value_at( pos ).address( );
                    if ( proxy.is_service_public( ) && proxy.is_remote_address( ) && proxy.is_valid( ) )
                    {
                        proxyList.add( proxy );
                    }
                }
            }

            areg::DisconnectReason reason { areg::DisconnectReason::ProviderDisconnected };
            if ( cmdService == ServiceManagerEventData::ServiceManagerCommand::CMD_LostConnection )
            {
                reason = areg::DisconnectReason::ServiceLost;
            }

            for ( uint32_t i = 0; i < stubList.size( ); ++i )
            {
                _unregister_provider( stubList[ i ], reason, registerProvider);
            }

            for ( uint32_t i = 0; i < proxyList.size( ); ++i )
            {
                _unregister_consumer( proxyList[ i ], reason, registerProvider);
            }
        }
        break;

    // GCOVR_EXCL_START: the switch lists only the commands this processor receives
    default:
        ASSERT( false );
        break;
    // GCOVR_EXCL_STOP
    }
}

void ServiceManagerEventProcessor::_register_provider( const StubAddress & whichServer, RegistrationProvider& registerProvider)
{
    LOG_SCOPE( areg_component_private_ServiceManagerEventProcessor, _register_provider);

    if ( whichServer.is_local_address( ) && (StubBase::find_stub( whichServer ) == nullptr) )
    {
        // Ignores a local provider that has no object any more.
        LOG_WARN( "Ignoring the registration of the provider [ %s ] that has no object", StubAddress::to_path( whichServer ).as_string( ) );
        return;
    }

    if ( whichServer.is_local_address( ) && whichServer.is_service_public( ) )
    {
        registerProvider.register_service_provider( whichServer );
    }

    ClientList clientList;

#if AREG_LOGGING
    const ServerInfo & server = mServerList.register_provider( whichServer, clientList );
    LOG_DBG( "Server [ %s ] is registered. Connection status [ %s ], there are [ %d ] waiting clients"
               , StubAddress::to_path( server.address( ) ).as_string( )
               , areg::as_string( server.connection_status( ) )
               , clientList.size( ) );
#else   // !AREG_LOGGING
    mServerList.register_provider( whichServer, clientList );
#endif  // !AREG_LOGGING

    for ( ClientList::LISTPOS pos = clientList.first_position( ); clientList.is_valid_position( pos ); pos = clientList.next_position( pos ) )
    {
        const ClientInfo & client{ clientList.value_at( pos ) };
        if ( client.is_connected( ) )
        {
            _send_connected( client.address( ), whichServer );
        }
    }
}

void ServiceManagerEventProcessor::_unregister_provider( const StubAddress & whichServer, const areg::DisconnectReason reason, RegistrationProvider& registerProvider)
{
    LOG_SCOPE( areg_component_private_ServiceManagerEventProcessor, _unregister_provider);

    if ( whichServer.is_local_address( ) && whichServer.is_service_public( ) )
    {
        if ( reason == areg::DisconnectReason::ProviderRejected )
        {
#if AREG_LOGGING
            // Rejected in the network only: the consumers of this process keep the local provider.
            const StubAddress named{ StubBase::registered_address( whichServer ) };
            LOG_ERR( "The provider of role name [ %s ], service [ %s ] is rejected in the network: another process already provides this public role name, or another one with the same number. It serves only the consumers of this process"
                       , named.role_name( ).as_string( )
                       , named.service_name( ).as_string( ) );
#endif  // AREG_LOGGING
            return;
        }

        registerProvider.unregister_service_provider( whichServer, reason );
    }

    ClientList clientList;

#if AREG_LOGGING
    ServerInfo server( mServerList.unregister_provider( whichServer, clientList ) );
    LOG_DBG( "Server [ %s ] is unregistered with reason [ %s ]. The service connection status was [ %s ], there are [ %d ] waiting clients"
               , StubAddress::to_path( server.address( ) ).as_string( )
               , areg::as_string( reason )
               , areg::as_string( server.connection_status( ) )
               , clientList.size( ) );
#else   // AREG_LOGGING
    static_cast<void>(mServerList.unregister_provider( whichServer, clientList ));
#endif  // AREG_LOGGING

    areg::ServiceConnectionState status = areg::service_connection( reason );
    for ( ClientList::LISTPOS pos = clientList.first_position( ); clientList.is_valid_position( pos ); pos = clientList.next_position( pos ) )
    {
        const ClientInfo & client{ clientList.value_at( pos ) };
        if ( client.is_connected( ) )
        {
            _send_disconnected( client.address( ), whichServer, status );
        }
    }
}

void ServiceManagerEventProcessor::_register_consumer( const ProxyAddress & whichClient, RegistrationProvider& registerProvider)
{
    LOG_SCOPE( areg_component_private_ServiceManagerEventProcessor, _register_consumer);

    if ( whichClient.is_local_address( ) && (ProxyBase::find_proxy( whichClient ) == nullptr) )
    {
        // Ignores a local consumer that has no object any more.
        LOG_WARN( "Ignoring the registration of the consumer [ %s ] that has no object", ProxyAddress::to_path( whichClient ).as_string( ) );
        return;
    }

    if ( whichClient.is_local_address( ) && whichClient.is_service_public( ) )
    {
        registerProvider.register_service_consumer( whichClient );
    }

    ClientInfo client;
    const ServerInfo & server = mServerList.register_consumer( whichClient, client );

    LOG_DBG( "Client [ %s ] is registered for server [ %s ], connection status [ %s ]"
               , ProxyAddress::to_path( client.address( ) ).as_string( )
               , StubAddress::to_path( server.address( ) ).as_string( )
               , areg::as_string( client.connection_status( ) ) );

    if ( client.is_connected( ) )
    {
        _send_connected( client.address(), server.address( ) );
    }
    else
    {
        LOG_INFO( "The Proxy [ %s ] has NO CONNECTION yet. Noting to send", ProxyAddress::to_path( client.address( ) ).as_string( ) );
    }
}

void ServiceManagerEventProcessor::_unregister_consumer( const ProxyAddress & whichClient, const areg::DisconnectReason reason, RegistrationProvider& registerProvider)
{
    LOG_SCOPE( areg_component_private_ServiceManagerEventProcessor, _unregister_consumer);

    if ( whichClient.is_local_address( ) && whichClient.is_service_public( ) )
    {
        registerProvider.unregister_service_consumer( whichClient, reason );
    }

    ClientInfo client;

    ServerInfo server = mServerList.unregister_consumer( whichClient, client );
    LOG_DBG( "Client [ %s ] is unregistered from server [ %s ], connection status [ %s ]"
               , ProxyAddress::to_path( client.address( ) ).as_string( )
               , StubAddress::to_path( server.address( ) ).as_string( )
               , areg::as_string( client.connection_status( ) ) );

    // The client is gone, only the server is told.
    if ( client.is_connected( ) )
    {
        _send_provider_disconnected( client.address(), server.address( ), areg::service_connection( reason ) );
    }
    else
    {
        LOG_INFO( "The Proxy [ %s ] has NO CONNECTION. Noting to send", ProxyAddress::to_path( client.address( ) ).as_string( ) );
    }
}

void ServiceManagerEventProcessor::_send_connected( const ProxyAddress & client, const StubAddress & server ) const
{
    LOG_SCOPE( areg_component_private_ServiceManagerEventProcessor, _send_connected );
    if ( server.is_local_address( ) && server.source( ) != areg::SOURCE_UNKNOWN )
    {
        LOG_DBG( "Sending to Stub [ %s ] notification of connected client [ %s ]"
                   , StubAddress::to_path( server ).as_string( )
                   , ProxyAddress::to_path( client ).as_string( ) );

        {
            StubConnectEvent clientConnect( client, server, areg::ServiceConnectionState::Connected );
            _check_notice( clientConnect );
            server.deliver_service_event( clientConnect );  // moves clientConnect into queue
        }
    }

    if ( client.is_local_address( ) && client.source( ) != areg::SOURCE_UNKNOWN )
    {
        LOG_DBG( "Sending to Proxy [ %s ] notification of connection to server [ %s ]"
                   , ProxyAddress::to_path( client ).as_string( )
                   , StubAddress::to_path( server ).as_string( ) );

        {
            ProxyConnectEvent proxyConnect( client, server, areg::ServiceConnectionState::Connected );
            _check_notice( proxyConnect );
            client.deliver_service_event( proxyConnect );  // moves proxyConnect into queue
        }
    }
}

void ServiceManagerEventProcessor::_send_disconnected( const ProxyAddress & client
                                                             , const StubAddress & server
                                                             , const areg::ServiceConnectionState status ) const
{
    LOG_SCOPE( areg_component_private_ServiceManagerEventProcessor, _send_disconnected);

    _send_provider_disconnected( client, server, status );
    if ( client.is_local_address( ) )
    {
        LOG_DBG( "Sending to Proxy [ %s ] notification of disconnection from server [ %s ]"
                   , ProxyAddress::to_path( client ).as_string( )
                   , StubAddress::to_path( server ).as_string( ) );

        ProxyConnectEvent proxyConnect(client, server, status);
        _check_notice( proxyConnect );
        client.deliver_service_event(proxyConnect);
    }
}

void ServiceManagerEventProcessor::_send_provider_disconnected( const ProxyAddress & client
                                                              , const StubAddress & server
                                                              , const areg::ServiceConnectionState status ) const
{
    LOG_SCOPE( areg_component_private_ServiceManagerEventProcessor, _send_provider_disconnected);

    if ( server.is_local_address( ) && server.source( ) != areg::SOURCE_UNKNOWN )
    {
        LOG_DBG( "Sending to Stub [ %s ] notification of disconnected client [ %s ]"
                   , StubAddress::to_path( server ).as_string( )
                   , ProxyAddress::to_path( client ).as_string( ) );

        StubConnectEvent clientConnect(client, server, status);
        _check_notice( clientConnect );
        clientConnect.set_event_priority(areg::EventPriority::HighPrio);
        server.deliver_service_event(clientConnect);
    }
}

void ServiceManagerEventProcessor::unregister_thread_services( const ThreadAddress & thread, areg::DisconnectReason reason, RegistrationProvider & registerProvider )
{
    LOG_SCOPE( areg_component_private_ServiceManagerEventProcessor, unregister_thread_services );

    // The addresses in the registry carry the thread by its number.
    // Snapshot to copies; removing from live lists would invalidate iterators.
    ArrayList<StubAddress> stubList;
    ArrayList<ProxyAddress> proxyList;
    for ( ServerList::MAPPOS posMap = mServerList.first_position( ); mServerList.is_valid_position( posMap ); posMap = mServerList.next_position( posMap ) )
    {
        const StubAddress & server = mServerList.key_at( posMap ).address( );
        const ClientList & clientList = mServerList.value_at( posMap );
        if ( server.is_valid( ) && server.is_local_address( ) && (server.thread( ) == thread) )
        {
            stubList.add( server );
        }

        for ( ClientList::LISTPOS pos = clientList.first_position( ); clientList.is_valid_position( pos ); pos = clientList.next_position( pos ) )
        {
            const ProxyAddress & proxy = clientList.value_at( pos ).address( );
            if ( proxy.is_valid( ) && proxy.is_local_address( ) && (proxy.thread( ) == thread) )
            {
                proxyList.add( proxy );
            }
        }
    }

    LOG_WARN( "Unregistering [ %u ] providers and [ %u ] consumers of the abandoned thread [ %s ]", stubList.size( ), proxyList.size( ), thread.name( ).as_string( ) );

    for ( uint32_t i = 0; i < stubList.size( ); ++ i )
    {
        _unregister_provider( stubList[ i ], reason, registerProvider );
    }

    for ( uint32_t i = 0; i < proxyList.size( ); ++ i )
    {
        _unregister_consumer( proxyList[ i ], reason, registerProvider );
    }
}

void ServiceManagerEventProcessor::unregister_by_number( uint32_t number, const ITEM_ID & cookie, areg::DisconnectReason reason, bool provider, RegistrationProvider & registerProvider )
{
    for ( ServerList::MAPPOS posMap = mServerList.first_position( ); mServerList.is_valid_position( posMap ); posMap = mServerList.next_position( posMap ) )
    {
        const ServerInfo & server = mServerList.key_at( posMap );
        if ( provider )
        {
            if ( server.is_connected( ) && (static_cast<uint32_t>(server.address( )) == number) && (server.address( ).cookie( ) == cookie) )
            {
                const StubAddress found{ server.address( ) };
                _unregister_provider( found, reason, registerProvider );
                return;
            }

            continue;
        }

        const ClientList & clientList = mServerList.value_at( posMap );
        for ( ClientList::LISTPOS pos = clientList.first_position( ); clientList.is_valid_position( pos ); pos = clientList.next_position( pos ) )
        {
            const ProxyAddress & proxy = clientList.value_at( pos ).address( );
            if ( (static_cast<uint32_t>(proxy) == number) && (proxy.cookie( ) == cookie) )
            {
                const ProxyAddress found{ proxy };
                _unregister_consumer( found, reason, registerProvider );
                return;
            }
        }
    }
}

void ServiceManagerEventProcessor::register_local_consumer( const ProxyAddress & whichClient, RegistrationProvider & registerProvider )
{
    _register_consumer( whichClient, registerProvider );
}

void ServiceManagerEventProcessor::unregister_missing_local( RegistrationProvider & registerProvider )
{
    LOG_SCOPE( areg_component_private_ServiceManagerEventProcessor, unregister_missing_local );

    // Snapshot to copies; removing from live lists would invalidate iterators.
    ArrayList<StubAddress> stubList;
    ArrayList<ProxyAddress> proxyList;
    for ( ServerList::MAPPOS posMap = mServerList.first_position( ); mServerList.is_valid_position( posMap ); posMap = mServerList.next_position( posMap ) )
    {
        const ServerInfo & server = mServerList.key_at( posMap );
        const ClientList & clientList = mServerList.value_at( posMap );
        if ( server.is_connected( ) && server.address( ).is_local_address( ) && (StubBase::find_stub( server.address( ) ) == nullptr) )
        {
            stubList.add( server.address( ) );
        }

        for ( ClientList::LISTPOS pos = clientList.first_position( ); clientList.is_valid_position( pos ); pos = clientList.next_position( pos ) )
        {
            const ProxyAddress & proxy = clientList.value_at( pos ).address( );
            if ( proxy.is_local_address( ) && (ProxyBase::find_proxy( proxy ) == nullptr) )
            {
                proxyList.add( proxy );
            }
        }
    }

    LOG_WARN( "Unregistering [ %u ] local providers and [ %u ] local consumers that have no object", stubList.size( ), proxyList.size( ) );

    for ( uint32_t i = 0; i < stubList.size( ); ++ i )
    {
        _unregister_provider( stubList[ i ], areg::DisconnectReason::ProviderDisconnected, registerProvider );
    }

    for ( uint32_t i = 0; i < proxyList.size( ); ++ i )
    {
        _unregister_consumer( proxyList[ i ], areg::DisconnectReason::ConsumerDisconnected, registerProvider );
    }
}

} // namespace areg
