/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        areglogger/client/private/LogObserverApi.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, Log Observer library API.
 *
 ************************************************************************/

#include "areglogger/client/LogObserverApi.h"
#include "areg/appbase/Application.hpp"
#include "areg/base/SyncPrimitives.hpp"

#include "areglogger/client/private/LoggerClient.hpp"
#include "areg/base/private/NeverDestroyed.hpp"

#include <atomic>

// Use these options if compile for Windows with MSVC
#ifdef _MSC_VER
    #pragma comment(lib, "areg")
    #pragma comment(lib, "aregextend")

#if defined(USE_SQLITE_PACKAGE) && (USE_SQLITE_PACKAGE != 0)
    #pragma comment(lib, "sqlite3")
#else   // defined(USE_SQLITE_PACKAGE) && (USE_SQLITE_PACKAGE != 0)
    #pragma comment(lib, "aregsqlite3")
#endif  //defined(USE_SQLITE_PACKAGE) && (USE_SQLITE_PACKAGE != 0)
#endif // _MSC_VER


namespace {
    struct LogObserverStruct
    {
        areg::Mutex     losLock     { false };  //!< The mutex to protect the log observer state and counter
        uint32_t        losCounter  { 0 };      //!< The log observer initialized counter
        ObserverState   losState    { ObserverState::ObserverUninitialized };   //!< The log observer state
        ObserverEvents  losEvents   { };        //!< The log observer events
    };
    
    LogObserverStruct& log_observer_data()
    {
        static areg::NeverDestroyed<LogObserverStruct> _theObserver;
        return _theObserver.object();
    }

    void _set_callbacks(ObserverEvents & dstCallbacks, const ObserverEvents* srcCallbacks)
    {
        if (srcCallbacks != nullptr)
        {
            dstCallbacks.evtObserverConfigured  = srcCallbacks->evtObserverConfigured;
            dstCallbacks.evtLogDbConfigured     = srcCallbacks->evtLogDbConfigured;
            dstCallbacks.evtServiceConnected    = srcCallbacks->evtServiceConnected;
            dstCallbacks.evtLoggingStarted      = srcCallbacks->evtLoggingStarted;
            dstCallbacks.evtLogDbCreated        = srcCallbacks->evtLogDbCreated;
            dstCallbacks.evtMessagingFailed     = srcCallbacks->evtMessagingFailed;
            dstCallbacks.evtInstConnected       = srcCallbacks->evtInstConnected;
            dstCallbacks.evtInstDisconnected    = srcCallbacks->evtInstDisconnected;
            dstCallbacks.evtLogRegisterScopes   = srcCallbacks->evtLogRegisterScopes;
            dstCallbacks.evtLogUpdatedScopes    = srcCallbacks->evtLogUpdatedScopes;
            dstCallbacks.evtLogMessage          = srcCallbacks->evtLogMessage;
            dstCallbacks.evtLogMessageEx        = srcCallbacks->evtLogMessageEx;
            dstCallbacks.evtLogSourceState      = srcCallbacks->evtLogSourceState;
            dstCallbacks.evtLogConfigRestored   = srcCallbacks->evtLogConfigRestored;
            dstCallbacks.evtLogConfigSaved      = srcCallbacks->evtLogConfigSaved;
        }
        else
        {
            dstCallbacks.evtObserverConfigured  = nullptr;
            dstCallbacks.evtLogDbConfigured     = nullptr;
            dstCallbacks.evtServiceConnected    = nullptr;
            dstCallbacks.evtLoggingStarted      = nullptr;
            dstCallbacks.evtLogDbCreated        = nullptr;
            dstCallbacks.evtMessagingFailed     = nullptr;
            dstCallbacks.evtInstConnected       = nullptr;
            dstCallbacks.evtInstDisconnected    = nullptr;
            dstCallbacks.evtLogRegisterScopes   = nullptr;
            dstCallbacks.evtLogUpdatedScopes    = nullptr;
            dstCallbacks.evtLogMessage          = nullptr;
            dstCallbacks.evtLogMessageEx        = nullptr;
            dstCallbacks.evtLogSourceState      = nullptr;
            dstCallbacks.evtLogConfigRestored   = nullptr;
            dstCallbacks.evtLogConfigSaved      = nullptr;
        }
    }

    inline bool _is_initialized(ObserverState state)
    {
        return (state != ObserverState::ObserverUninitialized);
    }

