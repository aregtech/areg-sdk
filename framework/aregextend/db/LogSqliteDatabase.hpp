#ifndef AREG_AREGEXTEND_DB_LOGSQLITEDATABASE_HPP
#define AREG_AREGEXTEND_DB_LOGSQLITEDATABASE_HPP
/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        aregextend/db/LogSqliteDatabase.hpp
 * \author      Artak Avetyan
 * \ingroup     Areg platform, extended library, SQLite Database log file.
 ************************************************************************/

/************************************************************************
 * Include files.
 ************************************************************************/
#include "areg/base/areg_global.h"

#include "aregextend/db/SqliteDatabase.hpp"
#include "aregextend/db/SqliteStatement.hpp"
#include "areg/component/ServiceDefs.hpp"
#include "areg/logging/LoggingDefs.hpp"
#include "areg/logging/LogDatabaseEngine.hpp"
#include "areg/base/String.hpp"
#include "areg/base/SyncPrimitives.hpp"

#include <memory>
#include <string_view>
#include <vector>

struct sqlite3;

namespace areg::ext {

class LogDbCheckpointer;

//////////////////////////////////////////////////////////////////////////
// LogSqliteDatabase class declaration
//////////////////////////////////////////////////////////////////////////
/**
 * \brief   The logging database engine, responsible to log messages in the database.
 **/
class LogSqliteDatabase final : public LogDatabaseEngine
{
//////////////////////////////////////////////////////////////////////////
// Internal types
//////////////////////////////////////////////////////////////////////////
public:
    /**
     * \brief   The result of opening a write transaction with begin_write().
     **/
    enum class WriteBegin : uint8_t
    {
          Opened    //!< The transaction is open and holds the write lock of the file.
        , Busy      //!< Another connection kept the write lock for the whole busy timeout.
        , Failed    //!< The transaction is not open for another reason.
    };

    //!< The structure of a filter by scopes and priorities
    struct ScopeFilter
    {
        uint32_t    scopeId     { 0u }; //!< Scope ID
        uint32_t    scopePrio   { 0u }; //!< Scope log prio
    };

    /**
     * \brief   The place of one row in the time ordered reading of the logs. The row id
     *          follows the timestamp so that the place stays unique when two logs were
     *          generated in the same moment.
     **/
    struct LogPosition
    {
        TIME64      timeCreated { 0 };  //!< The moment the log was generated.
        uint64_t    rowId       { 0 };  //!< The row of the log in the table.
    };

    /**
     * \brief   One stretch of time during which the logs of a scope are left out of the
     *          reading. An end of zero means the stretch is still open.
     **/
    struct RefusedSpan
    {
        uint32_t    scopeId     { 0u }; //!< The scope to leave out.
        ITEM_ID     targetId    { 0u }; //!< The process the scope belongs to.
        TIME64      fromTime    { 0 };  //!< The moment it stopped being read, zero for the whole file.
        TIME64      toTime      { 0 };  //!< The moment it started being read again, zero while still open.
    };

    /**
     * \brief   A marker of one log row, its master. A marker has no place of its own: it shows with
     *          its master wherever sorting or filtering puts the master. Its level and note can be
     *          changed; its master, author and the moment it was set never change.
     **/
    struct LogMarker
    {
        uint32_t            markerId    { 0u };     //!< The ID of the marker.
        uint32_t            masterId    { 0u };     //!< The ID of the log row the marker belongs to.
        areg::LogPriority   level       { areg::LogPriority::PrioInvalid }; //!< One of the `PrioMarker*` priorities.
        TIME64              timeSet     { 0 };      //!< The moment the marker was set.
        areg::String        author      { };        //!< The one who set the marker.
        areg::String        note        { };        //!< The note of the marker.
        areg::String        editor      { };        //!< The one who changed the marker last, empty if never changed.
        TIME64              timeEdited  { 0 };      //!< The moment of the last change, 0 if never changed.
    };

//////////////////////////////////////////////////////////////////////////
// Static methods
//////////////////////////////////////////////////////////////////////////
public:

    /**
     * \brief   Returns the SQL query to read instance dependent log scopes from the database. The
     *          ID of the instance can be specified (bound) to read scopes.
     **/
    static String read_scopes_query();

    /**
     * \brief   Returns the SQL query to read all instances from the database.
     **/
    static String read_instances_query();

    /**
     * \brief   Returns the SQL query to read all log messages from the database.
     **/
    static String read_all_log_messages_query();

    /**
     * \brief   Returns true if the priority is one of the marker levels: `PrioMarker`,
     *          `PrioMarkerInfo`, `PrioMarkerWarning` or `PrioMarkerError`.
     **/
    [[nodiscard]]
    static constexpr bool is_marker_level(areg::LogPriority level) noexcept;

//////////////////////////////////////////////////////////////////////////
// Constructor / Destructor
//////////////////////////////////////////////////////////////////////////
public:
    LogSqliteDatabase();
    virtual ~LogSqliteDatabase();

//////////////////////////////////////////////////////////////////////////
// Attributes
//////////////////////////////////////////////////////////////////////////
public:
    /**
     * \brief   Returns true if logging in the database is enabled. If logging is disabled, no
     *          database operation is performed.
     **/
    [[nodiscard]]
    inline bool is_database_logging_enabled() const noexcept;

    /**
     * \brief   Enables or disables the database logging. This flag should be set before initializing
     *          database, where the database file and data tables are created and initialized.
     *
     * \param   enable      Flag, indicating whether the logging in the database is enabled or not.
     **/
    inline void set_database_logging_enabled(bool enable) noexcept;

    /**
     * \brief   Returns database file path.
     **/
    [[nodiscard]]
    inline const String& database_path() const noexcept;

    /**
     * \brief   Returns the initial database file path. The initial file path may contain mask like
     *          timestamp, so that each time database is disconnected and connected again with the
     *          empty file path, it creates new file.
     **/
    [[nodiscard]]
    inline const String& initial_database_path() const noexcept;

    /**
     * \brief   Returns SQLite database object.
     **/
    [[nodiscard]]
    inline SqliteDatabase& database() noexcept;

    /**
     * \brief   Returns SQLite database object.
     **/
    [[nodiscard]]
    inline const SqliteDatabase& database() const noexcept;

