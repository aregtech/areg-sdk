#ifndef AREG_AREGLOGGER_CLIENT_LOGOBSERVERBASE_HPP
#define AREG_AREGLOGGER_CLIENT_LOGOBSERVERBASE_HPP
/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        areglogger/client/LogObserverBase.hpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, Log Observer library.
 *              The log observer base class.
 ************************************************************************/

/************************************************************************
 * Include files.
 ************************************************************************/
#include "areglogger/client/LogObserverSwitches.h"
#include "areglogger/client/LogObserverApi.h"

#include "areg/base/SocketDefs.hpp"
#include "areg/component/ServiceDefs.hpp"
#include "areg/logging/LoggingDefs.hpp"

#include <map>
#include <string>
#include <vector>

/************************************************************************
 * Dependencies.
 ************************************************************************/

namespace areg {
    class MessageEnvelope;
}

namespace areg::logger {

/**
 * \brief   Base class for log observer callbacks. Extend the class and implement virtual methods to
 *          intercept log observer events. If an instance is created, callbacks are triggered on the
 *          instance; otherwise, Log Observer API callbacks are used. This class should be
 *          implemented as a singleton.
 **/
class LOGGER_API LogObserverBase
{
//////////////////////////////////////////////////////////////////////////
// Friend classes
//////////////////////////////////////////////////////////////////////////
    friend class LoggerClient;
    friend class ObserverMessageProcessor;

//////////////////////////////////////////////////////////////////////////
// Protected constructor / destructor
//////////////////////////////////////////////////////////////////////////
protected:
    LogObserverBase();
    virtual ~LogObserverBase();

//////////////////////////////////////////////////////////////////////////
// Operations and attributes
//////////////////////////////////////////////////////////////////////////
public:

    /**
     * \brief   Initializes the log observer and makes automatic connection to the log collector.
     *          This method should be called before any other operation. Once the operation
     *          succeeded, multiple calls of this method will have no effect. The connection
     *          information is taken from the specified configuration file. If the `configFile`
     *          parameter is empty, it uses default path `./config/areg.init`.
     *
     * \param   configFile      The absolute or relative path to the configuration file. If string
     *                          is empty, uses `./config/areg.init` relative path.
     * \return  Returns true if successfully initialized; false otherwise.
     **/
    bool initialize(const std::string& configFile = String::EmptyString);

    /**
     * \brief   Releases the log observer and disconnects from log collector.
     **/
    void release();

    /**
     * \brief   Connects to the log collector service using the specified IP address and port.
     *
     * \param   address         The IP address of the log collector service to connect to. If empty,
     *                          uses IP address from configuration file.
     * \param   portNr          The port number to connect to. If 0, uses port number from
     *                          configuration file.
     * \param   dbLocation      The path to the logging database file. If empty, uses the path
     *                          specified in the config file. The path may contain masking like
     *                          `./log/log_%time%.db`.
     * \return  Returns true if the connection request was successfully triggered; false otherwise.
     *          The physical connection may not be established yet; it is confirmed via
     *          `on_log_service_connected()` callback.
     **/
    bool connect(const std::string& address, uint16_t portNr, const std::string& dbLocation);

    /**
     * \brief   Disconnects from the log collector service. Does not close the database; use
     *          `stop()` to close the database.
     **/
    void disconnect();

    /**
     * \brief   Pauses the log observer. The observer remains connected, but no logs are written.
     *          When resumed, logs are written to the same database file.
     *
     * \return  Returns true if processed successfully; false otherwise.
     **/
    bool pause();

    /**
     * \brief   Resumes a paused log observer. Logs continue to be written to the same database file.
     *
     * \return  Returns true if processed successfully; false otherwise.
     **/
    bool resume();

    /**
     * \brief   Stops the log observer, disconnects from log collector service, and closes the database file.
     *
     * \return  Returns true if processed successfully; false otherwise.
     **/
    bool stop();

    /**
     * \brief   Restarts the log observer. Establishes connection with the log collector service
     *          using existing connection information and creates a new database file.
     *
     * \param   dbLocation      The relative or absolute path to the logging database file. If
     *                          empty, uses the default path. The path may contain masking like
     *                          `log_%time%.sqlog`.
     * \return  Returns true if processed successfully; false otherwise.
     **/
    bool restart(const std::string& dbLocation = areg::String::EmptyString);

