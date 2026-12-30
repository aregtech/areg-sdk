/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Copyright (c) 2017-2026 Aregtech (Artak Avetyan)
 * Distributed under the licenses in LICENSE.txt.
 ************************************************************************/

#include "units/ServiceConsoleHarness.hpp"
#include "mtrouter/app/MultitargetRouter.hpp"
#include "areg/ipc/DataRateStats.hpp"
#include "areg/persist/ConfigManager.hpp"

namespace
{
    using service_harness::ConsoleSession;
    using service_harness::DEADLINE;
    using service_harness::ServiceOption;
    using service_harness::ServicePhase;
    using service_harness::ServiceUnderTest;
    using service_harness::TerminalCapture;
    using service_harness::descriptor;
    using service_harness::instance_line;
    using service_harness::rate_line;
    using service_harness::redirect;
    using service_harness::service_dispatcher;
    using service_harness::set_terminal;

    constexpr const char* SHORT_OPTIONS[]{"-c", "-h", "-i", "-l", "-n", "-p", "-q", "-r", "-s", "-t", "-u", "-v", "-w"};
    constexpr const char* LONG_OPTIONS[]{"--console", "--help", "--install", "--load", "--instances", "--pause", "--quit",
        "--restart", "--service", "--silent", "--uninstall", "--verbose", "--threads"};

    areg::ext::ServiceApplicationBase& application()
    {
        return MultitargetRouter::instance();
    }

    areg::DispatcherThread& router_dispatcher()
    {
        return service_dispatcher();
    }

    constexpr ServiceUnderTest ROUTER{ &application, "router", areg::COOKIE_ROUTER, "mtrouter_app_MultitargetRouter",
                                       "Found option [ MultitargetRouter::RouterOption::CMD_Router" };

    void check_console_verbose(bool expected)
    {
        service_harness::check_console_verbose(ROUTER, expected);
    }

    void check_listening()
    {
        service_harness::check_listening(ROUTER);
    }

    bool parse(const std::vector<std::string>& options)
    {
        return service_harness::parse(ROUTER, options);
    }

    struct PrivateConfig : service_harness::PrivateConfig
    {
        explicit PrivateConfig(bool enableLogging = false, uint32_t pairs = 0u)
            : service_harness::PrivateConfig(ROUTER, enableLogging, pairs)
        {
        }
    };

    struct ConnectedPeer : service_harness::ConnectedPeer
    {
        explicit ConnectedPeer(uint16_t port)
            : service_harness::ConnectedPeer(ROUTER, port)
        {
        }
    };

    void send_to_router(ConnectedPeer& peer, areg::MessageEnvelope&& message)
    {
        AREG_CHILD_CHECK(message.is_valid());
        const areg::EventHeader* header{ message.header() };
        const int32_t size{ static_cast<int32_t>(areg::wire_size(*header)) };
        AREG_CHILD_CHECK(peer.socket.send(areg::wire_data(*header), size) == size);
    }

    void expect_registration(ConnectedPeer& peer, areg::CallType action, areg::DisconnectReason reason)
    {
        areg::EventHeader received{};
        AREG_CHILD_CHECK(peer.socket.receive(areg::wire_header(received), areg::WIRE_HEADER_SIZE) == areg::WIRE_HEADER_SIZE);
        AREG_CHILD_CHECK(received.messageId == static_cast<uint32_t>(areg::FuncIdRange::SystemServiceNotifyRegister));
        AREG_CHILD_CHECK(received.callType == static_cast<uint8_t>(action));
        AREG_CHILD_CHECK(received.result == static_cast<uint32_t>(reason));
        AREG_CHILD_CHECK(received.bufHeader.biUsed == 0u);
    }
}

TEST(RouterApplicationTest, metadata_is_available_through_public_base_interface)
{
    AREG_EXPECT_IN_CHILD(
        auto& app = application();
        AREG_CHILD_CHECK(&app == &application());
        AREG_CHILD_CHECK(std::string(app.service_name_a()) == areg::ROUTER_SERVICE_NAME_ASCII);
        AREG_CHILD_CHECK(std::wstring(app.service_name_w()) == areg::ROUTER_SERVICE_NAME_WIDE);
        AREG_CHILD_CHECK(std::string(app.service_display_name_a()) == "Areg Multitarget Router Service");
        AREG_CHILD_CHECK(std::wstring(app.service_display_name_w()) == L"Areg Multitarget Router Service");
        AREG_CHILD_CHECK(std::wstring(app.service_description_w()) ==
            std::wstring(app.service_description_a(), app.service_description_a() + std::strlen(app.service_description_a())));
        AREG_CHILD_CHECK(std::string(app.service_description_a()).find("TCP / IP Multitarget Router") != std::string::npos);
        AREG_CHILD_CHECK(app.service_type() == areg::RemoteServiceKind::Router);
        AREG_CHILD_CHECK(app.connection_type() == areg::ConnectionType::Tcpip);
        AREG_CHILD_CHECK(app.state() == ServicePhase::Stopped);
        AREG_CHILD_CHECK(app.current_option() == ServiceOption::CMD_Console);
    );
}

// The service is installed and started under the name of the router process, on every platform.
TEST(RouterApplicationTest, service_name_is_the_name_of_the_router)
{
    const std::string ascii{ areg::ROUTER_SERVICE_NAME_ASCII };
    const std::wstring wide{ areg::ROUTER_SERVICE_NAME_WIDE };
    EXPECT_EQ(ascii, std::string(areg::DEFAULT_ROUTER_SERVICE_NAME) + ".service");
    EXPECT_EQ(wide, std::wstring(ascii.begin(), ascii.end()));
}

