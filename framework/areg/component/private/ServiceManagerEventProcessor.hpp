#ifndef AREG_COMPONENT_PRIVATE_SERVICEMANAGEREVENTPROCESSOR_HPP
#define AREG_COMPONENT_PRIVATE_SERVICEMANAGEREVENTPROCESSOR_HPP
/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        areg/component/private/ServiceManagerEventProcessor.hpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, The Service Manager processing helper class.
 *
 ************************************************************************/

 /************************************************************************
  * Include files
  ************************************************************************/
#include "areg/base/areg_global.h"

#include "areg/component/private/ServerList.hpp"
#include "areg/component/private/ServiceManagerEvents.hpp"
namespace areg {

/************************************************************************
 * Dependencies
 ************************************************************************/
class ConnectionProvider;
class RegistrationProvider;
class ProxyAddress;
class StubAddress;
class InStream;

//////////////////////////////////////////////////////////////////////////
// ServiceManagerEventProcessor class declaration
//////////////////////////////////////////////////////////////////////////
/**
 * \brief   Processes service manager events including server/client registration, connection
 *          status, and thread management.
 **/
class ServiceManagerEventProcessor
{
//////////////////////////////////////////////////////////////////////////
// Constructor / Destructor
//////////////////////////////////////////////////////////////////////////
public:
    /**
     * \brief   Initializes an empty processor.
     **/
    ServiceManagerEventProcessor();

//////////////////////////////////////////////////////////////////////////
// Attributes and operations
//////////////////////////////////////////////////////////////////////////
public:

    /**
     * \brief   Processes a service manager event.
     *
     * \param   cmdService          The service manager command to process.
     * \param   stream              The stream to deserialize data from.
     * \param   connectProvider     The connection provider to forward connection requests.
     * \param   registerProvider    The registration provider to forward register requests.
     **/
    void process_service_event( ServiceManagerEventData::ServiceManagerCommand cmdService
                            , const InStream & stream
                            , ConnectionProvider& connectProvider
                            , RegistrationProvider & registerProvider );

    /**
     * \brief   Unregisters every local provider and consumer whose address names one of the
     *          threads, and notifies their peers that they are disconnected.
     * \param   threads             The names of the threads.
     * \param   reason              The disconnect reason sent to the peers.
     * \param   registerProvider    The provider to send notification.
     **/
    void unregister_thread_services( const ThreadAddress & thread, areg::DisconnectReason reason, RegistrationProvider & registerProvider );

    /**
     * \brief   Unregisters the registered provider or consumer of the address number and cookie.
     *          Does nothing if no such address is registered.
     * \param   number              The number of the address.
     * \param   cookie              The cookie of the address.
     * \param   reason              The disconnect reason.
     * \param   provider            True to unregister a provider, false to unregister a consumer.
     * \param   registerProvider    The provider to send notification.
     **/
    void unregister_by_number( uint32_t number, const ITEM_ID & cookie, areg::DisconnectReason reason, bool provider, RegistrationProvider & registerProvider );

    /**
     * \brief   Unregisters every connected local provider and every local consumer that has no object.
     * \param   registerProvider    The provider to send notification.
     **/
    void unregister_missing_local( RegistrationProvider & registerProvider );

    /**
     * \brief   Registers a local consumer whose register request could not be posted.
     * \param   whichClient         The address of the consumer.
     * \param   registerProvider    The provider to send notification.
     **/
    void register_local_consumer( const ProxyAddress & whichClient, RegistrationProvider & registerProvider );

//////////////////////////////////////////////////////////////////////////
// Hidden calls
//////////////////////////////////////////////////////////////////////////
private:

    /**
     * \brief   Registers a service provider and sends connection notification.
     *
     * \param   whichServer         The server address to register.
     * \param   registerProvider    The provider to send notification.
     **/
    void _register_provider( const StubAddress & whichServer, RegistrationProvider& registerProvider );

    /**
     * \brief   Unregisters a service provider and sends disconnection notification.
     *
     * \param   whichServer         The server address to unregister.
     * \param   reason              The disconnect reason.
     * \param   registerProvider    The provider to send notification.
     **/
    void _unregister_provider( const StubAddress & whichServer, const areg::DisconnectReason reason, RegistrationProvider& registerProvider);

    /**
     * \brief   Registers a service consumer and sends connection notification.
     *
     * \param   whichClient         The client address to register.
     * \param   registerProvider    The provider to send notification.
     **/
    void _register_consumer( const ProxyAddress & whichClient, RegistrationProvider& registerProvider);

    /**
     * \brief   Unregisters a service consumer and sends disconnection notification.
     *
     * \param   whichClient         The client address to unregister.
     * \param   reason              The disconnect reason.
     * \param   registerProvider    The provider to send notification.
     **/
    void _unregister_consumer( const ProxyAddress & whichClient, const areg::DisconnectReason reason, RegistrationProvider& registerProvider);

    /**
     * \brief   Sends client connected notification event.
     *
     * \param   client      The client address.
     * \param   server      The server address.
     **/
    void _send_connected( const ProxyAddress & client, const StubAddress & server ) const;

    /**
     * \brief   Sends client disconnected notification event.
     *
     * \param   client      The client address.
     * \param   server      The server address.
     * \param   status      The service connection status.
     **/
    void _send_disconnected( const ProxyAddress & client, const StubAddress & server, const areg::ServiceConnectionState status ) const;

    /**
     * \brief   Sends the client disconnected notification event to the server only.
     *
     * \param   client      The client address.
     * \param   server      The server address.
     * \param   status      The service connection status.
     **/
    void _send_provider_disconnected( const ProxyAddress & client, const StubAddress & server, const areg::ServiceConnectionState status ) const;

//////////////////////////////////////////////////////////////////////////
// Member variables
//////////////////////////////////////////////////////////////////////////
private:
    /**
     * \brief   The Map of Server Info object as a Key and Client Info List as Values
     **/
    ServerList              mServerList;

//////////////////////////////////////////////////////////////////////////
// Forbidden calls
//////////////////////////////////////////////////////////////////////////
private:
    AREG_NOCOPY_NOMOVE( ServiceManagerEventProcessor );
};

} // namespace areg
#endif  // AREG_COMPONENT_PRIVATE_SERVICEMANAGEREVENTPROCESSOR_HPP
