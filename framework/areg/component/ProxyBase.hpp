#ifndef AREG_COMPONENT_PROXYBASE_HPP
#define AREG_COMPONENT_PROXYBASE_HPP
/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2027 Aregtech (Artak Avetyan)
 * \file        areg/component/ProxyBase.hpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit 
 * \author      Artak Avetyan
 * \brief       Areg Platform, Proxy Base class.
 *              All Proxy classes should derive from this class and
 *              extend functionalities.
 *              This class is pure virtual and cannot be instantiated.
 *              Derive this class and override pure virtual methods.
 *
 ************************************************************************/
/************************************************************************
 * Include files.
 ************************************************************************/
#include "areg/base/areg_global.h"
#include "areg/base/CommonDefs.hpp"
#include "areg/base/HashMap.hpp"
#include "areg/base/ArrayList.hpp"
#include "areg/base/ResourceListMap.hpp"
#include "areg/base/ResourceMap.hpp"
#include "areg/component/ProxyEvent.hpp"
#include "areg/component/ProxyAddress.hpp"

#include "areg/component/ServiceDefs.hpp"
#include "areg/component/StubAddress.hpp"
#include "areg/component/ServiceRequestEvent.hpp"

#include <atomic>
#include <functional>
#include <memory>

/************************************************************************
 * Dependencies
 ************************************************************************/
namespace areg {
    class NotificationConsumer;
    class NotificationEventData;
    class ServiceResponseEvent;
    class RemoteResponseEvent;
    class NotificationEvent;
    class DispatcherThread;
    class ProxyListener;
#if AREG_LOGGING
    class CallText;
#endif  // AREG_LOGGING
    class SharedBuffer;
    class ProxyEvent;
    class ProxyBase;
    class Version;
}

/************************************************************************
 * Global types
 ************************************************************************/
/**
 * \brief   Function type to create a Proxy object.
 *          roleName    The role name of servicing component to connect.
 *          ownerThread The instance of thread to dispatch messages.
 *                      If nullptr, uses current component thread.
 **/
using FuncCreateProxy = std::function< areg::ProxyBase* ( const areg::String & /*roleName*/, areg::DispatcherThread * /*ownerThread*/ ) >;

namespace areg {
//////////////////////////////////////////////////////////////////////////
// ProxyBase class declaration
//////////////////////////////////////////////////////////////////////////
/**
 * \brief   Base class for proxy objects that mediate client communication with remote services.
 *          Manages client-server connections, notification subscriptions, response routing, and
 *          attribute caching across multiple clients within a single thread.
 **/
class AREG_API ProxyBase  : public    ProxyEventConsumer
{
    friend class RemoteEventFactory;
    friend class SystemController;

    AREG_API_CONST static constexpr uint32_t CONNECTION_ID{ static_cast<uint32_t>(areg::FuncIdRange::ResponseServiceProviderConnection) };

//////////////////////////////////////////////////////////////////////////
// Internal classes, types and constants
//////////////////////////////////////////////////////////////////////////
private:
    //////////////////////////////////////////////////////////////////////////
    // ProxyBase::Listener class declaration
    //////////////////////////////////////////////////////////////////////////
    /**
     * \brief   Internal listener object for forwarding response and update notifications to
     *          clients; contains message ID, sequence number, and client reference.
     **/
    struct AREG_API Listener
    {
    //////////////////////////////////////////////////////////////////////////
    // ProxyBase::Listener class, Constructors / Destructor
    //////////////////////////////////////////////////////////////////////////
    public:
        Listener() = default;

        Listener(const Listener& src) = default;

        Listener(Listener&& src) = default;

        ~Listener() = default;

        /**
         * \brief   Initializes listener with message ID, sequence number, and client callback.
         **/
        inline constexpr Listener(const SequenceNumber & seqNr, NotificationConsumer * caller) noexcept;

    // ProxyBase::Listener class, Basic operators
    //////////////////////////////////////////////////////////////////////////
    public:

        ProxyBase::Listener & operator = ( const ProxyBase::Listener & src ) noexcept = default;

        ProxyBase::Listener & operator = ( ProxyBase::Listener && src ) noexcept = default;

        [[nodiscard]]
        inline constexpr bool operator == ( const ProxyBase::Listener & other ) const noexcept;

    //////////////////////////////////////////////////////////////////////////
    // Member variables
    //////////////////////////////////////////////////////////////////////////
    public:
        /**
         * \brief   Sequence number of listener. Attribute update listeners should have zero sequence number
         **/
        SequenceNumber          mSequenceNr{ areg::SEQUENCE_NUMBER_NOTIFY };
        /**
         * \brief   Pointer to notification event listener object, which should be instance of Proxy client.
         **/
        NotificationConsumer*   mListener{ nullptr };
        /**
         * \brief   The request a waiting caller sent; 0 for a subscription.
         **/
        uint32_t                mRequestId{ 0u };
    };

    //////////////////////////////////////////////////////////////////////////
    // ProxyBase::ProxyListenerList and ProxyListenerMap definitions
    //////////////////////////////////////////////////////////////////////////
    /************************************************************************
     * \brief   Flat list of listeners for a single message ID.
     ************************************************************************/
    using ProxyListenerList = ArrayList<ProxyBase::Listener>;

    //////////////////////////////////////////////////////////////////////////
    // ProxyBase::ProxyConnectList definition
    //////////////////////////////////////////////////////////////////////////
    /************************************************************************
     * \brief   Proxy Connected client List class to handle connect and disconnect service.
     ************************************************************************/
    using ProxyConnectList  = ArrayList<ProxyListener *>;

    /************************************************************************
     * \brief   One listener list per response, broadcast and attribute, by listener slot.
     ************************************************************************/
    using ProxyListenerSlots= ListenerSlots<ProxyListenerList>;