    /**
     * \brief   Returns SQLite database object.
     **/
    [[nodiscard]]
    inline SqliteStatement& statement() noexcept;

    /**
     * \brief   Returns SQLite database object.
     **/
    [[nodiscard]]
    inline const SqliteStatement& statement() const noexcept;

    /**
     * \brief   Returns true if the specified table exists or not.
     *
     * \param   table       The name of the table to check.
     * \param   master      The name of the schema to check. If nullptr, the default schema is used.
     * \return  Returns true if specified table exists in the specified schema.
     **/
    [[nodiscard]]
    bool table_exists(const char* table, const char* master = nullptr);

    /**
     * \brief   Drops specified table.
     * 
     * \param   table   The name of the table to drop.
     **/
    bool drop_table(const char* table);

//////////////////////////////////////////////////////////////////////////
// Overrides
//////////////////////////////////////////////////////////////////////////
public:

/************************************************************************/
// DatabaseEngine class overrides.
/************************************************************************/

    /**
     * \brief   Returns true if SqliteDatabase engine is opened and operable. Otherwise, returns false.
     **/
    bool is_operable() const noexcept final;

    /**
     * \brief   Connects to the specified database.
     *
     * \param   dbPath      The path to the database. If needed, the path may contain file path or
     *                      URL, user name and password. It is up to Database engine to parse the
     *                      path and initialize the connection. If the parameter is empty, it should
     *                      take the data from the 'areg.init' configuration file.
     * 
     * \param   role        The recorder writes the logs: it sets the write mode of the file,
     *                      prepares the insert statement and copies the write-ahead log in the
     *                      background. A viewer does none of that and may still write markers.
     * \return  Returns true if the file is a log database, or empty or missing for a recorder.
     **/
    bool connect(const String& dbPath, areg::DatabaseRole role) final;

    /**
     * \brief   Disconnects connected SqliteDatabase.
     **/
    void disconnect() final;

    /**
     * \brief   Execute the SQL script.
     *
     * \param   sql     The SQL script to execute.
     * \return  Returns true if succeeds to execute the SQL script.
     **/
    bool execute(const String & sql) final;

    /**
     * \brief   Call to start a transaction for multiple operations. Requires a matching commit or
     *          rollback call.
     **/
    bool begin() final;

    /**
     * \brief   Opens a transaction that takes the write lock of the file at once, so the writes
     *          inside it do not wait for another connection. Requires a matching commit or rollback
     *          call when it returns WriteBegin::Opened.
     *
     * \return  Returns WriteBegin::Opened when the transaction is open, WriteBegin::Busy when
     *          another connection held the write lock for the whole busy timeout, and
     *          WriteBegin::Failed in any other case.
     **/
    WriteBegin begin_write();

    /**
     * \brief   Commits or rolls back the SqliteDatabase changes and returns true if succeeded.
     *
     * \param   doCommit    If true, the SqliteDatabase engine should commit the changes. Otherwise,
     *                      the SqliteDatabase engine should rollback the changes.
     * \return  Returns true if operation succeeded. Otherwise, returns false.
     **/
    bool commit(bool doCommit) final;

/************************************************************************/
// LogDatabaseEngine class overrides.
/************************************************************************/

    /**
     * \brief   Returns true if the database and the log tables are initialized, and ready to log messages.
     **/
    bool tables_initialized() const noexcept final;

    /**
     * \brief   Called when logging message should be saved in the database.
     *
     * \param   message     The structure of the message to log.
     * \return  Returns true if succeeded to save the log in the database.
     **/
    bool log_message(const areg::LogEntry & message) final;

    /**
     * \brief   Returns the identifier of the log message saved by the last successful call of
     *          `log_message()`, or 0 if no message was saved yet.
     *
     * \note    Read it right after the call whose identifier is needed. Any other insert on the
     *          same connection replaces the value.
     **/
    [[nodiscard]]
    uint32_t last_log_id() const noexcept;

    /**
     * \brief   Saves the log message with the given identifier. Used by a writer that gives the
     *          identifiers itself, before the rows reach the database.
     *
     * \param   message     The structure of the message to log.
     * \param   logId       The identifier of the row. Zero lets the database choose it.
     * \return  Returns true if succeeded to save the log in the database.
     **/
    bool log_message(const areg::LogEntry & message, uint32_t logId);

    /**
     * \brief   Saves a log row that reports how many log messages were dropped because the
     *          database could not keep up with the incoming rate. The text starts with "Dropped".
     *
     * \param   dropped     The number of the dropped log messages.
     * \param   logId       The identifier of the row. Zero lets the database choose it.
     * \return  Returns true if succeeded to save the row.
     **/
    bool log_dropped_messages(uint32_t dropped, uint32_t logId);

    /**
     * \brief   Returns the greatest identifier in the logs table, or 0 if the table is empty.
     **/
    [[nodiscard]]
    uint32_t max_log_id();

    /**
     * \brief   Returns the greatest identifier in the markers table, or 0 if the file has no
     *          markers.
     **/
    [[nodiscard]]
    uint32_t max_marker_id();

    /**
     * \brief   Deletes one log message and its markers from the database, together.
     *
     * \param   logId   The identifier of the log message, as returned by `last_log_id()`.
     * \return  Returns true if the statements ran. A missing identifier is not an error.
     **/
    bool remove_log(uint32_t logId);

    /**
     * \brief   Sets a marker on an existing log row. A file written by an older version gains the
     *          tables and columns of this version first. The author is cut to `areg::LOG_NAME_SIZE - 1`
     *          bytes and the note to 1023 bytes. On a connection that writes logs, call it inside
     *          the open transaction of the logs, so that the file has one writer.
     *
     * \param   masterId    The identifier of the log row to mark, as returned by `last_log_id()`
     *                      or read by `fill_log_window()`.
     * \param   level       The level of the marker: `PrioMarker`, `PrioMarkerInfo`,
     *                      `PrioMarkerWarning` or `PrioMarkerError`.
     * \param   author      The one who sets the marker. Can be empty.
     * \param   note        The note of the marker. Can be empty.
     * \return  Returns the identifier of the new marker. Returns 0 if the level is not a marker
     *          level, the log row does not exist, or the marker was not saved.
     **/
    uint32_t add_marker(uint32_t masterId, areg::LogPriority level, const areg::String& author, const areg::String& note);

