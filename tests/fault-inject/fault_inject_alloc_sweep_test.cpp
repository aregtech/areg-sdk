/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        fault-inject/fault_inject_alloc_sweep_test.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, a model lifecycle in which each nothrow allocation fails in
 *              turn, a model whose component thread cannot be created, and the lifecycle
 *              requests and reports whose allocation fails.
 ************************************************************************/

/************************************************************************
 * Include files.
 ************************************************************************/
#include "units/GUnitTest.hpp"
#include "units/ChildProcess.hpp"
#include "fault-inject/FaultInject.hpp"
#include "fault-inject/FaultSweep.hpp"

#include "areg/appbase/Application.hpp"
#include "areg/base/FixedArray.hpp"
#include "areg/base/MemoryDefs.hpp"
#include "areg/base/SharedBuffer.hpp"
#include "areg/base/SharedPrimitive.hpp"
#include "areg/base/Socket.hpp"
#include "areg/base/String.hpp"
#include "areg/base/SyncPrimitives.hpp"
#include "areg/component/Component.hpp"
#include "areg/component/ComponentLoader.hpp"
#include "areg/component/ComponentThread.hpp"
#include "areg/component/Timer.hpp"
#include "areg/component/TimerConsumer.hpp"
#include "areg/component/WorkerThread.hpp"
#include "areg/component/WorkerThreadConsumer.hpp"
#include "areg/component/Event.hpp"
#include "areg/component/EventDefs.hpp"
#include "areg/component/private/EventQueue.hpp"
#include "areg/component/private/TimerEventData.hpp"
#include "areg/base/private/EnvelopeCache.hpp"
#include "areg/component/private/ServiceManagerEvents.hpp"
#include "areg/component/Channel.hpp"
#include "areg/component/ProxyAddress.hpp"
#include "areg/component/ServiceItem.hpp"
#include "areg/component/StubAddress.hpp"
#include "areg/component/private/Watchdog.hpp"
#include "areg/base/Thread.hpp"
#include "areg/base/ThreadAddress.hpp"
#include "aregextend/service/SystemServiceDefs.hpp"
#include "units/ServiceTestServer.hpp"

#if AREG_LOGGING
    #include "areg/ipc/RemoteServiceDefs.hpp"
    #include "areg/logging/LoggingDefs.hpp"
    #include "areg/logging/private/LayoutManager.hpp"
    #include "areglogger/client/LogObserverApi.h"
    #include "areglogger/client/private/LoggerClient.hpp"
    #include "areglogger/client/private/ObserverMessageProcessor.hpp"
#endif  // AREG_LOGGING

#include <atomic>
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#if defined(__linux__)
    #include <fcntl.h>
    #include <netinet/in.h>
    #include <sys/socket.h>
    #include <sys/wait.h>
    #include <unistd.h>
#endif  // defined(__linux__)

// The sanitizer runtimes define the global allocation functions themselves.
#if defined(__linux__) && !defined(__SANITIZE_ADDRESS__) && !defined(__SANITIZE_THREAD__)
    #if defined(__has_feature)
        #if !__has_feature(address_sanitizer) && !__has_feature(thread_sanitizer) && !__has_feature(memory_sanitizer)
            #define AREG_FAULT_SWEEP_TESTS  1
        #endif  // !__has_feature(...)
    #else   // defined(__has_feature)
        #define AREG_FAULT_SWEEP_TESTS      1
    #endif  // defined(__has_feature)
#endif  // defined(__linux__) && !sanitizer

namespace
{
    constexpr char const    _sweepModel[]   { "FaultSweepModel" };
    constexpr char const    _sweepThread[]  { "FaultSweepThread" };

#if defined(AREG_FAULT_SWEEP_TESTS)
    //!< The allocations the sweep fails, one per child; a lifecycle makes no more.
    constexpr uint32_t      SWEEP_COUNT     { 72u };

    //!< The allocations of one request that are failed in turn; a request makes no more.
    constexpr uint32_t      REQUEST_COUNT   { 16u };
    //!< The longest wait of a child for an event, in milliseconds.
    constexpr uint32_t      WAIT_MS         { 30'000u };
    //!< The watchdog timeout of the held thread, in milliseconds.
    constexpr uint32_t      HOLD_WATCH_MS   { 100u };
    constexpr char const    _holdModel[]    { "FaultHoldModel" };
    constexpr char const    _holdThread[]   { "FaultHoldThread" };
    constexpr char const    _hangModel[]    { "FaultHangModel" };
    constexpr char const    _hangThread[]   { "FaultHangThread" };
    constexpr char const    _longModel[]    { "FaultLongNameModelThatDoesNotFitTheSmallStringBuffer" };
    constexpr char const    _longThread[]   { "FaultLongNameThreadThatDoesNotFitTheSmallStringBuffer" };
    constexpr char const    _largeModel[]   { "FaultLargeModel" };
    constexpr char const    _hostModel[]    { "FaultHostModel" };
    constexpr char const    _hostThread[]   { "FaultHostThread" };
    constexpr char const    _hostWorker[]   { "FaultHostWorker" };
    constexpr char const    _hungModel[]    { "FaultHungModel" };
    constexpr char const    _hungThread[]   { "FaultHungThread" };
    constexpr char const    _hungWorker[]   { "FaultHungWorker" };
    constexpr char const    _managerThread[]{ "_AREG_SERVICE_MANAGER_THREAD_" };

    //!< The lifecycle deadline of the thread that hangs in its start, in milliseconds.
    constexpr uint32_t      HANG_DEADLINE_MS{ 50u };
    //!< The seconds after which a child that hangs is killed.
    constexpr uint32_t      CHILD_ALARM_S   { 20u };
    //!< One thread more than the first block of the records holds.
    constexpr uint32_t      LARGE_THREADS   { 9u };
    //!< The most allocations of one model load that are failed in turn.
    constexpr uint32_t      ATTEMPT_COUNT   { 400u };
    //!< The watchdog timeout of the worker thread, in milliseconds.
    constexpr uint32_t      WORKER_WATCH_MS { 10'000u };

    //!< Set by the handler that holds its thread.
    std::atomic_bool        gHolding        { false };
    //!< Signaled to let the held handler return.
    areg::SyncEvent         gRelease        { true, false };
    //!< Signaled when a new instance of the held thread started.
    areg::SyncEvent         gReplaced       { true, false };
    //!< Signaled when a component of the held thread was deleted.
    areg::SyncEvent         gDeleted        { true, false };
    //!< Signaled when the component that creates a worker thread is done.
    areg::SyncEvent         gHostDone       { true, false };
    //!< True if the new instance of the hung thread could create the worker of the same name.
    std::atomic_bool        gWorkerReplaced { false };
    //!< True if the child returned normally.
    bool _controlled_exit( int status )
    {
        return WIFEXITED( status ) && ( WEXITSTATUS( status ) == 0 );
    }

    using areg_sweep::StepResult;

    //!< The allocation the component of the host model fails.
    uint32_t                gHostSkip       { 0u };
    //!< The result of the creation of the guarded worker by the component of the host model.
    std::atomic<StepResult> gHostResult     { StepResult::Survived };

    //!< A component whose first user state fails the next allocation and holds the thread.
    class HoldComponent : public areg::Component
    {
    public:
        HoldComponent( const areg::ComponentEntry & entry, areg::ComponentThread & owner )
            : areg::Component( entry, owner )
        { }

    protected:
        void startup_component( areg::ComponentThread & comThread ) override
        {
            areg::Component::startup_component( comThread );
            if ( gHolding.load( ) )
            {
                gReplaced.set_signaled( );
            }
        }

        void on_user_state( uint32_t /*previous*/, uint32_t /*current*/ ) override
        {
            if ( gHolding.exchange( true ) == false )
            {
                AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, 0u, 1u ) );
                static_cast<void>( gRelease.lock( WAIT_MS ) );
            }
        }
    };

    //!< A component that hangs in its start until it is released.
    class HangComponent : public areg::Component
    {
    public:
        HangComponent( const areg::ComponentEntry & entry, areg::ComponentThread & owner )
            : areg::Component( entry, owner )
        { }

    protected:
        void startup_component( areg::ComponentThread & comThread ) override
        {
            areg::Component::startup_component( comThread );
            static_cast<void>( gRelease.lock( WAIT_MS ) );
        }
    };

    //!< A worker consumer that does nothing.
    class HostConsumer final : public areg::WorkerThreadConsumer
    {
    public:
        HostConsumer( )
            : areg::WorkerThreadConsumer( areg::String( _hostWorker ) )
        { }
    };

    //!< A component that creates a guarded worker with the allocation gHostSkip failing.
    class HostComponent : public areg::Component
    {
    public:
        HostComponent( const areg::ComponentEntry & entry, areg::ComponentThread & owner )
            : areg::Component( entry, owner )
        { }

    protected:
        void startup_component( areg::ComponentThread & comThread ) override
        {
            areg::Component::startup_component( comThread );
            const areg::String name( _hostWorker );
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, gHostSkip, 1u ) );
            areg::WorkerThread * worker{ create_worker_thread( name, mConsumer, comThread, WORKER_WATCH_MS ) };
            const uint32_t failed{ areg_fault::failed( areg_fault::FaultPoint::Allocation ) };
            ::areg_fault_disarm_all( );
            if ( worker == nullptr )
            {
                AREG_CHILD_CHECK( failed == 1u );
                gHostResult.store( StepResult::Refused );
            }
            else
            {
                delete_worker_thread( name );
                gHostResult.store( failed == 0u ? StepResult::Done : StepResult::Survived );
            }

            gHostDone.set_signaled( );
        }

    private:
        HostConsumer mConsumer;
    };

    //!< A component with a worker, whose first user state holds its thread.
    class HungHostComponent : public areg::Component
    {
    public:
        HungHostComponent( const areg::ComponentEntry & entry, areg::ComponentThread & owner )
            : areg::Component( entry, owner )
        { }

    protected:
        void startup_component( areg::ComponentThread & comThread ) override
        {
            areg::Component::startup_component( comThread );
            areg::WorkerThread * const worker{ create_worker_thread( areg::String( _hungWorker ), mConsumer, comThread ) };
            if ( gHolding.load( ) )
            {
                gWorkerReplaced.store( worker != nullptr );
                gReplaced.set_signaled( );
            }
        }

        void shutdown_component( areg::ComponentThread & comThread ) override
        {
            delete_worker_thread( areg::String( _hungWorker ) );
            areg::Component::shutdown_component( comThread );
        }

        void on_user_state( uint32_t /*previous*/, uint32_t /*current*/ ) override
        {
            if ( gHolding.exchange( true ) == false )
            {
                static_cast<void>( gRelease.lock( WAIT_MS ) );
            }
        }

    private:
        HostConsumer mConsumer;
    };

    template<class ComponentType>
    areg::Component * _create_component( const areg::ComponentEntry & entry, areg::ComponentThread & owner )
    {
        return new ComponentType( entry, owner );
    }

    areg::Component * _create_hold( const areg::ComponentEntry & entry, areg::ComponentThread & owner )
    {
        return new HoldComponent( entry, owner );
    }

    void _delete_hold( areg::Component & comp, const areg::ComponentEntry & /*entry*/ )
    {
        delete &comp;
        gDeleted.set_signaled( );
    }
#endif  // defined(AREG_FAULT_SWEEP_TESTS)

    //!< A component that does nothing.
    class SweepComponent : public areg::Component
    {
    public:
        SweepComponent( const areg::ComponentEntry & entry, areg::ComponentThread & owner )
            : areg::Component( entry, owner )
        { }
    };

    areg::Component * _create_sweep( const areg::ComponentEntry & entry, areg::ComponentThread & owner )
    {
        return new SweepComponent( entry, owner );
    }

    void _delete_sweep( areg::Component & comp, const areg::ComponentEntry & /*entry*/ )
    {
        delete &comp;
    }

    //!< Registers the model of this file once.
    bool _register_model( )
    {
        static const bool _registered{ [] {
            const areg::String thread( _sweepThread );
            areg::ComponentThreadEntry entry{ thread };
            entry.add_component( areg::ComponentEntry( thread, areg::String( "FaultSweepComponent" ), &_create_sweep, &_delete_sweep ) );
            areg::Model model( _sweepModel );
            model.add_thread( entry );
            return areg::ComponentLoader::add_model_unique( model );
        }() };
        return _registered;
    }