    //////////////////////////////////////////////////////////////////////////
    // ProxyBase::ProxyMap class declaration.
    //////////////////////////////////////////////////////////////////////////
    /************************************************************************
     * \details Proxy map is used to keep control of instantiated resource.
     *          As well as to lookup for already existing instance or proxy
     *          in the same thread. As a Key, it is using Proxy Address
     *          and value is instance of Proxy.
     ************************************************************************/
    /**
     * \brief   Proxy hash map
     **/
    using MapProxy          = HashMap<uint32_t, std::shared_ptr<ProxyBase>>;
    /**
     * \brief   Proxy resource map helper.
     **/
    using ImplProxyResource = ResourceMapImpl<uint32_t, std::shared_ptr<ProxyBase>>;

    /**
     * \brief   ProxyBase::MapProxyResource
     *          Proxy Resource Map declaration to keep controlling of all instantiated Proxy objects.
     *          ProxyAddress  The Key of Resource map is a Proxy address object.
     *          ProxyBase     The Values are pointers of Proxy object.
     *          ProxyMap      The type of Hash Mapping object used as container
     **/
    using MapProxyResource  = ConcurrentResourceMap<uint32_t, std::shared_ptr<ProxyBase>, MapProxy, ImplProxyResource>;

    //////////////////////////////////////////////////////////////////////////
    // ProxyBase::ThreadProxyList internal class declaration
    //////////////////////////////////////////////////////////////////////////
    /************************************************************************
     * \brief   The list of proxies. Used to save in Map List.
     ************************************************************************/
    using ThreadProxyList   = ArrayList<std::shared_ptr<ProxyBase>>;

    //////////////////////////////////////////////////////////////////////////
    // ProxyBase::ImplThreadProxyMap internal class declaration
    //////////////////////////////////////////////////////////////////////////
    /**
     * \brief   Helper class for managing maps of thread-local proxy lists.
     **/
    class ImplThreadProxyMap : public ResourceListMapImpl<uint32_t, std::shared_ptr<ProxyBase>, ThreadProxyList>
    {
    public:
        /**
         * \brief   Called when all resources are removed from the map.
         **/
        inline void impl_clean_list( const uint32_t & /* Key */, ThreadProxyList & /* List */ ) noexcept
        {
        }

        /**
         * \brief   Adds a proxy object to the given list.
         *
         * \param   List        The list of proxy objects to add to.
         * \param   Resource    The proxy object to add.
         **/
        inline void impl_add_resource( ThreadProxyList & List, std::shared_ptr<ProxyBase> Resource )
        {
            if ( Resource != nullptr )
            {
                List.add_if_unique( Resource );
            }
        }
        
        /**
         * \brief   Removes a proxy object from the given list.
         *
         * \param   List        The list of proxy objects to remove from.
         * \param   Resource    The proxy object to remove.
         * \return  True if the resource was found and removed; false otherwise.
         **/
        inline bool impl_remove_resource( ThreadProxyList & List, std::shared_ptr<ProxyBase> Resource ) noexcept
        {
            return (Resource != nullptr ? List.remove_elem( Resource, 0 ) : false);
        }
    };

    /**
     * \brief   The integer hash map which values are list of proxies.
     **/
    using MapThreadProxy    = IntegerHashMap<ThreadProxyList>;

    /**
     * \brief   The Map of the list, where the key is a magic number and values are list of proxies.
     **/
    using MapThreadProxyList= ConcurrentResourceListMap<uint32_t, std::shared_ptr<ProxyBase>, ThreadProxyList, MapThreadProxy, ImplThreadProxyMap>;

protected:
    //////////////////////////////////////////////////////////////////////////
    // ProxyBase::ServiceAvailableEvent internal class declaration
    //////////////////////////////////////////////////////////////////////////
    /**
     * \brief   Event sent to notify a client when a service becomes available, even if instantiated
     *          in a different thread.
     **/
    class AREG_API ServiceAvailableEvent : public Event
    {
    //////////////////////////////////////////////////////////////////////////
    // Constructor/ Destructor
    //////////////////////////////////////////////////////////////////////////
    public:
        /**
         * \brief   Initializes the event to notify the given consumer of service availability.
         **/
        explicit ServiceAvailableEvent( NotificationConsumer & consumer );

        ServiceAvailableEvent(const ServiceAvailableEvent& /*src*/) = default;

        ServiceAvailableEvent(ServiceAvailableEvent&& /*src*/) noexcept = default;

        ~ServiceAvailableEvent() override = default;

    //////////////////////////////////////////////////////////////////////////
    // Attributes
    //////////////////////////////////////////////////////////////////////////
    public:
        /**
         * \brief   Returns the client to notify of the service availability.
         **/
        [[nodiscard]]
        inline NotificationConsumer& consumer() const noexcept;

    //////////////////////////////////////////////////////////////////////////
    // Forbidden calls
    //////////////////////////////////////////////////////////////////////////
    private:
        ServiceAvailableEvent() = delete;
    };

//////////////////////////////////////////////////////////////////////////
// ProxyBase class static methods
//////////////////////////////////////////////////////////////////////////
public:
    /**
     * \brief   Finds or creates a proxy object, registering it in the current thread or specified
     *          owner thread, and increments the reference count on subsequent calls. A proxy that
     *          cannot be allocated ends the process with an out of memory fatal error.
     *
     * \param   roleName            The role name of the server component.
     * \param   serviceIfData       The service interface data containing name and version.
     * \param   connect             The listener to notify when server accepts the proxy connection.
     * \param   funcCreate          The function pointer to instantiate the proxy object if not yet registered.
     * \param   ownerThread         The dispatcher thread name where messages are dispatched. If empty, searches in the current thread.
     * \return  Returns a shared pointer to the proxy object.
     **/
    [[nodiscard]]
    static std::shared_ptr<ProxyBase> acquire_proxy( const String & roleName
                                                   , const areg::InterfaceData & serviceIfData
                                                   , ProxyListener & connect
                                                   , FuncCreateProxy funcCreate
                                                   , const String & ownerThread = String::empty_string() );