TEST(RouterApplicationTest, option_table_accepts_all_advertised_spellings)
{
    AREG_EXPECT_IN_CHILD(
        auto& app = application();
        const auto setup = app.app_options();
        AREG_CHILD_CHECK(setup.first != nullptr && setup.second == 13);
        for (size_t i = 0u; i < std::size(SHORT_OPTIONS); ++i)
        {
            areg::ext::OptionParser parser(setup.first, static_cast<uint32_t>(setup.second));
            const std::string suffix{ i == 3u ? "=private.init" : "" };
            AREG_CHILD_CHECK(parser.parse_option_line(areg::String((std::string(SHORT_OPTIONS[i]) + suffix).c_str())));
            AREG_CHILD_CHECK(parser.options().size() == 1u);
            const int32_t command{ parser.options()[0].inCommand };
            AREG_CHILD_CHECK(parser.parse_option_line(areg::String((std::string(LONG_OPTIONS[i]) + suffix).c_str())));
            AREG_CHILD_CHECK(parser.options().size() == 1u && parser.options()[0].inCommand == command);
        }
        areg::ext::OptionParser invalid(setup.first, static_cast<uint32_t>(setup.second));
        AREG_CHILD_CHECK(!invalid.parse_option_line("--not-a-router-option"));
        AREG_CHILD_CHECK(!invalid.parse_option_line("--save=private.init"));
    );
}

TEST(RouterApplicationTest, command_line_modes_and_reset_preserve_stopped_state)
{
    AREG_EXPECT_IN_CHILD(
        auto& app = application();
        AREG_CHILD_CHECK(parse({"--service"}) && app.current_option() == ServiceOption::CMD_Service);
        AREG_CHILD_CHECK(parse({"--install"}) && app.current_option() == ServiceOption::CMD_Install);
        AREG_CHILD_CHECK(parse({"--uninstall"}) && app.current_option() == ServiceOption::CMD_Uninstall);
        app.data_rate_helper().set_verbose(false);
        AREG_CHILD_CHECK(parse({"--verbose"}) && app.data_rate_helper().is_verbose());
        AREG_CHILD_CHECK(app.current_option() == ServiceOption::CMD_Console);
        AREG_CHILD_CHECK(parse({}) && app.current_option() == ServiceOption::CMD_Console);
        AREG_CHILD_CHECK(app.state() == ServicePhase::Stopped && !router_dispatcher().is_running());
    );
}

TEST(RouterApplicationTest, loaded_configuration_is_private_and_missing_load_is_rejected)
{
    AREG_EXPECT_IN_CHILD(
        PrivateConfig config;
        auto& app = application();
        AREG_CHILD_CHECK(parse({"--console", "--load=" + config.path}));
        AREG_CHILD_CHECK(!parse({"--load=" + config.path + ".missing"}));
        AREG_CHILD_CHECK(!parse({"--load="}));
        AREG_CHILD_CHECK(!parse({"--load"}));
        AREG_CHILD_CHECK(parse({"--console", "--load= " + config.path}));
        AREG_CHILD_CHECK(app.service_initialize(ServiceOption::CMD_Console, nullptr, nullptr));
        const auto& configuration = areg::Application::config_manager();
        AREG_CHILD_CHECK(configuration.remote_service_port(areg::RemoteServiceKind::Router, areg::ConnectionType::Tcpip) == config.port);
        AREG_CHILD_CHECK(configuration.remote_service_address(areg::RemoteServiceKind::Router, areg::ConnectionType::Tcpip) == "127.0.0.1");
        AREG_CHILD_CHECK(configuration.remote_service_enable(areg::RemoteServiceKind::Router, areg::ConnectionType::Tcpip));
        AREG_CHILD_CHECK(app.communication_controller().setup_connection_data(
            areg::RemoteServiceKind::Router, static_cast<uint32_t>(areg::ConnectionType::Tcpip)));
        AREG_CHILD_CHECK(app.communication_controller().is_host_setup());
        AREG_CHILD_CHECK(!router_dispatcher().is_running());
        app.service_release();
        config.check_unchanged();
    );
}

TEST(RouterApplicationTest, public_status_outputs_only_in_console_mode)
{
    AREG_EXPECT_IN_CHILD(
        set_terminal();
        auto& app = application();
        testing::internal::CaptureStdout();
        redirect(descriptor(stdout), descriptor(stdout));
        app.set_current_option(ServiceOption::CMD_Service);
        MultitargetRouter::print_status("C2-hidden-status");
        const std::string hidden{ testing::internal::GetCapturedStdout() };
        redirect(descriptor(stdout), descriptor(stdout));
        AREG_CHILD_CHECK(hidden.find("C2-hidden-status") == std::string::npos);
        testing::internal::CaptureStdout();
        redirect(descriptor(stdout), descriptor(stdout));
        app.set_current_option(ServiceOption::CMD_Console);
        MultitargetRouter::print_status("C2-visible-status");
        const std::string shown{ testing::internal::GetCapturedStdout() };
        redirect(descriptor(stdout), descriptor(stdout));
        AREG_CHILD_CHECK(shown.find("C2-visible-status") != std::string::npos);
        AREG_CHILD_CHECK(app.current_option() == ServiceOption::CMD_Console);
    );
}