#if defined(AREG_FAULT_SWEEP_TESTS)
    //!< Sets up the system, loads and unloads the model, and releases the system.
    void _lifecycle( )
    {
        areg::Application::setup( false, true, false, true, false );
        static_cast<void>( areg::Application::load_model( _sweepModel, true ) );
        areg::Application::unload_model( _sweepModel );
        areg::Application::release( );
    }

    //!< Returns the number of nothrow allocations of one lifecycle.
    uint32_t _count_allocations( )
    {
        areg_fault::FaultScope faults;
        if ( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, 0xFFFF'FFFFu, 1u ) == false )
            return 0u;

        _lifecycle( );
        return areg_fault::calls( areg_fault::FaultPoint::Allocation );
    }

    //!< Registers the model with the watchdog and the Restart policy once.
    bool _register_hold_model( )
    {
        static const bool _registered{ [] {
            const areg::String thread( _holdThread );
            areg::ComponentThreadEntry entry{ thread };
            entry.mWatchdogTimeout = HOLD_WATCH_MS;
            entry.mFailurePolicy = areg::FailurePolicy::Restart;
            entry.add_component( areg::ComponentEntry( thread, areg::String( "FaultHoldComponent" ), &_create_hold, &_delete_hold ) );
            areg::Model model( _holdModel );
            model.add_thread( entry );
            return areg::ComponentLoader::add_model_unique( model );
        }() };
        return _registered;
    }

    //!< Registers a model of one component thread once, with a component of the given type.
    bool _add_single_model( const char * modelName, const char * threadName, const char * roleName, FuncCreateComponent create, uint32_t deadline, areg::FailurePolicy policy )
    {
        const areg::String thread( threadName );
        areg::ComponentThreadEntry entry{ thread };
        entry.mLifecycleTimeout = deadline;
        entry.mFailurePolicy = policy;
        entry.add_component( areg::ComponentEntry( thread, areg::String( roleName ), create, &_delete_sweep ) );
        areg::Model model{ areg::String( modelName ) };
        model.add_thread( entry );
        return areg::ComponentLoader::add_model_unique( model );
    }

    bool _register_hang_model( )
    {
        static const bool _registered{ _add_single_model( _hangModel, _hangThread, "FaultHangRole", &_create_component<HangComponent>, HANG_DEADLINE_MS, areg::FailurePolicy::Restart ) };
        return _registered;
    }

    bool _register_long_model( )
    {
        static const bool _registered{ _add_single_model( _longModel, _longThread, "FaultLongRole", &_create_sweep, 0u, areg::FailurePolicy::Exit ) };
        return _registered;
    }

    bool _register_host_model( )
    {
        static const bool _registered{ _add_single_model( _hostModel, _hostThread, "FaultHostRole", &_create_component<HostComponent>, 0u, areg::FailurePolicy::Exit ) };
        return _registered;
    }

    //!< Registers once the model whose thread has a worker, with the watchdog and the Restart policy.
    bool _register_hung_model( )
    {
        static const bool _registered{ [] {
            const areg::String thread( _hungThread );
            areg::ComponentThreadEntry entry{ thread };
            entry.mWatchdogTimeout = HOLD_WATCH_MS;
            entry.mFailurePolicy = areg::FailurePolicy::Restart;
            entry.add_component( areg::ComponentEntry( thread, areg::String( "FaultHungRole" ), &_create_component<HungHostComponent>, &_delete_hold ) );
            areg::Model model( _hungModel );
            model.add_thread( entry );
            return areg::ComponentLoader::add_model_unique( model );
        }() };
        return _registered;
    }

    //!< Registers once the model with more threads than the first block of the records holds.
    bool _register_large_model( )
    {
        static const bool _registered{ [] {
            areg::Model model{ areg::String( _largeModel ) };
            for ( uint32_t i = 0u; i < LARGE_THREADS; ++ i )
            {
                const std::string suffix{ std::to_string( i ) };
                const areg::String thread( ( std::string( "FaultLargeT" ) + suffix ).c_str( ) );
                areg::ComponentThreadEntry entry{ thread };
                entry.add_component( areg::ComponentEntry( thread, areg::String( ( std::string( "FaultLargeR" ) + suffix ).c_str( ) ), &_create_sweep, &_delete_sweep ) );
                model.add_thread( entry );
            }

            return areg::ComponentLoader::add_model_unique( model );
        }() };
        return _registered;
    }

    //!< Sets up the system and loads the model with a thread that hangs, with one allocation failing.
    void _hang_lifecycle( uint32_t index )
    {
        ::alarm( CHILD_ALARM_S );
        areg_fault::FaultScope faults;
        AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, index, 1u ) );
        areg::Application::setup( false, true, false, true, true );
        const bool loaded{ areg::Application::load_model( _hangModel, true ) };
        ::areg_fault_disarm_all( );
        gRelease.set_signaled( );
        AREG_CHILD_CHECK( loaded == false );
        static_cast<void>( areg::Application::unload_model( _hangModel ) );
        areg::Application::release( );
    }

    //!< Loads the model with long names and counts the throwing allocations of its unload.
    void _unload_allocates_nothing( )
    {
        areg::Application::setup( false, true, false, true, false );
        AREG_CHILD_CHECK( areg::Application::load_model( _longModel, true ) );
        areg::Thread * const manager{ areg::Thread::find_by_address( areg::ThreadAddress( _managerThread ) ) };
        AREG_CHILD_CHECK( manager != nullptr );

        ::areg_fault_count_throwing_new( static_cast<uint64_t>( manager->id( ) ) );
        AREG_CHILD_CHECK( areg::Application::unload_model( _longModel ) );
        const uint32_t counted{ ::areg_fault_throwing_new_count( ) };
        ::areg_fault_count_throwing_new( 0u );

        AREG_CHILD_CHECK( counted == 0u );
        areg::Application::release( );
    }

    //!< Fails the allocation skip of the load of the large model: the model is loaded or left unloaded, and loads after.
    StepResult _large_load_step( uint32_t skip )
    {
        areg::Application::setup( false, true, false, true, false );
        bool loaded{ false };
        uint32_t failed{ 0u };
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, skip, 1u ) );
            loaded = areg::Application::load_model( _largeModel, true );
            failed = areg_fault::failed( areg_fault::FaultPoint::Allocation );
        }

        if ( loaded )
        {
            AREG_CHILD_CHECK( areg::Application::model_state( _largeModel ) == areg::ModelState::Loaded );
            AREG_CHILD_CHECK( areg::Application::unload_model( _largeModel ) );
        }
        else
        {
            AREG_CHILD_CHECK( failed != 0u );
            AREG_CHILD_CHECK( areg::Application::model_state( _largeModel ) == areg::ModelState::Unloaded );
        }

        AREG_CHILD_CHECK( areg::Application::load_model( _largeModel, true ) );
        AREG_CHILD_CHECK( areg::Application::unload_model( _largeModel ) );
        areg::Application::release( );
        return ( failed == 0u ? StepResult::Done : ( loaded ? StepResult::Survived : StepResult::Refused ) );
    }

    //!< A guard armed when the watchdog manager stops leaves its list and can be destroyed.
    void _guard_outlives_the_manager( )
    {
        areg::Application::setup( false, true, false, true, true );
        {
            areg::Watchdog guard{ areg::String( "FaultGuard" ) };
            AREG_CHILD_CHECK( guard.arm( WAIT_MS ) );
            areg::Application::stop_watchdog_manager( );
            AREG_CHILD_CHECK( guard.arm( WAIT_MS ) == false );
        }

        areg::Application::release( );
    }

    //!< Holds a thread with a worker until it is abandoned: the name of the worker is free for its new instance.
    void _abandoned_thread_releases_its_worker( )
    {
        areg::Application::setup( false, true, false, true, true );
        AREG_CHILD_CHECK( areg::Application::load_model( _hungModel, true ) );
        AREG_CHILD_CHECK( areg::Application::set_user_state( 1u ) );
        AREG_CHILD_CHECK( gReplaced.lock( WAIT_MS ) );
        AREG_CHILD_CHECK( gWorkerReplaced.load( ) );
        gRelease.set_signaled( );
        AREG_CHILD_CHECK( gDeleted.lock( WAIT_MS ) );
        AREG_CHILD_CHECK( areg::Application::unload_model( _hungModel ) );
        areg::Application::release( );
    }

    //!< Arms a guard repeatedly while every allocation fails.
    void _arming_allocates_nothing( )
    {
        areg::Application::setup( false, true, false, true, true );
        {
            areg::Watchdog guard{ areg::String( "FaultGuard" ) };
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, 0u, 0u ) );
            for ( uint32_t i = 0u; i < 5u; ++ i )
            {
                AREG_CHILD_CHECK( guard.arm( WAIT_MS ) );
            }

            AREG_CHILD_CHECK( areg_fault::calls( areg_fault::FaultPoint::Allocation ) == 0u );
            guard.stop_guard( );
        }

        areg::Application::release( );
    }

    //!< Fails the allocation skip of a watchdog: a watchdog without its parts reports it cannot be armed.
    StepResult _watchdog_step( uint32_t skip )
    {
        areg_fault::FaultScope faults;
        AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, skip, 1u ) );
        areg::Watchdog guard{ areg::String( "FaultGuard" ) };
        const uint32_t failed{ areg_fault::failed( areg_fault::FaultPoint::Allocation ) };
        ::areg_fault_disarm_all( );
        if ( failed == 0u )
        {
            AREG_CHILD_CHECK( guard.can_arm( ) );
            return StepResult::Done;
        }

        AREG_CHILD_CHECK( guard.can_arm( ) == false );
        return StepResult::Refused;
    }

    //!< Fails the allocation skip of an unload request: a refused unload returns false and leaves the model loaded.
    StepResult _unload_request_step( uint32_t skip )
    {
        areg::Application::setup( false, true, false, true, false );
        AREG_CHILD_CHECK( areg::Application::load_model( _sweepModel, true ) );
        bool unloaded{ false };
        uint32_t failed{ 0u };
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, skip, 1u ) );
            unloaded = areg::Application::unload_model( _sweepModel );
            failed = areg_fault::failed( areg_fault::FaultPoint::Allocation );
        }

        StepResult result{ StepResult::Survived };
        if ( failed == 0u )
        {
            AREG_CHILD_CHECK( unloaded );
            result = StepResult::Done;
        }
        else if ( unloaded == false )
        {
            AREG_CHILD_CHECK( areg::Application::model_state( _sweepModel ) == areg::ModelState::Loaded );
            AREG_CHILD_CHECK( areg::Application::unload_model( _sweepModel ) );
            result = StepResult::Refused;
        }
        else
        {
            AREG_CHILD_CHECK( areg::Application::model_state( _sweepModel ) == areg::ModelState::Unloaded );
            AREG_CHILD_CHECK( areg::Application::load_model( _sweepModel, true ) );
            AREG_CHILD_CHECK( areg::Application::unload_model( _sweepModel ) );
        }

        AREG_CHILD_CHECK( areg::Application::model_state( _sweepModel ) == areg::ModelState::Unloaded );
        areg::Application::release( );
        return result;
    }

    //!< Fails the allocation skip of a user state request: a refused request returns false and keeps the user state.
    StepResult _user_state_request_step( uint32_t skip )
    {
        areg::Application::setup( false, true, false, true, false );
        AREG_CHILD_CHECK( areg::Application::load_model( _sweepModel, true ) );
        const uint32_t userState{ areg::Application::user_state( ) };
        AREG_CHILD_CHECK( areg::Application::unload_model( _sweepModel ) );

        StepResult result{ StepResult::Done };
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, skip, 1u ) );
            if ( areg::Application::set_user_state( userState + 1u ) == false )
            {
                AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::Allocation ) == 1u );
                AREG_CHILD_CHECK( areg::Application::user_state( ) == userState );
                result = StepResult::Refused;
            }
        }

        AREG_CHILD_CHECK( areg::Application::model_state( _sweepModel ) == areg::ModelState::Unloaded );
        areg::Application::release( );
        return result;
    }

    //!< Holds a thread until its watchdog expires, with the first report of the expiry refused.
    void _refused_watchdog_report_is_retried( )
    {
        areg_fault::FaultScope faults;
        areg::Application::setup( false, true, false, true, true );
        AREG_CHILD_CHECK( areg::Application::load_model( _holdModel, true ) );
        AREG_CHILD_CHECK( areg::Application::set_user_state( 1u ) );
        AREG_CHILD_CHECK( gReplaced.lock( WAIT_MS ) );
        AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::Allocation ) == 1u );
        gRelease.set_signaled( );
        AREG_CHILD_CHECK( gDeleted.lock( WAIT_MS ) );
        AREG_CHILD_CHECK( areg::Application::unload_model( _holdModel ) );
        areg::Application::release( );
    }