    /**
     * \brief   Finds or creates a proxy object, registering it in the current thread or specified
     *          owner thread, and increments the reference count on subsequent calls. A proxy that
     *          cannot be allocated ends the process with an out of memory fatal error.
     *
     * \param   roleName            The role name of the server component.
     * \param   serviceIfData       The service interface data containing name and version.
     * \param   connect             The listener to notify when server accepts the proxy connection.
     * \param   funcCreate          The function pointer to instantiate the proxy object if not yet registered.
     * \param   ownerThread         The dispatcher thread unique number. If 0, searches in the current thread.
     * \return  Returns a shared pointer to the proxy object.
     **/
    [[nodiscard]]
    static std::shared_ptr<ProxyBase> acquire_proxy( const String & roleName
                                                   , const areg::InterfaceData & serviceIfData
                                                   , ProxyListener & connect
                                                   , FuncCreateProxy funcCreate
                                                   , const UniqueNumber ownerThread );

    /**
     * \brief   Finds or creates a proxy object in the specified dispatcher thread, and increments
     *          the reference count on subsequent calls. A proxy that cannot be allocated ends the
     *          process with an out of memory fatal error.
     *
     * \param   roleName            The role name of the server component.
     * \param   serviceIfData       The service interface data containing name and version.
     * \param   connect             The listener to notify when server accepts the proxy connection.
     * \param   funcCreate          The function pointer to instantiate the proxy object if not yet registered.
     * \param   ownerThread         The dispatcher thread where messages are dispatched.
     * \return  Returns a shared pointer to the proxy object.
     * \note    Overload that takes a thread reference instead of thread name.
     **/
    [[nodiscard]]
    static std::shared_ptr<ProxyBase> acquire_proxy( const String & roleName
                                                   , const areg::InterfaceData & serviceIfData
                                                   , ProxyListener & connect
                                                   , FuncCreateProxy funcCreate
                                                   , DispatcherThread & ownerThread );

    /**
     * \brief   Searches the proxy registry and returns the proxy object at the specified address.
     *
     * \param   proxyAddress    The address of the proxy object to find.
     * \return  Returns a shared pointer to the proxy object if found; otherwise returns nullptr.
     **/
    [[nodiscard]]
    static inline std::shared_ptr<ProxyBase> find_proxy( const ProxyAddress & proxyAddress );

    /**
     * \brief   Searches the proxy registry and returns the proxy object at the specified unique proxy number.
     *
     * \param   proxyId    The unique ID of the proxy object to find.
     * \return  Returns a shared pointer to the proxy object if found; otherwise returns nullptr.
     **/
    [[nodiscard]]
    static inline std::shared_ptr<ProxyBase> find_proxy( const UniqueNumber proxyId );

    /**
     * \brief   Populates the output list with all proxy objects registered in the specified thread.
     *
     * \param   ownerThread         The thread from which to retrieve proxies.
     * \param[out] threadProxyList     Receives the list of proxies created in the specified thread.
     * \return  Returns the number of proxies added to the list.
     **/
    static int32_t find_thread_proxies( DispatcherThread & ownerThread, ArrayList<std::shared_ptr<ProxyBase>> & threadProxyList );

    /**
     * \brief   Creates a remote response event indicating request delivery or processing failure.
     *          Returns an invalid Event if no proxy is found for the given target address.
     *
     * \param   target      The address of the target proxy to receive the failure event.
     * \param   msgId       The message ID of the failed request.
     * \param   kind        The kind of the message ID of the failed request.
     * \param   errCode     The error code indicating the failure reason.
     * \param   seqNr       The sequence number associated with the request.
     * \return  A ServiceResponseEvent value; check is_valid() before use.
     **/
    [[nodiscard]]
    static ServiceResponseEvent request_failure_event(const ProxyAddress & target, uint32_t msgId, areg::CallType kind, areg::ResultType errCode, const SequenceNumber & seqNr);

    /**
     * \brief   Acquires a lock on proxy resources for thread-safe access to the proxy registry.
     **/
    static inline void lock_resource() noexcept;

    /**
     * \brief   Releases the lock on proxy resources.
     **/
    static inline void unlock_resource() noexcept;

//////////////////////////////////////////////////////////////////////////
// ProxyBase class, Constructor / Destructor.
//////////////////////////////////////////////////////////////////////////
protected:
    /**
     * \brief   Initializes the proxy with the server component role name, service interface data,
     *          and optional owner thread.
     *
     * \param   roleName            The role name of the server component to connect to.
     * \param   serviceIfData       The service interface structure containing interface metadata.
     * \param   ownerThread         The thread that owns this proxy and dispatches its messages. If
     *                              nullptr, uses the current thread.
     **/
    ProxyBase( const String & roleName, const areg::InterfaceData & serviceIfData, DispatcherThread * ownerThread = nullptr );

public:
    virtual ~ProxyBase() = default;

//////////////////////////////////////////////////////////////////////////
// Attributes
//////////////////////////////////////////////////////////////////////////
public:

    /**
     * \brief   Returns the address of this proxy.
     **/
    [[nodiscard]]
    inline const ProxyAddress & proxy_address() const noexcept;

    /**
     * \brief   Returns the address of the target stub service.
     **/
    [[nodiscard]]
    inline const StubAddress & stub_address() const noexcept;

    /**
     * \brief   Returns true if the server has accepted the proxy connection; false otherwise.
     **/
    [[nodiscard]]
    inline bool is_connected() const noexcept;