    /**
     * \brief   Returns true if the log observer is initialized.
     **/
    [[nodiscard]]
    bool is_initialized() const noexcept;

    /**
     * \brief   Returns true if the log observer is connected to the log collector service.
     **/
    [[nodiscard]]
    bool is_connected() const noexcept;

    /**
     * \brief   Returns true if the log observer is fully operable and able to collect and write logs.
     **/
    [[nodiscard]]
    bool is_stated() const noexcept;

    /**
     * \brief   Returns the address of the log collector service.
     **/
    [[nodiscard]]
    const areg::SocketAddress & logger_address() const noexcept;

    /**
     * \brief   Returns the IP address of the log collector service.
     **/
    [[nodiscard]]
    const std::string& logger_ip_address() const noexcept;

    /**
     * \brief   Returns the host name or IP address of the log collector service.
     **/
    [[nodiscard]]
    const std::string& logger_host_name() const noexcept;

    /**
     * \brief   Returns the TCP port number to connect to the log collector service.
     **/
    [[nodiscard]]
    uint16_t logger_port() const noexcept;

    /**
     * \brief   Returns the logging state set in the configuration.
     **/
    [[nodiscard]]
    bool config_logger_enabled() const noexcept;

    /**
     * \brief   Returns the IP address of log collector service set in the configuration.
     **/
    [[nodiscard]]
    std::string config_logger_address() const;

    /**
     * \brief   Sets the IP address of the log collector service in the configuration.
     *
     * \param   address     The IP address of the log collector service to set.
     **/
    void set_config_logger_address(const std::string& address);

    /**
     * \brief   Returns the TCP port number of log collector service set in the configuration.
     **/
    [[nodiscard]]
    uint16_t config_logger_port() const noexcept;

    /**
     * \brief   Sets the TCP port number of the log collector service in the configuration.
     *
     * \param   portNr      The port number of the log collector service to set.
     **/
    void set_config_logger_port(uint16_t portNr);

    /**
     * \brief   Sets the TCP/IP address and port number of the log collector service in the active configuration.
     *
     * \param   address     The IP address of the log collector service to set.
     * \param   portNr      The TCP port number of the log collector service to set.
     **/
    void set_config_logger_connection(const std::string& address, uint16_t portNr);

    /**
     * \brief   Returns the database path name set in the configuration.
     **/
    [[nodiscard]]
    std::string config_logger_database() const;

    /**
     * \brief   Sets the database path name in the configuration. The path may contain mask like `log_%time%.sqlog`.
     *
     * \param   dbFilePath      The database path to set.
     **/
    void set_config_logger_database(const std::string& dbFilePath);

    /**
     * \brief   Returns the log database file location directory name. The path may contain mask like `log_%time%`.
     **/
    [[nodiscard]]
    std::string config_logger_database_location() const;

    /**
     * \brief   Sets the log database file location directory name. The path may contain mask like `log_%time%`.
     *
     * \param   dbLocation      The database location to set.
     **/
    void set_config_logger_database_location(const std::string& dbLocation);

    /**
     * \brief   Returns the name of the database file. The name may contain mask like `log_%time%.sqlog`.
     **/
    [[nodiscard]]
    std::string config_logger_database_name() const;

    /**
     * \brief   Sets the name of the database file. The name may contain mask like `log_%time%.sqlog`.
     *
     * \param   dbName      The database name to set.
     **/
    void set_config_logger_database_name(const std::string& dbName);

    /**
     * \brief   Returns the path of the currently active logging database. The returned path does not contain mask.
     **/
    [[nodiscard]]
    std::string active_database_path() const;

    /**
     * \brief   Returns the path of the database set during initialization. The path may contain mask like `log_%time%.sqlog`.
     *
     * \return  Returns the path of the database set during initialization.
     **/
    [[nodiscard]]
    std::string init_database_path() const;

    /**
     * \brief   Queries the log database and returns the list of names of connected instances.
     *
     * \param[out] names       On output, contains the list of names of connected instances.
     **/
    void log_instance_names(std::vector<areg::String>& names);

    /**
     * \brief   Queries the log database and returns the list of IDs of connected instances.
     *
     * \param[out] ids     On output, contains the list of IDs of connected instances.
     **/
    void log_instances(std::vector<ITEM_ID>& ids);