    inline bool _is_disconnected(ObserverState state)
    {
        return (state == ObserverState::ObserverDisconnected);
    }

    inline bool _is_connected(ObserverState state)
    {
        return (state >= ObserverState::ObserverConnected);
    }

    inline bool _is_started(ObserverState state)
    {
        return (state == ObserverState::ObserverConnected);
    }

    /**
     * \brief   Copies the text if the buffer holds it with its null-terminated character.
     * \param   text    The text to copy.
     * \param   buffer  The buffer to write, can be null.
     * \param   space   The length of the buffer, inclusive the null-terminated character.
     * \return  The number of characters copied. If the text is not copied, the space to allocate.
     **/
    inline int32_t _copy_text(const areg::String& text, char* buffer, int32_t space)
    {
        const int32_t length{ static_cast<int32_t>(text.length()) };
        if ((buffer != nullptr) && (space > length))
        {
            return static_cast<int32_t>(areg::copy_string<char, char>(buffer, static_cast<areg::CharCount>(space), text.as_string(), text.length()));
        }

        return (length != 0 ? length + 1 : 0);
    }
} // namespace

LOGGER_API_IMPL bool log_observer_initialize(const ObserverEvents * callbacks, const char* configFilePath /* = nullptr */)
{
    LogObserverStruct& theObserver { log_observer_data() };
    areg::Lock lock(theObserver.losLock);

    ++theObserver.losCounter;

    if (_is_initialized(theObserver.losState) == false)
    {
        areg::logger::LoggerClient& client = areg::logger::LoggerClient::instance();
        theObserver.losState = ObserverState::ObserverDisconnected;
        _set_callbacks(theObserver.losEvents, callbacks);
        client.set_callbacks(&theObserver.losEvents);
        const bool configured{ areg::Application::is_configured() };
        areg::Application::setup(false, false, false, true, false, configFilePath, static_cast<areg::ConfigListener *>(&client));
        if (configured)
        {
            // Reports the configuration that an earlier setup() of the application has loaded.
            static_cast<areg::ConfigListener &>(client).post_read_configuration(areg::Application::config_manager());
        }
    }

    return _is_initialized(theObserver.losState);
}

LOGGER_API_IMPL bool log_observer_connect_logger(const char* dbPath, const char* ipAddress /*= nullptr*/, uint16_t portNr /* = 0 */)
{
    LogObserverStruct& theObserver { log_observer_data() };
    areg::Lock lock(theObserver.losLock);

    if (_is_disconnected(theObserver.losState))
    {
        areg::logger::LoggerClient& client = areg::logger::LoggerClient::instance();
        client.open_logging_database(dbPath);
        if (client.start_logger_client(ipAddress, portNr))
        {
            theObserver.losState = ObserverState::ObserverConnected;
        }
    }

    return _is_connected(theObserver.losState);
}

LOGGER_API_IMPL void log_observer_disconnect_logger()
{
    LogObserverStruct& theObserver { log_observer_data() };
    areg::Lock lock(theObserver.losLock);

    if (_is_connected(theObserver.losState))
    {
        areg::logger::LoggerClient& client = areg::logger::LoggerClient::instance();
        client.stop_logger_client();
        client.close_logging_database();
        theObserver.losState = ObserverState::ObserverDisconnected;
    }
}

LOGGER_API_IMPL bool log_observer_pause_logging(bool doPause)
{
    LogObserverStruct& theObserver { log_observer_data() };
    areg::Lock lock(theObserver.losLock);

    bool result{ _is_initialized(theObserver.losState) };
    if (_is_connected(theObserver.losState))
    {
        theObserver.losState = doPause ? ObserverState::ObserverPaused : ObserverState::ObserverConnected;
        areg::logger::LoggerClient::instance().set_paused(doPause);
    }

    return result;
}

LOGGER_API_IMPL bool log_observer_stop_logging(bool doStop, const char* dbPath /* = NULL*/)
{
    LogObserverStruct& theObserver { log_observer_data() };
    areg::Lock lock(theObserver.losLock);
    bool result{ false };
    if (_is_connected(theObserver.losState))
    {
        areg::logger::LoggerClient& client = areg::logger::LoggerClient::instance();
        if (doStop)
        {
            theObserver.losState = ObserverState::ObserverPaused;
            client.set_paused(true);
            client.close_logging_database();
            result = true;
        }
        else
        {
            if (client.open_logging_database(dbPath))
            {
                theObserver.losState = ObserverState::ObserverConnected;
                client.set_paused(false);
                result = true;
            }
        }
    }

    return result;
}