    /**
     * \brief   Returns the current connection status of the proxy.
     **/
    [[nodiscard]]
    inline areg::ServiceConnectionState connection_status() const noexcept;

    /**
     * \brief   Returns true if at least one listener is registered for the entry.
     *
     * \param   kind        Response, Broadcast or Attribute. Any other kind has no listener.
     * \param   index       The index of the entry in its kind.
     **/
    [[nodiscard]]
    bool has_any_listener(areg::CallType kind, uint32_t index) const noexcept;

    /**
     * \brief   Returns true if at least one subscriber is registered for the update notifications of the entry.
     *
     * \param   kind        Response, Broadcast or Attribute. Any other kind has no subscriber.
     * \param   index       The index of the entry in its kind.
     **/
    [[nodiscard]]
    bool has_notification_listener(areg::CallType kind, uint32_t index) const noexcept;

    /**
     * \brief   Returns the dispatcher thread that owns this proxy.
     **/
    [[nodiscard]]
    inline DispatcherThread & proxy_dispatcher_thread() const noexcept;

#ifdef DEBUG

    /**
     * \brief   Returns the number of listeners registered in this proxy.
     **/
    [[nodiscard]]
    inline uint32_t listener_count() const noexcept;

#endif // DEBUG


//////////////////////////////////////////////////////////////////////////
// Public Operations
//////////////////////////////////////////////////////////////////////////
public:

    /**
     * \brief   Decrements the proxy reference count. When the count reaches zero, unregisters the
     *          proxy, notifies the server of disconnection, and deletes the proxy.
     *
     * \param   connect     The listener to notify when the proxy is fully disconnected.
     **/
    void free_proxy( ProxyListener & connect );

    /**
     * \brief   Stops the proxy when the owning thread completes. Notifies all clients of
     *          disconnection, removes all listeners, and releases resources.
     **/
    void stop_proxy();

    /**
     * \brief   Removes this proxy from the proxy map and from the thread proxy map, so that
     *          acquire_proxy() can no longer hand it out. Called when the owner dispatcher
     *          thread is released: mDispatcherThread is a reference to it, and a proxy left
     *          in the maps would carry a released thread behind it. Does nothing if the
     *          proxy is not registered, or if another proxy is registered with its address.
     *          The last shared reference destroys the object.
     **/
    void detach_from_registry();

    /**
     * \brief   Registers or updates a notification listener. Requests the stub to start notifications
     *          if this is the first listener, or sends an immediate update if listeners already exist.
     *
     * \param   kind            Response, Broadcast or Attribute. Any other kind is ignored.
     * \param   index           The index of the entry in its kind. An index out of range is ignored.
     * \param   caller          The notification consumer to register.
     * \param   alwaysNotify    If true, sends a notification even if one is already pending; if
     *                          false, skips redundant notifications.
     **/
    void set_notification(areg::CallType kind, uint32_t index, NotificationConsumer* caller, bool alwaysNotify = false);

    /**
     * \brief   Removes the subscription of the consumer to the entry.
     *
     * \param   kind        Response, Broadcast or Attribute.
     * \param   index       The index of the entry in its kind.
     * \param   caller      The notification consumer to remove.
     **/
    void clear_notification(areg::CallType kind, uint32_t index, NotificationConsumer* caller);

    /**
     * \brief   Clears all notifications for the specified listener and unregisters it.
     *          The service connection notification is not affected, the caller keeps
     *          being informed when the service provider goes down and comes back.
     * \param   caller      The notification consumer object to unregister.
     **/
    inline void clear_all_notifications(NotificationConsumer& caller);

protected:
/************************************************************************/
// ProxyEventConsumer interface overrides. Should be implemented
/************************************************************************/

    /**
     * \brief   Processes a response event received from the stub. Must be overridden by derived classes.
     *
     * \param   eventElem       The service response event containing response data and metadata from the stub.
     **/
    void process_response_event(ServiceResponseEvent& eventElem) override = 0;

/************************************************************************/
// ProxyBase overrides. Should be implemented.
/************************************************************************/

    /**
     * \brief   Creates a service availability event for a new client.
     *          Must be overridden by derived classes.
     *
     * \param   consumer    The consumer to receive the service availability event.
     * \return  Returns a valid pointer to the created event; otherwise nullptr.
     **/
    [[nodiscard]]
    virtual ProxyBase::ServiceAvailableEvent create_service_available( NotificationConsumer & consumer ) = 0;

    /**
     * \brief   Creates a notification event to deliver to client objects.
     *          Must be overridden by derived classes.
     *
     * \param   data    The notification event data containing client notification information.
     * \return  Returns the newly created notification event object.
     **/
    [[nodiscard]]
    virtual NotificationEvent create_client_notification( const NotificationEventData & data ) const = 0;

    /**
     * \brief   Creates a request event to send to the stub.
     *          Must be overridden by derived classes.
     *
     * \param   args        The buffer containing serialized request arguments.
     * \param   reqId       The ID of the request call.
     * \return  Returns a valid pointer to the created request event.
     **/
    [[nodiscard]]
    virtual ServiceRequestEvent create_request( const areg::SharedBuffer & args, uint32_t reqId ) = 0;

    /**
     * \brief   Creates a request event with pre-allocate space to serialize data send to the stub.
     *          Must be overridden by derived classes.
     *
     * \param   reqId       The ID of the request call.
     * \param   reserve     Payload bytes to reserve after the header for the serialized parameters.
     * \return  A typed empty request event; check is_valid() before use.
     **/
    [[nodiscard]]
    virtual ServiceRequestEvent create_request( uint32_t reqId, uint32_t reserve ) = 0;