    /**
     * \brief   Sets a marker with the given identifier on an existing log row, as `add_marker()`
     *          does. Used by a writer that gives the identifiers itself.
     *
     * \param   markerId    The identifier of the marker.
     * \param   masterId    The identifier of the log row to mark.
     * \param   level       The level of the marker, one of the `PrioMarker*` priorities.
     * \param   author      The one who sets the marker. Can be empty.
     * \param   note        The note of the marker. Can be empty.
     * \param   timeSet     The moment the marker was set.
     * \return  Returns true if the marker was saved. Returns false if the level is not a marker
     *          level or the log row does not exist.
     **/
    bool insert_marker(uint32_t markerId, uint32_t masterId, areg::LogPriority level, const areg::String& author, const areg::String& note, TIME64 timeSet);

    /**
     * \brief   Changes the level and the note of a marker and records who changed it and when. The
     *          master, the author and the moment the marker was set stay as they are.
     *
     * \param   markerId    The identifier of the marker.
     * \param   level       The new level, one of the `PrioMarker*` priorities.
     * \param   note        The new note, cut to 1023 bytes. Can be empty.
     * \param   editor      The one who changes the marker, cut to `areg::LOG_NAME_SIZE - 1` bytes. Can be empty.
     * \param   timeEdited  The moment of the change.
     * \return  Returns true if the marker exists and was changed. Returns false if the level is not
     *          a marker level, the marker does not exist, or the change was not saved.
     **/
    bool update_marker(uint32_t markerId, areg::LogPriority level, const areg::String& note, const areg::String& editor, TIME64 timeEdited);

    /**
     * \brief   Puts a marker back exactly as given, with its identifier, author, times and editor.
     *          A marker with the same identifier is replaced. Used to undo a removal or a change.
     *
     * \param   marker  The marker to put back, as read by `read_markers()`.
     * \return  Returns true if the marker was saved. Returns false if the identifier is 0, the level
     *          is not a marker level, or the master row does not exist.
     **/
    bool restore_marker(const LogMarker& marker);

    /**
     * \brief   Removes one marker.
     *
     * \param   markerId    The identifier of the marker, as returned by `add_marker()`.
     * \return  Returns true if the statement ran. A missing identifier is not an error. Returns
     *          false if the file has no markers table.
     **/
    bool remove_marker(uint32_t markerId);

    /**
     * \brief   Reads all markers of the file, in the order they were set. In a file written by a
     *          version without marker changes the editor is empty and the time of change is 0.
     *
     * \param[out] markers The list to fill. It is cleared first.
     * \return  Returns the number of markers. Returns 0 if the file has no markers table.
     **/
    uint32_t read_markers(std::vector<LogMarker>& markers);

    /**
     * \brief   Called when need to log information about log source instance.
     *
     * \param   instance        The structure of the logging message source to save in database.
     * \param   timestamp       The timestamp to register when the instance is logged.
     * \return  Returns true if succeeded to save the log instance in the database.
     **/
    bool log_instance_connected(const areg::ConnectedInstance & instance, const DateTime & timestamp) final;

    /**
     * \brief   Called when an instance of log source is disconnected. This call should as well
     *          automatically deactivate the log scopes.
     *
     * \param   cookie          The cookie ID of the instance to mark as disconnected.
     * \param   timestamp       The deactivation timestamp to set.
     * \return  Returns true if operation succeeded.
     **/
    bool log_instance_disconnected(const ITEM_ID & cookie, const DateTime & timestamp) final;

    /**
     * \brief   Called when need to log the information of the scope in the database.
     *
     * \param   scope           The log scope information to save in the database.
     * \param   cookie          The cookie of the log scope owner instance.
     * \param   timestamp       The timestamp to register when the scope is logged.
     * \return  Returns true if succeeded to save the log scope in the database.
     **/
    bool log_scope_activate(const areg::ScopeEntry & scope, const ITEM_ID & cookie, const DateTime & timestamp) final;

    /**
     * \brief   Called when need to log the information of the scope in the database.
     *
     * \param   scopeName       The name of the scope.
     * \param   scopeId         The ID of the scope.
     * \param   scopePrio       The log priority of the scope.
     * \param   cookie          The cookie of the log scope owner instance.
     * \param   timestamp       The timestamp to register when the scope is logged.
     * \return  Returns true if succeeded to save the log scope in the database.
     **/
    bool log_scope_activate(const String & scopeName, uint32_t scopeId, uint32_t scopePrio, const ITEM_ID & cookie, const DateTime & timestamp) final;

    /**
     * \brief   Called when need to log the information of the list of scopes in the database.
     *
     * \param   scopes          The information of the list of the log scope to save in the
     *                          database.
     * \param   cookie          The cookie of the log scope owner instance.
     * \param   timestamp       The timestamp to register when the scope is logged.
     * \return  Returns the number of scope entries saved in the database.
     **/
    uint32_t log_scopes_activate(const areg::ScopeNames& scopes, const ITEM_ID& cookie, const DateTime& timestamp) final;

    /**
     * \brief   Call to deactivate all scopes related with the specified cookie ID.
     *
     * \param   cookie          The cookie ID, which scopes should be marked as deactivated.
     * \param   timestamp       The deactivation timestamp to set.
     * \return  Returns true if operation succeeded.
     **/
    bool log_scopes_deactivate(const ITEM_ID & cookie, const DateTime & timestamp) final;

    /**
     * \brief   Call to deactivate a single scope related with the specified cookie ID.
     *
     * \param   cookie          The cookie ID, which scope should be marked as deactivated.
     * \param   scopeId         The scope ID to mark as deactivated.
     * \param   timestamp       The deactivation timestamp to set.
     * \return  Returns true if operation succeeded.
     **/
    bool log_scope_deactivate(const ITEM_ID & cookie, uint32_t scopeId, const DateTime & timestamp) final;

    /**
     * \brief   Rolls back the database changes and returns true if succeeded.
     **/
    bool rollback() final;

//////////////////////////////////////////////////////////////////////////
// Attributes and operations
//////////////////////////////////////////////////////////////////////////