#endif  // defined(AREG_FAULT_SWEEP_TESTS)
}

/**
 * \brief   A component thread the system cannot create fails the load of its model, which is
 *          left unloaded; the next load of the same model starts the thread.
 **/
TEST( FaultInjectSweepTest, model_whose_thread_cannot_be_created_fails_to_load_and_loads_later )
{
    ASSERT_TRUE( _register_model( ) );
    AREG_EXPECT_IN_CHILD(
        areg::Application::setup( false, true, false, true, false );
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::ThreadCreate, EAGAIN ) );
            AREG_CHILD_CHECK( areg::Application::load_model( _sweepModel, true ) == false );
            AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::ThreadCreate ) == 1u );
        }
        AREG_CHILD_CHECK( areg::Application::model_state( _sweepModel ) == areg::ModelState::Unloaded );
        AREG_CHILD_CHECK( areg::Application::load_model( _sweepModel, true ) );
        areg::Application::unload_model( _sweepModel );
        AREG_CHILD_CHECK( areg::Application::model_state( _sweepModel ) == areg::ModelState::Unloaded );
        areg::Application::release( );
    );
}

#if defined(AREG_FAULT_SWEEP_TESTS)

/**
 * \brief   Reproduces the defect: each nothrow allocation of a model lifecycle fails in turn, one
 *          per child. The load may fail, but no lifecycle event is lost: the process neither
 *          crashes, nor hangs, nor is ended by the failure policy. A synchronization object or a
 *          command of the router connection that cannot be allocated ends it with its fatal error.
 **/
TEST( FaultInjectSweepTest, every_failed_allocation_of_a_model_lifecycle_is_survived )
{
    ASSERT_TRUE( _register_model( ) );
    const uint32_t allocations{ _count_allocations( ) };
    EXPECT_GT( allocations, 0u );
    EXPECT_LE( allocations, SWEEP_COUNT );

    for ( uint32_t index = 0u; index < SWEEP_COUNT; ++ index )
    {
        SCOPED_TRACE( "failed allocation " + std::to_string( index ) + " of " + std::to_string( allocations ) );
        ::testing::GTEST_FLAG( death_test_style ) = "threadsafe";
        EXPECT_EXIT( {
            areg_sweep::accept_fatal( { areg_sweep::FATAL_MUTEX, areg_sweep::FATAL_SYNC_EVENT, areg_sweep::FATAL_REMOTE_CONNECTION } );
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, index, 1u ) );
            _lifecycle( );
            ::areg_child::pass( );
        }, areg_sweep::survived_or_fatal, "" );
    }
}

/**
 * \brief   Reproduces the defect: an allocation that fails while the deadline guard is created or
 *          armed left a hung thread without a deadline, and the load never returned. Each
 *          allocation of the setup and the load fails in turn, and the load always ends, or a
 *          synchronization object or a command of the router connection that cannot be allocated
 *          ends the process with its fatal error.
 **/
TEST( FaultInjectSweepTest, failed_allocation_never_leaves_a_hung_thread_without_a_deadline )
{
    ASSERT_TRUE( _register_hang_model( ) );
    for ( uint32_t index = 0u; index < SWEEP_COUNT; ++ index )
    {
        SCOPED_TRACE( "failed allocation " + std::to_string( index ) );
        ::testing::GTEST_FLAG( death_test_style ) = "threadsafe";
        EXPECT_EXIT( {
            areg_sweep::accept_fatal( { areg_sweep::FATAL_MUTEX, areg_sweep::FATAL_SYNC_EVENT, areg_sweep::FATAL_REMOTE_CONNECTION } );
            _hang_lifecycle( index );
            ::areg_child::pass( );
        }, areg_sweep::survived_or_fatal, "" );
    }
}

/**
 * \brief   Reproduces the defect: arming a guard allocated an event each time, so a guard could
 *          not be armed while the memory was short.
 **/
TEST( FaultInjectSweepTest, arming_a_guard_allocates_nothing )
{
    AREG_EXPECT_IN_CHILD( _arming_allocates_nothing( ) );
}

/**
 * \brief   A watchdog whose timer or arm event cannot be allocated reports that it cannot be
 *          armed, and the one built with every allocation available can.
 **/
TEST( FaultInjectSweepTest, watchdog_without_its_parts_cannot_be_armed )
{
    areg_sweep::sweep_in_children( REQUEST_COUNT, StepResult::Refused, { areg_sweep::FATAL_MUTEX, areg_sweep::FATAL_SYNC_EVENT }, &_watchdog_step );
}

/**
 * \brief   Reproduces the defect: the controller copied the names of the models and threads with
 *          an allocation that aborts when it fails. Its unload path makes no such allocation.
 **/
TEST( FaultInjectSweepTest, unload_of_a_model_with_long_names_makes_no_throwing_allocation )
{
    ASSERT_TRUE( _register_long_model( ) );
    AREG_EXPECT_IN_CHILD( _unload_allocates_nothing( ) );
}

/**
 * \brief   A guard armed when the watchdog manager stops is taken out of its list, cannot be
 *          armed afterwards, and is destroyed without touching the stopped manager.
 **/
TEST( FaultInjectSweepTest, guard_armed_when_the_manager_stops_is_released )
{
    AREG_EXPECT_IN_CHILD( _guard_outlives_the_manager( ) );
}

/**
 * \brief   A hung thread that is abandoned takes its worker out of the thread registry, so the
 *          new instance of the thread can create the worker of the same name.
 **/
TEST( FaultInjectSweepTest, abandoned_thread_leaves_the_name_of_its_worker_free )
{
    ASSERT_TRUE( _register_hung_model( ) );
    AREG_EXPECT_IN_CHILD( _abandoned_thread_releases_its_worker( ) );
}

/**
 * \brief   A component thread object that cannot be allocated fails the load of its model; the
 *          next load of the same model starts the thread.
 **/
TEST( FaultInjectSweepTest, component_thread_that_cannot_be_allocated_fails_the_load )
{
    ASSERT_TRUE( _register_model( ) );
    AREG_EXPECT_IN_CHILD(
        areg::Application::setup( false, true, false, true, false );
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::AlignedAllocation, 0, 0u, 1u ) );
            AREG_CHILD_CHECK( areg::Application::load_model( _sweepModel, true ) == false );
            AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::AlignedAllocation ) == 1u );
        }
        AREG_CHILD_CHECK( areg::Application::model_state( _sweepModel ) == areg::ModelState::Unloaded );
        AREG_CHILD_CHECK( areg::Application::load_model( _sweepModel, true ) );
        areg::Application::unload_model( _sweepModel );
        areg::Application::release( );
    );
}

/**
 * \brief   Each allocation of the load of a model that outgrows the first block of the records
 *          fails in turn: the model is loaded or left unloaded, and the load ends each time.
 **/
TEST( FaultInjectSweepTest, every_failed_allocation_of_a_large_model_is_survived )
{
    ASSERT_TRUE( _register_large_model( ) );
    areg_sweep::sweep_in_children( ATTEMPT_COUNT, StepResult::Refused, { areg_sweep::FATAL_MUTEX, areg_sweep::FATAL_SYNC_EVENT }, &_large_load_step );
}

/**
 * \brief   Each allocation of a guarded worker fails in turn: a worker that cannot be built
 *          completely is not created, and its creation reports it.
 **/
TEST( FaultInjectSweepTest, guarded_worker_that_cannot_be_built_is_not_created )
{
    ASSERT_TRUE( _register_host_model( ) );
    areg_sweep::sweep_in_children( REQUEST_COUNT, StepResult::Refused, { areg_sweep::FATAL_MUTEX, areg_sweep::FATAL_SYNC_EVENT }, [] ( uint32_t skip ) {
        gHostSkip = skip;
        areg::Application::setup( false, true, false, true, true );
        AREG_CHILD_CHECK( areg::Application::load_model( _hostModel, true ) );
        AREG_CHILD_CHECK( gHostDone.lock( WAIT_MS ) );
        AREG_CHILD_CHECK( areg::Application::unload_model( _hostModel ) );
        areg::Application::release( );
        return gHostResult.load( );
    } );
}

/**
 * \brief   Reproduces the defect: an unload request that cannot be built or posted reports it to
 *          the caller, and the model stays loaded.
 **/
TEST( FaultInjectSweepTest, lifecycle_request_that_cannot_be_posted_returns_false_and_changes_nothing )
{
    ASSERT_TRUE( _register_model( ) );
    areg_sweep::sweep_in_children( REQUEST_COUNT, StepResult::Refused, { areg_sweep::FATAL_MUTEX, areg_sweep::FATAL_SYNC_EVENT }, &_unload_request_step );
}

/**
 * \brief   Reproduces the defect: a user state request that cannot be built or posted reports it
 *          to the caller, and the user state stays as it was.
 **/
TEST( FaultInjectSweepTest, user_state_request_that_cannot_be_posted_returns_false_and_keeps_the_state )
{
    ASSERT_TRUE( _register_model( ) );
    areg_sweep::sweep_in_children( REQUEST_COUNT, StepResult::Refused, { areg_sweep::FATAL_MUTEX, areg_sweep::FATAL_SYNC_EVENT }, &_user_state_request_step );
}

/**
 * \brief   Reproduces the defect: the report of an expired watchdog that cannot be built is sent
 *          again later, and the failure policy of the hung thread still runs.
 **/
TEST( FaultInjectSweepTest, watchdog_report_that_cannot_be_built_once_still_runs_the_policy )
{
    ASSERT_TRUE( _register_hold_model( ) );
    AREG_EXPECT_IN_CHILD( _refused_watchdog_report_is_retried( ) );
}

namespace
{
    //!< Fails each allocation of the argument conversion in turn, then converts with none failing.
    void _refused_argument_conversion_returns_null( )
    {
        char first[]    { "app" };
        char second[]   { "--console" };
        char* argv[]    { first, second };
        for ( uint32_t skip = 0u; skip < 3u; ++ skip )
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, skip, 1u ) );
            AREG_CHILD_CHECK( areg::ext::convert_arguments<char>( argv, 2 ) == nullptr );
            AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::Allocation ) == 1u );
        }

        char** result = areg::ext::convert_arguments<char>( argv, 2 );
        AREG_CHILD_CHECK( ( result != nullptr ) && ( std::strcmp( result[1], "--console" ) == 0 ) );
        areg::ext::delete_arguments( result, 2 );

        wchar_t wideFirst[] { L"app" };
        wchar_t wideSecond[]{ L"--console" };
        wchar_t* wideArgv[] { wideFirst, wideSecond };
        for ( uint32_t skip = 0u; skip < 3u; ++ skip )
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, skip, 1u ) );
            AREG_CHILD_CHECK( areg::ext::convert_arguments<wchar_t>( wideArgv, 2 ) == nullptr );
            AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::Allocation ) == 1u );
        }

        result = areg::ext::convert_arguments<wchar_t>( wideArgv, 2 );
        AREG_CHILD_CHECK( ( result != nullptr ) && ( std::strcmp( result[0], "app" ) == 0 ) && ( std::strcmp( result[1], "--console" ) == 0 ) );
        areg::ext::delete_arguments( result, 2 );
    }
}