    /**
     * \brief   Creates a request event to start or stop receiving update notifications.
     *          Must be overridden by derived classes.
     *
     * \param   msgId       The message ID to subscribe or unsubscribe. Should be an attribute or
     *                      response ID.
     * \param   reqType     The type of notification request (subscribe or unsubscribe).
     * \param   kind        The kind of the message ID: Attribute, Broadcast, Response, or Interface to remove all.
     * \return  Returns a valid pointer to the created request event.
     **/
    [[nodiscard]]
    virtual ServiceRequestEvent create_notification_request( uint32_t msgId, areg::RequestType reqType, areg::CallType kind ) = 0;

    /**
     * \brief   Creates an error response event when a remote request fails to reach the target.
     *          Base returns an invalid ServiceResponseEvent. Override in generated proxies.
     *
     * \param   addrProxy       The address of the proxy that sent the failed request.
     * \param   msgId           The message ID of the failed request.
     * \param   kind            The kind of the message ID of the failed request.
     * \param   reason          The failure reason code.
     * \param   seqNr           The sequence number of the failed request.
     * \return  A ServiceResponseEvent value; check is_valid() before use.
     **/
    [[nodiscard]]
    virtual ServiceResponseEvent create_request_failed( const ProxyAddress & addrProxy, uint32_t msgId, areg::CallType kind, areg::ResultType reason, const SequenceNumber & seqNr ) const = 0;

#if AREG_LOGGING
    /**
     * \brief   Returns the text that identifies this consumer in the logs, as the connected provider sees it.
     **/
    [[nodiscard]]
    CallText log_consumer() const noexcept;

    /**
     * \brief   Returns the text that identifies a call of this consumer in the logs of both sides.
     *
     * \param   seqNr   The sequence number of the call.
     **/
    [[nodiscard]]
    CallText log_call( const SequenceNumber & seqNr ) const noexcept;

    /**
     * \brief   Called before a request is sent, to log it. The base does nothing.
     *
     * \param   msgId   The ID of the request.
     * \param   seqNr   The sequence number of the call; areg::SEQUENCE_NUMBER_ANY if the request
     *                  has no response.
     **/
    virtual void on_request_sending( uint32_t msgId, const SequenceNumber & seqNr ) noexcept;

    /**
     * \brief   Called when the proxy is connected or disconnected, before its clients are notified,
     *          to log it. The base does nothing.
     *
     * \param   status  The new connection status.
     **/
    virtual void on_connection_changed( areg::ServiceConnectionState status ) noexcept;
#endif  // AREG_LOGGING

/************************************************************************/
// ProxyEventConsumer interface overrides.
/************************************************************************/
    /**
     * \brief   Processes a proxy-specific event. Called when a proxy event is dispatched.
     *
     * \param   eventElem       The proxy event to process.
     **/
    void process_proxy_event( ProxyEvent & eventElem ) override;

    /**
     * \brief   Processes a generic event that is not a proxy event. Called when such an event is
     *          dispatched.
     *
     * \param   eventElem       The generic event to process.
     **/
    void process_generic_event( Event & eventElem ) override;

    /**
     * \brief   Called when the server connection status changes. Updates proxy connection state.
     *
     * \param   server      The address of the stub service.
     * \param   channel     The communication channel used for delivery.
     * \param   status      The new connection status. Must be Connected to send messages.
     **/
    void service_connection_updated( const StubAddress & server, const Channel & channel, areg::ServiceConnectionState status ) override;

/************************************************************************/
// ProxyBase interface overrides
/************************************************************************/

    /**
     * \brief   Processes a service availability notification for a client.
     *
     * \param   consumer        The consumer to notify of service availability.
     **/
    virtual void process_available_event( NotificationConsumer & consumer );

    /**
     * \brief   Removes a listener and all its associated notifications. Notifies the stub to stop
     *          sending events if no other listeners remain. The service connection notification
     *          is kept, it belongs to acquire_proxy() and free_proxy().
     *
     * \param   consumer    The listener to unregister.
     **/
    virtual void unregister_listener( NotificationConsumer * consumer );

    /**
     * \brief   Creates and sends a notification event to a specific consumer. Can be overridden to
     *          add custom behavior.
     *
     * \param   kind        Response, Broadcast or Attribute.
     * \param   index       The index of the entry in its kind.
     * \param   resType     The result type to include in the notification.
     * \param   seqNr       The sequence number used to identify the listener.
     * \param   caller      The consumer to be notified.
     **/
    virtual void send_notification_event( areg::CallType kind, uint32_t index, areg::ResultType resType, const SequenceNumber & seqNr, NotificationConsumer * caller );

    /**
     * \brief   Registers all service event listeners. Called when the proxy is instantiated.
     *          Derived classes should override to register listeners.
     **/
    virtual void register_service_listeners();

    /**
     * \brief   Unregisters all service event listeners. Called when the proxy is freed. Derived
     *          classes should override to unregister listeners.
     **/
    virtual void unregister_service_listeners() noexcept;

//////////////////////////////////////////////////////////////////////////
// Operations
//////////////////////////////////////////////////////////////////////////
protected:

    /**
     * \brief   Sends a request to the stub to start sending update notifications of the entry.
     *          Nothing is sent for a kind that is not an attribute, a response or a broadcast, or an index out of range.
     *
     * \param   kind        Response, Broadcast or Attribute.
     * \param   index       The index of the entry in its kind.
     **/
    inline void start_notification( areg::CallType kind, uint32_t index );

    /**
     * \brief   Sends a request to the stub to stop sending update notifications of the entry.
     *          Nothing is sent for a kind that is not an attribute, a response or a broadcast, or an index out of range.
     *
     * \param   kind        Response, Broadcast or Attribute.
     * \param   index       The index of the entry in its kind.
     **/
    inline void stop_notification( areg::CallType kind, uint32_t index );

    /**
     * \brief   Stops all attribute, response and broadcast update notifications from the stub,
     *          as stop_notification() does for each subscribed message ID.
     **/
    inline void stop_all_notifications();