    /**
     * \brief   Call to query and get list of names of connected instances from log database.
     * 
     * \param[out] names       On output, the vector contains names of connected instances.
     **/
    void log_instance_names(std::vector<areg::String>& names);

    /**
     * \brief   Call to query and get list of names of connected instances from log database.
     **/
    [[nodiscard]]
    std::vector<areg::String> log_instance_names();

    /**
     * \brief   Call to query and get list of IDs of connected instances from log database.
     * \param[out] ids     On output, the vector contains IDs of connected instances.
     **/
    void log_instances(std::vector<ITEM_ID>& ids);

    /**
     * \brief   Call to query and get list of IDs of connected instances from log database.
     **/
    [[nodiscard]]
    std::vector<ITEM_ID> log_instances();

    /**
     * \brief   Call to query and get list of names of threads of the connected instances from log database.
     * \param[out] names       On output, the vector contains names of threads of connected instances.
     **/
    void log_thread_names(std::vector<areg::String>& names);

    /**
     * \brief   Call to query and get list of names of threads of the connected instances from log database.
     **/
    [[nodiscard]]
    std::vector<String> log_thread_names();

    /**
     * \brief   Call to query and get list of IDs of threads of the connected instances from log database.
     * \param[out] ids     On output, the vector contains IDs of threads of connected instances.
     **/
    void log_threads(std::vector<ITEM_ID>& ids);

    /**
     * \brief   Call to query and get list of IDs of threads of the connected instances from log database.
     **/
    [[nodiscard]]
    std::vector<ITEM_ID> log_threads();

    /**
     * \brief   Call to get the list of log priorities.
     * \param   names       On output, the vector contains names of log priorities.
     **/
    void log_priority_names(std::vector<areg::String>& names);

    /**
     * \brief   Call to get the list of log priorities.
     **/
    [[nodiscard]]
    std::vector<areg::String> log_priority_names();

    /**
     * \brief   Call to query and get information of connected instances from log database. This
     *          query will receive list of all registered instances.
     *
     * \param[out] infos       On output, the vector contains information of connected instances.
     **/
    void log_instance_infos(std::vector< areg::ConnectedInstance>& infos);

    /**
     * \brief   Call to query and get information of connected instances from log database. This
     *          query will receive list of all registered instances.
     **/
    [[nodiscard]]
    std::vector<areg::ConnectedInstance> log_instance_infos();

    /**
     * \brief   Call to query and get information of log scopes of specified instance from log
     *          database. This query will receive list of all registered scopes.
     *
     * \param[out]  scopes  On output, the vector contains information of log scopes.
     * \param       instId  The ID of the instance to get log scopes.
     **/
    void log_inst_scopes(std::vector<areg::ScopeEntry>& scopes, ITEM_ID instId);

    /**
     * \brief   Call to query and get information of log scopes of specified instance from log
     *          database. This query will receive list of all registered scopes.
     *
     * \param   instId      The ID of the instance to get log scopes.
     **/
    [[nodiscard]]
    std::vector<areg::ScopeEntry> log_inst_scopes(ITEM_ID instId);

    /**
     * \brief   Call to get all log messages from log database.
     *
     * \param[out] messages    On output, the vector contains all log messages.
     **/
    void log_messages(std::vector<SharedBuffer>& messages);

    /**
     * \brief   Call to get all log messages from log database.
     **/
    [[nodiscard]]
    std::vector<areg::SharedBuffer> log_messages();

    /**
     * \brief   Call to get log messages of the specified instance from log database. If `instId` is
     *          `areg::COOKIE_ANY` it receives the list of all instances similar to the call to `log_messages()`.
     *
     * \param[out]  messages    On output, the vector contains log messages of the specified instance.
     * \param       instId      The ID of the instance to get log messages. If `areg::COOKIE_ANY`
     *                          it receives log messages of all instances.
     **/
    void log_inst_messages(std::vector<areg::SharedBuffer>& messages, ITEM_ID instId = areg::COOKIE_ANY);

    /**
     * \brief   Call to get log messages of the specified instance from log database. If `instId` is
     *          `areg::COOKIE_ANY` it receives the list of all instances similar to the call to `log_messages()`.
     *
     * \param   instId  The ID of the instance to get log messages. If `areg::COOKIE_ANY`
     *                  it receives log messages of all instances.
     **/
    [[nodiscard]]
    std::vector<areg::SharedBuffer> log_inst_messages(ITEM_ID instId = areg::COOKIE_ANY);

    /**
     * \brief   Call to get log messages of the specified scope from log database. If `scopeId` is
     *          `0` it receives the list of all scopes similar to the call to `log_messages()`.
     *
     * \param[out]  messages    On output, the vector contains log messages of the specified scope.
     * \param       scopeId     The ID of the scope to get log messages. If `0` it receives log messages of all scopes.
     **/
    void log_scope_messages(std::vector<areg::SharedBuffer>& messages, uint32_t scopeId = 0);

    /**
     * \brief   Call to get log messages of the specified scope from log database. If `scopeId` is
     *          `0` it receives the list of all scopes similar to the call to `log_messages()`.
     *
     * \param   scopeId     The ID of the scope to get log messages. If `0` it receives log messages of all scopes.
     **/
    [[nodiscard]]
    std::vector<areg::SharedBuffer> log_scope_messages(uint32_t scopeId = 0);

    /**
     * \brief   Call to get log messages of the specified instance and log scope ID from log
     *          database. If `instId` is `areg::COOKIE_ANY` and `scopeId` is `0`, it receives
     *          the list of all logs similar to the call to `log_messages()`.
     *
     * \param[out] messages    On output, the vector contains log messages of the specified instance
     *                         and scope.
     * \param   instId      The ID of the instance to get log messages. If `areg::COOKIE_ANY`
     *                      it receives log messages of all instances.
     * \param   scopeId     The ID of the scope to get log messages. If `0` it receives log messages of all scopes.
     **/
    void log_messages(std::vector<areg::SharedBuffer>& messages, ITEM_ID instId, uint32_t scopeId);