TEST(RouterApplicationTest, malformed_commands_report_errors_and_help_remains_usable)
{
    AREG_EXPECT_IN_CHILD(
        PrivateConfig config(true);
        ConsoleSession console(config);
        console.command("--not-a-router-option", "unexpected command");
        console.command("--console --install --uninstall --service --load=\"" + config.path + "\"",
                        "This command should be used in command line");
        console.command("--help", "Usage of Areg Multi-target Message Router");
        console.command("--instances", "There are no connected instances");
        console.command("--threads", "Active per-client thread pairs: 0");
        console.quit();
        config.check_unchanged();
        config.check_options_logged({"Console", "Install", "Uninstall", "Service", "Load",
            "PrintHelp", "Instances", "Threads", "Quit"});
    );
}

// Reproduces the defect: a scrolled screen published its old rows again, so a test matched the text of an earlier command.
TEST(RouterApplicationTest, scrolled_terminal_publishes_no_old_rows)
{
    TerminalCapture terminal;
    const std::string filler(38u, '\n');
    terminal.feed(filler.data(), filler.size());
    const std::string marker{ "earlier-command-output\n" };
    terminal.feed(marker.data(), marker.size());
    const size_t offset{ terminal.transcript.size() };
    const std::string scroll{ "first-new-row\r\nsecond-new-row\r\nthird-new-row\r\n" };
    terminal.feed(scroll.data(), scroll.size());

    EXPECT_NE(std::string::npos, terminal.transcript.find("third-new-row", offset));
    EXPECT_EQ(std::string::npos, terminal.transcript.find("earlier-command-output", offset));
}

#if !defined(_WIN32)
// Reproduces the defect: a line feed on a terminal keeps the column, and the capture drew the rate rows at the wrong place.
TEST(RouterApplicationTest, terminal_keeps_the_column_on_a_line_feed)
{
    TerminalCapture terminal;
    const std::string rows{ "\x1b[4;2H Send data rate ...:      0.00  Bytes / sec."
                            "\x1b[5;2H Recv data rate ...:      0.00  Bytes / sec."
                            "\x1b[6;2H Send messages ....:         0 msgs/sec"
                            "\x1b[7;2H Recv messages ....:         0 msgs/sec" };
    terminal.feed(rows.data(), rows.size());
    const std::string update{ "\x1b[4;26H124\n\b\b\b257\n  1\n\b1" };
    terminal.feed(update.data(), update.size());

    EXPECT_TRUE(terminal.shows("Send data rate ...:    124.00  Bytes / sec."));
    EXPECT_TRUE(terminal.shows("Recv data rate ...:    257.00  Bytes / sec."));
    EXPECT_TRUE(terminal.shows("Send messages ....:         1 msgs/sec"));
    EXPECT_TRUE(terminal.shows("Recv messages ....:         1 msgs/sec"));
}
#endif

// Reproduces the defect: a row written again with the same text was not published, so a test waited for it until the deadline.
TEST(RouterApplicationTest, terminal_publishes_a_row_written_again_with_the_same_text)
{
    TerminalCapture terminal;
    const std::string row{ "\x1b[5;1Hsame-row-text" };
    terminal.feed(row.data(), row.size());
    const size_t offset{ terminal.transcript.size() };
    terminal.feed(row.data(), row.size());

    EXPECT_NE(std::string::npos, terminal.transcript.find("same-row-text", offset));
}

// Reproduces the defect: the usage text was discarded at exit, so a failed command line printed nothing.
TEST(RouterApplicationTest, command_line_help_is_plain_text)
{
    AREG_EXPECT_IN_CHILD(
        set_terminal();
        for (const char* option : {"--help", "--not-a-router-option"})
        {
            testing::internal::CaptureStdout();
            const bool parsed{ parse({option}) };
            const std::string usage{ testing::internal::GetCapturedStdout() };
            AREG_CHILD_CHECK(!parsed);
            AREG_CHILD_CHECK(usage.find("Usage of Areg Multi-target Message Router") != std::string::npos);
            AREG_CHILD_CHECK(usage.find("--threads") != std::string::npos);
            AREG_CHILD_CHECK(usage.find('\x1b') == std::string::npos);
        }
    );
}

// Reproduces the defect: on a small terminal the help text wrapped and scrolled the screen, the title was lost.
TEST(RouterApplicationTest, help_keeps_the_screen_in_place_on_small_terminals)
{
#if defined(_WIN32)
    GTEST_SKIP() << "the console of a Windows test is a pipe";
#else
    for (const service_harness::TerminalSize size : { service_harness::TerminalSize{ 80, 24 }, service_harness::TerminalSize{ 120, 30 } })
    {
        AREG_EXPECT_IN_CHILD(
            PrivateConfig config;
            ConsoleSession console(config, size);
            console.command("-h", "Usage of Areg Multi-target Message Router");
            console.command("--instances", "There are no connected instances");
            const int promptX{ areg::ext::COORD_USER_INPUT.posX + static_cast<int>(areg::ext::FORMAT_WAIT_QUIT.size()) };
            AREG_CHILD_CHECK(console.wait_screen([&](const VtScreen& screen)
                { return (screen.cursor_x() == promptX) && (screen.cursor_y() == areg::ext::COORD_USER_INPUT.posY); }));
            AREG_CHILD_CHECK(console.wait_screen([](const VtScreen& screen)
                { return (screen.scrolled() == 0) && (screen.wrapped() == 0) && (screen.row(0).rfind("Areg Multi-target Message Router console application", 0) == 0); }));
            console.quit();
        );
    }
#endif
}