    /**
     * \brief   Stops update notifications of a list of entries of one kind.
     *
     * \param   kind            Response, Broadcast or Attribute.
     * \param   indexes         The indexes of the entries in their kind.
     * \param   count           The number of indexes in the array.
     **/
    inline void stop_notifications( areg::CallType kind, const uint32_t indexes[], int32_t count );

    /**
     * \brief   Returns read-only access to the proxy data containing attribute and response state.
     **/
    [[nodiscard]]
    inline const areg::ProxyData & proxy_data() const noexcept;

    /**
     * \brief   Returns modifiable access to the proxy data containing attribute and response state.
     * \note    Non-const overload allowing modification.
     **/
    [[nodiscard]]
    inline areg::ProxyData & proxy_data() noexcept;

    /**
     * \brief   Registers the proxy to receive events of the specified type.
     *
     * \param   eventClass      The runtime class ID of the event type to register for.
     **/
    inline void register_for_event( const uint32_t eventClass );

    /**
     * \brief   Unregisters the proxy from receiving events of the specified type.
     *
     * \param   eventClass      The runtime class ID of the event type to unregister from.
     **/
    inline void unregister_for_event( const uint32_t eventClass ) noexcept;

    /**
     * \brief   Removes a specific listener from the listener list of the entry.
     *
     * \param   kind        Response, Broadcast or Attribute.
     * \param   index       The index of the entry in its kind.
     * \param   seqNr       The sequence number of the listener.
     * \param   caller      The notification consumer to remove.
     **/
    void remove_listener( areg::CallType kind, uint32_t index, const SequenceNumber & seqNr, NotificationConsumer * caller ) noexcept;

    /**
     * \brief   Adds a listener to the listener list of the entry, optionally checking for duplicates.
     *          GuardedBy(mListenerLock): caller must hold mListenerLock or delegate to a method that does.
     *
     * \param   kind        Response, Broadcast or Attribute.
     * \param   index       The index of the entry in its kind.
     * \param   seqNr       The sequence number of the listener.
     * \param   caller      The notification consumer to add.
     * \param   unique      If true, adds only if the listener does not already exist; if false,
     *                      always adds.
     * \param   reqId       The request a waiting caller sent; 0 for a subscription.
     * \return  Returns true if the listener was added; false if it already existed and unique was
     *          true, or the entry is not a response, broadcast or attribute of the interface.
     **/
    bool add_listener( areg::CallType kind, uint32_t index, const SequenceNumber & seqNr, NotificationConsumer * caller, bool unique, uint32_t reqId = 0u );

    /**
     * \brief   Sets the data state of an attribute, a response or a broadcast by its index.
     *
     * \param   kind        Attribute, Response or Broadcast. Any other kind is ignored.
     * \param   index       The index of the entry in its kind.
     * \param   newState    The new data state to set.
     **/
    inline void set_state( areg::CallType kind, uint32_t index, areg::DataState newState ) noexcept;

    /**
     * \brief   Updates the proxy connection status.
     **/
    inline void set_connection_status(areg::ServiceConnectionState status) noexcept;

    /**
     * \brief   Notifies the subscribers of the message ID and the caller waiting for the sequence
     *          number, which is removed. A client is notified once even if it is both. A request
     *          failure (RequestError, RequestBusy, RequestCanceled, RequestUnsupported,
     *          MessageUndelivered, ServiceUnavailable) with a sequence number reaches only that caller.
     *
     * \param   kind                Response, Broadcast or Attribute.
     * \param   index               The index of the entry in its kind.
     * \param   result              The result code to include in notifications.
     * \param   seqNrToSearch       The sequence number of the waiting caller. If SEQUENCE_NUMBER_NOTIFY,
     *                              notifies only the subscribers.
     **/
    void notify_listeners( areg::CallType kind, uint32_t index, areg::ResultType result, const SequenceNumber & seqNrToSearch );

    /**
     * \brief   Notifies the caller of a failed request and drops its waiting entry. The state of
     *          the response of the request becomes invalid.
     *
     * \param   reqIndex    The index of the failed request.
     * \param   respIndex   The index of the response of the request.
     * \param   result      The failure.
     * \param   seqNr       The sequence number of the failed call.
     **/
    void notify_request_failed( uint32_t reqIndex, uint32_t respIndex, areg::ResultType result, const SequenceNumber & seqNr );

    /**
     * \brief   Sends a request event to the stub with serialized arguments and an optional response listener.
     *
     * \param   reqId       The ID of the request.
     * \param   args        The buffer containing serialized request arguments. Can be empty if the request has no parameters.
     * \param   caller      The consumer to receive the response. Must be non-null if the request
     *                      has a response; can be null if the request is one-way.
     * \param   respIndex   The index of the response of the request, areg::RESPONSE_INDEX_NONE if it has none.
     * \return  The sequence number of the request, or areg::SEQUENCE_NUMBER_ANY if it has no response.
     **/
    inline SequenceNumber send_request_event( uint32_t reqId, const areg::SharedBuffer & args, NotificationConsumer * caller, uint32_t respIndex );

    /**
     * \brief   Sends a request event to the stub with serialized arguments and an optional response listener.
     *
     * \param   reqEvent    The prepared request event to send.
     * \param   caller      The consumer to receive the response. Must be non-null if the request
     *                      has a response; can be null if the request is one-way.
     * \param   respIndex   The index of the response of the request, areg::RESPONSE_INDEX_NONE if it has none.
     * \return  The sequence number of the request, or areg::SEQUENCE_NUMBER_ANY if it has no response.
     **/
    SequenceNumber send_request_event(ServiceRequestEvent& reqEvent, NotificationConsumer* caller, uint32_t respIndex);