    /**
     * \brief   Queries the log database and returns the list of names of threads of the connected instances.
     *
     * \param[out] names       On output, contains the list of all thread names that sent messages.
     **/
    void log_thread_names(std::vector<areg::String>& names);

    /**
     * \brief   Queries the log database and returns the list of IDs of threads of the connected instances.
     *
     * \param[out] ids     On output, contains the list of all thread IDs that sent messages.
     **/
    void log_threads(std::vector<ITEM_ID>& ids);

    /**
     * \brief   Returns the list of log priorities.
     *
     * \param[out] names       On output, contains the names of all priorities.
     **/
    void log_priority_names(std::vector<areg::String>& names);

    /**
     * \brief   Queries the log database and returns information of all connected instances.
     *
     * \param[out] infos       On output, contains the list of information of all registered
     *                         instances in database.
     **/
    void log_instance_infos(std::vector< areg::ConnectedInstance>& infos);

    /**
     * \brief   Queries the log database and returns information of log scopes of a specified instance.
     *
     * \param[out] scopes   On output, contains the list of all registered scopes in database
     *                      related with the specified instance ID.
     * \param   instId      The ID of the instance.
     **/
    void log_inst_scopes(std::vector<areg::ScopeEntry>& scopes, ITEM_ID instId);

    /**
     * \brief   Returns all log messages from the log database.
     *
     * \param[out] messages    On output, contains the list of all log messages.
     **/
    void log_messages(std::vector<areg::SharedBuffer>& messages);

    /**
     * \brief   Returns log messages of a specified instance from the log database. If `instId` is
     *          `areg::COOKIE_ANY`, returns log messages of all instances.
     *
     * \param[out] messages On output, contains the list of log messages of the specified instance.
     * \param   instId      The ID of the instance to get log messages from. If
     *                      `areg::COOKIE_ANY`, returns log messages of all instances.
     **/
    void log_inst_messages(std::vector<areg::SharedBuffer>& messages, ITEM_ID instId = areg::COOKIE_ANY);

    /**
     * \brief   Returns log messages of a specified scope from the log database. If `scopeId` is
     *          `0`, returns log messages of all scopes.
     *
     * \param[out] messages On output, contains the list of log messages of the specified scope.
     * \param   scopeId     The ID of the scope to get log messages from. If `0`, returns log
     *                      messages of all scopes.
     **/
    void log_scope_messages(std::vector<areg::SharedBuffer>& messages, uint32_t scopeId = 0);

    /**
     * \brief   Returns log messages of a specified instance and scope from the log database. If
     *          `instId` is `areg::COOKIE_ANY` and `scopeId` is `0`, returns all log messages.
     *
     * \param[out] messages On output, contains the list of log messages of the specified instance and scope.
     * \param   instId      The ID of the instance to get log messages from. If
     *                      `areg::COOKIE_ANY`, returns log messages of all instances.
     * \param   scopeId     The ID of the scope to get log messages from. If `0`, returns log
     *                      messages of all scopes.
     **/
    void log_messages(std::vector<areg::SharedBuffer>& messages, ITEM_ID instId, uint32_t scopeId);

    /**
     * \brief   Returns the database ID of the log message being delivered to `on_log_message()`.
     *          Valid only inside `on_log_message()`, on the thread that calls it. Returns 0 if the
     *          database is off or the message was not saved.
     **/
    [[nodiscard]]
    uint32_t delivered_log_id() const noexcept;

    /**
     * \brief   Sets a marker on a log row of the logging database. The marker belongs to the row,
     *          its master: a viewer shows it with the row wherever sorting or filtering puts the
     *          row. The observer saves the marker in order with the logs, so the file keeps one
     *          writer and a marker of a row not saved yet is saved after it. Can be called inside
     *          `on_log_message()`.
     *
     * \param   masterId    The database ID of the log row to mark, for example
     *                      `delivered_log_id()` inside `on_log_message()`.
     * \param   level       The marker level: `areg::LogPriority::PrioMarker`, `PrioMarkerInfo`,
     *                      `PrioMarkerWarning` or `PrioMarkerError`.
     * \param   author      The one who sets the marker, cut to 63 bytes. Can be empty.
     * \param   note        The note of the marker, cut to 1023 bytes. Can be empty.
     * \param   timeSet     The time the marker is set, in microseconds since the epoch. 0 means now.
     * \return  Returns the ID of the new marker. Returns 0 if the level is not a marker level,
     *          no row with this ID was queued, or the database is not open. A marker of a row
     *          deleted before the marker is saved is not saved.
     **/
    uint32_t add_marker(uint32_t masterId, areg::LogPriority level, const std::string& author, const std::string& note, TIME64 timeSet = 0);

