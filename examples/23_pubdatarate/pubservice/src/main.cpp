//============================================================================
// Name        : main.cpp
// Author      : Artak Avetyan
// Version     :
// Copyright   : (c) 2021-2026 Aregtech (Artak Avetyan).
// Description : The application provides network discoverable Public service,
//               which predefined methods are called from remote clients.
//============================================================================

#include "areg/base/areg_global.h"
#include "areg/appbase/Application.hpp"
#include "areg/component/ComponentLoader.hpp"
#include "areg/logging/areg_log.h"
#include "areg/base/String.hpp"

#include "pubservice/src/ServicingComponent.hpp"
#include "pubservice/src/UtilityDefs.hpp"

#ifdef _MSC_VER
    #pragma comment(lib, "areg")
    #pragma comment(lib, "aregextend")
    #pragma comment(lib, "23_generated")
#endif // _MSC_VER

//////////////////////////////////////////////////////////////////////////
//
// The following design will instantiate servicing component.
//
//////////////////////////////////////////////////////////////////////////

constexpr char const _modelName[]  { "ServiceModel" };   //!< The name of model

// Describe mode, set model name
BEGIN_MODEL(_modelName)

    // define component thread
    BEGIN_REGISTER_THREAD_EX2( "TestServiceProviderThread", areg::WATCHDOG_IGNORE, areg::DEFAULT_STACK_SIZE, 24 * 1024u, areg::Bool::False, 0u)
        // define component, set role name. This will trigger default 'create' and 'delete' methods of component
        BEGIN_REGISTER_COMPONENT(LargeData::ServiceRoleName, ServicingComponent)
            // register HelloWorld service implementation.
            REGISTER_IMPLEMENT_SERVICE( LargeData::ServiceName, LargeData::InterfaceVersion )
        // end of component description
        END_REGISTER_COMPONENT(LargeData::ServiceRoleName)
    // end of thread description
    END_REGISTER_THREAD( "TestServiceProviderThread" )

// end of model description
END_MODEL(_modelName)

//////////////////////////////////////////////////////////////////////////
// main method.
//////////////////////////////////////////////////////////////////////////
DEF_LOG_SCOPE(examples_23_pubservice_main, main);
/**
 * \brief   The main method enables logging, service manager and timer.
 *          it loads and unloads the services, releases application.
 **/
int main(int argc, char* argv[])
{
    areg::ext::Console& console = areg::ext::Console::instance();

    // Parse command-line arguments so the benchmark can start unattended.
    // Example: 23_pubservice -t=0 -l=1 -c=10 -s
    // With -n the application runs without the console and needs -s and -d.
    areg::String cmd;
    for (int i = 1; i < argc; ++i)
    {
        areg::String arg(argv[i]);
        arg.make_lower();
        if ((arg == "-n") || (arg == "--headless"))
        {
            util::g_headless = true;
            continue;
        }

        if (cmd.is_empty() == false)
        {
            cmd += " ";
        }

        cmd += arg;
    }

    if (cmd.is_empty() == false)
    {
        util::g_startup_options.parseCommand(cmd);
    }

    if (util::g_headless && ((cmd.is_empty()) || util::g_startup_options.hasError() ||
        (util::g_startup_options.hasStart() == false) || (util::g_startup_options.mDuration == 0u)))
    {
        console.print_txt("Usage: 23_pubservice -n [-w=<pixels>] [-h=<pixels>] [-l=<lines>] [-t=<ns>] [-c=<channels>] -d=<seconds> -s\n"
                          "  -n, --headless   Run without the console: draw nothing and read no key. Starts\n"
                          "                   generating at once, runs -d seconds after 23_pubclient connects,\n"
                          "                   then quits. 23_pubclient quits with it. Needs -s and -d.\n"
                          "  no -n            Run with the full screen console; the options above are optional.\n");
        return 1;
    }

    if (util::g_headless == false)
    {
        console.output_below("Testing large data servicing, run as a ultra-small Server...");
    }

    // force to start logging with default settings
    LOGGING_CONFIGURE_AND_START( nullptr, false );
    // Initialize application, enable logging, servicing, routing, timer and watchdog.
    // Use default settings.
    areg::Application::setup( );

    do
    {
        LOG_SCOPE( examples_23_pubservice_main, main );
        LOG_DBG("The application has been initialized, loading model [ %s ]", _modelName);

        // load model to initialize components
        areg::Application::load_model(_modelName);

        LOG_DBG("Servicing model is loaded");

        // wait until Application quit signal is set.
        areg::Application::wait_quit(areg::WAIT_INFINITE);

        // stop and unload components
        areg::Application::unload_model(_modelName);

        // release and cleanup resources of application.
        areg::Application::release();

    } while (false);

    if (util::g_headless == false)
    {
        console.output_below("Completed testing large data servicing component. Check the logs...");
    }

    console.uninitialize();

    return (ServicingComponent::has_failed() ? 2 : 0);
}