TEST(RouterApplicationTest, resized_terminal_is_redrawn_with_the_title_and_prompt)
{
#if defined(_WIN32)
    GTEST_SKIP() << "the console of a Windows test is a pipe";
#else
    AREG_EXPECT_IN_CHILD(
        PrivateConfig config;
        ConsoleSession console(config);
        console.command("-h", "Usage of Areg Multi-target Message Router");
        service_harness::resize_terminal(service_harness::TerminalSize{ 100, 30 });
        console.expect_gone("Usage of Areg Multi-target Message Router");
        AREG_CHILD_CHECK(console.wait_screen([](const VtScreen& screen)
            { return screen.row(0).rfind("Areg Multi-target Message Router console application", 0) == 0; }));
        console.command("--instances", "There are no connected instances");
        console.quit();
    );
#endif
}

// Reproduces the defect: the router took the cookie to disconnect from the payload, so any client could drop another one.
TEST(RouterApplicationTest, disconnect_request_releases_only_its_sender)
{
    AREG_EXPECT_IN_CHILD(
        PrivateConfig config;
        ConsoleSession console(config);
        ConnectedPeer owner(config.port);
        ConnectedPeer other(config.port);
        const ITEM_ID ownerCookie{ owner.reply.target };
        const ITEM_ID otherCookie{ other.reply.target };

        areg::StubAddress provider(0x4321u, areg::Version(1u, 2u, 3u), areg::ServiceType::Public, 0x1234u, 0x1111u, 0x2222u);
        provider.set_cookie(ownerCookie);
        provider.set_source(ownerCookie);
        areg::ProxyAddress consumer(0x4321u, areg::Version(1u, 2u, 3u), areg::ServiceType::Public, 0x1234u, 0x3333u, 0x4444u);
        consumer.set_cookie(otherCookie);
        consumer.set_source(otherCookie);
        send_to_router(owner, areg::router_register_service(provider, ownerCookie, areg::COOKIE_ROUTER));
        send_to_router(other, areg::router_register_consumer(consumer, otherCookie, areg::COOKIE_ROUTER));
        expect_registration(owner, areg::CallType::RegisterConsumer, areg::DisconnectReason::UndefinedReason);
        expect_registration(other, areg::CallType::RegisterProvider, areg::DisconnectReason::UndefinedReason);

        areg::MessageEnvelope bye{ areg::create_disconnect_request(otherCookie, areg::COOKIE_ROUTER) };
        AREG_CHILD_CHECK(bye.header() != nullptr);
        bye.header()->source = static_cast<uint32_t>(ownerCookie);
        send_to_router(owner, std::move(bye));

        expect_registration(other, areg::CallType::UnregisterProvider, areg::DisconnectReason::ProviderDisconnected);
        const auto instances = application().communication_controller().instances();
        areg::ConnectedInstance survivor;
        AREG_CHILD_CHECK(instances.size() == 1u && instances.find(otherCookie, survivor));
        console.quit();
    );
}

namespace
{
    //!< A provider of the service on that peer, with that role number and stub number 0x2222.
    areg::StubAddress provider_on(const ConnectedPeer& peer, uint32_t service, uint32_t role)
    {
        areg::StubAddress result(service, areg::Version(1u, 2u, 3u), areg::ServiceType::Public, role, 0x1111u, 0x2222u);
        result.set_cookie(peer.reply.target);
        result.set_source(peer.reply.target);
        return result;
    }

    //!< A consumer of the service on that peer, of the provider with that role number.
    areg::ProxyAddress consumer_on(const ConnectedPeer& peer, uint32_t service, uint32_t role)
    {
        areg::ProxyAddress result(service, areg::Version(1u, 2u, 3u), areg::ServiceType::Public, role, 0x3333u, 0x4444u);
        result.set_cookie(peer.reply.target);
        result.set_source(peer.reply.target);
        return result;
    }

    //!< Registers the service and role on the provider peer and its consumer on the other, and reads both connect notices.
    void connect_service(ConnectedPeer& provider, ConnectedPeer& consumer, uint32_t service, uint32_t role = 0x1234u)
    {
        send_to_router(provider, areg::router_register_service(provider_on(provider, service, role), provider.reply.target, areg::COOKIE_ROUTER));
        send_to_router(consumer, areg::router_register_consumer(consumer_on(consumer, service, role), consumer.reply.target, areg::COOKIE_ROUTER));
        expect_registration(provider, areg::CallType::RegisterConsumer, areg::DisconnectReason::UndefinedReason);
        expect_registration(consumer, areg::CallType::RegisterProvider, areg::DisconnectReason::UndefinedReason);
    }

    //!< Sends the disconnect request of the peer, with the reason it claims in the result.
    void say_goodbye(ConnectedPeer& peer, areg::DisconnectReason claimed)
    {
        areg::MessageEnvelope bye{ areg::create_disconnect_request(peer.reply.target, areg::COOKIE_ROUTER) };
        AREG_CHILD_CHECK(bye.header() != nullptr);
        bye.set_result(static_cast<uint32_t>(claimed));
        send_to_router(peer, std::move(bye));
    }

    //!< Checks that only the survivor is left in the router's instance list.
    void check_only_survivor(const ConnectedPeer& survivor)
    {
        const auto instances = application().communication_controller().instances();
        areg::ConnectedInstance left;
        AREG_CHILD_CHECK(instances.size() == 1u && instances.find(survivor.reply.target, left));
    }

    //!< The consumer's connection ends without a goodbye; its provider is told the consumer is lost.
    void check_dropped_consumer(uint32_t pairs)
    {
        PrivateConfig config(false, pairs);
        ConsoleSession console(config);
        ConnectedPeer provider(config.port);
        ConnectedPeer consumer(config.port);
        connect_service(provider, consumer, 0x4321u);

        consumer.socket.close();

        expect_registration(provider, areg::CallType::UnregisterConsumer, areg::DisconnectReason::ConsumerLost);
        check_only_survivor(provider);
        console.quit();
    }