    /**
     * \brief   Removes a marker from the logging database. The removal is saved in order with the logs.
     *
     * \param   markerId    The ID of the marker, as returned by `add_marker()`.
     * \return  Returns true if the removal is queued; false otherwise.
     **/
    bool remove_marker(uint32_t markerId);

    /**
     * \brief   Changes the level and the note of a marker and records who changed it and when. The
     *          master row, the author and the moment the marker was set stay. The change is saved
     *          in order with the logs.
     *
     * \param   markerId    The ID of the marker, as returned by `add_marker()`.
     * \param   level       The new level: `areg::LogPriority::PrioMarker`, `PrioMarkerInfo`,
     *                      `PrioMarkerWarning` or `PrioMarkerError`.
     * \param   note        The new note, cut to 1023 bytes. Can be empty.
     * \param   editor      The one who changes the marker, cut to 63 bytes. Can be empty.
     * \param   timeEdited  The moment of the change.
     * \return  Returns true if the change is queued. Returns false if the ID is 0, the level is not
     *          a marker level, or the database is not open.
     **/
    bool update_marker(uint32_t markerId, areg::LogPriority level, const std::string& note, const std::string& editor, TIME64 timeEdited);

    /**
     * \brief   Puts a marker back exactly as it was, with its ID, author, times and editor, for
     *          example to undo its removal or its change. A marker with the same ID is replaced.
     *          Saved in order with the logs.
     *
     * \param   markerId    The ID of the marker.
     * \param   masterId    The database ID of the log row the marker belongs to.
     * \param   level       The level, one of the `PrioMarker*` priorities.
     * \param   author      The one who set the marker. Can be empty.
     * \param   note        The note. Can be empty.
     * \param   timeSet     The moment the marker was set.
     * \param   editor      The one who changed it last. Empty if never changed.
     * \param   timeEdited  The moment of the last change. 0 if never changed.
     * \return  Returns true if it is queued. Returns false if the ID is 0, the level is not a
     *          marker level, or the database is not open. A marker whose row is gone is not saved.
     **/
    bool restore_marker(uint32_t markerId, uint32_t masterId, areg::LogPriority level, const std::string& author, const std::string& note, TIME64 timeSet, const std::string& editor, TIME64 timeEdited);

    /**
     * \brief   Reads the state of the queue of the logs that wait to be saved in the database: the
     *          logs dropped because the queue was full, the logs not saved yet and the bytes they
     *          hold. Takes no lock, so it can be called while the observer saves the rest of the
     *          queue on disconnect.
     *
     * \param[out] state    The state of the queue.
     * \return  Returns true if the observer saves the logs in a database now.
     **/
    bool queue_state(LogQueueState& state) const noexcept;

//////////////////////////////////////////////////////////////////////////
// Actions
//////////////////////////////////////////////////////////////////////////
public:

    /**
     * \brief   Requests the list of connected instances that make logs.
     *
     * \return  Returns true if processed with success; false otherwise.
     **/
    bool request_instances();

    /**
     * \brief   Requests the list of registered scopes of a specified connected instance.
     *
     * \param   target      The cookie ID of the target instance to receive the list of registered
     *                      scopes. If the target is `areg::TARGET_ALL` (or 0), receives the
     *                      list of scopes of all connected instances. Otherwise, must be a valid
     *                      cookie ID of a connected log instance.
     * \return  Returns true if processed with success; false otherwise.
     **/
    bool request_scopes(ITEM_ID target = areg::TARGET_ALL);

