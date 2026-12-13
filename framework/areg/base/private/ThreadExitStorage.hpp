#ifndef AREG_BASE_PRIVATE_THREADEXITSTORAGE_HPP
#define AREG_BASE_PRIVATE_THREADEXITSTORAGE_HPP
/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        areg/base/private/ThreadExitStorage.hpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, per-thread objects destroyed at thread exit, for MinGW GCC.
 *
 *              MinGW GCC emulates thread_local storage and frees it before the
 *              thread_local destructors run, so such a destructor works on freed
 *              memory. With this compiler the per-thread objects that need a
 *              destructor live on the heap instead, reached through a Windows TLS
 *              slot and destroyed by a fiber storage callback, which runs on the
 *              exiting thread with the object as its argument.
 ************************************************************************/

/************************************************************************
 * Include files.
 ************************************************************************/
#include "areg/base/areg_global.h"

#if defined(__MINGW32__) && !defined(__clang__)
    #define AREG_THREAD_EXIT_STORAGE    1
#endif  // defined(__MINGW32__) && !defined(__clang__)

#if defined(AREG_THREAD_EXIT_STORAGE)

#include <windows.h>

#include <atomic>
#include <cstdint>
#include <cstdlib>
#include <new>

namespace areg::os
{
    //!< The most fiber storage slots one module registers.
    constexpr uint32_t          THREAD_EXIT_SLOTS_MAX{ 8u };

    //!< Set while the module unloads: the objects of the remaining threads are left to the process exit.
    inline std::atomic<bool>    g_threadExitClosing{ false };

    //!< The number of registered fiber storage slots.
    inline std::atomic<uint32_t> g_threadExitCount{ 0u };

    //!< The registered fiber storage slots.
    inline DWORD                g_threadExitSlots[THREAD_EXIT_SLOTS_MAX]{ };

    //!< Releases the fiber storage slots when the module unloads.
    struct ThreadExitRelease
    {
        ~ThreadExitRelease()
        {
            g_threadExitClosing.store(true, std::memory_order_release);
            const uint32_t count{ g_threadExitCount.load(std::memory_order_acquire) };
            for (uint32_t i = 0u; (i < count) && (i < THREAD_EXIT_SLOTS_MAX); ++i)
            {
                ::FlsFree(g_threadExitSlots[i]);
            }
        }
    };

    inline ThreadExitRelease    g_threadExitRelease;

    /**
     * \brief   Allocates a fiber storage slot with the callback and registers it for release.
     *          Returns FLS_OUT_OF_INDEXES if no slot is available.
     **/
    inline DWORD thread_exit_slot(PFLS_CALLBACK_FUNCTION release) noexcept
    {
        static_cast<void>(&g_threadExitRelease);
        const DWORD slot{ ::FlsAlloc(release) };
        if (slot == FLS_OUT_OF_INDEXES)
            return FLS_OUT_OF_INDEXES;

        const uint32_t index{ g_threadExitCount.fetch_add(1u, std::memory_order_acq_rel) };
        if (index >= THREAD_EXIT_SLOTS_MAX)
        {
            ::FlsFree(slot);
            return FLS_OUT_OF_INDEXES;
        }

        g_threadExitSlots[index] = slot;
        return slot;
    }

    /**
     * \brief   One object of type T per thread, created on first use and destroyed when the thread exits.
     **/
    template<typename T>
    class ThreadExitStorage
    {
    public:
        /**
         * \brief   Returns the object of the calling thread, created on first use.
         *          Returns nullptr after the thread released its object, or without memory.
         **/
        static T * get() noexcept
        {
            const Slots & slots{ _slots() };
            if (slots.tls == TLS_OUT_OF_INDEXES)
                return nullptr;

            // Keeps the last error value, which TlsGetValue clears.
            const DWORD error{ ::GetLastError() };
            void * value{ ::TlsGetValue(slots.tls) };
            T * result{ nullptr };
            if (value == nullptr)
            {
                result = _create(slots);
            }
            else if (value != _released())
            {
                result = static_cast<T *>(value);
            }

            ::SetLastError(error);
            return result;
        }

        /**
         * \brief   Returns the object of the calling thread. A thread that already released its
         *          object gets a new one that is kept until the process exits.
         **/
        static T & get_always() noexcept
        {
            T * result{ get() };
            if (result == nullptr)
            {
                const DWORD error{ ::GetLastError() };
                result = new (std::nothrow) T();
                if (result == nullptr)
                {
                    std::abort();
                }

                ::TlsSetValue(_slots().tls, result);
                ::SetLastError(error);
            }

            return *result;
        }

    private:
        //!< The TLS slot that points to the object, and the fiber storage slot that destroys it.
        struct Slots
        {
            DWORD   tls;
            DWORD   fls;
        };

        //!< The value of the TLS slot after the thread released its object.
        static inline void * _released() noexcept
        {
            return reinterpret_cast<void *>(static_cast<uintptr_t>(1u));
        }

        static const Slots & _slots() noexcept
        {
            static const Slots _value{ ::TlsAlloc(), thread_exit_slot(&ThreadExitStorage<T>::_release) };
            return _value;
        }

        static T * _create(const Slots & slots) noexcept
        {
            if (g_threadExitClosing.load(std::memory_order_acquire))
                return nullptr;

            T * result{ new (std::nothrow) T() };
            if (result != nullptr)
            {
                ::TlsSetValue(slots.tls, result);
                if (slots.fls != FLS_OUT_OF_INDEXES)
                {
                    ::FlsSetValue(slots.fls, result);
                }
            }

            return result;
        }

        //!< The fiber storage callback, called on the exiting thread with its object.
        static void WINAPI _release(void * value) noexcept
        {
            if ((value == nullptr) || (value == _released()))
                return;

            ::TlsSetValue(_slots().tls, _released());
            if (g_threadExitClosing.load(std::memory_order_acquire) == false)
            {
                delete static_cast<T *>(value);
            }
        }
    };

} // namespace areg::os

#endif  // defined(AREG_THREAD_EXIT_STORAGE)

#endif  // AREG_BASE_PRIVATE_THREADEXITSTORAGE_HPP