/**
 * \brief   Reproduces the defect: the conversion of the command line used a throwing allocation,
 *          so a failed one ended the process. Each failed allocation now returns null, for narrow
 *          and wide arguments.
 **/
TEST( FaultInjectSweepTest, argument_conversion_that_cannot_allocate_returns_null )
{
    AREG_EXPECT_IN_CHILD( _refused_argument_conversion_returns_null( ) );
}

#endif  // defined(AREG_FAULT_SWEEP_TESTS)

namespace
{
#if defined(AREG_FAULT_SWEEP_TESTS)
    //!< Fails every nothrow allocation while a fixed array is resized and copied.
    void _fixed_array_survives_failed_allocation( )
    {
        areg_fault::FaultScope faults;
        const int32_t source[]{ 1, 2, 3 };
        const int32_t longer[]{ 9, 8, 7, 6, 5 };
        areg::FixedArray<int32_t> values( source, 3u );
        const areg::FixedArray<int32_t> other( longer, 5u );

        AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, 0u, 0u ) );
        const bool resized{ values.resize( 8u ) };
        areg_fault::keep_allocation( values );
        AREG_CHILD_CHECK( resized == false );
        const bool copied{ values.copy( other ) };
        areg_fault::keep_allocation( values );
        AREG_CHILD_CHECK( copied == false );
        AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::Allocation ) == 2u );
        AREG_CHILD_CHECK( values.size( ) == 3u && values[ 0 ] == 1 && values[ 1 ] == 2 && values[ 2 ] == 3 );

        AREG_CHILD_CHECK( values.resize( 2u ) );
        AREG_CHILD_CHECK( areg_fault::calls( areg_fault::FaultPoint::Allocation ) == 2u );
        AREG_CHILD_CHECK( values.size( ) == 2u && values[ 1 ] == 2 );

        const areg::FixedArray<int32_t> failedCopy( other );
        const areg::FixedArray<int32_t> failedList( longer, 5u );
        const areg::FixedArray<int32_t> failedCount( 4u );
        areg_fault::keep_allocation( failedCopy );
        areg_fault::keep_allocation( failedList );
        areg_fault::keep_allocation( failedCount );
        AREG_CHILD_CHECK( failedCopy.size( ) == 0u && failedList.size( ) == 0u && failedCount.size( ) == 0u );
        AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::Allocation ) == 5u );

        ::areg_fault_disarm_all( );
        AREG_CHILD_CHECK( values.resize( 4u ) && values.size( ) == 4u && values[ 1 ] == 2 );
        AREG_CHILD_CHECK( values.copy( other ) && values == other );
    }

    //!< Fails one aligned allocation of the setup and the load, then lets the system stop; a thread without a queue cannot be stopped.
    void _setup_with_failed_aligned_allocation( uint32_t index )
    {
        ::alarm( CHILD_ALARM_S );
        areg_fault::FaultScope faults;
        AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::AlignedAllocation, 0, index, 1u ) );
        areg::Application::setup( false, true, false, true, false );
        static_cast<void>( areg::Application::load_model( _sweepModel, true ) );
        ::areg_fault_disarm_all( );
        static_cast<void>( areg::Application::unload_model( _sweepModel ) );
        areg::Application::release( );
    }

    //!< Starts a pool server and checks that every pair of the pool runs and stops with the server.
    void _pool_server_starts_every_pair( )
    {
        constexpr uint32_t pairs{ 2u };
        areg::Application::setup( false, false, false, true, false );
        service_test::TestServer server( service_test::Policy::Accept, pairs );
        server.apply_connection_data( areg::String( "127.0.0.1" ), static_cast<uint16_t>( 21000u + (static_cast<uint32_t>( ::getpid( ) ) % 3000u) ) );

        AREG_CHILD_CHECK( server.connect_service_host( ) && server.wait_started( 1u ) );
        AREG_CHILD_CHECK( server.active_client_pair_count( ) == pairs );

        server.disconnect_service_host( );
        server.wait_to_complete( );
        AREG_CHILD_CHECK( server.active_client_pair_count( ) == 0u );
        areg::Application::release( );
    }
#endif  // defined(AREG_FAULT_SWEEP_TESTS)
}

/**
 * \brief   A pool server starts every pair of its pool and stops them with the server.
 **/
#if defined(AREG_FAULT_SWEEP_TESTS)
TEST( FaultInjectSweepTest, pool_server_starts_and_stops_every_pair )
{
    AREG_EXPECT_IN_CHILD( _pool_server_starts_every_pair( ) );
}
#endif  // defined(AREG_FAULT_SWEEP_TESTS)

#if defined(AREG_FAULT_SWEEP_TESTS)
/**
 * \brief   A fixed array whose allocation fails reports it and keeps its previous contents.
 **/
TEST( FaultInjectSweepTest, fixed_array_that_cannot_allocate_stays_unchanged )
{
    AREG_EXPECT_IN_CHILD( _fixed_array_survives_failed_allocation( ) );
}
#endif  // defined(AREG_FAULT_SWEEP_TESTS)

#if defined(AREG_FAULT_SWEEP_TESTS) && AREG_LOGGING

namespace
{
    uint32_t    gConnectCalls   { 0u };     //!< Calls of the instances connected callback.
    uint32_t    gConnectCount   { 0u };     //!< The instances of the last call of the callback.
    ITEM_ID     gConnectFirst   { 0u };     //!< The cookie of the first instance of the last call.

    void _on_instances_connected( const LogInstance * instances, uint32_t count )
    {
        ++ gConnectCalls;
        gConnectCount = count;
        gConnectFirst = count != 0u ? instances[ 0 ].liCookie : 0u;
    }

    //!< Returns the notification of the collector that two sources are connected.
    areg::MessageEnvelope _connected_sources( ITEM_ID first )
    {
        static constexpr areg::EventHeader header{ areg::message_notify_instances( ) };
        areg::MessageEnvelope message;
        AREG_CHILD_CHECK( message.init_envelope( header, 512u ) != nullptr );
        message << areg::RemoteConnectionState::Connected;
        message << 2u;
        for ( ITEM_ID cookie = first; cookie < first + 2u; ++ cookie )
        {
            areg::ConnectedInstance instance;
            instance.ciSource   = areg::MessageSource::SourceClient;
            instance.ciBitness  = areg::InstanceBitness::Bitness64;
            instance.ciCookie   = cookie;
            instance.ciTimestamp= 1u;
            instance.ciInstance = "sweep_instance";
            instance.ciLocation = "/sweep/location";
            message << instance;
        }

        message.move_to_begin( );
        return message;
    }

    //!< Fails the allocations of a notification of connected sources in turn.
    void _refused_instance_list_drops_only_the_notification( )
    {
        ObserverEvents events{ };
        events.evtInstConnected = &_on_instances_connected;
        areg::logger::LoggerClient::instance( ).set_callbacks( &events );
        areg::logger::ObserverMessageProcessor processor( areg::logger::LoggerClient::instance( ) );

        uint32_t dropped{ 0u };
        bool completed{ false };
        for ( uint32_t skip = 0u; ( skip < REQUEST_COUNT ) && ( completed == false ); ++ skip )
        {
            const ITEM_ID first{ 100u + skip * 10u };
            const areg::MessageEnvelope message{ _connected_sources( first ) };
            gConnectCalls = 0u;
            {
                areg_fault::FaultScope faults;
                AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, skip, 1u ) );
                processor.notify_connected_clients( message );
                completed = ( areg_fault::failed( areg_fault::FaultPoint::Allocation ) == 0u );
            }

            AREG_CHILD_CHECK( gConnectCalls <= 1u );
            if ( gConnectCalls == 1u )
            {
                AREG_CHILD_CHECK( gConnectCount == 2u );
                AREG_CHILD_CHECK( gConnectFirst == first );
            }
            else if ( completed == false )
            {
                ++ dropped;
            }
            else
            {
                AREG_CHILD_CHECK( gConnectCalls == 1u );
            }
        }

        AREG_CHILD_CHECK( dropped != 0u );
        AREG_CHILD_CHECK( completed );
        AREG_CHILD_CHECK( gConnectCalls == 1u && gConnectCount == 2u );
    }
}

/**
 * \brief   The list of connected sources for the callback cannot be allocated: the notification is
 *          dropped without a crash, a notification that follows is delivered whole.
 **/
TEST( FaultInjectSweepTest, instance_list_that_cannot_be_allocated_drops_only_the_notification )
{
    AREG_EXPECT_IN_CHILD( _refused_instance_list_drops_only_the_notification( ); );
}

#endif  // defined(AREG_FAULT_SWEEP_TESTS) && AREG_LOGGING

#if defined(AREG_FAULT_SWEEP_TESTS)

namespace
{
    constexpr char const    _alignedModel[]     { "FaultAlignedHostModel" };
    constexpr char const    _alignedThread[]    { "FaultAlignedHostThread" };
    constexpr char const    _alignedWorker[]    { "FaultAlignedWorker" };

    //!< Signaled when the component that creates the worker with a failing allocation is done.
    areg::SyncEvent         gAlignedDone        { true, false };

    //!< An event that carries a tag.
    struct TagEvent : public areg::Event
    {
        explicit TagEvent( uint32_t tag )
            : areg::Event( areg::EventType::EventCustomExternal, areg::EventPriority::NormalPrio )
        {
            set_event_id( tag );
        }
    };

    //!< A worker consumer of the component below.
    class AlignedConsumer final : public areg::WorkerThreadConsumer
    {
    public:
        AlignedConsumer( )
            : areg::WorkerThreadConsumer( areg::String( _alignedWorker ) )
        { }
    };

    //!< A component that creates a worker whose first aligned allocation fails.
    class AlignedHostComponent : public areg::Component
    {
    public:
        AlignedHostComponent( const areg::ComponentEntry & entry, areg::ComponentThread & owner )
            : areg::Component( entry, owner )
        { }