    /**
     * \brief   Requests to update the priority of logging messages to receive. The indicated scopes
     *          can be a scope group.
     *
     * \param   target      The valid cookie ID of the target instance to update the log message
     *                      priority. This value cannot be `areg::TARGET_ALL` (or 0xFF).
     * \param   scopes      The list of scopes or scope group to update the priority. Scope groups
     *                      should end with `*`. For example `areg_base_*`. In this case the ID of
     *                      the scope can be 0.
     * \param   count       The number of scope entries in the list.
     * \return  Returns true if processed with success; false otherwise.
     **/
    bool request_change_scope_prio(ITEM_ID target, const ScopeInfo* scopes, uint32_t count);

    /**
     * \brief   Requests to save current configuration of a specified target. This is normally
     *          called after updating the log priority of an instance, so that the next start logs
     *          messages of the scopes and priorities currently set.
     *
     * \param   target      The cookie ID of the target instance to save the configuration. If the target
     *                      is `areg::TARGET_ALL` (or 0xFF), the request is sent to  connected instances.
     *                      Otherwise, must be a valid cookie ID of a connected log instance.
     * \return  Returns true if processed with success; false otherwise.
     **/
    bool request_save_config(ITEM_ID target = areg::TARGET_ALL);

    /**
     * \brief   Requests a target to apply the scope priorities it has saved. The target takes them
     *          from its configuration manager and does not read the configuration file again.
     *
     * \param   target      The cookie ID of the target instance to restore the configuration. If the
     *                      target is `areg::TARGET_ALL` (or 0xFF), the request is sent to all
     *                      connected instances.
     * \return  Returns true if processed with success; false otherwise.
     **/
    bool request_restore_config(ITEM_ID target = areg::TARGET_ALL);

    /**
     * \brief   Requests to change the way a log source produces and sends its logs. The target
     *          stays connected and keeps answering the scope list queries in every state. The state
     *          applies to the logs the target handles after it gets the request; the logs it handles
     *          while not sending are gone, nothing is replayed.
     *
     * \param   target      The valid cookie ID of the target log source to change the state.
     * \param   state       The new state to set for the log source. A stopped source produces no
     *                      log at all, a paused source produces the logs and does not send them.
     *                      Leaving the stopped state sets the scope priorities back to what they
     *                      were before the stop, and the source sends the new scope list.
     * \return  Returns true if processed with success; false otherwise.
     **/
    bool request_source_state(ITEM_ID target, areg::LogSourceState state);

    /**
     * \brief   Saves the configuration of the log observer in the configuration file.
     **/
    void save_logger_config();

//////////////////////////////////////////////////////////////////////////
// Protected Overrides / Callbacks
//////////////////////////////////////////////////////////////////////////
protected:
/************************************************************************
 * LogObserverBase overrides
 ************************************************************************/

    /**
     * \brief   Callback triggered when initializing and configuring the observer. Indicates the IP
     *          address and port number of the log collector service set in the configuration file.
     *
     * \param   isEnabled   The flag indicating whether the logging service is enabled or not.
     * \param   address     The null-terminated string of the IP address of the log collector service set in the configuration file.
     * \param   port        The IP port number of the log collector service set in the configuration file.
     **/
    virtual void on_log_observer_configured(bool isEnabled, const std::string & address, uint16_t port) = 0;

    /**
     * \brief   Callback triggered when initializing and configuring the observer. Indicates the
     *          supported database, the database location or URI, and the database user name.
     *
     * \param   isEnabled   The flag indicating whether logging in the database is enabled or not.
     * \param   dbName      The name of the supported database.
     * \param   dbLocation  The relative or absolute path to the database. The path may contain a mask.
     * \param   dbUser      The database user to use when logging in. If null or empty, the database may not require the user name.
     **/
    virtual void on_log_db_configured(bool isEnabled, const std::string & dbName, const std::string & dbLocation, const std::string & dbUser) = 0;

    /**
     * \brief   Callback triggered when the observer connects or disconnects from the log collector service.
     *
     * \param   isConnected     Flag indicating whether observer is connected or disconnected.
     * \param   address         The IP address of the log collector service to connect or disconnect from.
     * \param   port            The IP port number of the log collector service to connect or disconnect from.
     **/
    virtual void on_log_service_connected(bool isConnected, const std::string & address, uint16_t port) = 0;

    /**
     * \brief   Callback triggered when starting or pausing the log observer. If paused, on resume
     *          logs continue in the same file. If stopped, on restart a new file is created.
     *
     * \param   isStarted   The flag indicating whether the log observer is started or paused.
     **/
    virtual void on_log_observer_started(bool isStarted) = 0;