    //!< The provider's connection ends without a goodbye; its consumer is told the provider is lost.
    void check_dropped_provider(uint32_t pairs)
    {
        PrivateConfig config(false, pairs);
        ConsoleSession console(config);
        ConnectedPeer provider(config.port);
        ConnectedPeer consumer(config.port);
        connect_service(provider, consumer, 0x4321u);

        provider.socket.close();

        expect_registration(consumer, areg::CallType::UnregisterProvider, areg::DisconnectReason::ProviderLost);
        check_only_survivor(consumer);
        console.quit();
    }

    //!< The peer says goodbye; the other side is told it disconnected, whatever the goodbye claims.
    void check_goodbye(uint32_t pairs, bool providerLeaves, areg::DisconnectReason claimed)
    {
        PrivateConfig config(false, pairs);
        ConsoleSession console(config);
        ConnectedPeer provider(config.port);
        ConnectedPeer consumer(config.port);
        connect_service(provider, consumer, 0x4321u);

        if (providerLeaves)
        {
            say_goodbye(provider, claimed);
            expect_registration(consumer, areg::CallType::UnregisterProvider, areg::DisconnectReason::ProviderDisconnected);
            check_only_survivor(consumer);
        }
        else
        {
            say_goodbye(consumer, claimed);
            expect_registration(provider, areg::CallType::UnregisterConsumer, areg::DisconnectReason::ConsumerDisconnected);
            check_only_survivor(provider);
        }

        console.quit();
    }
}

/**
 * \brief   Reproduces the defect: a consumer whose connection broke was reported to its provider
 *          as disconnected in order, so the provider could not tell a crash from a finish.
 **/
TEST(RouterApplicationTest, a_dropped_consumer_is_reported_lost_to_its_provider)
{
    AREG_EXPECT_IN_CHILD(check_dropped_consumer(0u););
}

/**
 * \brief   Reproduces the defect: in pool mode too, a dropped consumer was reported as disconnected in order.
 **/
TEST(RouterApplicationTest, a_dropped_consumer_is_reported_lost_to_its_provider_in_pool_mode)
{
    AREG_EXPECT_IN_CHILD(check_dropped_consumer(2u););
}

/**
 * \brief   Reproduces the defect: a provider whose connection broke was reported to its consumer
 *          as disconnected in order.
 **/
TEST(RouterApplicationTest, a_dropped_provider_is_reported_lost_to_its_consumer)
{
    AREG_EXPECT_IN_CHILD(check_dropped_provider(0u););
}

/**
 * \brief   Reproduces the defect: in pool mode too, a dropped provider was reported as disconnected in order.
 **/
TEST(RouterApplicationTest, a_dropped_provider_is_reported_lost_to_its_consumer_in_pool_mode)
{
    AREG_EXPECT_IN_CHILD(check_dropped_provider(2u););
}

/**
 * \brief   Reproduces the defect: a dropped peer that provides one service and consumes another was
 *          reported disconnected in order on both; the other peer is told both are lost, consumer first.
 **/
TEST(RouterApplicationTest, a_dropped_peer_reports_its_consumer_and_its_provider_lost)
{
    AREG_EXPECT_IN_CHILD(
        PrivateConfig config;
        ConsoleSession console(config);
        ConnectedPeer dropped(config.port);
        ConnectedPeer survivor(config.port);
        connect_service(dropped, survivor, 0x4321u);
        connect_service(survivor, dropped, 0x4322u, 0x1235u);

        dropped.socket.close();

        expect_registration(survivor, areg::CallType::UnregisterConsumer, areg::DisconnectReason::ConsumerLost);
        expect_registration(survivor, areg::CallType::UnregisterProvider, areg::DisconnectReason::ProviderLost);
        check_only_survivor(survivor);
        console.quit();
    );
}

/**
 * \brief   A consumer that says goodbye is reported to its provider as disconnected, not lost.
 **/
TEST(RouterApplicationTest, a_consumer_that_says_goodbye_is_reported_disconnected)
{
    AREG_EXPECT_IN_CHILD(check_goodbye(0u, false, areg::DisconnectReason::UndefinedReason););
}

/**
 * \brief   A provider that says goodbye in pool mode is reported to its consumer as disconnected, not lost.
 **/
TEST(RouterApplicationTest, a_provider_that_says_goodbye_in_pool_mode_is_reported_disconnected)
{
    AREG_EXPECT_IN_CHILD(check_goodbye(2u, true, areg::DisconnectReason::UndefinedReason););
}

/**
 * \brief   A provider's goodbye whose result claims a lost connection is still an orderly disconnect:
 *          a client cannot make the router report its own goodbye as a loss.
 **/
TEST(RouterApplicationTest, a_goodbye_that_claims_a_lost_connection_is_reported_disconnected)
{
    AREG_EXPECT_IN_CHILD(check_goodbye(0u, true, areg::DisconnectReason::ClientConnectionLost););
}

/**
 * \brief   A consumer's goodbye that claims to be lost is reported to its provider as disconnected.
 **/
TEST(RouterApplicationTest, a_goodbye_that_claims_a_lost_consumer_is_reported_disconnected)
{
    AREG_EXPECT_IN_CHILD(check_goodbye(0u, false, areg::DisconnectReason::ConsumerLost););
}

/**
 * \brief   System messages the router only accepts are not forwarded, nor is a message that is not
 *          executable, and neither is a connection response without a target; a connection response with a target reaches the target.
 *          A service interface call is forwarded whatever its message ID is, also an ID equal to a system ID.
 **/