    protected:
        void startup_component( areg::ComponentThread & comThread ) override
        {
            areg::Component::startup_component( comThread );
            const areg::String name( _alignedWorker );
            const areg::ThreadAddress address( name );
            {
                areg_fault::FaultScope faults;
                AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::AlignedAllocation, 0, 0u, 1u ) );
                AREG_CHILD_CHECK( create_worker_thread( name, mConsumer, comThread ) == nullptr );
                AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::AlignedAllocation ) == 1u );
            }

            AREG_CHILD_CHECK( areg::Thread::find_by_address( address ) == nullptr );
            areg::WorkerThread * const worker{ create_worker_thread( name, mConsumer, comThread ) };
            AREG_CHILD_CHECK( worker != nullptr );
            AREG_CHILD_CHECK( worker->is_ready( ) );
            AREG_CHILD_CHECK( areg::Thread::find_by_address( address ) == worker );
            AREG_CHILD_CHECK( create_worker_thread( name, mConsumer, comThread ) == worker );
            delete_worker_thread( name );
            AREG_CHILD_CHECK( areg::Thread::find_by_address( address ) == nullptr );
            gAlignedDone.set_signaled( );
        }

    private:
        AlignedConsumer mConsumer;
    };

    bool _register_aligned_host_model( )
    {
        static const bool _registered{ _add_single_model( _alignedModel, _alignedThread, "FaultAlignedHostRole", &_create_component<AlignedHostComponent>, 0u, areg::FailurePolicy::Exit ) };
        return _registered;
    }

    //!< A queue whose ring cannot be allocated holds no lanes and can acquire them again.
    void _queue_without_ring_acquires_it_later( )
    {
        areg::EventQueue queue( 32u );
        areg_fault::FaultScope faults;
        AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::AlignedAllocation, 0, 0u, 1u ) );
        AREG_CHILD_CHECK( queue.acquire_lanes( ) == false );
        AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::AlignedAllocation ) == 1u );

        areg::Event event{ TagEvent( 7u ) };
        AREG_CHILD_CHECK( queue.push_event( event ) == false );
        AREG_CHILD_CHECK( event.is_valid( ) );
        AREG_CHILD_CHECK( queue.has_pending( ) == false );
        AREG_CHILD_CHECK( queue.pop_event( ).is_valid( ) == false );

        queue.exit_queue( true );
        AREG_CHILD_CHECK( queue.pop_event( ).is_exit_prio( ) );
        queue.reset_exit( );

        AREG_CHILD_CHECK( queue.acquire_lanes( ) );
        AREG_CHILD_CHECK( queue.push_event( event ) );
        AREG_CHILD_CHECK( queue.pop_event( ).event_id( ) == 7u );
        AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::AlignedAllocation ) == 1u );
    }

    constexpr char const    _guardedModel[]     { "FaultGuardedModel" };
    constexpr char const    _guardedThread[]    { "FaultGuardedThread" };

    //!< Registers once the model of one component thread with a watchdog.
    bool _register_guarded_model( )
    {
        static const bool _registered{ [] {
            const areg::String thread( _guardedThread );
            areg::ComponentThreadEntry entry{ thread };
            entry.mWatchdogTimeout = WORKER_WATCH_MS;
            entry.add_component( areg::ComponentEntry( thread, areg::String( "FaultGuardedRole" ), &_create_sweep, &_delete_sweep ) );
            areg::Model model( _guardedModel );
            model.add_thread( entry );
            return areg::ComponentLoader::add_model_unique( model );
        }() };
        return _registered;
    }

    //!< Fails the allocation skip of the point in the load of a model: the load fails with no thread left, or succeeds, and the next load works.
    StepResult _single_load_step( areg_fault::FaultPoint point, const char * modelName, const char * threadName, uint32_t skip )
    {
        areg::Application::setup( false, true, false, true, true );
        const areg::ThreadAddress address( threadName );
        bool loaded{ false };
        uint32_t failed{ 0u };
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( point, 0, skip, 1u ) );
            loaded = areg::Application::load_model( modelName, true );
            failed = areg_fault::failed( point );
        }

        if ( loaded )
        {
            AREG_CHILD_CHECK( areg::Application::model_state( modelName ) == areg::ModelState::Loaded );
            AREG_CHILD_CHECK( areg::Application::unload_model( modelName ) );
        }
        else
        {
            AREG_CHILD_CHECK( failed != 0u );
            AREG_CHILD_CHECK( areg::Application::model_state( modelName ) == areg::ModelState::Unloaded );
            AREG_CHILD_CHECK( areg::Thread::find_by_address( address ) == nullptr );
        }

        AREG_CHILD_CHECK( areg::Application::load_model( modelName, true ) );
        AREG_CHILD_CHECK( areg::Application::unload_model( modelName ) );
        AREG_CHILD_CHECK( areg::Application::model_state( modelName ) == areg::ModelState::Unloaded );
        areg::Application::release( );
        return ( failed == 0u ? StepResult::Done : ( loaded ? StepResult::Survived : StepResult::Refused ) );
    }
}

/**
 * \brief   A queue whose ring cannot be allocated reports it, holds no lanes (refuses an event
 *          and keeps it, ends its consumer on exit) and acquires the lanes on the next call.
 **/
TEST( FaultInjectSweepTest, event_queue_that_cannot_allocate_its_ring_acquires_it_later )
{
    AREG_EXPECT_IN_CHILD( _queue_without_ring_acquires_it_later( ) );
}

/**
 * \brief   A worker thread object that cannot be allocated is not created and not registered; the
 *          next creation of the same name starts a ready worker, and deleting it frees the name.
 **/
TEST( FaultInjectSweepTest, worker_thread_that_cannot_be_allocated_is_not_created )
{
    ASSERT_TRUE( _register_aligned_host_model( ) );
    AREG_EXPECT_IN_CHILD(
        areg::Application::setup( false, true, false, true, false );
        AREG_CHILD_CHECK( areg::Application::load_model( _alignedModel, true ) );
        AREG_CHILD_CHECK( gAlignedDone.lock( WAIT_MS ) );
        AREG_CHILD_CHECK( areg::Application::unload_model( _alignedModel ) );
        areg::Application::release( );
    );
}

/**
 * \brief   Each nothrow allocation of the load of a model fails in turn: a failed load leaves the
 *          model unloaded and no thread of it running, and the next load succeeds.
 **/
TEST( FaultInjectSweepTest, every_failed_allocation_of_a_single_thread_load_leaves_nothing_running )
{
    ASSERT_TRUE( _register_model( ) );
    areg_sweep::sweep_in_children( ATTEMPT_COUNT, StepResult::Refused, { areg_sweep::FATAL_MUTEX, areg_sweep::FATAL_SYNC_EVENT }, [] ( uint32_t skip ) { return _single_load_step( areg_fault::FaultPoint::Allocation, _sweepModel, _sweepThread, skip ); } );
}

/**
 * \brief   Each aligned allocation of the load of a model fails in turn, with the same outcome.
 **/
TEST( FaultInjectSweepTest, every_failed_aligned_allocation_of_a_single_thread_load_leaves_nothing_running )
{
    ASSERT_TRUE( _register_model( ) );
    areg_sweep::sweep_in_children( ATTEMPT_COUNT, StepResult::Refused, { areg_sweep::FATAL_MUTEX, areg_sweep::FATAL_SYNC_EVENT }, [] ( uint32_t skip ) { return _single_load_step( areg_fault::FaultPoint::AlignedAllocation, _sweepModel, _sweepThread, skip ); } );
}

/**
 * \brief   The same sweep for a model whose thread has a watchdog: the watchdog that cannot be built
 *          fails the load, and nothing of the thread stays running.
 **/
TEST( FaultInjectSweepTest, every_failed_allocation_of_a_guarded_thread_load_leaves_nothing_running )
{
    ASSERT_TRUE( _register_guarded_model( ) );
    areg_sweep::sweep_in_children( ATTEMPT_COUNT, StepResult::Refused, { areg_sweep::FATAL_MUTEX, areg_sweep::FATAL_SYNC_EVENT }, [] ( uint32_t skip ) { return _single_load_step( areg_fault::FaultPoint::Allocation, _guardedModel, _guardedThread, skip ); } );
}

TEST( FaultInjectSweepTest, every_failed_aligned_allocation_of_a_guarded_thread_load_leaves_nothing_running )
{
    ASSERT_TRUE( _register_guarded_model( ) );
    areg_sweep::sweep_in_children( ATTEMPT_COUNT, StepResult::Refused, { areg_sweep::FATAL_MUTEX, areg_sweep::FATAL_SYNC_EVENT }, [] ( uint32_t skip ) { return _single_load_step( areg_fault::FaultPoint::AlignedAllocation, _guardedModel, _guardedThread, skip ); } );
}

/**
 * \brief   A dispatcher whose ring cannot be allocated must not run without a queue: after any
 *          one failed aligned allocation the system must stop and the child must exit with 0.
 *          Reproduces the defect: such a thread reported started, and its stop never arrived.
 **/
TEST( FaultInjectSweepTest, bug_902_setup_with_a_failed_ring_allocation_must_stop )
{
    ASSERT_TRUE( _register_model( ) );
    for ( uint32_t index = 0u; index < REQUEST_COUNT; ++ index )
    {
        SCOPED_TRACE( "failed aligned allocation " + std::to_string( index ) );
        ::testing::GTEST_FLAG( death_test_style ) = "threadsafe";
        EXPECT_EXIT( {
            _setup_with_failed_aligned_allocation( index );
            ::areg_child::pass( );
        }, _controlled_exit, "" );
    }
}

namespace
{
    //!< The service, role and thread names of the addresses; longer than one block of the stream.
    constexpr char const    _dataService[]  { "FaultDataServiceNameThatIsLongerThanTheFirstBlockOfTheStream" };
    constexpr char const    _dataRole[]     { "FaultDataRoleNameThatIsLongerThanTheFirstBlockOfTheStream" };
    constexpr char const    _dataThread[]   { "FaultDataThreadNameThatIsLongerThanTheFirstBlockOfTheStream" };

    //!< Returns the bytes of the event data; empty if the data is not valid.
    std::vector<uint8_t> _data_bytes( const areg::ServiceManagerEventData & data )
    {
        std::vector<uint8_t> bytes;
        if ( data.is_valid( ) )
        {
            const areg::InStream & stream{ data.read_stream( ) };
            stream.reset( );
            uint8_t part[ 64 ];
            for ( uint32_t got = stream.read( part, sizeof( part ) ); got != 0u; got = stream.read( part, sizeof( part ) ) )
            {
                bytes.insert( bytes.end( ), part, part + got );
            }

            stream.reset( );
        }

        return bytes;
    }

    //!< Fails each allocation of the factory in turn: its data is either not valid or holds every field.
    template<typename Factory>
    void _event_data_complete_or_invalid( Factory factory )
    {
        const std::vector<uint8_t> expected{ _data_bytes( factory( ) ) };
        AREG_CHILD_CHECK( expected.empty( ) == false );
        areg_fault::FaultScope faults;
        uint32_t refused{ 0u };
        bool finished{ false };
        for ( uint32_t skip = 0u; ( skip < REQUEST_COUNT ) && ( finished == false ); ++ skip )
        {
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, skip, 1u ) );
            const areg::ServiceManagerEventData data{ factory( ) };
            const uint32_t failed{ areg_fault::failed( areg_fault::FaultPoint::Allocation ) };
            ::areg_fault_disarm_all( );
            finished = ( failed == 0u );
            if ( data.is_valid( ) == false )
                ++ refused;
            else
                AREG_CHILD_CHECK( _data_bytes( data ) == expected );
        }

        AREG_CHILD_CHECK( finished );
        AREG_CHILD_CHECK( refused != 0u );
    }

    //!< Sweeps the factories of the service manager data that write more than one field.
    void _service_manager_data_complete_or_invalid( )
    {
        const areg::ServiceItem service( areg::String( _dataService ), areg::Version( 1u, 2u, 3u ), areg::ServiceType::Public );
        areg::StubAddress stub( service, areg::String( _dataRole ), areg::String( _dataThread ) );
        stub.set_cookie( areg::COOKIE_REMOTE_SERVICE + 920u );
        areg::ProxyAddress proxy( service, areg::String( _dataRole ), areg::String( _dataThread ) );
        proxy.set_cookie( areg::COOKIE_REMOTE_SERVICE + 921u );
        const areg::Channel channel( 0x9201u, 0x9202u, 0x9203u );
        constexpr areg::DisconnectReason reason{ areg::DisconnectReason::ProviderDisconnected };

        _event_data_complete_or_invalid( [&stub]( ) { return areg::ServiceManagerEventData::register_stub( stub ); } );
        _event_data_complete_or_invalid( [&stub]( ) { return areg::ServiceManagerEventData::unregister_stub( stub, reason ); } );
        _event_data_complete_or_invalid( [&proxy]( ) { return areg::ServiceManagerEventData::register_proxy( proxy ); } );
        _event_data_complete_or_invalid( [&proxy]( ) { return areg::ServiceManagerEventData::unregister_proxy( proxy, reason ); } );
        _event_data_complete_or_invalid( [&channel]( ) { return areg::ServiceManagerEventData::register_connection( channel ); } );
        _event_data_complete_or_invalid( [&channel]( ) { return areg::ServiceManagerEventData::unregister_connection( channel ); } );
        _event_data_complete_or_invalid( [&channel]( ) { return areg::ServiceManagerEventData::lost_connection( channel ); } );
        _event_data_complete_or_invalid( []( ) { return areg::ServiceManagerEventData::start_connection( areg::RemoteServiceKind::Router, 1u ); } );
        _event_data_complete_or_invalid( []( ) { return areg::ServiceManagerEventData::model_request( true, 7u, 9u ); } );
        _event_data_complete_or_invalid( []( ) { return areg::ServiceManagerEventData::watchdog_expired( 11u, true ); } );
    }
}