    /**
     * \brief   Call to get log messages of the specified instance and log scope ID from log
     *          database. If `instId` is `areg::COOKIE_ANY` and `scopeId` is `0`, it receives
     *          the list of all logs similar to the call to `log_messages()`.
     *
     * \param   instId      The ID of the instance to get log messages. If `areg::COOKIE_ANY`
     *                      it receives log messages of all instances.
     * \param   scopeId     The ID of the scope to get log messages. If `0` it receives log messages of all scopes.
     **/
    [[nodiscard]]
    std::vector<areg::SharedBuffer> log_messages(ITEM_ID instId, uint32_t scopeId);

    /**
     * \brief   Call to get log scopes using SQLite Statement object. The SQLite Statement should be
     *          already initialized and the parameters should be bound, if there is any. The method
     *          will extract the log scopes from the statement up to the specified maximum number of
     *          entries or all if the `maxEntries` is `-1`.
     *
     * \param[out] scopes   The vector to fill with log scopes. The extracted scopes will be
     *                      added to the existing vector.
     * \param   stmt        The SQLite Statement object to extract log scopes. The Statement should
     *                      be already initialized and the parameters should be bound, if there is any.
     * \param   maxEntries  The maximum number of log scopes to extract from the statement. If this number is negative,
     *                      it should extract all available log scopes.
     * \return  Returns number of entries added to the vector.
     **/
    static int32_t log_inst_scopes(std::vector<areg::ScopeEntry>& scopes, areg::ext::SqliteStatement& stmt, int32_t maxEntries = -1);

    /**
     * \brief   Call to get log messages using SQLite Statement object. The SQLite Statement should
     *          be already initialized and the parameters should be bound, if there is any. The
     *          method will extract the log messages from the statement up to the specified maximum
     *          number of entries or all if the `maxEntries` is `-1`.
     *
     * \param[out] logs     The vector to fill with log messages. The extracted messages will be
     *                      added to the existing vector.
     * \param   stmt        The SQLite Statement object to extract log messages. The Statement should be
     *                      already initialized and the parameters should be bound, if there is any.
     * \param   maxEntries  The maximum number of log messages to extract from the statement. If this number is negative,
     *                      it should extract all available log messages.
     * \return  Returns number of entries added to the vector.
     **/
    static int32_t log_messages(std::vector<areg::SharedBuffer>& logs, areg::ext::SqliteStatement& stmt, int32_t maxEntries = -1);

    /**
     * \brief   Fills log instances in the specified array. The array should be initialized and it
     *          should have enough space to set data. The method does not append instance to the
     *          array. Use `count_log_instances()` method to know the initialized size of array to
     *          re-size. On output, the `infos` array will not change the size and will contain
     *          instance information extracted from database.
     *
     * \param[in,out] infos     The array to set instance information from database. It should
     *                          have enough space to set data. On output, this array will not
     *                          change the size.
     * \param   stmt            The SQLite Statement object to extract instance information. The
     *                          Statement should be already initialized and prepared to extract instance information.
     * \return  Returns number of entries set in the array.
     **/
    static int32_t fill_log_instances(std::vector<areg::ConnectedInstance>& infos, areg::ext::SqliteStatement& stmt);

    /**
     * \brief   Fills scope data in the specified array. The array should be initialized and it
     *          should have enough space to set data. The method does not append scope to the array.
     *          Use `count_scope_entries()` method to know the initialized size of array to re-size.
     *          On output, the `scopes` array will not change the size and it will contain scope
     *          information starting at position `startAt` and maximum `maxEntries`, if this number
     *          is positive. This method can be called in the loop until the returns number is equal
     *          to `maxEntries`.
     *
     * \param[in,out] scopes    The array to set scope information from database. It should have
     *                          enough space to set data. On output, this array will not change
     *                          the size and will contain scope information starting from position
     *                          `startAt` with maximum `maxEntries` number of entries, if it is
     *                          positive number.
     * \param   stmt            The SQLite Statement object to extract scope information. The Statement
     *                          should be already initialized and prepared to extract scope information.
     * \param   startAt         The zero-based position to start to fill scope data. The first call in
     *                          the loop should have position 0.
     * \param   maxEntries      The maximum number of scope entries to set in the array. If this number is negative,
     *                          it should fetch all remaining scope entries.
     * \return  Returns number of entries set in the array.
     **/
    static int32_t fill_inst_scopes(std::vector<areg::ScopeEntry>& scopes, areg::ext::SqliteStatement& stmt, uint32_t startAt, int32_t maxEntries = -1);

    /**
     * \brief   Fills log message data in the specified array. The array should be initialized and
     *          it should have enough space to set data. The method does not append log message to
     *          the array. Use `count_log_entries()` method to know the initialized size of array to
     *          re-size. On output, the `logs` array will not change the size and it will contain
     *          log messages starting at position `startAt` and maximum `maxEntries`, if this number
     *          is positive. This method can be called in the loop until the returns number is equal
     *          to `maxEntries`.
     *
     * \param[in,out] logs      The array to set log message information from database. It should
     *                          have enough space to set data. On output, this array will not
     *                          change the size and will contain log messages starting from
     *                          position `startAt` with maximum `maxEntries` number of entries, if
     *                          it is positive number.
     * \param   stmt            The SQLite Statement object to extract log messages. The Statement
     *                          should be already initialized and prepared to extract log messages.
     * \param   startAt         The zero-based position to start to fill log messages. The first call in
     *                          the loop should have position 0.
     * \param   maxEntries      The maximum number of log messages to set in the array. If this number is negative,
     *                          it should fetch all remaining log messages.
     * \return  Returns number of entries set in the array.
     **/
    static int32_t fill_log_messages(std::vector<areg::SharedBuffer>& logs, areg::ext::SqliteStatement& stmt, uint32_t startAt, int32_t maxEntries = -1);

    /**
     * \brief   Call to setup statement to read the list of logging scopes from log database. The
     *          statement will fetch all scopes if `instId` is `areg::TARGET_ALL`. The
     *          statement object should be already initialized and bind with the log database. The
     *          logging database should be opened for reading data.
     *
     * \param[out]  stmt    The SQLite statement object bound with SQLite logging database.
     * \param       instId  The ID of instance to filter. If `areg::TARGET_ALL` is specified, it applies filter for all instances.
     * \return  Returns number of scopes of specified instance.
     **/
    uint32_t setup_statement_read_scopes(areg::ext::SqliteStatement& stmt, ITEM_ID instId = areg::TARGET_ALL);