    /**
     * \brief   Builds an empty, ready-to-fill request event in a single heap allocation
     *
     * \param   reqId       The ID of the request call.
     * \param   reserve     Payload bytes to pre-reserve to serialize
     * \return  A typed request event; check is_valid() before serializing into it.
     **/
    [[nodiscard]]
    inline ServiceRequestEvent create_request_event( uint32_t reqId, uint32_t reserve = 0u );

    /**
     * \brief   Sends a request to the stub to start or stop sending update notifications.
     *
     * \param   msgId       The attribute or response message ID to subscribe or unsubscribe.
     * \param   reqType     The request type indicating whether to start or stop notifications.
     * \param   kind        The kind of the message ID.
     **/
    void send_notify_request( uint32_t msgId, areg::RequestType reqType, areg::CallType kind );

    /**
     * \brief   Sends a request to the stub to start or stop sending update notifications.
     **/
    void send_notify_request(ServiceRequestEvent& notifyEvent);

    /**
     * \brief   Returns true if the specified consumer is registered in the listener list.
     **/
    [[nodiscard]]
    bool is_listener_registered( NotificationConsumer & caller ) const;

    /**
     * \brief   Sends a service availability event to a client.
     *
     * \param   eventInstance       The service availability event to send.
     **/
    void send_service_event( ProxyBase::ServiceAvailableEvent& eventInstance );

//////////////////////////////////////////////////////////////////////////
// Member variables
//////////////////////////////////////////////////////////////////////////
protected:
    /**
     * \brief   The address of Proxy
     **/
    ProxyAddress            mProxyAddress;

    /**
     * \brief   The address of Implemented Stub Service Interface
     **/
    StubAddress             mStubAddress;

    /**
     * \brief   Sequence number counter. Changed on ever request send
     **/
    SequenceNumber          mSequenceCount;

#if defined(_MSC_VER)
    #pragma warning(push)
    #pragma warning(disable: 4251)
#endif  // _MSC_VER

    /**
     * \brief   The listeners of every response, broadcast and attribute, by listener slot.
     **/
    ProxyListenerSlots      mListeners;

    /**
     * \brief   The listeners of the service connection.
     **/
    ProxyListenerList       mConnectListeners;

    /**
     * \brief   Guards all accesses to mListeners, mConnectListeners and mSequenceCount.
     **/
    mutable SpinLock        mListenerLock;

    /**
     * \brief   The list of connected clients of the proxy.
     **/
    ProxyConnectList        mListConnect;

    /**
     * \brief   Proxy instance reference counter.
     *          On every request to start Proxy, this counter will
     *          increase value. On request to free Proxy, it will
     *          decrease value. And when reaches zero, will delete
     *          Proxy object.
     **/
    std::atomic_uint32_t    mProxyInstCount;

#if AREG_LOGGING
    /**
     * \brief   The cookie the last connected provider sees this consumer with. Used in the logs.
     **/
    std::atomic<ITEM_ID>    mLogCookie;
#endif  // AREG_LOGGING

#if defined(_MSC_VER)
    #pragma warning(pop)
#endif  // _MSC_VER

    /**
     * \brief   Flag, indicating whether the proxy is stopped or not.
     *          Stopped proxy is inactive and cannot neither receive, nor respond on message.
     *          The stopped proxy should be recreated again. This flag for internal use.
     **/
    bool                    mIsStopped;

    /**
     * \brief   Proxy data, containing service interface information
     *          attribute and parameter update state.
     **/
    areg::ProxyData         mProxyData;

    /**
     * \brief   The Proxy dispatcher thread object
     **/
    DispatcherThread &      mDispatcherThread;

private:

    /**
     * \brief   Indicates the Service connection status.
     **/
    areg::ServiceConnectionState   mConnectionStatus;

    /**
     * \brief   Flag, indicating whether the proxy is connected or not.
     **/
    bool                    mIsConnected;

//////////////////////////////////////////////////////////////////////////
// Hidden calls
//////////////////////////////////////////////////////////////////////////
private:
    /**
     * \brief   Returns a reference to this proxy object.
     **/
    [[nodiscard]]
    inline ProxyBase & self() noexcept;

    /**
     * \brief   Returns the listener slot of the entry, areg::INVALID_MESSAGE_INDEX if it has none.
     **/
    [[nodiscard]]
    inline uint32_t _slot( areg::CallType kind, uint32_t index ) const noexcept;

    /**
     * \brief   Notifies the listeners of the entry \a listenKind, \a listenIndex, as notify_listeners()
     *          does, with \a kind and \a index as the entry the clients receive.
     **/
    void _notify_listeners( areg::CallType listenKind, uint32_t listenIndex, areg::CallType kind, uint32_t index, areg::ResultType result, const SequenceNumber & seqNrToSearch );

    /**
     * \brief   Returns true if the slot has a subscriber. GuardedBy(mListenerLock).
     **/
    [[nodiscard]]
    bool _has_subscriber( uint32_t slot ) const noexcept;

    /**
     * \brief   Returns the global registry of all proxy objects in the system.
     **/
    [[nodiscard]]
    static MapProxyResource&     map_proxies() noexcept;

    /**
     * \brief   Returns the map of thread-local proxy lists indexed by dispatcher thread.
     **/
    [[nodiscard]]
    static MapThreadProxyList&   thread_proxies() noexcept;