/**
 * \brief   Reproduces the defect: a nothrow allocation that failed after the first fields of an
 *          address were written was not noticed, and the half written data was posted as valid.
 *          Expected: the data of each factory is either not valid or holds every field.
 **/
TEST( FaultInjectSweepTest, bug_920_service_manager_data_whose_allocation_fails_is_complete_or_not_valid )
{
    AREG_EXPECT_IN_CHILD( _service_manager_data_complete_or_invalid( ) );
}

#if defined(AREG_FAULT_HELLO)

#include "examples/02_minimalipc/services/HelloServiceConsumerBase.hpp"
#include "examples/02_minimalipc/services/HelloServiceProviderBase.hpp"

namespace
{
    constexpr char const    _serviceModel[]     { "FaultServiceModel" };
    constexpr char const    _serviceThread[]    { "FaultServiceThread" };
    constexpr char const    _serviceRole[]      { "FaultHelloRole" };
    //!< The most allocations of one lifecycle with services that are failed in turn.
    constexpr uint32_t      SERVICE_ATTEMPTS    { 2'000u };

    //!< Signaled when the consumer got a response.
    areg::SyncEvent         gResponse           { true, false };

    //!< A local provider of the hello service; it answers every request.
    class SweepProvider final : public    areg::Component
                              , protected HelloServiceProviderBase
    {
    public:
        SweepProvider( const areg::ComponentEntry & entry, areg::ComponentThread & owner )
            : areg::Component           ( entry, owner )
            , HelloServiceProviderBase  ( static_cast<areg::Component &>(*this) )
        { }

    protected:
        void request_hello_service( ) override
        {
            response_hello_service( );
        }
    };

    //!< A consumer of the local provider; it sends a request when connected and signals the response.
    class SweepConsumer final : public    areg::Component
                              , protected HelloServiceConsumerBase
    {
    public:
        SweepConsumer( const areg::ComponentEntry & entry, areg::ComponentThread & owner )
            : areg::Component           ( entry, owner )
            , HelloServiceConsumerBase  ( entry.mDependencyServices[0].mRoleName, static_cast<areg::Component &>(*this) )
        { }

    protected:
        bool service_connected( areg::ServiceConnectionState status, areg::ProxyBase & proxy ) override
        {
            const bool result{ HelloServiceConsumerBase::service_connected( status, proxy ) };
            if ( areg::is_service_connected( status ) )
                request_hello_service( );

            return result;
        }

        void response_hello_service( ) override
        {
            gResponse.set_signaled( );
        }
    };

    //!< Registers once the model of one thread with a provider and its consumer.
    bool _register_service_model( )
    {
        static const bool _registered{ [] {
            const areg::String thread( _serviceThread );
            areg::ComponentThreadEntry entry{ thread };
            areg::ComponentEntry provider( thread, areg::String( _serviceRole ), &_create_component<SweepProvider>, &_delete_sweep );
            provider.add_supported_service( areg::ServiceEntry( areg::String( HelloService::ServiceName ), HelloService::InterfaceVersion ) );
            areg::ComponentEntry consumer( thread, areg::String( "FaultHelloConsumer" ), &_create_component<SweepConsumer>, &_delete_sweep );
            consumer.add_dependency_service( areg::DependencyEntry( areg::String( _serviceRole ) ) );
            entry.add_component( provider );
            entry.add_component( consumer );
            areg::Model model( _serviceModel );
            model.add_thread( entry );
            return areg::ComponentLoader::add_model_unique( model );
        }() };
        return _registered;
    }

    //!< Loads the model, waits until the consumer got a response from the provider, and unloads it.
    bool _service_round( )
    {
        gResponse.reset( );
        const bool loaded{ areg::Application::load_model( _serviceModel, true ) };
        const bool served{ loaded && gResponse.lock( WAIT_MS ) };
        return areg::Application::unload_model( _serviceModel ) && served
            && ( areg::Application::model_state( _serviceModel ) == areg::ModelState::Unloaded );
    }

    //!< Fails the allocation skip of the point in a load and unload of the model: a failed load leaves no thread, and the next round is served.
    StepResult _service_lifecycle_step( areg_fault::FaultPoint point, uint32_t skip )
    {
        areg::Application::setup( false, true, false, true, false );
        const areg::ThreadAddress address( _serviceThread );
        bool loaded{ false };
        bool unloaded{ false };
        uint32_t failed{ 0u };
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( point, 0, skip, 1u ) );
            loaded = areg::Application::load_model( _serviceModel, true );
            unloaded = areg::Application::unload_model( _serviceModel );
            failed = areg_fault::failed( point );
        }

        if ( unloaded == false )
        {
            // An unload request that cannot be built changes nothing.
            AREG_CHILD_CHECK( areg::Application::model_state( _serviceModel ) == areg::ModelState::Loaded );
            AREG_CHILD_CHECK( areg::Application::unload_model( _serviceModel ) );
        }

        AREG_CHILD_CHECK( areg::Application::model_state( _serviceModel ) == areg::ModelState::Unloaded );
        AREG_CHILD_CHECK( areg::Thread::find_by_address( address ) == nullptr );
        AREG_CHILD_CHECK( _service_round( ) );
        areg::Application::release( );
        return ( failed == 0u ? StepResult::Done : ( loaded ? StepResult::Survived : StepResult::Refused ) );
    }
}

/**
 * \brief   Reproduces the defects: each nothrow allocation of the load and unload of a model with
 *          a local provider and its consumer fails in turn (component thread, components, stub,
 *          proxy, the records and the events of the service manager), one per child. A proxy
 *          without its state tables was used, and a service manager request without its data
 *          registered an empty address. Expected: a failed load leaves no thread, and the next
 *          load is served; a proxy without memory ends the process with its out of memory fatal error.
 **/
TEST( FaultInjectSweepTest, bug_917_every_failed_allocation_of_a_service_model_lifecycle_leaves_the_next_round_served )
{
    ASSERT_TRUE( _register_service_model( ) );
    areg_sweep::sweep_in_children( SERVICE_ATTEMPTS, StepResult::Refused, { areg_sweep::FATAL_MUTEX, areg_sweep::FATAL_SYNC_EVENT, areg_sweep::FATAL_CONNECTION_NOTICE, areg_sweep::FATAL_SERVICE_CONSUMER }, [] ( uint32_t skip ) { return _service_lifecycle_step( areg_fault::FaultPoint::Allocation, skip ); } );
}

namespace
{
    //!< Fails the allocation skip of the point in the unload of a served model: the registry holds no stale entry, and the next round is served.
    StepResult _service_unload_step( areg_fault::FaultPoint point, uint32_t skip )
    {
        areg::Application::setup( false, true, false, true, false );
        const areg::ThreadAddress address( _serviceThread );
        gResponse.reset( );
        AREG_CHILD_CHECK( areg::Application::load_model( _serviceModel, true ) );
        AREG_CHILD_CHECK( gResponse.lock( WAIT_MS ) );

        bool unloaded{ false };
        uint32_t failed{ 0u };
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( point, 0, skip, 1u ) );
            unloaded = areg::Application::unload_model( _serviceModel );
            failed = areg_fault::failed( point );
        }

        if ( unloaded == false )
            AREG_CHILD_CHECK( areg::Application::unload_model( _serviceModel ) );

        AREG_CHILD_CHECK( areg::Application::model_state( _serviceModel ) == areg::ModelState::Unloaded );
        AREG_CHILD_CHECK( areg::Thread::find_by_address( address ) == nullptr );
        AREG_CHILD_CHECK( _service_round( ) );
        areg::Application::release( );
        return ( failed == 0u ? StepResult::Done : StepResult::Survived );
    }
}

/**
 * \brief   Each nothrow allocation of the unload of a served model with a local provider and its
 *          consumer fails in turn: the model is unloaded, and the next load connects and serves
 *          the consumer.
 **/
TEST( FaultInjectSweepTest, every_failed_allocation_of_a_served_model_unload_leaves_the_next_round_served )
{
    ASSERT_TRUE( _register_service_model( ) );
    areg_sweep::sweep_in_children( SERVICE_ATTEMPTS, StepResult::Survived, { areg_sweep::FATAL_MUTEX, areg_sweep::FATAL_SYNC_EVENT, areg_sweep::FATAL_CONNECTION_NOTICE }, [] ( uint32_t skip ) { return _service_unload_step( areg_fault::FaultPoint::Allocation, skip ); } );
}

TEST( FaultInjectSweepTest, every_failed_aligned_allocation_of_a_service_model_lifecycle_leaves_the_next_round_served )
{
    ASSERT_TRUE( _register_service_model( ) );
    areg_sweep::sweep_in_children( SERVICE_ATTEMPTS, StepResult::Refused, { areg_sweep::FATAL_MUTEX, areg_sweep::FATAL_SYNC_EVENT, areg_sweep::FATAL_CONNECTION_NOTICE }, [] ( uint32_t skip ) { return _service_lifecycle_step( areg_fault::FaultPoint::AlignedAllocation, skip ); } );
}

#endif  // defined(AREG_FAULT_HELLO)

namespace
{
    //!< Returns true if the system thread of the given name is registered and running.
    bool _system_thread_runs( const char * name )
    {
        const areg::Thread * thread{ areg::Thread::find_by_address( areg::ThreadAddress( name ) ) };
        return (thread != nullptr) && thread->is_running( );
    }

    //!< Fails the first timer thread in setup, then one ring allocation from ringSkip on, for each ringSkip in turn.
    void _setup_with_timer_failing_twice( )
    {
        bool timerFailedOnRetry{ false };
        for ( uint32_t ringSkip = 0u; ringSkip < 4u; ++ ringSkip )
        {
            {
                areg_fault::FaultScope faults;
                AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::ThreadCreate, EAGAIN, 0u, 1u ) );
                AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::AlignedAllocation, 0, ringSkip, 1u ) );
                areg::Application::setup( false, true, false, true, false );
                AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::ThreadCreate ) == 1u );
            }

            const bool timerRuns{ _system_thread_runs( "_AREG_TIMER_THREAD_NAME_" ) };
            const bool managerRuns{ _system_thread_runs( "_AREG_SERVICE_MANAGER_THREAD_" ) };
            AREG_CHILD_CHECK( areg::Application::system_state( ) == areg::AppState::Failure );
            AREG_CHILD_CHECK( areg::Application::is_servicing_ready( ) == false );
            timerFailedOnRetry = timerFailedOnRetry || (managerRuns && (timerRuns == false));

            areg::Application::release( );
            AREG_CHILD_CHECK( areg::Application::system_state( ) == areg::AppState::Stopped );
        }

        AREG_CHILD_CHECK( timerFailedOnRetry );
    }
}

/**
 * \brief   A timer manager that cannot start in setup leaves the session in Failure, also when the
 *          Service Manager starts and its own start of the timer fails again; release ends the
 *          session.
 **/
TEST( FaultInjectSweepTest, setup_reports_failure_when_the_timer_cannot_start_for_the_service_manager )
{
    AREG_EXPECT_IN_CHILD( _setup_with_timer_failing_twice( ) );
}

#endif  // defined(AREG_FAULT_SWEEP_TESTS)