    /**
     * \brief   Callback triggered when the logging database is created.
     *
     * \param   dbLocation      The relative or absolute path to the logging database.
     **/
    virtual void on_log_db_created(const std::string & dbLocation) = 0;

    /**
     * \brief   Callback triggered when fails to send or receive a message.
     **/
    virtual void on_log_messaging_failed() = 0;

    /**
     * \brief   Callback triggered when receiving the list of connected instances that make logs.
     *          The answer to the request of the instances lists every connected instance, so an
     *          empty list means that no instance that makes logs is connected.
     *
     * \param   instances       The list of the connected instances.
     **/
    virtual void on_log_instances_connect(const std::vector< areg::ConnectedInstance > & instances) = 0;

    /**
     * \brief   Callback triggered when receiving the list of disconnected instances that make logs.
     *
     * \param   instances       The list of the disconnected instances.
     **/
    virtual void on_log_instances_disconnect(const std::vector< areg::ConnectedInstance > & instances) = 0;

    /**
     * \brief   Callback triggered when the connection with the log collector service is lost.
     **/
    virtual void on_log_service_disconnected() = 0;

    /**
     * \brief   Callback triggered when receiving the list of scopes registered in an application.
     *
     * \param   cookie      The cookie ID of the connected instance/application. Same as
     *                      `LogInstance::liCookie`.
     * \param   scopes      The list of scopes registered in the application. Each entry contains
     *                      the ID of the scope, message priority, and the full name.
     * \param   count       The number of scope entries in the list.
     **/
    virtual void on_log_register_scopes(ITEM_ID cookie, const ScopeInfo* scopes, int32_t count) = 0;

    /**
     * \brief   Callback triggered when receiving the list of previously registered scopes with new priorities.
     *
     * \param   cookie      The cookie ID of the connected instance/application. Same as
     *                      `LogInstance::liCookie`.
     * \param   scopes      The list of previously registered scopes. Each entry contains the ID of
     *                      the scope, message priority, and the full name.
     * \param   count       The number of scope entries in the list.
     **/
    virtual void on_log_update_scopes(ITEM_ID cookie, const ScopeInfo* scopes, int32_t count) = 0;

    /**
     * \brief   Callback triggered when receiving a message to log.
     *
     * \param   logMessage  The structure of the message to log.
     **/
    virtual void on_log_message(const areg::MessageEnvelope& logMessage) = 0;

    /**
     * \brief   Callback triggered when a log source changed the way it produces and sends its logs.
     *
     * \param   cookie      The cookie ID of the log source.
     * \param   state       The state the source is in. A stopped source produces no log at all,
     *                      a paused source produces the logs and does not send them.
     * \param   byObserver  The cookie ID of the observer that asked for the change, or 0 when the
     *                      log collector made it by itself.
     **/
    virtual void on_log_source_state(ITEM_ID cookie, areg::LogSourceState state, ITEM_ID byObserver) = 0;

    /**
     * \brief   Callback triggered when a log source applied the saved scope priorities.
     *          The source sends the new scope list right after this callback.
     *
     * \param   cookie      The cookie ID of the log source that restored its configuration.
     **/
    virtual void on_log_configuration_restored(ITEM_ID cookie) = 0;

    /**
     * \brief   Callback triggered when a log source saved its scope priorities in its configuration
     *          file, as asked by a request to save the configuration. A source that fails to save
     *          it does not answer.
     *
     * \param   cookie      The cookie ID of the log source that saved its configuration.
     **/
    virtual void on_log_configuration_saved(ITEM_ID cookie) = 0;

//////////////////////////////////////////////////////////////////////////
// Hidden methods
//////////////////////////////////////////////////////////////////////////
private:
    static  LogObserverBase* _theLogObserver; //!< The instance of the log observer base class.

//////////////////////////////////////////////////////////////////////////
// Forbidden calls
//////////////////////////////////////////////////////////////////////////
private:
    AREG_NOCOPY_NOMOVE(LogObserverBase);
};

} // namespace areg::logger

#endif // AREG_AREGLOGGER_CLIENT_LOGOBSERVERBASE_HPP
