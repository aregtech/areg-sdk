/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Copyright (c) 2017-2027 Aregtech (Artak Avetyan)
 * Distributed under the licenses in LICENSE.txt.
 *
 * \file        units/LogObserverAppTest.cpp
 * \brief       Areg Platform, tests of the log observer application started from its main
 *              function: the help, and the options run from the command line.
 ************************************************************************/

#include "units/GUnitTest.hpp"
#include "units/ChildProcess.hpp"
#include "areg/base/Process.hpp"
#include "areg/ipc/RemoteServiceDefs.hpp"
#include "areg/logging/LoggingDefs.hpp"
#include "areglogger/client/LogObserverApi.h"
#include "logobserver/app/LogObserver.hpp"

// Includes the Windows headers, which define macros with names of the headers above.
#include "units/LogCollectorFake.hpp"

#include <chrono>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <string>
#include <system_error>
#include <thread>
#include <utility>
#include <vector>

#if defined(_WIN32)
    #include <io.h>
#else   // defined(_WIN32)
    #include <unistd.h>
#endif  // defined(_WIN32)

#if AREG_LOGGING

namespace
{
    namespace fs = std::filesystem;

    //!< Runs the log observer with the options and returns what it printed on the standard output.
    std::string run_observer(const std::vector<std::string> & options)
    {
        const fs::path out{ fs::temp_directory_path() / ("areg-observer-app-" + std::to_string(areg::Process::instance().id()) + ".txt") };
        std::fflush(stdout);
#if defined(_WIN32)
        const int saved{ ::_dup(::_fileno(stdout)) };
#else   // defined(_WIN32)
        const int saved{ ::dup(::fileno(stdout)) };
#endif  // defined(_WIN32)
        AREG_CHILD_CHECK(saved >= 0);
#if defined(_WIN32)
        FILE * stream{ nullptr };
        AREG_CHILD_CHECK(::freopen_s(&stream, out.string().c_str(), "w", stdout) == 0);
#else   // defined(_WIN32)
        AREG_CHILD_CHECK(std::freopen(out.string().c_str(), "w", stdout) != nullptr);
#endif  // defined(_WIN32)

        std::vector<std::string> storage{ "logobserver" };
        storage.insert(storage.end(), options.begin(), options.end());
        std::vector<char *> argv;
        for (std::string & value : storage)
        {
            argv.push_back(value.data());
        }

        LogObserver::instance().log_main(static_cast<int32_t>(argv.size()), argv.data());

        std::fflush(stdout);
#if defined(_WIN32)
        AREG_CHILD_CHECK(::_dup2(saved, ::_fileno(stdout)) == 0);
        ::_close(saved);
#else   // defined(_WIN32)
        AREG_CHILD_CHECK(::dup2(saved, ::fileno(stdout)) >= 0);
        ::close(saved);
#endif  // defined(_WIN32)

        std::ifstream input(out, std::ios::binary);
        const std::string text{ std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>() };
        input.close();
        std::error_code error;
        fs::remove(out, error);
        return text;
    }

    //!< Writes a configuration of the log collector connection and returns its path.
    //!< The connection is switched off if the port is 0.
    std::string write_config(const fs::path & dir, uint16_t port = 0u)
    {
        std::error_code error;
        fs::create_directories(dir, error);
        const fs::path config{ dir / "observer.init" };
        std::ofstream file(config, std::ios::trunc);
        file << "log::*::enable = false\n"
             << "log::*::enable::db = false\n"
             << "logger::*::service = logcollector\n"
             << "logger::*::connect = tcpip\n"
             << "logger::*::enable::tcpip = " << (port != 0u ? "true" : "false") << "\n"
             << "logger::*::address::tcpip = 127.0.0.1\n"
             << "logger::*::port::tcpip = " << (port != 0u ? port : 1u) << "\n";
        file.close();
        AREG_CHILD_CHECK(file.good());
        return config.generic_string();
    }

    constexpr ITEM_ID   FIRST   { 401u };   //!< An instance that answers every request.
    constexpr ITEM_ID   SECOND  { 402u };   //!< An instance that leaves during a request.
    constexpr ITEM_ID   THIRD   { 403u };   //!< An instance that never reports its scopes.
    constexpr ITEM_ID   UNKNOWN { 499u };   //!< An instance the collector never announces.

    //!< A collector of two instances. Notes every request of the observer that has a target.
    class ScriptedCollector
    {
    public:
        //!< A request of the observer: the message and its target. COOKIE_LOGGER addresses all instances.
        using Request = std::pair<areg::FuncIdRange, ITEM_ID>;

        bool open()
        {
            return mFake.open();
        }

        uint16_t port() const
        {
            return mFake.port();
        }

        const std::vector<Request> & requests() const
        {
            return mRequests;
        }

        //!< Serves one observer until it closes the connection. Returns true if every message was sent.
        bool serve()
        {
            areg::MessageEnvelope message;
            bool result{ accept_observer(message)
                      && (message.message_id() == static_cast<uint32_t>(areg::FuncIdRange::SystemServiceConnect))
                      && mFake.send(areg::create_connect_notify(areg::COOKIE_LOGGER, log_fake::SOURCE_COOKIE)) };
            while (result && mFake.read(message))
            {
                result = answer(static_cast<areg::FuncIdRange>(message.message_id()), static_cast<ITEM_ID>(message.target()));
            }

            return result;
        }