#if defined(AREG_FAULT_SWEEP_TESTS)

namespace
{
    int32_t gClosedValue    { -1 }; //!< The value the closer of the counted handle got last.
    uint32_t gClosedCount   { 0u }; //!< Calls of the closer of the counted handle.

    void _count_close( int32_t value ) noexcept
    {
        gClosedValue = value;
        ++ gClosedCount;
    }

    using CountedHandle = areg::SharedPrimitive<int32_t, -1, _count_close>;

    //!< Wraps a value while the control block cannot be allocated: the value is closed once and the object is empty.
    void _handle_without_control_block_is_closed( )
    {
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, 0u, 1u ) );
            const CountedHandle handle( 42 );
            areg_fault::keep_allocation( handle );
            AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::Allocation ) == 1u );
            AREG_CHILD_CHECK( handle.has_value( ) == false );
            AREG_CHILD_CHECK( handle.value( ) == -1 );
            AREG_CHILD_CHECK( handle.use_count( ) == 0 );
            AREG_CHILD_CHECK( ( gClosedCount == 1u ) && ( gClosedValue == 42 ) );
        }

        AREG_CHILD_CHECK( gClosedCount == 1u );

        const int fd{ ::socket( AF_INET, SOCK_STREAM, 0 ) };
        AREG_CHILD_CHECK( fd >= 0 );
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, 0u, 1u ) );
            const areg::Socket::SocketHandle handle( static_cast<SOCKETHANDLE>( fd ) );
            areg_fault::keep_allocation( handle );
            AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::Allocation ) == 1u );
            AREG_CHILD_CHECK( handle.has_value( ) == false );
            errno = 0;
            AREG_CHILD_CHECK( ( ::fcntl( fd, F_GETFD ) == -1 ) && ( errno == EBADF ) );
        }

        {
            const CountedHandle handle( 7 );
            const CountedHandle copy( handle );
            AREG_CHILD_CHECK( handle.has_value( ) && ( copy.value( ) == 7 ) && ( handle.use_count( ) == 2 ) );
            AREG_CHILD_CHECK( gClosedCount == 1u );
        }

        AREG_CHILD_CHECK( ( gClosedCount == 2u ) && ( gClosedValue == 7 ) );
    }

    //!< A buffer type with a value set by its constructor.
    struct ProbeBuffer
    {
        uint32_t    value{ 7u };    //!< The value the constructor sets.
    };

    //!< Allocates a buffer while no memory is left, then with memory.
    void _buffer_allocator_without_memory_returns_null( )
    {
        areg::BufferAllocator<ProbeBuffer> allocate;
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, 0u, 1u ) );
            ProbeBuffer * const refused{ allocate( 64u ) };
            areg_fault::keep_allocation( refused );
            AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::Allocation ) == 1u );
            AREG_CHILD_CHECK( refused == nullptr );
        }

        ProbeBuffer * const buffer{ allocate( 64u ) };
        AREG_CHILD_CHECK( ( buffer != nullptr ) && ( buffer->value == 7u ) );
        areg::BufferDeleter<ProbeBuffer>( )( buffer );
    }
}

/**
 * \brief   A shared primitive whose control block cannot be allocated closes the value it was
 *          given, once, and stays empty; the socket handle closes its descriptor.
 **/
TEST( FaultInjectSweepTest, shared_primitive_without_its_control_block_closes_the_value_and_is_empty )
{
    AREG_EXPECT_IN_CHILD( _handle_without_control_block_is_closed( ) );
}

/**
 * \brief   The buffer allocator returns null when no memory is left, and a constructed buffer otherwise.
 **/
TEST( FaultInjectSweepTest, buffer_allocator_without_memory_returns_null )
{
    AREG_EXPECT_IN_CHILD( _buffer_allocator_without_memory_returns_null( ) );
}

#endif  // defined(AREG_FAULT_SWEEP_TESTS)

#if defined(AREG_FAULT_SWEEP_TESTS) && AREG_LOGGING

namespace
{
    //!< Returns the text the layouts write for the entry.
    std::string _render_layouts( const areg::LayoutManager & layouts, const areg::LogEntry & entry )
    {
        areg::SharedBuffer buffer;
        layouts.log_message( entry, buffer );
        return buffer.size_used( ) == 0u ? std::string( ) : std::string( reinterpret_cast<const char *>( buffer.buffer( ) ), buffer.size_used( ) );
    }

    //!< Fails each allocation of the layout objects in turn: no layout is created, and all are with memory.
    void _layouts_without_memory_are_not_created( )
    {
        constexpr char format[]{ "a=%a e=%e m=%m p=%p s=%s t=%t x=%x y=%y z=%z 100%% d%d tail%n" };

        ::alarm( CHILD_ALARM_S );
        areg::LogEntry entry;
        entry.logDataType   = areg::LogDataType::Remote;
        entry.logCookie     = 42u;
        entry.logModuleId   = 0xABCDEFu;
        entry.logThreadId   = 123u;
        entry.logScopeId    = 456u;
        entry.logMessagePrio= areg::LogPriority::PrioWarning;
        entry.logModuleLen  = static_cast<uint32_t>( areg::copy_string( entry.logModule, areg::LOG_NAME_SIZE, "module" ) );
        entry.logThreadLen  = static_cast<uint32_t>( areg::copy_string( entry.logThread, areg::LOG_NAME_SIZE, "worker" ) );
        entry.logMessageLen = static_cast<uint32_t>( areg::copy_string( entry.logMessage, areg::LOG_NAME_SIZE, "payload" ) );

        areg::LayoutManager reference;
        uint32_t count{ 0u };
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, 0xFFFF'FFFFu, 1u ) );
            AREG_CHILD_CHECK( reference.create_layouts( format ) );
            count = areg_fault::calls( areg_fault::FaultPoint::Allocation );
        }

        // 10 specifiers and the text before each; the second exclusive specifier creates none.
        AREG_CHILD_CHECK( count >= 20u );
        const std::string expected{ _render_layouts( reference, entry ) };
        AREG_CHILD_CHECK( expected.find( "m=payload" ) != std::string::npos );

        areg::LayoutManager layouts;
        for ( uint32_t skip = 0u; skip < count; ++ skip )
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, skip, 1u ) );
            const bool created{ layouts.create_layouts( format ) };
            AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::Allocation ) == 1u );
            AREG_CHILD_CHECK( created == false );
            AREG_CHILD_CHECK( layouts.is_valid( ) == false );
            AREG_CHILD_CHECK( _render_layouts( layouts, entry ).empty( ) );
        }

        AREG_CHILD_CHECK( layouts.create_layouts( areg::String( format ) ) );
        AREG_CHILD_CHECK( layouts.is_valid( ) );
        AREG_CHILD_CHECK( _render_layouts( layouts, entry ) == expected );
    }
}

/**
 * \brief   A layout format whose layout object cannot be allocated creates no layout at all and
 *          returns, for each allocation in turn; the same manager creates all of them with memory.
 **/
TEST( FaultInjectSweepTest, layouts_whose_object_cannot_be_allocated_are_not_created )
{
    AREG_EXPECT_IN_CHILD( _layouts_without_memory_are_not_created( ) );
}

/**
 * \brief   A long layout format that cannot be copied for parsing creates no layout, and the
 *          same manager creates the layouts of that format with memory.
 **/
TEST( FaultInjectSweepTest, long_layout_format_without_memory_for_its_copy_creates_no_layout )
{
    AREG_EXPECT_IN_CHILD(
        ::alarm( CHILD_ALARM_S );
        const std::string format{ std::string( 600u, 'x' ) + "%m%n" };
        areg::LayoutManager layouts;
        AREG_CHILD_CHECK( layouts.create_layouts( format.c_str( ) ) );

        bool created{ true };
        uint32_t failed{ 0u };
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, 0u, 1u ) );
            created = layouts.create_layouts( format.c_str( ) );
            failed = areg_fault::failed( areg_fault::FaultPoint::Allocation );
        }

        AREG_CHILD_CHECK( failed == 1u );
        AREG_CHILD_CHECK( created == false );
        AREG_CHILD_CHECK( layouts.is_valid( ) == false );
        AREG_CHILD_CHECK( layouts.create_layouts( format.c_str( ) ) );
        AREG_CHILD_CHECK( layouts.is_valid( ) );
    );
}

#endif  // defined(AREG_FAULT_SWEEP_TESTS) && AREG_LOGGING

#if defined(AREG_FAULT_SWEEP_TESTS)

#include "units/TestMessageTable.hpp"
#include "areg/component/DispatcherThread.hpp"
#include "areg/component/NotificationEvent.hpp"
#include "areg/component/ProxyBase.hpp"
#include "areg/component/ProxyListener.hpp"
#include "areg/component/RequestEvents.hpp"
#include "areg/component/ResponseEvents.hpp"

#include <chrono>
#include <functional>
#include <future>
#include <memory>

namespace
{
    constexpr char const    _proxyRole[]        { "FaultSnapshotProvider" };
    //!< More clients than a snapshot holds without a heap allocation.
    constexpr uint32_t      SNAPSHOT_CLIENTS    { 9u };
    constexpr SequenceNumber  WAITING_SEQUENCE{ 5u };

    constexpr uint32_t      _proxyRequests[]    { areg::crc32_calculate( "fault_request" ) };
    constexpr uint32_t      _proxyResponses[]   { areg::crc32_calculate( "fault_response" ) };
    constexpr uint16_t      _proxyResponseMap[] { 0u };
    constexpr uint32_t      _proxyParamCounts[] { 0u };

    const areg_test::TestMessageTable   _proxyRequestTable  { _proxyRequests, 1u };
    const areg_test::TestMessageTable   _proxyResponseTable { _proxyResponses, 1u };

    const areg::InterfaceData _proxyInterface
    {
        areg_test::make_interface( "FaultSnapshotService", areg::Version( 1, 0, 0 ), areg::ServiceType::Local
                                 , _proxyRequestTable.table( ), _proxyResponseTable.table( ), areg::MessageTable{ }, areg::MessageTable{ }
                                 , _proxyResponseMap, _proxyParamCounts )
    };

    //!< A client that counts its connection callbacks and notifications.
    class SnapshotClient final : public areg::ProxyListener
    {
    public:
        SnapshotClient( ) = default;

        bool service_connected( areg::ServiceConnectionState status, areg::ProxyBase & ) override
        {
            mConnected += areg::is_service_connected( status ) ? 1u : 0u;
            mDisconnected += areg::is_service_connected( status ) ? 0u : 1u;
            return true;
        }

        void process_notification_event( areg::NotificationEvent & ) override
        {
        }

        void process_notification( areg::CallType, uint32_t, areg::ResultType, SequenceNumber ) override
        {
            ++ mNotified;
        }

        uint32_t    mConnected      { 0u };
        uint32_t    mDisconnected   { 0u };
        uint32_t    mNotified       { 0u };
    };

    //!< A proxy of the test interface whose protected calls the test makes.
    class SnapshotProxy final : public areg::ProxyBase
    {
    public:
        SnapshotProxy( const areg::String & role, areg::DispatcherThread * owner )
            : areg::ProxyBase( role, _proxyInterface, owner )
        {
        }

        using areg::ProxyBase::add_listener;
        using areg::ProxyBase::notify_listeners;
        using areg::ProxyBase::process_available_event;
        using areg::ProxyBase::service_connection_updated;

        static areg::ProxyBase * create( const areg::String & role, areg::DispatcherThread * owner )
        {
            return new SnapshotProxy( role, owner );
        }

    protected:
        void process_response_event( areg::ServiceResponseEvent & ) override
        {
        }

        void process_custom_event( areg::Event & ) override
        {
        }

        ServiceAvailableEvent create_service_available( areg::NotificationConsumer & consumer ) override
        {
            return ServiceAvailableEvent( consumer );
        }

        areg::NotificationEvent create_client_notification( const areg::NotificationEventData & data ) const override
        {
            return areg::NotificationEvent( data );
        }