TEST(RouterApplicationTest, only_executable_messages_with_a_target_are_forwarded)
{
    AREG_EXPECT_IN_CHILD(
        PrivateConfig config;
        ConsoleSession console(config);
        ConnectedPeer sender(config.port);
        ConnectedPeer target(config.port);
        const ITEM_ID senderCookie{ sender.reply.target };
        const ITEM_ID targetCookie{ target.reply.target };

        const auto make = [&](areg::FuncIdRange id, ITEM_ID to)
        {
            areg::MessageEnvelope message{ areg::create_disconnect_request(senderCookie, areg::COOKIE_ROUTER) };
            AREG_CHILD_CHECK(message.header() != nullptr);
            message.header()->messageId = static_cast<uint32_t>(id);
            message.header()->source    = static_cast<uint32_t>(senderCookie);
            message.header()->target    = static_cast<uint32_t>(to);
            return message;
        };

        send_to_router(sender, make(static_cast<areg::FuncIdRange>(areg::SYSTEM_ID_LAST), targetCookie));
        send_to_router(sender, make(static_cast<areg::FuncIdRange>(0x00ABCDEFu), targetCookie));
        send_to_router(sender, make(areg::FuncIdRange::SystemServiceQueryInstances, targetCookie));
        send_to_router(sender, make(areg::FuncIdRange::SystemServiceNotifyDuplicate, targetCookie));
        send_to_router(sender, make(areg::FuncIdRange::ResponseServiceProviderConnection, areg::TARGET_UNKNOWN));
        send_to_router(sender, make(areg::FuncIdRange::ResponseServiceProviderConnection, targetCookie));

        std::vector<uint32_t> systemIds;
        systemIds.push_back(static_cast<uint32_t>(areg::FuncIdRange::EmptyFunctionId));
        for (uint32_t id = static_cast<uint32_t>(areg::FuncIdRange::ResponseServiceProviderConnection); id <= static_cast<uint32_t>(areg::FuncIdRange::SystemServiceNotifyDuplicate); ++id)
            systemIds.push_back(id);

        for (uint32_t id : systemIds)
        {
            areg::MessageEnvelope call{ make(static_cast<areg::FuncIdRange>(id), targetCookie) };
            call.header()->eventType = static_cast<uint16_t>(areg::EventType::EventRemoteRequest);
            call.header()->callType  = static_cast<uint8_t>(areg::CallType::Request);
            send_to_router(sender, std::move(call));
        }

        const auto receive_forwarded = [&]() -> areg::EventHeader
        {
            areg::EventHeader received{};
            AREG_CHILD_CHECK(target.socket.receive(areg::wire_header(received), areg::WIRE_HEADER_SIZE) == areg::WIRE_HEADER_SIZE);
            AREG_CHILD_CHECK(received.source == static_cast<uint32_t>(senderCookie));
            AREG_CHILD_CHECK(received.target == static_cast<uint32_t>(targetCookie));
            std::vector<uint8_t> payload(received.bufHeader.biUsed);
            if (payload.empty() == false)
                AREG_CHILD_CHECK(target.socket.receive(payload.data(), static_cast<int32_t>(payload.size())) == static_cast<int32_t>(payload.size()));
            return received;
        };

        // The interface calls keep their order; the system message may come between them.
        uint32_t connections{ 0u };
        size_t next{ 0u };
        for (size_t i = 0u; i <= systemIds.size(); ++i)
        {
            const areg::EventHeader received{ receive_forwarded() };
            if (received.callType == static_cast<uint8_t>(areg::CallType::Request))
            {
                AREG_CHILD_CHECK(next < systemIds.size());
                AREG_CHILD_CHECK(received.messageId == systemIds[next]);
                ++next;
            }
            else
            {
                AREG_CHILD_CHECK(received.messageId == static_cast<uint32_t>(areg::FuncIdRange::ResponseServiceProviderConnection));
                ++connections;
            }
        }

        AREG_CHILD_CHECK((connections == 1u) && (next == systemIds.size()));
        console.quit();
    );
}

// A registration request of a type the router does not know changes nothing: the router keeps
// serving, and the registration that follows is processed as if the request never came.
TEST(RouterApplicationTest, registration_request_of_an_unknown_type_is_ignored)
{
    AREG_EXPECT_IN_CHILD(
        PrivateConfig config;
        ConsoleSession console(config);
        ConnectedPeer owner(config.port);
        ConnectedPeer other(config.port);
        const ITEM_ID ownerCookie{ owner.reply.target };
        const ITEM_ID otherCookie{ other.reply.target };

        areg::StubAddress provider(0x4321u, areg::Version(1u, 2u, 3u), areg::ServiceType::Public, 0x1234u, 0x1111u, 0x2222u);
        provider.set_cookie(ownerCookie);
        provider.set_source(ownerCookie);
        areg::ProxyAddress consumer(0x4321u, areg::Version(1u, 2u, 3u), areg::ServiceType::Public, 0x1234u, 0x3333u, 0x4444u);
        consumer.set_cookie(otherCookie);
        consumer.set_source(otherCookie);
        send_to_router(other, areg::router_register_consumer(consumer, otherCookie, areg::COOKIE_ROUTER));

        areg::MessageEnvelope unknown{ areg::router_register_service(provider, ownerCookie, areg::COOKIE_ROUTER) };
        AREG_CHILD_CHECK(unknown.header() != nullptr);
        unknown.header()->callType = 0x30u;
        send_to_router(owner, std::move(unknown));

        areg::MessageEnvelope marker{ areg::create_disconnect_request(ownerCookie, areg::COOKIE_ROUTER) };
        AREG_CHILD_CHECK(marker.header() != nullptr);
        marker.header()->messageId = static_cast<uint32_t>(areg::FuncIdRange::ResponseServiceProviderConnection);
        marker.header()->source    = static_cast<uint32_t>(ownerCookie);
        marker.header()->target    = static_cast<uint32_t>(otherCookie);
        send_to_router(owner, std::move(marker));

        areg::EventHeader received{};
        AREG_CHILD_CHECK(other.socket.receive(areg::wire_header(received), areg::WIRE_HEADER_SIZE) == areg::WIRE_HEADER_SIZE);
        AREG_CHILD_CHECK(received.messageId == static_cast<uint32_t>(areg::FuncIdRange::ResponseServiceProviderConnection));
        std::vector<uint8_t> payload(received.bufHeader.biUsed);
        if (payload.empty() == false)
            AREG_CHILD_CHECK(other.socket.receive(payload.data(), static_cast<int32_t>(payload.size())) == static_cast<int32_t>(payload.size()));

        send_to_router(owner, areg::router_register_service(provider, ownerCookie, areg::COOKIE_ROUTER));
        expect_registration(owner, areg::CallType::RegisterConsumer, areg::DisconnectReason::UndefinedReason);
        expect_registration(other, areg::CallType::RegisterProvider, areg::DisconnectReason::UndefinedReason);
        console.quit();
    );
}