LOGGER_API_IMPL ObserverState log_observer_current_state()
{
    LogObserverStruct& theObserver { log_observer_data() };
    areg::Lock lock(theObserver.losLock);
    return theObserver.losState;
}

LOGGER_API_IMPL void log_observer_release()
{
    LogObserverStruct& theObserver { log_observer_data() };
    areg::Lock lock(theObserver.losLock);

    if (theObserver.losCounter != 0)
        --theObserver.losCounter;

    if ((theObserver.losCounter == 0) && _is_initialized(theObserver.losState))
    {
        areg::logger::LoggerClient& client = areg::logger::LoggerClient::instance();
        client.set_callbacks(nullptr);
        client.stop_logger_client();
        areg::Application::release();
        _set_callbacks(theObserver.losEvents, nullptr);
        theObserver.losState = ObserverState::ObserverUninitialized;
    }
}

LOGGER_API_IMPL bool log_observer_is_initialized()
{
    LogObserverStruct& theObserver { log_observer_data() };
    areg::Lock lock(theObserver.losLock);
    return _is_initialized(theObserver.losState);
}

LOGGER_API_IMPL bool log_observer_is_connected()
{
    LogObserverStruct& theObserver { log_observer_data() };
    areg::Lock lock(theObserver.losLock);
    bool result{ false };
    if (_is_initialized(theObserver.losState))
    {
        areg::logger::LoggerClient& client = areg::logger::LoggerClient::instance();
        result = client.is_connected_state();
    }

    return result;
}

LOGGER_API_IMPL bool log_observer_is_started()
{
    LogObserverStruct& theObserver { log_observer_data() };
    areg::Lock lock(theObserver.losLock);
    return _is_started(theObserver.losState);
}

LOGGER_API_IMPL const char* log_observer_logger_address()
{
    LogObserverStruct& theObserver { log_observer_data() };
    areg::Lock lock(theObserver.losLock);
    const char * result{ nullptr };
    if (_is_initialized(theObserver.losState))
    {
        areg::logger::LoggerClient& client = areg::logger::LoggerClient::instance();
        result = client.address().host_address().as_string();
    }

    return result;
}

LOGGER_API_IMPL uint16_t log_observer_logger_port()
{
    LogObserverStruct& theObserver { log_observer_data() };
    areg::Lock lock(theObserver.losLock);
    uint16_t result{ areg::InvalidPort };
    if (_is_initialized(theObserver.losState))
    {
        areg::logger::LoggerClient& client = areg::logger::LoggerClient::instance();
        result = client.address().host_port();
    }

    return result;
}

LOGGER_API_IMPL bool log_observer_config_logger_enabled()
{
    LogObserverStruct& theObserver { log_observer_data() };
    areg::Lock lock(theObserver.losLock);
    bool result{ false };
    if (_is_initialized(theObserver.losState))
    {
        areg::logger::LoggerClient& client = areg::logger::LoggerClient::instance();
        result = client.is_config_logger_connect_enabled();
    }

    return result;
}

LOGGER_API_IMPL bool log_observer_config_logger_address(char* addrBuffer, uint32_t space)
{
    LogObserverStruct& theObserver { log_observer_data() };
    areg::Lock lock(theObserver.losLock);
    bool result{ false };
    if (_is_initialized(theObserver.losState))
    {
        areg::logger::LoggerClient& client = areg::logger::LoggerClient::instance();
        areg::String addr{ client.config_logger_address() };
        if ((addrBuffer != nullptr) && (static_cast<uint32_t>(addr.length()) < space))
        {
            result = areg::copy_string<char, char>(addrBuffer, addr.length() + 1, addr.as_string(), addr.length()) > 0;
        }
    }

    return result;
}

LOGGER_API_IMPL uint16_t log_observer_config_logger_port()
{
    LogObserverStruct& theObserver { log_observer_data() };
    areg::Lock lock(theObserver.losLock);
    uint16_t result{ areg::InvalidPort };
    if (_is_initialized(theObserver.losState))
    {
        areg::logger::LoggerClient& client = areg::logger::LoggerClient::instance();
        result = client.config_logger_port();
    }

    return result;
}