        areg::ServiceRequestEvent create_request( const areg::SharedBuffer & data, uint32_t request ) override
        {
            return areg::LocalRequestEvent( data, proxy_address( ), stub_address( ), request );
        }

        areg::ServiceRequestEvent create_request( uint32_t request, uint32_t reserve ) override
        {
            return areg::LocalRequestEvent( proxy_address( ), stub_address( ), request, reserve );
        }

        areg::ServiceRequestEvent create_notification_request( uint32_t, areg::RequestType, areg::CallType ) override
        {
            return areg::ServiceRequestEvent( areg::MessageEnvelope{ } );
        }

        areg::ServiceResponseEvent create_request_failed( const areg::ProxyAddress & target, uint32_t message, areg::CallType kind
                                                        , areg::ResultType reason, const SequenceNumber & sequence ) const override
        {
            return areg::LocalResponseEvent( target, reason, message, kind, sequence );
        }
    };

    //!< A dispatcher thread that runs one action and reports when it is done.
    class SnapshotThread final : public areg::DispatcherThread
    {
    public:
        explicit SnapshotThread( std::function<void( areg::DispatcherThread & )> action )
            : areg::DispatcherThread( areg::String( "FaultSnapshotThread" ), areg::DEFAULT_STACK_SIZE, areg::QUEUE_MIN_RING_CAPACITY, areg::Bool::True, 0 )
            , mAction( std::move( action ) )
        {
        }

        std::future<void> completion( )
        {
            return mDone.get_future( );
        }

    protected:
        bool post_event( areg::Event & event ) override
        {
            return areg::EventDispatcher::post_event( event );
        }

        void on_run( ) override
        {
            mAction( *this );
            mDone.set_value( );
        }

    private:
        std::function<void( areg::DispatcherThread & )> mAction;
        std::promise<void> mDone;
    };

    //!< Counts the clients whose counter selected by the member is not zero.
    uint32_t _count_clients( const SnapshotClient ( &clients )[SNAPSHOT_CLIENTS], uint32_t SnapshotClient::* counter )
    {
        uint32_t result{ 0u };
        for ( const SnapshotClient & client : clients )
        {
            result += ( client.*counter != 0u ) ? 1u : 0u;
        }

        return result;
    }

    //!< Fails the snapshot allocation of each notification loop of a proxy with many clients.
    void _proxy_snapshots_without_memory( areg::DispatcherThread & owner )
    {
        SnapshotClient clients[SNAPSHOT_CLIENTS];
        std::shared_ptr<areg::ProxyBase> shared{ areg::ProxyBase::acquire_proxy( areg::String( _proxyRole ), _proxyInterface, clients[0], &SnapshotProxy::create, owner ) };
        AREG_CHILD_CHECK( shared != nullptr );
        SnapshotProxy & proxy{ static_cast<SnapshotProxy &>( *shared ) };
        for ( uint32_t i = 1u; i < SNAPSHOT_CLIENTS; ++ i )
        {
            AREG_CHILD_CHECK( areg::ProxyBase::acquire_proxy( areg::String( _proxyRole ), _proxyInterface, clients[i], &SnapshotProxy::create, owner ) == shared );
        }

        const areg::StubAddress server( _proxyInterface, areg::String( _proxyRole ), owner.name( ) );
        const areg::Channel channel( static_cast<uint32_t>( owner.address( ) ), server.source( ), areg::COOKIE_LOCAL );
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, 0u, 1u ) );
            proxy.service_connection_updated( server, channel, areg::ServiceConnectionState::Connected );
            AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::Allocation ) == 1u );
        }

        AREG_CHILD_CHECK( proxy.is_connected( ) );
        const uint32_t connected{ _count_clients( clients, &SnapshotClient::mConnected ) };
        AREG_CHILD_CHECK( ( connected != 0u ) && ( connected < SNAPSHOT_CLIENTS ) );
        for ( SnapshotClient & client : clients )
        {
            proxy.process_available_event( client );
            AREG_CHILD_CHECK( client.mConnected == 1u );
        }

        for ( SnapshotClient & client : clients )
        {
            AREG_CHILD_CHECK( proxy.add_listener( areg::CallType::Response, 0u, areg::SEQUENCE_NUMBER_NOTIFY, &client, true ) );
        }

        AREG_CHILD_CHECK( proxy.add_listener( areg::CallType::Response, 0u, WAITING_SEQUENCE, &clients[0], false, _proxyRequests[0] ) );
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, 0u, 1u ) );
            proxy.notify_listeners( areg::CallType::Response, 0u, areg::ResultType::RequestOK, WAITING_SEQUENCE );
            AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::Allocation ) == 1u );
        }

        AREG_CHILD_CHECK( _count_clients( clients, &SnapshotClient::mNotified ) == 0u );
        proxy.notify_listeners( areg::CallType::Response, 0u, areg::ResultType::RequestOK, WAITING_SEQUENCE );
        for ( const SnapshotClient & client : clients )
        {
            AREG_CHILD_CHECK( client.mNotified == 1u );
        }

        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, 0u, 1u ) );
            proxy.stop_proxy( );
            AREG_CHILD_CHECK( areg_fault::failed( areg_fault::FaultPoint::Allocation ) == 1u );
        }

        const uint32_t disconnected{ _count_clients( clients, &SnapshotClient::mDisconnected ) };
        AREG_CHILD_CHECK( ( disconnected != 0u ) && ( disconnected < SNAPSHOT_CLIENTS ) );
        AREG_CHILD_CHECK( proxy.is_connected( ) == false );
        for ( SnapshotClient & client : clients )
        {
            shared->free_proxy( client );
        }
    }

    //!< Runs the snapshot scenario on a dispatcher thread of its own.
    void _proxy_snapshots_on_thread( )
    {
        SnapshotThread thread( &_proxy_snapshots_without_memory );
        std::future<void> done{ thread.completion( ) };
        AREG_CHILD_CHECK( thread.start( areg::WAIT_INFINITE ) );
        AREG_CHILD_CHECK( done.wait_for( std::chrono::seconds( 30 ) ) == std::future_status::ready );
        AREG_CHILD_CHECK( thread.shutdown( areg::WAIT_INFINITE ) == areg::Thread::ThreadCompletion::Completed );
    }
}

/**
 * \brief   A proxy without memory for the snapshot of its clients notifies the first ones of a
 *          connection change, and drops a notification and its waiting caller.
 **/
TEST( FaultInjectSweepTest, proxy_without_memory_for_a_snapshot_notifies_the_first_clients_or_drops_the_notification )
{
    AREG_EXPECT_IN_CHILD( _proxy_snapshots_on_thread( ) );
}

#endif  // defined(AREG_FAULT_SWEEP_TESTS)

#if defined(AREG_FAULT_SWEEP_TESTS)

namespace
{
    constexpr char const    _timerModel[]   { "FaultTimerModel" };
    constexpr char const    _timerThread[]  { "FaultTimerThread" };
    constexpr char const    _timerFatal[]   { "out of memory: a timer expiry event cannot be created, check the application for a memory leak or the free RAM of the machine" };

    //!< Set when the timer of the component expired.
    areg::SyncEvent                         gTimerFired     { true, false };
    //!< The thread of the timer component, set when it starts.
    std::atomic<areg::DispatcherThread *>   gTimerThread    { nullptr };

    //!< A component that starts a one-shot timer when it starts.
    class TimerSweepComponent final : public    areg::Component
                                    , protected areg::TimerConsumer
    {
    public:
        TimerSweepComponent( const areg::ComponentEntry & entry, areg::ComponentThread & owner )
            : areg::Component   ( entry, owner )
            , areg::TimerConsumer( )
            , mTimer            ( static_cast<areg::TimerConsumer &>(*this), areg::String( "FaultSweepTimer" ) )
        { }

        //!< Posts an expiry of the timer of the component to its thread.
        bool post_expiry( areg::DispatcherThread & target )
        {
            return areg::TimerEvent::send_event( mTimer, target );
        }

        static std::atomic<TimerSweepComponent *> sInstance;

    protected:
        void startup_component( areg::ComponentThread & comThread ) override
        {
            areg::Component::startup_component( comThread );
            gTimerThread.store( &comThread );
            sInstance.store( this );
            static_cast<void>( mTimer.start_timer( 1u, areg::Timer::ONE_TIME ) );
        }

        void shutdown_component( areg::ComponentThread & comThread ) override
        {
            sInstance.store( nullptr );
            mTimer.stop_timer( );
            areg::Component::shutdown_component( comThread );
        }

        void process_timer( areg::Timer & /*timer*/ ) override
        {
            gTimerFired.set_signaled( );
        }

    private:
        areg::Timer mTimer;
    };

    std::atomic<TimerSweepComponent *> TimerSweepComponent::sInstance { nullptr };

    areg::Component * _create_timer_sweep( const areg::ComponentEntry & entry, areg::ComponentThread & owner )
    {
        return new TimerSweepComponent( entry, owner );
    }

    void _delete_timer_sweep( areg::Component & comp, const areg::ComponentEntry & /*entry*/ )
    {
        delete &comp;
    }

    //!< Registers the model of the timer component once.
    bool _register_timer_model( )
    {
        static const bool _registered{ [] {
            const areg::String thread( _timerThread );
            areg::ComponentThreadEntry entry{ thread };
            entry.add_component( areg::ComponentEntry( thread, areg::String( "FaultTimerComponent" ), &_create_timer_sweep, &_delete_timer_sweep ) );
            areg::Model model( _timerModel );
            model.add_thread( entry );
            return areg::ComponentLoader::add_model_unique( model );
        }() };
        return _registered;
    }

    //!< Ends the child as passed for the fatal error of a timer expiry, otherwise as failed.
    void _exit_on_timer_fatal( const char * reason ) noexcept
    {
        ::areg_fault_disarm_all( );
        if ( ( reason != nullptr ) && ( std::strcmp( reason, _timerFatal ) == 0 ) )
        {
            std::_Exit( 0 );
        }

        std::fprintf( stderr, "child check failed: unexpected fatal error '%s'\n", reason != nullptr ? reason : "" );
        std::fflush( stderr );
        std::_Exit( ::areg_child::CHILD_CHECK_FAILED );
    }

    //!< Posts a timer expiry from a thread without cached envelope blocks while every allocation fails.
    void _timer_expiry_without_memory( )
    {
        areg::Application::setup( false, true, false, true, false );
        AREG_CHILD_CHECK( areg::Application::load_model( _timerModel, true ) );
        AREG_CHILD_CHECK( gTimerFired.lock( WAIT_MS ) );
        TimerSweepComponent * component{ TimerSweepComponent::sInstance.load( ) };
        areg::DispatcherThread * target{ gTimerThread.load( ) };
        AREG_CHILD_CHECK( ( component != nullptr ) && ( target != nullptr ) );

        static_cast<void>( areg::set_fatal_handler( &_exit_on_timer_fatal ) );
        areg::envelope_cache_trim( );
        {
            areg_fault::FaultScope faults;
            AREG_CHILD_CHECK( areg_fault::arm( areg_fault::FaultPoint::Allocation, 0, 0u, 0u ) );
            static_cast<void>( component->post_expiry( *target ) );
        }

        // The expiry that cannot be allocated never returns.
        AREG_CHILD_CHECK( false );
    }
}

/**
 * \brief   Reproduces the defect: a timer expiry event that could not be allocated was written
 *          through a null payload and crashed its thread. Now it ends the process with the out of
 *          memory fatal error of the timer.
 **/
TEST( FaultInjectSweepTest, timer_expiry_event_that_cannot_be_allocated_ends_the_process_with_its_fatal_error )
{
    ASSERT_TRUE( _register_timer_model( ) );
    AREG_EXPECT_IN_CHILD( _timer_expiry_without_memory( ) );
}

#endif  // defined(AREG_FAULT_SWEEP_TESTS)