    private:
        //!< Reads the first message of the first observer that stays connected. An observer drops a
        //!< connection that completes after its connect timeout, and connects again.
        bool accept_observer(areg::MessageEnvelope & message)
        {
            const auto deadline{ std::chrono::steady_clock::now() + std::chrono::milliseconds(log_fake::WAIT_MS) };
            while (std::chrono::steady_clock::now() < deadline)
            {
                if (mFake.accept_source() && mFake.read(message, deadline))
                    return true;

                mFake.close_peer();
            }

            return false;
        }

        bool answer(areg::FuncIdRange request, ITEM_ID target)
        {
            switch (request)
            {
            case areg::FuncIdRange::SystemServiceQueryInstances:
                return connected({ FIRST, SECOND, FIRST });

            case areg::FuncIdRange::ServiceLogQueryScopes:
                mRequests.emplace_back(request, target);
                if (target == THIRD)
                    return true;
                if (target == areg::COOKIE_LOGGER)
                    return disconnected(SECOND) && scopes(FIRST, 2u);
                return scopes(UNKNOWN, 1u) && scopes(target, target == FIRST ? 2u : 1u);

            case areg::FuncIdRange::ServiceLogUpdateScopes:
                mRequests.emplace_back(request, target);
                return ((target == SECOND) || updated(FIRST)) && ((target == FIRST) || updated(SECOND));

            case areg::FuncIdRange::ServiceSaveLogConfiguration:
                mRequests.emplace_back(request, target);
                if (target != areg::COOKIE_LOGGER)
                    return connected({ FIRST, THIRD }) && saved(target);
                return connected({}) && saved(FIRST) && saved(THIRD);

            default:
                return true;
            }
        }

        bool send_from(areg::MessageEnvelope message, areg::FuncIdRange id, ITEM_ID source)
        {
            message.set_message_id(static_cast<uint32_t>(id));
            message.set_source(static_cast<uint32_t>(source));
            message.set_target(static_cast<uint32_t>(log_fake::SOURCE_COOKIE));
            return mFake.send(message);
        }

        areg::MessageEnvelope instances_message(areg::RemoteConnectionState state)
        {
            static constexpr areg::EventHeader header{ areg::message_notify_instances() };
            areg::MessageEnvelope message;
            if (message.init_envelope(header, 256u) != nullptr)
            {
                message << state;
            }

            return message;
        }

        bool connected(const std::vector<ITEM_ID> & cookies)
        {
            areg::MessageEnvelope message{ instances_message(areg::RemoteConnectionState::Connected) };
            message << static_cast<uint32_t>(cookies.size());
            for (const ITEM_ID cookie : cookies)
            {
                areg::ConnectedInstance instance;
                instance.ciSource    = areg::MessageSource::SourceClient;
                instance.ciBitness   = areg::InstanceBitness::Bitness64;
                instance.ciCookie    = cookie;
                instance.ciTimestamp = 1u;
                instance.ciInstance  = "source" + std::to_string(cookie);
                message << instance;
            }

            return send_from(message, areg::FuncIdRange::SystemServiceNotifyInstances, areg::COOKIE_LOGGER);
        }

        bool disconnected(ITEM_ID cookie)
        {
            areg::MessageEnvelope message{ instances_message(areg::RemoteConnectionState::Disconnected) };
            message << 1u;
            message << cookie;
            return send_from(message, areg::FuncIdRange::SystemServiceNotifyInstances, areg::COOKIE_LOGGER);
        }

        bool scopes(ITEM_ID source, uint32_t count)
        {
            areg::ScopeNames names;
            for (uint32_t i = 0u; i < count; ++i)
            {
                names.add(areg::ScopeEntry("observer_app_scope", i + 1u, static_cast<uint32_t>(areg::LogPriority::PrioDebug)));
            }

            // The update message has the fields of the register message: the count and the entries.
            const areg::MessageEnvelope message{ areg::message_update_scopes(source, log_fake::SOURCE_COOKIE, names) };
            return send_from(message, areg::FuncIdRange::ServiceLogRegisterScopes, source);
        }

        bool updated(ITEM_ID source)
        {
            return send_from(areg::message_scopes_updated(source, log_fake::SOURCE_COOKIE, areg::ScopeList()), areg::FuncIdRange::ServiceLogScopesUpdated, source);
        }

        bool saved(ITEM_ID source)
        {
            return send_from(areg::message_configuration_saved(), areg::FuncIdRange::ServiceLogConfigurationSaved, source);
        }

        log_fake::RuntimeCollector  mFake;      //!< The connection of the collector.
        std::vector<Request>        mRequests;  //!< The requests of the observer in the order of arrival.
    };