    /**
     * \brief   Call to setup statement to read the list of logs from logging database. The
     *          statement will fetch all logs if `instId` is `areg::TARGET_ALL`. The statement
     *          object should be already initialized and bind with the log database. The logging
     *          database should be opened for reading data.
     *
     * \param[out]  stmt    The SQLite statement object bound with SQLite logging database.
     * \param       instId  The ID of instance to filter. If `areg::TARGET_ALL` is specified, it applies filter for all instances.
     * \param       limit   The maximum number of rows to return. A negative value means no limit.
     * \param       offset  The zero-based row offset for pagination.
     * \return  Returns number of log messages of specified instance ID.
     **/
    uint32_t setup_statement_read_logs(
        areg::ext::SqliteStatement& stmt,
        ITEM_ID instId = areg::TARGET_ALL,
        int32_t limit = -1,
        uint32_t offset = 0
    );

    /**
     * \brief   Sets up the log filters.
     *
     * \param   instId      The ID of instance to filter.
     * \param   filter      The scope prio filters to setup.
     * \return  Returns number of log entries after applying filter.
     **/
    uint32_t setup_filter_logs(ITEM_ID instId, const areg::ArrayList<ScopeFilter>& filter);

    /**
     * \brief   Sets up the statement to extract filtered logs from database for the given instance
     *          and returns the number of filtered logs to extract.
     *
     * \param[out]  stmt    The statement object to use to extract logs from database.
     * \param       instId  The ID of instance to filter. If `areg::TARGET_ALL` is specified, it applies filter for all instances.
     * \return  Returns number of log entries after applying filter.
     **/
    uint32_t setup_statement_read_filter_logs(areg::ext::SqliteStatement& stmt, ITEM_ID instId = areg::TARGET_ALL);

    /**
     * \brief   Returns number of log messages of specified instance ID. Returns number of all log
     *          messages if the instance ID is `areg::TARGET_ALL`.
     *
     * \param   instId      The ID of instance to filter. If `areg::TARGET_ALL` is specified, it returns number of all log messages.
     **/
    [[nodiscard]]
    uint32_t count_log_entries(ITEM_ID instId = areg::TARGET_ALL);

    /**
     * \brief   Returns number of scopes of specified instance ID. Returns number of all scopes if
     *          the instance ID is `areg::TARGET_ALL`.
     *
     * \param   instId      The ID of instance to filter. If `areg::TARGET_ALL` is specified, it returns number of all scopes.
     **/
    [[nodiscard]]
    uint32_t count_scope_entries(ITEM_ID instId = areg::TARGET_ALL);

    /**
     * \brief   Returns number of log instances.
     **/
    [[nodiscard]]
    uint32_t count_log_instances();

    /**
     * \brief   Returns number of filtered log messages of specified instance ID.
     * 
     * \param   instId      The ID of instance to filter. If `areg::TARGET_ALL` is specified,
     *                      it returns number of all log messages.
     **/
    [[nodiscard]]
    uint32_t count_filter_logs(ITEM_ID instId = areg::TARGET_ALL);

    /**
     * \brief   Resets the logging priority filter mask of the specified instance ID or for all
     *          instances. Returns true if operation succeeded.
     *
     * \param   instId  The ID of instance to reset filter. If `areg::TARGET_ALL` is specified, it resets filter for all
     **/
    bool reset(ITEM_ID instId = areg::TARGET_ALL);

    /**
     * \brief   Disables the logging priority filter mask of the specified instance ID or for all
     *          instances. Returns true if operation succeeded.
     **/
    bool disable_filter_mask(ITEM_ID instId = areg::TARGET_ALL);

    /**
     * \brief   Creates the index that orders the logs by the time they were generated, unless
     *          the database already carries it. A database created by this class has the index
     *          from the start; a file written before the index existed gains it here.
     *
     *          Building it over an existing large table takes time proportional to the number
     *          of rows, so call it from a worker thread and not while serving the interface.
     *
     * \return  Returns true if the database carries the index when the call returns. A database
     *          opened read only cannot gain it and returns false.
     **/
    bool ensure_time_index();

    /**
     * \brief   Prepares a statement that reads one window of logs in the order they were
     *          generated, starting after the given place. Rows that a refused span covers
     *          are left out by the query itself, so the window comes back full.
     *
     * \param   stmt    The statement to prepare.
     * \param   after   The place to continue from. A zeroed place starts at the first log.
     * \param   limit   The greatest number of rows the window holds.
     * \return  Returns true if the statement is ready to be read.
     **/
    bool setup_statement_read_window(SqliteStatement& stmt, const LogPosition& after, int32_t limit);

    /**
     * \brief   Prepares a statement that reads one window of logs backwards, ending before
     *          the given place. The rows come back newest first, so the caller reverses them.
     *
     * \param   stmt    The statement to prepare.
     * \param   before  The place to read back from. A zeroed place starts at the last log.
     * \param   limit   The greatest number of rows the window holds.
     * \return  Returns true if the statement is ready to be read.
     **/
    bool setup_statement_read_window_back(SqliteStatement& stmt, const LogPosition& before, int32_t limit);

    /**
     * \brief   Prepares a statement that reads one window of filtered logs in the order they were
     *          generated, starting after the given place. A row passes when it has no scope, or
     *          when the rules set by `setup_filter_logs()` pass its scope and priority.
     *
     * \param   stmt    The statement to prepare.
     * \param   instId  The instance to read. `areg::TARGET_ALL` reads all instances.
     * \param   after   The place to continue from. A zeroed place starts at the first log.
     * \param   limit   The greatest number of rows the window holds.
     * \return  Returns true if the statement is ready to be read. Returns false if no filter is set.
     **/
    bool setup_statement_read_filter_window(SqliteStatement& stmt, ITEM_ID instId, const LogPosition& after, int32_t limit);