// A connection failure of a running router drops its clients and starts it again: new clients are accepted.
TEST(RouterApplicationTest, connection_failure_of_a_running_router_drops_the_clients_and_restarts_it)
{
    AREG_EXPECT_IN_CHILD(
        PrivateConfig config;
        ConsoleSession console(config);
        auto& communication = application().communication_controller();
        ConnectedPeer before(config.port);
        AREG_CHILD_CHECK(communication.is_host_connected());

        communication.connection_failure();
        areg::EventHeader dropped{};
        AREG_CHILD_CHECK(before.socket.receive(areg::wire_header(dropped), areg::WIRE_HEADER_SIZE) != areg::WIRE_HEADER_SIZE);
        check_listening();

        ConnectedPeer after(config.port);
        AREG_CHILD_CHECK(communication.is_host_connected());
        AREG_CHILD_CHECK(communication.instances().size() == 1u);
        console.quit();
    );
}

TEST(RouterApplicationTest, connected_instance_is_rendered_and_pause_restart_close_and_reopen_host)
{
    AREG_EXPECT_IN_CHILD(
        PrivateConfig config(true);
        ConsoleSession console(config);
        auto& app = application();
        ConnectedPeer client(config.port);
        const auto instances = app.communication_controller().instances();
        AREG_CHILD_CHECK(instances.size() == 1u);
        areg::ConnectedInstance instance;
        AREG_CHILD_CHECK(instances.find(client.reply.target, instance));
        AREG_CHILD_CHECK(instance.ciInstance == areg::Process::instance().name().as_string());
        AREG_CHILD_CHECK(static_cast<uint32_t>(instance.ciBitness) == sizeof(void*) * 8u);
        const size_t rendered{ console.command("--instances", "Instance ID") };
        console.expect(instance_line(1u, client.reply.target, instance), rendered);
        console.expect(rate_line(areg::ext::FORMAT_SEND_DATA, client.received_bytes()));
        console.expect(rate_line(areg::ext::FORMAT_RECV_DATA, client.sentBytes));
        console.expect("Send messages ....:         1 msgs/sec");
        console.expect("Recv messages ....:         1 msgs/sec");
        console.command("--pause", "paused");
        AREG_CHILD_CHECK(!router_dispatcher().is_running());
        AREG_CHILD_CHECK(!app.communication_controller().is_host_connected());
        AREG_CHILD_CHECK(app.communication_controller().instances().is_empty());
        client.socket.close();
        console.silent_command();
        check_console_verbose(false);
        console.command("--help", "Usage of Areg Multi-target Message Router");
        console.command("--silent --threads", "Active per-client thread pairs: 0");
        console.verbose_command();
        check_console_verbose(true);
        console.command("--help", "Usage of Areg Multi-target Message Router");
        console.command("--verbose --threads", "Active per-client thread pairs: 0");
        check_console_verbose(true);
        console.command("--restart", "restarted");
        check_listening();
        ConnectedPeer restored(config.port);
        ConnectedPeer second(config.port);
        const auto populated = app.communication_controller().instances();
        AREG_CHILD_CHECK(populated.size() == 2u);
        AREG_CHILD_CHECK(second.reply.target != restored.reply.target);
        const size_t multiple{ console.command("--instances", "Instance ID") };
        console.expect("    1. |", multiple);
        console.expect("    2. |", multiple);
        for (auto position = populated.first_position(); populated.is_valid_position(position); position = populated.next_position(position))
        {
            ITEM_ID cookie{ 0u };
            areg::ConnectedInstance connected;
            populated.at_position(position, cookie, connected);
            console.expect_any({instance_line(1u, cookie, connected), instance_line(2u, cookie, connected)}, multiple);
        }
        console.command("--pause", "paused");
        AREG_CHILD_CHECK(!router_dispatcher().is_running());
        AREG_CHILD_CHECK(!app.communication_controller().is_host_connected());
        AREG_CHILD_CHECK(app.communication_controller().instances().is_empty());
        restored.socket.close();
        second.socket.close();
        console.command("--instances", "There are no connected instances");
        console.command("--restart", "restarted");
        check_listening();
        AREG_CHILD_CHECK(app.communication_controller().is_host_connected());
        console.quit();
        config.check_unchanged();
        config.check_options_logged({"Instances", "Silent", "Verbose", "Pause", "Restart", "Quit"});
    );
}