LOGGER_API_IMPL bool log_observer_request_instances()
{
    LogObserverStruct& theObserver { log_observer_data() };
    bool result{ false };
    areg::Lock lock(theObserver.losLock);
    if (_is_initialized(theObserver.losState))
    {
        result = areg::logger::LoggerClient::instance().request_connected_instances();
    }

    return result;
}

LOGGER_API_IMPL bool log_observer_request_scopes(ITEM_ID target /* = ID_IGNORED */)
{
    LogObserverStruct& theObserver { log_observer_data() };
    bool result{ false };
    areg::Lock lock(theObserver.losLock);
    if (_is_initialized(theObserver.losState))
    {
        result = areg::logger::LoggerClient::instance().request_scopes(target);
    }

    return result;
}

LOGGER_API_IMPL bool log_observer_request_change_scope_prio(ITEM_ID target, const ScopeInfo* scopes, uint32_t count)
{
    LogObserverStruct& theObserver { log_observer_data() };
    bool result{ false };
    areg::Lock lock(theObserver.losLock);
    if (_is_initialized(theObserver.losState) && (target != ID_IGNORE))
    {
        areg::ScopeNames scopeList(count);
        for (uint32_t i = 0; i < count; ++i)
        {
            scopeList.add(areg::ScopeEntry(scopes[i].lsName, scopes[i].lsId, scopes[i].lsPrio));
        }

        result = areg::logger::LoggerClient::instance().request_change_scope_prio( scopeList, target);
    }

    return result;
}

LOGGER_API_IMPL bool log_observer_request_save_config(ITEM_ID target /* = ID_IGNORED */)
{
    LogObserverStruct& theObserver { log_observer_data() };
    bool result{ false };
    areg::Lock lock(theObserver.losLock);
    if (_is_initialized(theObserver.losState))
    {
        result = areg::logger::LoggerClient::instance().request_save_configuration(target);
    }

    return result;
}

LOGGER_API_IMPL bool log_observer_request_restore_config(ITEM_ID target /* = ID_IGNORED */)
{
    LogObserverStruct& theObserver { log_observer_data() };
    bool result{ false };
    areg::Lock lock(theObserver.losLock);
    if (_is_initialized(theObserver.losState))
    {
        result = areg::logger::LoggerClient::instance().request_restore_configuration(target);
    }

    return result;
}

LOGGER_API_IMPL bool log_observer_request_source_state(ITEM_ID target, unsigned char state)
{
    LogObserverStruct& theObserver { log_observer_data() };
    bool result{ false };
    areg::Lock lock(theObserver.losLock);
    if (_is_initialized(theObserver.losState))
    {
        result = areg::logger::LoggerClient::instance().request_source_state(target, static_cast<areg::LogSourceState>(state));
    }

    return result;
}

LOGGER_API_IMPL uint32_t log_observer_add_log(ITEM_ID cookie, uint16_t prio, uint64_t timestamp, const char * message)
{
    LogObserverStruct& theObserver { log_observer_data() };
    uint32_t result{ 0 };
    areg::Lock lock(theObserver.losLock);
    if (_is_initialized(theObserver.losState))
    {
        result = areg::logger::LoggerClient::instance().add_log( cookie
                                                               , static_cast<areg::LogPriority>(prio)
                                                               , static_cast<TIME64>(timestamp)
                                                               , message);
    }

    return result;
}

LOGGER_API_IMPL bool log_observer_remove_log(uint32_t logId)
{
    LogObserverStruct& theObserver { log_observer_data() };
    bool result{ false };
    areg::Lock lock(theObserver.losLock);
    if (_is_initialized(theObserver.losState))
    {
        result = areg::logger::LoggerClient::instance().remove_log(logId);
    }

    return result;
}

LOGGER_API_IMPL uint32_t log_observer_delivered_log_id(void)
{
    return areg::logger::LoggerClient::instance().delivered_log_id();
}

LOGGER_API_IMPL uint32_t log_observer_add_marker(uint32_t masterId, uint16_t level, const char * author, const char * note)
{
    LogObserverStruct& theObserver { log_observer_data() };
    uint32_t result{ 0 };
    areg::Lock lock(theObserver.losLock);
    if (_is_initialized(theObserver.losState))
    {
        result = areg::logger::LoggerClient::instance().add_marker( masterId
                                                                  , static_cast<areg::LogPriority>(level)
                                                                  , areg::String(author)
                                                                  , areg::String(note));
    }

    return result;
}

