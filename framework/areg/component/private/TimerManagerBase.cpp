/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        areg/component/private/TimerManagerBase.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, The System Timer Manager Base class.
 *
 ************************************************************************/
#include "areg/component/private/TimerManagerBase.hpp"
#include "areg/component/ExitEvent.hpp"

// Linux-specific includes are in linux/TimerManagerBaseLinux.cpp.

namespace areg {

//////////////////////////////////////////////////////////////////////////
// Implement Runtime
//////////////////////////////////////////////////////////////////////////
AREG_IMPLEMENT_RUNTIME(TimerManagerBase, DispatcherThread)

TimerManagerBase::TimerManagerBase(const String& threadName, uint32_t stackSizeKb, uint32_t maxQueue)
    : DispatcherThread          (threadName, stackSizeKb, maxQueue)
    , TimerManagerEventConsumer ( )
#ifdef __linux__
    , mEpollFd  (-1)
    , mCommandFd(-1)
    , mExitFd   (-1)
#endif  // __linux__
{
}

// GCOVR_EXCL_START: never deleted, both timer managers live until the process ends
TimerManagerBase::~TimerManagerBase()
{
#ifdef __linux__
    _close_descriptors();
#endif  // __linux__
}
// GCOVR_EXCL_STOP

// Windows and macOS drive their timers from an OS callback, so this loop only serves the
// event queue. Linux and the other POSIX platforms have their own loop.
#if !defined(__linux__) && (defined(__APPLE__) || !(defined(_POSIX) || defined(POSIX)))

bool TimerManagerBase::post_event(Event& eventElem)
{
    return (eventElem.event_id() == TimerManagerEvent::CLASS_ID) && EventDispatcher::post_event(eventElem);
}

bool TimerManagerBase::run_dispatcher()
{
    ready_for_events(true);

    bool isExit{ false };   // true once the ExitEvent is dequeued -> leave the loop

    do
    {
        // Drain all queued timer events without re-entering the wait between them.
        for (;;)
        {
            Event eventElem = pick_event();

            if (eventElem.is_exit_prio())
            {
                isExit = true;
                break;
            }

            if (!eventElem.is_valid())
            {
                break;
            }

            if (prepare_dispatch_event(eventElem))
            {
                dispatch_event(eventElem);
            }

            post_dispatch_event(eventElem);

            ASSERT(mInternalEvents.is_empty());
        }

        if (isExit)
            break;

        // Block until a timer event is posted or exit is triggered (queue owns the wake-up).
        mExternalEvents.wait_event(areg::WAIT_INFINITE);

    } while (true);

    ready_for_events(false);
    remove_all_events();

    ASSERT(mInternalEvents.is_empty());

    return isExit;
}

void TimerManagerBase::stop_manager_thread(bool waitComplete)
{
    if (waitComplete)
    {
        shutdown(areg::WAIT_INFINITE);
    }
    else
    {
        trigger_exit();
    }
}

#endif  // Windows and macOS

void TimerManagerBase::ready_for_events(bool is_ready)
{
    if (is_ready)
    {
        TimerManagerEvent::add_listener(static_cast<TimerManagerEventConsumer&>(self()), static_cast<DispatcherThread&>(self()));
    }
    else
    {
        TimerManagerEvent::remove_listener(static_cast<TimerManagerEventConsumer&>(self()), static_cast<DispatcherThread&>(self()));
    }

    DispatcherThread::ready_for_events(is_ready);
}

bool TimerManagerBase::start_manager_thread()
{
    if (is_ready())
        return true;

    if (start(areg::DO_NOT_WAIT) == false)
        return false;

    if (wait_start(areg::WAIT_INFINITE) && is_ready())
        return true;

    // Joins the thread that ended before it was ready and clears its start signal.
    static_cast<void>(shutdown(areg::WAIT_INFINITE));
    mEventStarted.reset();
    return false;
}

bool TimerManagerBase::wait_completion(uint32_t waitForCompleteMs /*= areg::WAIT_INFINITE*/)
{
    return (shutdown(waitForCompleteMs) == Thread::ThreadCompletion::Completed);
}

} // namespace areg