    /**
     * \brief   Prepares a statement that reads one window of filtered logs backwards, ending before
     *          the given place. The rows come back newest first, so the caller reverses them.
     *
     * \param   stmt    The statement to prepare.
     * \param   instId  The instance to read. `areg::TARGET_ALL` reads all instances.
     * \param   before  The place to read back from. A zeroed place starts at the last log.
     * \param   limit   The greatest number of rows the window holds.
     * \return  Returns true if the statement is ready to be read. Returns false if no filter is set.
     **/
    bool setup_statement_read_filter_window_back(SqliteStatement& stmt, ITEM_ID instId, const LogPosition& before, int32_t limit);

    /**
     * \brief   Prepares a statement that reads one window of logs at a row number, in the order
     *          the window methods read. A jump far away reads its window here once, then the
     *          place of the last row read continues by keyset. The query skips `offset` rows,
     *          so it costs as much as the rows before the window.
     *
     * \param   stmt    The statement to prepare. Read it with `fill_log_window()`.
     * \param   offset  The number of the first row of the window, counted from 0.
     * \param   limit   The greatest number of rows the window holds.
     * \return  Returns true if the statement is ready to be read.
     **/
    bool setup_statement_read_window_at(SqliteStatement& stmt, uint32_t offset, int32_t limit);

    /**
     * \brief   Prepares a statement that reads one window of filtered logs at a row number of the
     *          filtered rows, in the order `setup_statement_read_filter_window()` reads.
     *
     * \param   stmt    The statement to prepare. Read it with `fill_log_window()`.
     * \param   instId  The instance to read. `areg::TARGET_ALL` reads all instances.
     * \param   offset  The number of the first filtered row of the window, counted from 0.
     * \param   limit   The greatest number of rows the window holds.
     * \return  Returns true if the statement is ready to be read. Returns false if no filter is set.
     **/
    bool setup_statement_read_filter_window_at(SqliteStatement& stmt, ITEM_ID instId, uint32_t offset, int32_t limit);

    /**
     * \brief   Prepares a statement that reads the log rows that have a marker of the given levels,
     *          in the order they were generated, with the columns of a window. If a filter is set
     *          by `setup_filter_logs()`, only the rows it passes are read.
     *
     * \param   stmt        The statement to prepare. Read it with `fill_log_window()`.
     * \param   instId      The instance to read. `areg::TARGET_ALL` reads all instances.
     * \param   levelMask   The bits of the marker levels to read. A row is read when one of its
     *                      markers has `(level & levelMask) != 0`; `PrioMarker` reads every marker.
     * \return  Returns the number of rows the statement reads. Returns 0 and leaves the statement
     *          empty if the file has no markers table.
     **/
    uint32_t setup_statement_read_marked_logs(SqliteStatement& stmt, ITEM_ID instId, uint16_t levelMask);

    /**
     * \brief   Replaces the stretches of time the reading leaves out. The stretches live in
     *          the temporary database, so they are dropped when the connection closes and
     *          they never touch the log file, including a file opened read only.
     *
     * \param   spans   The stretches to apply. An empty list reads everything again.
     * \return  Returns true if the stretches were applied.
     **/
    bool set_refused_spans(const areg::ArrayList<RefusedSpan>& spans);

    /**
     * \brief   Reads rows of a prepared window into the given list and reports the place of
     *          the last row read, which is where the next window continues from. The statement
     *          is reset when the call returns: a window is one query, and the connection holds
     *          no read after it.
     *
     * \param   logs        The list to append the rows to.
     * \param   stmt        The statement prepared by one of the window methods.
     * \param   maxEntries  The greatest number of rows to read. A negative value reads all rows.
     * \param   lastRead    On return, the place of the last row read.
     * \return  Returns the number of rows read.
     **/
    static int32_t fill_log_window(std::vector<areg::SharedBuffer>& logs, SqliteStatement& stmt, int32_t maxEntries, LogPosition& lastRead);

    /**
     * \brief   Reads rows of a prepared window as the method above does, and appends the database
     *          identifier of every row read, in the same order as the rows.
     *
     * \param   logs        The list to append the rows to.
     * \param   stmt        The statement prepared by one of the window methods.
     * \param   maxEntries  The greatest number of rows to read. A negative value reads all rows.
     * \param   lastRead    On return, the place of the last row read.
     * \param   rowIds      The list to append the identifiers of the rows to.
     * \return  Returns the number of rows read.
     **/
    static int32_t fill_log_window(std::vector<areg::SharedBuffer>& logs, SqliteStatement& stmt, int32_t maxEntries, LogPosition& lastRead, std::vector<uint32_t>& rowIds);

//////////////////////////////////////////////////////////////////////////
// Hidden methods
//////////////////////////////////////////////////////////////////////////
private:

    /**
     * \brief   Opens or creates the specified database file. The path can be relative or absolute,
     *          it may as contain the mask.
     *
     * \param   dbPath      The relative or absolute path the database file.
     * \param   role        What the connection does with the database.
     * \param[out] outIsEmpty  On output true if the database has no schema objects.
     * \return  Returns true if the file is a log database, or an empty one opened by a recorder.
     **/
    inline bool _open(const areg::String& dbPath, areg::DatabaseRole role, bool& outIsEmpty);

    /**
     * \brief   Inserts a marker on an existing log row. Called with mLock taken.
     *
     * \param   markerId    The identifier of the marker. Zero lets the database choose it.
     * \return  Returns the identifier of the saved marker, or 0 if it was not saved.
     **/
    inline uint32_t _insert_marker(uint32_t markerId, uint32_t masterId, areg::LogPriority level, const areg::String& author, const areg::String& note, TIME64 timeSet);

    /**
     * \brief   Adds to the open file the tables, columns and triggers of this version that it does
     *          not have, and writes the file kind and revision, all in one transaction. Does nothing
     *          once it succeeded on this connection. Called with mLock taken, before the first write.
     * \return  Returns true if the file has every part of this version when the call returns.
     **/
    inline bool _ensure_format();

    /**
     * \brief   Returns true if the table of the main database has the column. Called with mLock taken.
     **/
    inline bool _has_column(std::string_view table, std::string_view column);

    /**
     * \brief   Returns true if the log row exists. Called with mLock taken.
     **/
    inline bool _log_exists(uint32_t logId);

    /**
     * \brief   Returns the greatest value of the `id` column of the given table, or 0. Called
     *          with mLock taken.
     **/
    inline uint32_t _max_id(std::string_view sql);

