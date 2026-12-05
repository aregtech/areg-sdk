/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        areg/base/private/posix/MutexPosix.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, POSIX Mutex wrapper class.
 *
 ************************************************************************/

#if defined(_POSIX) || defined(POSIX)

/************************************************************************
 * Includes
 ************************************************************************/
#include "areg/base/private/posix/MutexPosix.hpp"
#include "areg/base/FatalError.hpp"
#ifdef __APPLE__
    #include <climits>
    #include <time.h>

extern "C" {
    int __ulock_wait(uint32_t operation, void* addr, uint64_t value, uint32_t timeout_us);
    int __ulock_wake(uint32_t operation, void* addr, uint64_t wake_value);
}

namespace
{
    //!< The __ulock operation that compares a 32-bit word and waits while it holds the value.
    constexpr uint32_t  ULOCK_COMPARE_AND_WAIT  { 1u };
    //!< The __ulock flag that wakes every thread waiting on the word.
    constexpr uint32_t  ULOCK_WAKE_ALL          { 0x00000100u };

    //!< Returns the monotonic time in microseconds.
    inline uint64_t _monotonic_us() noexcept
    {
        timespec now{ };
        ::clock_gettime(CLOCK_MONOTONIC, &now);
        return static_cast<uint64_t>(now.tv_sec) * 1'000'000u + static_cast<uint64_t>(now.tv_nsec) / 1'000u;
    }
}
#endif  // __APPLE__

namespace areg::os {

//////////////////////////////////////////////////////////////////////////
// MutexPosix class implementation
//////////////////////////////////////////////////////////////////////////

MutexPosix::MutexPosix( areg::os::SyncKind syncType, bool isRecursive )
    : SyncObjectPosix( syncType )

    , mPosixMutex       ( )
    , mMutexValid       ( false )
    , mPosixMutexAttr   ( )
    , mMutexAttrValid   ( false )
{
    _init_posix_mutex( isRecursive );
}

MutexPosix::~MutexPosix()   // GCOVR_EXCL_LINE: deleting destructor variant, never used
{
    if (mMutexValid)
    {
        ::pthread_mutex_destroy(&mPosixMutex);
    }

    if (mMutexAttrValid)
    {
        ::pthread_mutexattr_destroy(&mPosixMutexAttr);
    }

    mMutexValid     = false;
    mMutexAttrValid = false;
}   // GCOVR_EXCL_LINE: deleting destructor variant, never used

bool MutexPosix::is_valid() const noexcept
{
    return (mMutexValid && mMutexAttrValid);
}

void MutexPosix::free_resources()
{
    pthread_mutex_unlock(&mPosixMutex);
}

inline void MutexPosix::_init_posix_mutex( bool isRecursive )
{
    if ( areg::RETURNED_OK == ::pthread_mutexattr_init( &mPosixMutexAttr ) )
    {
        mMutexAttrValid = true;
        if ( areg::RETURNED_OK == ::pthread_mutexattr_settype( &mPosixMutexAttr, isRecursive ? PTHREAD_MUTEX_RECURSIVE : PTHREAD_MUTEX_DEFAULT ) )
        {
            if ( areg::RETURNED_OK == ::pthread_mutex_init( &mPosixMutex, &mPosixMutexAttr ) )
            {
                mMutexValid = true;
            }
            else
            {
                ::pthread_mutexattr_destroy( &mPosixMutexAttr );
                mMutexAttrValid = false;    // mutex was never created
            }
        }
        else
        {
            ::pthread_mutexattr_destroy( &mPosixMutexAttr );
            mMutexAttrValid = false;
        }
    }

    if ( mMutexValid == false )
    {
        areg::fatal_error( "pthread_mutex_init failed, a mutex cannot be created" );
    }
}

bool MutexPosix::lock( uint32_t msTimeout /*= areg::WAIT_INFINITE*/ ) const noexcept
{
    bool result = false;
    if ( is_valid() )
    {
        if ( areg::WAIT_INFINITE == msTimeout )
        {
            result = areg::RETURNED_OK == ::pthread_mutex_lock( &mPosixMutex );
        }
        else
        {
#ifdef __APPLE__
            // No pthread_mutex_timedlock on macOS: the waiter sleeps on the release counter, which unlock() changes and wakes.
            result = areg::RETURNED_OK == ::pthread_mutex_trylock( &mPosixMutex );
            if ( (result == false) && (msTimeout != areg::DO_NOT_WAIT) )
            {
                const uint64_t endUs{ _monotonic_us( ) + static_cast<uint64_t>(msTimeout) * 1'000u };
                mTimedWaiters.fetch_add( 1u, std::memory_order_relaxed );
                std::atomic_thread_fence( std::memory_order_seq_cst );
                for ( ; ; )
                {
                    const uint32_t releases{ mReleases.load( std::memory_order_acquire ) };
                    if ( areg::RETURNED_OK == ::pthread_mutex_trylock( &mPosixMutex ) )
                    {
                        result = true;
                        break;
                    }

                    const uint64_t nowUs{ _monotonic_us( ) };
                    if ( nowUs >= endUs )
                        break;

                    const uint64_t leftUs{ endUs - nowUs };
                    const uint32_t waitUs{ leftUs < static_cast<uint64_t>(UINT_MAX) ? static_cast<uint32_t>(leftUs) : UINT_MAX };
                    ::__ulock_wait( ULOCK_COMPARE_AND_WAIT, &mReleases, releases, waitUs );
                }

                mTimedWaiters.fetch_sub( 1u, std::memory_order_relaxed );
            }
#else   // !__APPLE__
            timespec deadline;
            areg::os::timeout_from_now(deadline, msTimeout);
            result = areg::RETURNED_OK == ::pthread_mutex_timedlock( &mPosixMutex, &deadline );
#endif  // __APPLE__
        }
    }

    return result;
}

#ifdef __APPLE__
void MutexPosix::_wake_timed_waiters() const noexcept
{
    mReleases.fetch_add( 1u, std::memory_order_release );
    ::__ulock_wake( ULOCK_COMPARE_AND_WAIT | ULOCK_WAKE_ALL, &mReleases, 0u );
}
#endif  // __APPLE__

} // namespace areg::os

#endif // defined(_POSIX) || defined(POSIX)