    //!< Returns the row that '--instances' prints for the instance: its number, cookie, and count of scopes.
    std::string instance_row(uint32_t number, ITEM_ID cookie, uint32_t scopes)
    {
        areg::String row;
        row.format("  %3u. |%11u |  x64  |   %5u  |  source%u ", number, static_cast<uint32_t>(cookie), scopes, static_cast<uint32_t>(cookie));
        return std::string(row.as_string());
    }

    void scenario_options_reach_the_instances()
    {
        using Id = areg::FuncIdRange;
        ScriptedCollector collector;
        AREG_CHILD_CHECK(collector.open());
        bool served{ false };
        std::thread server([&collector, &served]() { served = collector.serve(); });

        const fs::path dir{ fs::temp_directory_path() / ("areg-observer-app-" + std::to_string(areg::Process::instance().id())) };
        const std::string config{ write_config(dir, collector.port()) };
        const std::string text{ run_observer({ "--load=" + config, "--instances", "--query=402", "--scope=401::app_one=ERROR"
                                             , "--scope=app_two=WARN;", "--scope", "--pause", "--restart", "--restart", "--query", "--instances"
                                             , "--config=401", "--instances", "--config=*", "--instances", "--stop", "--quit" }) };
        server.join();
        std::error_code error;
        fs::remove_all(dir, error);
        AREG_CHILD_CHECK(served);
        AREG_CHILD_CHECK(text.find("No answer within") == std::string::npos);
        AREG_CHILD_CHECK(text.find("reported no data") == std::string::npos);
        AREG_CHILD_CHECK(text.find("Log observer failed to request update scopes.") != std::string::npos);
        AREG_CHILD_CHECK(log_observer_is_initialized() == false);

        // Both instances are asked for their scopes when they connect, and then the options follow.
        const std::vector<ScriptedCollector::Request> expected
        {
              { Id::ServiceLogQueryScopes, FIRST }
            , { Id::ServiceLogQueryScopes, SECOND }
            , { Id::ServiceLogQueryScopes, SECOND }
            , { Id::ServiceLogUpdateScopes, FIRST }
            , { Id::ServiceLogUpdateScopes, areg::COOKIE_LOGGER }
            , { Id::ServiceLogQueryScopes, areg::COOKIE_LOGGER }
            , { Id::ServiceSaveLogConfiguration, FIRST }
            , { Id::ServiceLogQueryScopes, THIRD }
            , { Id::ServiceSaveLogConfiguration, areg::COOKIE_LOGGER }
        };
        AREG_CHILD_CHECK(collector.requests() == expected);

        // The four lists in their order: both instances, one left, one joined, none.
        const std::size_t both{ text.find(instance_row(2u, SECOND, 1u)) };
        AREG_CHILD_CHECK(both != std::string::npos);
        AREG_CHILD_CHECK(text.find(instance_row(1u, FIRST, 2u)) < both);
        const std::size_t left{ text.find(instance_row(1u, FIRST, 2u), both) };
        AREG_CHILD_CHECK(left != std::string::npos);
        AREG_CHILD_CHECK(text.find("source402", both + instance_row(2u, SECOND, 1u).size()) == std::string::npos);
        const std::size_t joined{ text.find(instance_row(2u, THIRD, 0u), left) };
        AREG_CHILD_CHECK(joined != std::string::npos);
        const std::size_t none{ text.find("There are no connected instances", joined) };
        AREG_CHILD_CHECK(none != std::string::npos);
        AREG_CHILD_CHECK(text.find("source40", none) == std::string::npos);
    }
}

/**
 * \brief   The help option prints the usage and starts no observer.
 **/
TEST(LogObserverAppTest, help_prints_the_usage_and_starts_nothing)
{
    AREG_EXPECT_IN_CHILD(
        const std::string text{ run_observer({ "--help" }) };
        AREG_CHILD_CHECK(text.find("--help") != std::string::npos);
        AREG_CHILD_CHECK(log_observer_is_initialized() == false);
    );
}

/**
 * \brief   Options run from the command line without a log collector connection report it, report
 *          each option, and end the observer.
 **/
TEST(LogObserverAppTest, command_line_options_without_a_collector_connection_report_and_end)
{
    AREG_EXPECT_IN_CHILD(
        const fs::path dir{ fs::temp_directory_path() / ("areg-observer-app-" + std::to_string(areg::Process::instance().id())) };
        const std::string config{ write_config(dir) };
        const std::string text{ run_observer({ "--load=" + config, "--instances", "--query", "--pause" }) };
        AREG_CHILD_CHECK(text.find("Failed to trigger the connection with the log collector") != std::string::npos);
        AREG_CHILD_CHECK(log_observer_is_initialized() == false);
        std::error_code error;
        fs::remove_all(dir, error);
    );
}

/**
 * \brief   The options of the command line run in their order, each after the answers of the instances it
 *          addresses. An instance that leaves is not awaited, and the list shows the instances of that moment.
 **/
TEST(LogObserverAppTest, command_line_options_reach_the_addressed_instances_and_wait_for_their_answers)
{
    AREG_EXPECT_IN_CHILD(
        scenario_options_reach_the_instances();
    );
}

#endif  // AREG_LOGGING