    /**
     * \brief   In the opened empty database file, creates the tables and indexes and writes the
     *          initial information.
     * \return  Returns true if every statement succeeded.
     **/
    inline bool _create_schema() noexcept;

    /**
     * \brief   Logs the initial information in the database like logging version and application name.
     * \return  Returns true if both rows are written.
     **/
    inline bool _initialize() noexcept;

    /**
     * \brief   Extracts the log message from the SqliteStatement and copies it to the SharedBuffer.
     *
     * \param   stmt    The SqliteStatement to extract the log message.
     * \param   buf     The SharedBuffer to copy the log message.
     **/
    inline static void _copy_log_message(areg::ext::SqliteStatement& stmt, areg::SharedBuffer& buf);

    /**
     * \brief   Extracts the log instance from the SqliteStatement and copies it to the areg::ConnectedInstance.
     *
     * \param   stmt    The SqliteStatement to extract the log instance.
     * \param   inst    The areg::ConnectedInstance to copy the log instance.
     **/
    inline static void _copy_log_instances(areg::ext::SqliteStatement& stmt, areg::ConnectedInstance & inst);

    /**
     * \brief   Extracts the log scope from the SqliteStatement and copies it to the areg::ScopeEntry.
     *
     * \param   stmt        The SqliteStatement to extract the log scope.
     * \param   scope       The areg::ScopeEntry to copy the log scope.
     **/
    inline static void _copy_log_scopes(areg::ext::SqliteStatement& stmt, areg::ScopeEntry& scope);

    /**
     * \brief   Updates the filter information for the specified instance.
     *
     * \param   instId      The instance ID to apply filters.
     * \param   filter      The list of scopes and filter mask to apply.
     * \return  Returns true if operation succeeded.
     **/
    inline uint32_t _update_filter_log_scopes(ITEM_ID instId, const areg::ArrayList<ScopeFilter>& filter);

    /**
     * \brief   Creates the temporary table of refused stretches unless it already exists.
     **/
    inline bool _create_temp_refused() noexcept;

    /**
     * \brief   Prepares a filtered window from one of the filtered window queries and binds the
     *          instance, the place and the limit. Called with mLock taken.
     **/
    inline bool _setup_filter_window(SqliteStatement& stmt, ITEM_ID instId, const LogPosition& place, int32_t limit, std::string_view sqlFormat);

    /**
     * \brief   Reads the rows of a window, appends their identifiers if `rowIds` is not null, and
     *          resets the statement.
     **/
    inline static int32_t _fill_window(std::vector<areg::SharedBuffer>& logs, SqliteStatement& stmt, int32_t maxEntries, LogPosition& lastRead, std::vector<uint32_t>* rowIds);

    /**
     * \brief   Starts the background checkpoint of a writing connection and moves the write-ahead
     *          log checkpoints of the commits to it. Without it the commits checkpoint themselves.
     **/
    inline void _start_checkpointer();

    /**
     * \brief   Stops the background checkpoint and returns the checkpoints to the commits.
     **/
    inline void _stop_checkpointer();

    /**
     * \brief   Called by SQLite on the writing thread after each commit.
     *
     * \param   context     The background checkpoint of the connection.
     * \param   db          The writing connection.
     * \param   dbName      The name of the committed database.
     * \param   walPages    The number of pages in the write-ahead log.
     * \return  Returns 0 (SQLITE_OK).
     **/
    static int _on_wal_commit(void* context, ::sqlite3* db, const char* dbName, int walPages);

//////////////////////////////////////////////////////////////////////////
// Member variables.
//////////////////////////////////////////////////////////////////////////
protected:
    //!< The path to the SQLite database file.
    SqliteDatabase  mDatabase;

    //!< The statement to log messages in the database.
    SqliteStatement mStmtLogs;

    //!< The initial path to the SQLIte database file. The path may contain mask like timestamp.
    areg::String    mDbInitPath;

    //!< Flag, indicating whether the database and data tables are initialized or not.
    bool            mIsInitialized;

    //!< Flag, indicating whether the database logging is enabled or not.
    bool            mDbLogEnabled;

    //!< Flag, indicating whether the open file has every table, column and trigger of this version.
    bool            mFormatReady;

    //!< Protects the database operations.
    areg::CriticalSection   mLock;

    //!< The background checkpoint of a writing connection, null when the commits checkpoint themselves.
    std::unique_ptr<LogDbCheckpointer>  mCheckpointer;

//////////////////////////////////////////////////////////////////////////
// Forbidden calls.
//////////////////////////////////////////////////////////////////////////
private:
    AREG_NOCOPY_NOMOVE(LogSqliteDatabase);
};

//////////////////////////////////////////////////////////////////////////
// LogSqliteDatabase class inline methods.
//////////////////////////////////////////////////////////////////////////

constexpr bool LogSqliteDatabase::is_marker_level(areg::LogPriority level) noexcept
{
    return (level == areg::LogPriority::PrioMarker)
        || (level == areg::LogPriority::PrioMarkerInfo)
        || (level == areg::LogPriority::PrioMarkerWarning)
        || (level == areg::LogPriority::PrioMarkerError);
}

bool LogSqliteDatabase::is_database_logging_enabled() const noexcept
{
    return mDbLogEnabled;
}

inline void LogSqliteDatabase::set_database_logging_enabled(bool enable) noexcept
{
    mDbLogEnabled = enable;
}

inline const String& LogSqliteDatabase::database_path() const noexcept
{
    return mDatabase.path();
}

inline const String& LogSqliteDatabase::initial_database_path() const noexcept
{
    return mDbInitPath;
}

inline SqliteDatabase& LogSqliteDatabase::database() noexcept
{
    return mDatabase;
}

inline const SqliteDatabase& LogSqliteDatabase::database() const noexcept
{
    return mDatabase;
}

inline SqliteStatement& LogSqliteDatabase::statement() noexcept
{
    return mStmtLogs;
}

inline const SqliteStatement& LogSqliteDatabase::statement() const noexcept
{
    return mStmtLogs;
}

} // namespace areg::ext

#endif  // AREG_AREGEXTEND_DB_LOGSQLITEDATABASE_HPP