    /**
     * \brief   Takes the proxies of the threads out of the proxy map and of the thread proxy map.
     *          The objects are not touched; their consumers release them.
     * \param   threads     The names of the threads.
     **/
    static void _detach_thread_proxies( const ThreadAddress & thread );

//////////////////////////////////////////////////////////////////////////
// Forbidden calls
//////////////////////////////////////////////////////////////////////////
private:
    /**
     * \brief
     * \note    Default constructor is deleted; use parameterized constructor instead.
     **/
    ProxyBase() = delete;
    AREG_NOCOPY_NOMOVE( ProxyBase );
};

//////////////////////////////////////////////////////////////////////////
// ProxyBase::Listener class implementation
//////////////////////////////////////////////////////////////////////////

inline constexpr ProxyBase::Listener::Listener(const SequenceNumber& seqNr, NotificationConsumer* caller) noexcept
    : mSequenceNr(seqNr)
    , mListener(caller)
{
}

inline constexpr bool ProxyBase::Listener::operator == (const ProxyBase::Listener& other) const noexcept
{
    return (other.mSequenceNr == mSequenceNr) && (other.mListener == mListener);
}

//////////////////////////////////////////////////////////////////////////
// ProxyBase::ServiceAvailableEvent class inline function implementation
//////////////////////////////////////////////////////////////////////////
inline NotificationConsumer& ProxyBase::ServiceAvailableEvent::consumer() const noexcept
{
    return **reinterpret_cast<NotificationConsumer * const *>(payload_ptr());
}

//////////////////////////////////////////////////////////////////////////
// ProxyBase class inline function implementation
//////////////////////////////////////////////////////////////////////////

inline std::shared_ptr<ProxyBase> ProxyBase::find_proxy(const ProxyAddress& proxyAddress)
{
    return map_proxies().find_resource_object(static_cast<uint32_t>(proxyAddress));
}

inline std::shared_ptr<ProxyBase> ProxyBase::find_proxy(const UniqueNumber proxyId)
{
    return map_proxies().find_resource_object(static_cast<uint32_t>(proxyId));
}

inline void ProxyBase::clear_all_notifications(NotificationConsumer & listener)
{
    unregister_listener(&listener);
}

inline ProxyBase & ProxyBase::self() noexcept
{
    return (*this);
}

inline void ProxyBase::lock_resource() noexcept
{
    ProxyBase::map_proxies().lock();
}

inline void ProxyBase::unlock_resource() noexcept
{
    ProxyBase::map_proxies().unlock();
}

inline const ProxyAddress& ProxyBase::proxy_address() const noexcept
{
    return mProxyAddress;
}

inline const StubAddress& ProxyBase::stub_address() const noexcept
{
    return mStubAddress;
}

inline bool ProxyBase::is_connected() const noexcept
{
    return mIsConnected;
}

inline void ProxyBase::set_connection_status(areg::ServiceConnectionState status) noexcept
{
    mConnectionStatus = status;
    mIsConnected = areg::is_service_connected(status);
}

inline areg::ServiceConnectionState ProxyBase::connection_status() const noexcept
{
    return mConnectionStatus;
}

inline uint32_t ProxyBase::_slot( areg::CallType kind, uint32_t index ) const noexcept
{
    return areg::listener_slot(mProxyData.mIfData, kind, index);
}

inline void ProxyBase::start_notification( areg::CallType kind, uint32_t index )
{
    if (is_connected() && (_slot(kind, index) != areg::INVALID_MESSAGE_INDEX))
    {
        send_notify_request( mProxyData.mIfData.message_id(kind, index), areg::RequestType::StartNotify, kind );
    }
}

inline void ProxyBase::stop_notification( areg::CallType kind, uint32_t index )
{
    if (is_connected() && (_slot(kind, index) != areg::INVALID_MESSAGE_INDEX))
    {
        send_notify_request( mProxyData.mIfData.message_id(kind, index), areg::RequestType::StopNotify, kind );
    }
}

inline void ProxyBase::stop_all_notifications()
{
    if (is_connected())
    {
        send_notify_request( static_cast<uint32_t>(areg::FuncIdRange::EmptyFunctionId), areg::RequestType::RemoveAllNotify, areg::CallType::Interface );
    }
}

inline void ProxyBase::stop_notifications( areg::CallType kind, const uint32_t indexes[], int32_t count )
{
    for ( int i = 0; i < count; ++ i ) 
    {
        stop_notification( kind, indexes[i] );
    }
}

inline const areg::ProxyData & ProxyBase::proxy_data() const noexcept
{
    return mProxyData;
}

inline areg::ProxyData & ProxyBase::proxy_data() noexcept
{
    return mProxyData;
}

inline void ProxyBase::register_for_event( const uint32_t eventClass )
{
    Event::add_listener( eventClass, static_cast<EventConsumer &>(self( )), static_cast<uint32_t>(mProxyAddress.thread()) );
}

inline void ProxyBase::unregister_for_event( const uint32_t eventClass ) noexcept
{
    Event::remove_listener( eventClass, static_cast<EventConsumer &>(self( )), static_cast<uint32_t>(mProxyAddress.thread()) );
}

inline void ProxyBase::set_state( areg::CallType kind, uint32_t index, areg::DataState newState ) noexcept
{
    mProxyData.set_data_state( kind, index, newState );
}

inline DispatcherThread & ProxyBase::proxy_dispatcher_thread() const noexcept
{
    return mDispatcherThread;
}

inline ServiceRequestEvent ProxyBase::create_request_event(uint32_t reqId, uint32_t reserve /*= 0u*/)
{
    return create_request(reqId, reserve);
}

inline SequenceNumber ProxyBase::send_request_event(uint32_t reqId, const SharedBuffer& args, NotificationConsumer* caller, uint32_t respIndex)
{
    ServiceRequestEvent reqEvent{ create_request(args, reqId) };
    return send_request_event(reqEvent, caller, respIndex);
}

#ifdef DEBUG

inline uint32_t ProxyBase::listener_count() const noexcept
{
    uint32_t total = mConnectListeners.size();
    for (uint32_t i = 0u; i < mListeners.size(); ++i)
        total += mListeners.at(i)->size();
    return total;
}

#endif // DEBUG

} // namespace areg
#endif  // AREG_COMPONENT_PROXYBASE_HPP