// Reproduces the defect: the console read the pool list while the service thread filled it. It needs TSan to fail.
TEST(RouterApplicationTest, thread_pair_display_matches_pool_configuration_and_pause_restart)
{
    AREG_EXPECT_IN_CHILD(
        PrivateConfig config(false, 2u);
        ConsoleSession console(config);
        auto& communication = application().communication_controller();
        AREG_CHILD_CHECK(communication.active_client_pair_count() == 2u);
        console.command("--threads", "Active per-client thread pairs: 2");
        console.command("--pause", "paused");
        AREG_CHILD_CHECK(communication.active_client_pair_count() == 0u);
        console.command("--threads", "Active per-client thread pairs: 0");
        console.command("--restart", "restarted");
        check_listening();
        AREG_CHILD_CHECK(communication.active_client_pair_count() == 2u);
        console.command("--threads", "Active per-client thread pairs: 2");
        console.quit();
        AREG_CHILD_CHECK(communication.active_client_pair_count() == 0u);
        config.check_unchanged();
    );
}

TEST(RouterApplicationRateTest, service_helper_queries_exact_wire_totals_and_mute_resets_interval)
{
    AREG_EXPECT_IN_CHILD(
        PrivateConfig config;
        auto& app = application();
        AREG_CHILD_CHECK(parse({"--console", "--load=" + config.path}));
        AREG_CHILD_CHECK(app.service_initialize(ServiceOption::CMD_Console, nullptr, nullptr));
        AREG_CHILD_CHECK(app.service_start() && app.state() == ServicePhase::Running);
        check_listening();
        ConnectedPeer client(config.port);
        app.service_pause();
        AREG_CHILD_CHECK(app.state() == ServicePhase::Paused && !router_dispatcher().is_running());
        AREG_CHILD_CHECK(app.communication_controller().instances().is_empty());
        client.socket.close();
        auto& helper = app.data_rate_helper();
        uint64_t bytes{ 999u };
        uint32_t messages{ 999u };
        helper.query_data_received(bytes, messages);
        AREG_CHILD_CHECK(bytes == client.sentBytes && messages == 1u);
        helper.query_data_sent(bytes, messages);
        AREG_CHILD_CHECK(bytes == client.received_bytes() && messages == 1u);
        helper.query_data_received(bytes, messages);
        AREG_CHILD_CHECK(bytes == 0u && messages == 0u);
        helper.query_data_sent(bytes, messages);
        AREG_CHILD_CHECK(bytes == 0u && messages == 0u);
        helper.set_verbose(false);
        AREG_CHILD_CHECK(!helper.is_verbose());
        helper.query_data_received(bytes, messages);
        AREG_CHILD_CHECK(bytes == 0u && messages == 0u);
        helper.query_data_sent(bytes, messages);
        AREG_CHILD_CHECK(bytes == 0u && messages == 0u);
        helper.set_verbose(true);
        AREG_CHILD_CHECK(helper.is_verbose());
        AREG_CHILD_CHECK(app.service_continue() && app.state() == ServicePhase::Running);
        check_listening();
        app.service_stop();
        AREG_CHILD_CHECK(app.state() == ServicePhase::Stopping && !router_dispatcher().is_running());
        app.service_release();
        AREG_CHILD_CHECK(app.set_state(ServicePhase::Stopped));
        config.check_unchanged();
    );
}

// Reproduces the defect: the rate thread redrew the four rows that silent mode had cleared.
TEST(RouterApplicationRateTest, silent_mode_outputs_no_rate_rows)
{
    AREG_EXPECT_IN_CHILD(
        PrivateConfig config;
        ConsoleSession console(config);
        auto& helper = application().data_rate_helper();
        AREG_CHILD_CHECK(helper.output_data_rate());
        console.silent_command();
        const size_t silent{ console.mark() };
        AREG_CHILD_CHECK(!helper.output_data_rate());
        console.command("--threads", "Active per-client thread pairs: 0");
        AREG_CHILD_CHECK(!console.shown_since("Send data rate", silent));
        console.verbose_command();
        AREG_CHILD_CHECK(helper.output_data_rate());
        console.quit();
        config.check_unchanged();
    );
}

// Reproduces the defect: the enabled flag was a plain bool that one thread wrote while another read it. It needs TSan to fail.
TEST(RouterApplicationRateTest, live_enabled_changes_are_thread_safe)
{
    AREG_EXPECT_IN_CHILD(
        areg::DataRateStats stats;
        stats.set_enabled(true);
        std::promise<void> started;
        auto ready = started.get_future();
        std::thread producer([&]()
        {
            started.set_value();
            for (uint32_t i = 0u; i < 10'000u; ++i)
                stats.accumulate(7u, 1u);
        });
        AREG_CHILD_CHECK(ready.wait_for(DEADLINE) == std::future_status::ready);
        for (uint32_t i = 0u; i < 10'000u; ++i)
            stats.set_enabled((i & 1u) != 0u);
        producer.join();
        stats.set_enabled(false);
        stats.accumulate(999u, 999u);
        AREG_CHILD_CHECK(stats.extract_bytes() == 0u && stats.extract_msgs() == 0u);
        stats.set_enabled(true);
        stats.accumulate(7u * 13u, 13u);
        AREG_CHILD_CHECK(stats.extract_bytes() == 91u && stats.extract_msgs() == 13u);
    );
}