LOGGER_API_IMPL bool log_observer_remove_marker(uint32_t markerId)
{
    LogObserverStruct& theObserver { log_observer_data() };
    bool result{ false };
    areg::Lock lock(theObserver.losLock);
    if (_is_initialized(theObserver.losState))
    {
        result = areg::logger::LoggerClient::instance().remove_marker(markerId);
    }

    return result;
}

LOGGER_API_IMPL bool log_observer_update_marker(uint32_t markerId, uint16_t level, const char * note, const char * editor, TIME64 timeEdited)
{
    LogObserverStruct& theObserver { log_observer_data() };
    bool result{ false };
    areg::Lock lock(theObserver.losLock);
    if (_is_initialized(theObserver.losState))
    {
        result = areg::logger::LoggerClient::instance().update_marker( markerId
                                                                     , static_cast<areg::LogPriority>(level)
                                                                     , areg::String(note)
                                                                     , areg::String(editor)
                                                                     , timeEdited);
    }

    return result;
}

LOGGER_API_IMPL bool log_observer_restore_marker(uint32_t markerId, uint32_t masterId, uint16_t level, const char * author, const char * note, TIME64 timeSet, const char * editor, TIME64 timeEdited)
{
    LogObserverStruct& theObserver { log_observer_data() };
    bool result{ false };
    areg::Lock lock(theObserver.losLock);
    if (_is_initialized(theObserver.losState))
    {
        areg::ext::LogSqliteDatabase::LogMarker marker;
        marker.markerId     = markerId;
        marker.masterId     = masterId;
        marker.level        = static_cast<areg::LogPriority>(level);
        marker.timeSet      = timeSet;
        marker.author       = areg::String(author);
        marker.note         = areg::String(note);
        marker.editor       = areg::String(editor);
        marker.timeEdited   = timeEdited;
        result = areg::logger::LoggerClient::instance().restore_marker(marker);
    }

    return result;
}

LOGGER_API_IMPL bool log_observer_queue_state(LogQueueState* state)
{
    if (state == nullptr)
        return false;

    const areg::ext::LogDbWriter::QueueState queue{ areg::logger::LoggerClient::instance().queue_state() };
    state->lqDropped        = queue.dropped;
    state->lqPendingBytes   = queue.pendingBytes;
    state->lqPeakBytes      = queue.peakBytes;
    state->lqLimitBytes     = queue.limitBytes;
    state->lqPending        = queue.pending;
    state->lqReserved       = 0u;
    return queue.running;
}

LOGGER_API_IMPL int32_t log_observer_active_database_path(char* dbPath, int32_t space)
{
    return _copy_text(areg::logger::LoggerClient::instance().active_database_path(), dbPath, space);
}

LOGGER_API_IMPL int32_t log_observer_initial_database_path(char* dbPath, int32_t space)
{
    return _copy_text(areg::logger::LoggerClient::instance().initial_database_path(), dbPath, space);
}

LOGGER_API_IMPL int32_t log_observer_config_database_path(char* dbPath, int32_t space)
{
    return _copy_text(areg::logger::LoggerClient::instance().config_database_path(), dbPath, space);
}

LOGGER_API_IMPL int32_t log_observer_config_database_location(char* dbLocation, int32_t space)
{
    return _copy_text(areg::logger::LoggerClient::instance().config_database_location(), dbLocation, space);
}

LOGGER_API_IMPL bool log_observer_set_config_database_location(const char* dbLocation)
{
    return areg::logger::LoggerClient::instance().set_config_database_location(dbLocation);
}

LOGGER_API_IMPL int32_t log_observer_config_database_name(char* dbName, int32_t space)
{
    return _copy_text(areg::logger::LoggerClient::instance().config_database_name(), dbName, space);
}

LOGGER_API_IMPL bool log_observer_set_config_database_name(const char* dbName)
{
    return areg::logger::LoggerClient::instance().set_config_database_name(dbName);
}

LOGGER_API_IMPL bool log_observer_config_update(const char* address, uint16_t port, const char* dbFilePath, bool makeSave)
{
    areg::logger::LoggerClient& logger = areg::logger::LoggerClient::instance();
    bool result{ false };
    if (logger.set_config_logger_connection(address, port) && logger.set_config_database_path(dbFilePath, true))
    {
        result = makeSave ? logger.request_save_configuration() : true;
    }

    return result;
}
