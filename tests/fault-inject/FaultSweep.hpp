#ifndef AREG_TESTS_FAULT_INJECT_FAULTSWEEP_HPP
#define AREG_TESTS_FAULT_INJECT_FAULTSWEEP_HPP
/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        fault-inject/FaultSweep.hpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, Unit Tests. Allocation sweeps that fail one allocation per child
 *              process, and the fatal errors areg calls when an allocation fails, which end a
 *              child as a result of the sweep. Linux only.
 ************************************************************************/

/************************************************************************
 * Include files.
 ************************************************************************/
#include "units/GUnitTest.hpp"
#include "units/ChildProcess.hpp"
#include "fault-inject/FaultInject.hpp"

#if defined(__linux__)

#include "areg/base/FatalError.hpp"

#include <sys/wait.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <initializer_list>
#include <string>
#include <vector>

namespace areg_sweep
{
    //!< The outcome of one step of a sweep, which fails one allocation.
    enum class StepResult : int
    {
          Survived  = 0     //!< The allocation failed and the operation succeeded.
        , Fatal     = 3     //!< An allocation areg treats as fatal failed: the fatal error ended the child.
        , Done      = 4     //!< The armed allocation was not made: the sweep is complete.
        , Refused   = 5     //!< The allocation failed and the operation reported it.
    };

    //!< The fatal error of a mutex that cannot be allocated.
    constexpr const char * FATAL_MUTEX              { "no memory, a Mutex cannot be created" };
    //!< The fatal error of a synchronization event that cannot be allocated.
    constexpr const char * FATAL_SYNC_EVENT         { "no memory, a SyncEvent cannot be created" };
    //!< The fatal error of a step of a remote service connection that cannot be allocated.
    constexpr const char * FATAL_REMOTE_CONNECTION  { "out of memory: a remote service connection cannot proceed, check the application for a memory leak or the free RAM of the machine" };
    //!< The fatal error of a router connection report that cannot be allocated.
    constexpr const char * FATAL_CONNECTION_REPORT  { "out of memory: a router connection report cannot be created, check the application for a memory leak or the free RAM of the machine" };
    //!< The fatal error of a timer expiry event that cannot be allocated.
    constexpr const char * FATAL_TIMER_EXPIRY       { "out of memory: a timer expiry event cannot be created, check the application for a memory leak or the free RAM of the machine" };
    //!< The fatal error of a consumer created at run time whose state cannot be allocated.
    constexpr const char * FATAL_SERVICE_CONSUMER   { "out of memory: a service consumer cannot be created, check the application for a memory leak or the free RAM of the machine" };
    //!< The fatal error of a full table of consumer registers waiting to be posted.
    constexpr const char * FATAL_CONSUMER_REGISTERS { "out of memory: the registers of service consumers cannot be posted, check the application for a memory leak or the free RAM of the machine" };
    //!< The fatal error of a connect or disconnect notice to a consumer or a provider that cannot be allocated.
    constexpr const char * FATAL_CONNECTION_NOTICE  { "out of memory: a service connection notice cannot be created, check the application for a memory leak or the free RAM of the machine" };

    //!< The fatal errors the running sweep accepts, set in the child before the fault is armed.
    inline std::vector<const char *> gAcceptedFatals;

    //!< Ends the child with StepResult::Fatal for a fatal error the sweep accepts, otherwise as failed.
    inline void exit_on_fatal( const char * reason ) noexcept
    {
        ::areg_fault_disarm_all( );
        for ( const char * expected : gAcceptedFatals )
        {
            if ( ( reason != nullptr ) && ( std::strcmp( reason, expected ) == 0 ) )
            {
                std::_Exit( static_cast<int>( StepResult::Fatal ) );
            }
        }

        std::fprintf( stderr, "child check failed: unexpected fatal error '%s'\n", reason != nullptr ? reason : "" );
        std::fflush( stderr );
        std::_Exit( ::areg_child::CHILD_CHECK_FAILED );
    }

    //!< Lets only the listed fatal errors of a failed allocation end the child. Call before arming a fault.
    inline void accept_fatal( std::initializer_list<const char *> reasons )
    {
        gAcceptedFatals.assign( reasons );
        static_cast<void>( areg::set_fatal_handler( &exit_on_fatal ) );
    }

    //!< Ends the child with the result of the step. Runs the exit handlers.
    [[noreturn]] inline void exit_with( StepResult result )
    {
        std::fflush( stdout );
        std::fflush( stderr );
        std::exit( static_cast<int>( result ) );
    }

    //!< The exit status of the last child of a sweep, set in the parent.
    inline int gChildStatus { -1 };

    //!< True if the child returned normally or ended with a fatal error it accepts.
    inline bool survived_or_fatal( int status )
    {
        return WIFEXITED( status ) && ( ( WEXITSTATUS( status ) == 0 ) || ( WEXITSTATUS( status ) == static_cast<int>( StepResult::Fatal ) ) );
    }

    //!< Keeps the status of the child; true if it ended with a step result.
    inline bool step_exit( int status )
    {
        gChildStatus = status;
        if ( WIFEXITED( status ) == false )
            return false;

        const int code{ WEXITSTATUS( status ) };
        return ( code == static_cast<int>( StepResult::Survived ) ) || ( code == static_cast<int>( StepResult::Fatal ) )
            || ( code == static_cast<int>( StepResult::Done ) )     || ( code == static_cast<int>( StepResult::Refused ) );
    }

    //!< True if the last child of the sweep ended with the result.
    inline bool child_result_is( StepResult result )
    {
        return WIFEXITED( gChildStatus ) && ( WEXITSTATUS( gChildStatus ) == static_cast<int>( result ) );
    }

    /**
     * \brief   Runs the step in one child per allocation, the allocation at index skip failing,
     *          until a step reports that the armed allocation was not made. At least one step
     *          must end with the required result. Must be the last death test of its test.
     *
     * \param   limit       The most steps of the sweep.
     * \param   required    The result at least one step must end with.
     * \param   reasons     The fatal errors of the sites the step reaches; any other fatal error fails the step.
     * \param   step        Called in the child with the index of the failing allocation; returns the result.
     **/
    template<typename Step>
    void sweep_in_children( uint32_t limit, StepResult required, std::initializer_list<const char *> reasons, Step step )
    {
        uint32_t matched{ 0u };
        bool done{ false };
        for ( uint32_t skip = 0u; ( skip < limit ) && ( done == false ); ++ skip )
        {
            SCOPED_TRACE( "failed allocation " + std::to_string( skip ) );
            gChildStatus = -1;
            ::testing::GTEST_FLAG( death_test_style ) = "threadsafe";
            EXPECT_EXIT( {
                accept_fatal( reasons );
                exit_with( step( skip ) );
            }, step_exit, "" );
            done = child_result_is( StepResult::Done );
            matched += child_result_is( required ) ? 1u : 0u;
        }

        EXPECT_TRUE( done );
        EXPECT_NE( matched, 0u );
    }
}

#endif  // defined(__linux__)

#endif  // AREG_TESTS_FAULT_INJECT_FAULTSWEEP_HPP
