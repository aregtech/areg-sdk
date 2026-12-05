/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        units/EventQueueTest.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, unit tests for EventQueue.
 *              Covers single-threaded correctness (push/pop, priority lanes,
 *              capacity, exit state, doorbell polling) and multi-threaded
 *              stress (many producers, single consumer) verifying no event loss
 *              and no lost wake-up, and a dispatcher posting to its own full queue.
 ************************************************************************/

/************************************************************************
 * Include files.
 ************************************************************************/
#include "units/GUnitTest.hpp"
#include "areg/component/private/EventQueue.hpp"
#include "areg/component/private/SimpleEvent.hpp"
#include "areg/component/Event.hpp"
#include "areg/component/EventDefs.hpp"
#include "areg/component/DispatcherThread.hpp"
#include "areg/component/EventTemplate.hpp"
#include "areg/base/Thread.hpp"

#include <atomic>
#include <chrono>
#include <future>
#include <thread>
#include <vector>

#if defined(_WIN32)
    #ifndef NOMINMAX
        #define NOMINMAX
    #endif  // NOMINMAX
    #include <Windows.h>
#else   // !defined(_WIN32)
    #include <time.h>
#endif  // defined(_WIN32)

namespace
{
    using areg::Event;
    using areg::EventType;
    using areg::EventPriority;
    using areg::EventQueue;

    //!< Event protectedly inherits MessageEnvelope, so set_event_id() is reachable only
    //!< from a derived class. This thin tag carries the test id in the event buffer.
    struct TagEvent : public Event
    {
        TagEvent(uint32_t tag, EventPriority prio)
            : Event(EventType::EventCustomExternal, prio)
        {
            set_event_id(tag);
        }
    };

    //!< Builds a valid normal/priority event tagged with \a tag (read back via event_id()).
    inline Event makeEvent(uint32_t tag, EventPriority prio = EventPriority::NormalPrio)
    {
        return TagEvent(tag, prio);
    }

    //!< A wait object that counts the calls of wake().
    struct CountingWaiter final : public areg::QueueWaiter
    {
        std::atomic<uint32_t>   wakes   { 0u };
        areg::SimpleEvent       signal  { };

        void wake() noexcept override
        {
            wakes.fetch_add(1u, std::memory_order_relaxed);
            signal.set_signaled();
        }
    };

    //!< Milliseconds a producer blocks on a full ring in the tests that wait for a slot.
    constexpr uint32_t  FULL_WAIT_MS    { 120'000u };

    //!< A push that returns later than this has waited for a slot.
    constexpr long long FULL_PROMPT_MS  { FULL_WAIT_MS / 2u };

    //!< An EventQueue holding its lanes, the state a running dispatcher keeps it in.
    struct ReadyQueue : public EventQueue
    {
        explicit ReadyQueue(uint32_t maxQueue, bool dropOnFull = false, uint32_t waitMs = areg::QUEUE_DEFAULT_FULL_WAIT_MS)
            : EventQueue(maxQueue, dropOnFull, waitMs)
        {
            acquire_lanes();
        }
    };
}

//////////////////////////////////////////////////////////////////////////
// Single-threaded correctness
//////////////////////////////////////////////////////////////////////////

TEST(EventQueueTest, empty_on_construction)
{
    ReadyQueue queue(0u);
    EXPECT_FALSE(queue.has_pending());
    EXPECT_FALSE(queue.is_exit_triggered());
    EXPECT_FALSE(queue.pop_event().is_valid());
    EXPECT_FALSE(queue.wait_event(areg::DO_NOT_WAIT));
}

TEST(EventQueueTest, push_pop_single)
{
    ReadyQueue queue(0u);
    Event evt = makeEvent(42u);
    queue.push_event(evt);

    EXPECT_FALSE(evt.is_valid());           // moved-from after push
    EXPECT_TRUE(queue.has_pending());
    EXPECT_TRUE(queue.wait_event(areg::DO_NOT_WAIT));

    Event out = queue.pop_event();
    ASSERT_TRUE(out.is_valid());
    EXPECT_EQ(out.event_id(), 42u);
    EXPECT_FALSE(queue.has_pending());
    EXPECT_FALSE(queue.pop_event().is_valid());
}

TEST(EventQueueTest, fifo_order_normal_lane)
{
    ReadyQueue queue(0u);
    constexpr uint32_t COUNT{ 100u };
    for (uint32_t i = 0u; i < COUNT; ++i)
    {
        Event evt = makeEvent(i);
        queue.push_event(evt);
    }

    for (uint32_t i = 0u; i < COUNT; ++i)
    {
        Event out = queue.pop_event();
        ASSERT_TRUE(out.is_valid());
        EXPECT_EQ(out.event_id(), i);
    }

    EXPECT_FALSE(queue.has_pending());
}

TEST(EventQueueTest, priority_lane_drained_first)
{
    ReadyQueue queue(0u);
    Event normal   = makeEvent(1u, EventPriority::NormalPrio);   queue.push_event(normal);
    Event high     = makeEvent(2u, EventPriority::HighPrio);     queue.push_event(high);
    Event critical = makeEvent(3u, EventPriority::CriticalPrio); queue.push_event(critical);

    EXPECT_EQ(queue.pop_event().event_id(), 3u);    // critical first
    EXPECT_EQ(queue.pop_event().event_id(), 2u);    // then high
    EXPECT_EQ(queue.pop_event().event_id(), 1u);    // then normal

    EXPECT_FALSE(queue.has_pending());
}

TEST(EventQueueTest, priority_lane_keeps_posting_order_per_priority)
{
    // Critical events in posting order, then high events in posting order, whichever push path.
    ReadyQueue queue(0u);
    Event h1 = makeEvent(1u, EventPriority::HighPrio);      queue.push_event(h1);
    Event c2 = makeEvent(2u, EventPriority::CriticalPrio);  queue.push_event(c2);
    Event h3 = makeEvent(3u, EventPriority::HighPrio);      EXPECT_EQ(queue.try_push_event(h3), EventQueue::PushResult::Queued);
    Event c4 = makeEvent(4u, EventPriority::CriticalPrio);  EXPECT_EQ(queue.try_push_event(c4), EventQueue::PushResult::Queued);
    Event batch[3] =
    {
          makeEvent(5u, EventPriority::HighPrio)
        , makeEvent(6u, EventPriority::CriticalPrio)
        , makeEvent(7u, EventPriority::HighPrio)
    };
    EXPECT_EQ(queue.push_events(batch, 3u), 0u);
    Event c8 = makeEvent(8u, EventPriority::CriticalPrio);  queue.push_event(c8);

    for (uint32_t expected : { 2u, 4u, 6u, 8u, 1u, 3u, 5u, 7u })
    {
        EXPECT_EQ(queue.pop_event().event_id(), expected);
    }

    EXPECT_FALSE(queue.has_pending());
}

TEST(EventQueueTest, exit_preempts_is_sticky_and_resets)
{
    ReadyQueue queue(0u);
    Event normal = makeEvent(7u);
    queue.push_event(normal);

    queue.exit_queue(true);
    EXPECT_TRUE(queue.is_exit_triggered());
    EXPECT_TRUE(queue.has_pending());

    // Exit preempts the queued normal event and is sticky.
    EXPECT_TRUE(queue.pop_event().is_exit_prio());
    EXPECT_TRUE(queue.pop_event().is_exit_prio());

    // Clearing exit lets the still-queued normal event resurface.
    queue.reset_exit();
    EXPECT_FALSE(queue.is_exit_triggered());
    Event out = queue.pop_event();
    ASSERT_TRUE(out.is_valid());
    EXPECT_EQ(out.event_id(), 7u);
    EXPECT_FALSE(queue.has_pending());
}

TEST(EventQueueTest, push_event_exit_routes_to_sticky_flag)
{
    // An ExitPrio event must NOT be queued: it sets the sticky exit flag so pop_event()
    // synthesizes the singleton ExitEvent and the queue itself stays empty.
    ReadyQueue queue(0u);
    Event exit = makeEvent(0u, EventPriority::ExitPrio);
    queue.push_event(exit);

    EXPECT_TRUE(queue.is_exit_triggered());
    EXPECT_TRUE(queue.has_pending());
    EXPECT_TRUE(queue.pop_event().is_exit_prio());
}

TEST(EventQueueTest, pop_events_preempts_with_exit)
{
    // pop_events() must honor the sticky exit flag and return a single ExitEvent,
    // exactly like pop_event().
    ReadyQueue queue(0u);
    Event normal = makeEvent(5u);
    queue.push_event(normal);
    queue.exit_queue(true);

    Event out[4];
    const uint32_t popped = queue.pop_events(out, 4u);
    EXPECT_EQ(popped, 1u);
    EXPECT_TRUE(out[0].is_exit_prio());
}

TEST(EventQueueTest, push_events_routes_exit_to_flag)
{
    // A batch whose highest-priority slot is an exit must set the sticky flag, not queue it.
    ReadyQueue queue(0u);
    Event batch[3] =
    {
          makeEvent(0u, EventPriority::ExitPrio)
        , makeEvent(1u, EventPriority::HighPrio)
        , makeEvent(2u, EventPriority::NormalPrio)
    };

    const uint32_t overflow = queue.push_events(batch, 3u);
    EXPECT_EQ(overflow, 0u);
    EXPECT_TRUE(queue.is_exit_triggered());
    EXPECT_TRUE(queue.pop_event().is_exit_prio());   // exit preempts the queued high/normal events
}

TEST(EventQueueTest, drained_exit_delivers_queued_and_refuses_new)
{
    ReadyQueue queue(0u);
    Event first  = makeEvent(1u);
    Event high   = makeEvent(2u, EventPriority::HighPrio);
    Event second = makeEvent(3u);
    EXPECT_TRUE(queue.push_event(first));
    EXPECT_TRUE(queue.push_event(high));
    EXPECT_TRUE(queue.push_event(second));

    queue.exit_queue(false);
    EXPECT_TRUE(queue.is_closed());
    EXPECT_FALSE(queue.is_exit_triggered());

    Event lateNormal = makeEvent(4u);
    Event lateHigh   = makeEvent(5u, EventPriority::HighPrio);
    EXPECT_FALSE(queue.push_event(lateNormal));
    EXPECT_FALSE(queue.push_event(lateHigh));
    EXPECT_EQ(queue.try_push_event(lateNormal), EventQueue::PushResult::Refused);

    const uint32_t expected[] { 2u, 1u, 3u };
    for (uint32_t id : expected)
    {
        Event out = queue.pop_event();
        ASSERT_TRUE(out.is_valid());
        ASSERT_FALSE(out.is_exit_prio());
        EXPECT_EQ(out.event_id(), id);
    }

    EXPECT_TRUE(queue.has_pending());
    EXPECT_TRUE(queue.pop_event().is_exit_prio());
    EXPECT_TRUE(queue.pop_event().is_exit_prio());
}

TEST(EventQueueTest, drained_exit_batch_pop_ends_with_exit)
{
    ReadyQueue queue(0u);
    Event batch[3] { makeEvent(1u), makeEvent(2u), makeEvent(3u) };
    EXPECT_EQ(queue.push_events(batch, 3u), 0u);
    queue.exit_queue(false);

    Event out[8];
    EXPECT_EQ(queue.pop_events(out, 8u), 3u);
    EXPECT_FALSE(out[2].is_exit_prio());
    EXPECT_EQ(queue.pop_events(out, 8u), 1u);
    EXPECT_TRUE(out[0].is_exit_prio());
}

TEST(EventQueueTest, exit_now_overrides_drained_exit)
{
    ReadyQueue queue(0u);
    Event first  = makeEvent(1u);
    Event second = makeEvent(2u);
    EXPECT_TRUE(queue.push_event(first));
    EXPECT_TRUE(queue.push_event(second));

    queue.exit_queue(false);
    Event out = queue.pop_event();
    ASSERT_TRUE(out.is_valid());
    EXPECT_EQ(out.event_id(), 1u);

    queue.exit_queue(true);
    EXPECT_TRUE(queue.is_exit_triggered());
    EXPECT_TRUE(queue.pop_event().is_exit_prio());

    // A later drained request does not downgrade the exit now.
    queue.exit_queue(false);
    EXPECT_TRUE(queue.is_exit_triggered());
    EXPECT_TRUE(queue.pop_event().is_exit_prio());
}

TEST(EventQueueTest, drained_exit_releases_a_producer_blocked_on_full_ring)
{
    ReadyQueue queue(areg::QUEUE_MIN_RING_CAPACITY, false, FULL_WAIT_MS);
    uint32_t pushed{ 0u };
    for (; pushed < areg::QUEUE_MIN_RING_CAPACITY; ++pushed)
    {
        Event evt = makeEvent(pushed);
        ASSERT_EQ(queue.try_push_event(evt), EventQueue::PushResult::Queued);
    }

    std::atomic<bool> result{ true };
    const auto start{ std::chrono::steady_clock::now() };
    std::thread producer([&]
    {
        Event evt = makeEvent(1000u);
        result.store(queue.push_event(evt), std::memory_order_release);
    });

    std::this_thread::sleep_for(std::chrono::milliseconds(50));
    queue.exit_queue(false);
    producer.join();

    const auto waited{ std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - start).count() };
    EXPECT_FALSE(result.load(std::memory_order_acquire));
    EXPECT_LT(waited, FULL_PROMPT_MS);

    uint32_t popped{ 0u };
    while (queue.pop_event().is_exit_prio() == false)
        ++popped;

    EXPECT_EQ(popped, pushed);
}

TEST(EventQueueTest, drained_exit_ends_under_a_steady_producer)
{
    // A producer posting without pause must not keep a drained exit alive.
    ReadyQueue queue(0u);
    std::atomic<bool> stop{ false };
    std::thread producer([&]
    {
        uint32_t id{ 0u };
        while (stop.load(std::memory_order_acquire) == false)
        {
            Event evt = makeEvent(++id);
            static_cast<void>(queue.push_event(evt));
        }
    });

    while (queue.wait_event(10u) == false)
    {
    }

    queue.exit_queue(false);

    uint32_t popped{ 0u };
    bool exited{ false };
    const auto deadline{ std::chrono::steady_clock::now() + std::chrono::seconds(5) };
    while ((exited == false) && (std::chrono::steady_clock::now() < deadline))
    {
        Event evt = queue.pop_event();
        if (evt.is_exit_prio())
            exited = true;
        else if (evt.is_valid())
            ++popped;
        else
            queue.wait_event(10u);
    }

    // The drained exit refuses the producer from the request on, whenever it posts next.
    const bool closed{ queue.is_closed() };

    stop.store(true, std::memory_order_release);
    producer.join();

    EXPECT_TRUE(exited);
    EXPECT_GT(popped, 0u);
    EXPECT_TRUE(closed);
}

TEST(EventQueueTest, capacity_overflow_returns_event)
{
    constexpr uint32_t CAPACITY{ 32u };
    // A short block timeout: the test wants the event handed back, not the full wait.
    ReadyQueue queue(CAPACITY, false, 50u);
    for (uint32_t i = 0u; i < CAPACITY; ++i)
    {
        Event evt = makeEvent(i);
        queue.push_event(evt);
    }

    Event overflow = makeEvent(999u);
    Event removed;
    queue.push_event(overflow, &removed);
    ASSERT_TRUE(removed.is_valid());
    EXPECT_EQ(removed.event_id(), 999u);
}

TEST(EventQueueTest, consumer_push_to_full_ring_fails_at_once)
{
    // A long block timeout: a wait for a slot would show as a delay.
    ReadyQueue queue(areg::QUEUE_MIN_RING_CAPACITY, false, FULL_WAIT_MS);
    queue.set_consumer(areg::Thread::current_thread_id());
    for (uint32_t i = 0u; i < areg::QUEUE_MIN_RING_CAPACITY; ++i)
    {
        Event evt = makeEvent(i);
        ASSERT_TRUE(queue.push_event(evt));
    }

    const auto start{ std::chrono::steady_clock::now() };

    Event single = makeEvent(100u);
    Event removed;
    EXPECT_FALSE(queue.push_event(single, &removed));
    ASSERT_TRUE(removed.is_valid());
    EXPECT_EQ(removed.event_id(), 100u);

    Event deferred = makeEvent(101u);
    ASSERT_EQ(queue.try_push_event(deferred), EventQueue::PushResult::MustWait);
    EXPECT_FALSE(queue.wait_push_event(deferred));

    Event batch[2]{ makeEvent(102u), makeEvent(103u) };
    EXPECT_EQ(queue.push_events(batch, 2u), 2u);

    const auto waited{ std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - start).count() };
    EXPECT_LT(waited, FULL_PROMPT_MS);
}

TEST(EventQueueTest, other_thread_push_to_full_ring_waits_for_the_consumer)
{
    ReadyQueue queue(areg::QUEUE_MIN_RING_CAPACITY, false, FULL_WAIT_MS);
    queue.set_consumer(areg::Thread::current_thread_id());
    for (uint32_t i = 0u; i < areg::QUEUE_MIN_RING_CAPACITY; ++i)
    {
        Event evt = makeEvent(i);
        ASSERT_TRUE(queue.push_event(evt));
    }

    std::atomic<bool> done{ false };
    std::atomic<bool> result{ false };
    std::thread producer([&]
    {
        Event evt = makeEvent(1000u);
        result.store(queue.push_event(evt), std::memory_order_release);
        done.store(true, std::memory_order_release);
    });

    std::this_thread::sleep_for(std::chrono::milliseconds(100));
    EXPECT_FALSE(done.load(std::memory_order_acquire));
    EXPECT_TRUE(queue.pop_event().is_valid());
    producer.join();
    EXPECT_TRUE(result.load(std::memory_order_acquire));
}

TEST(EventQueueTest, remove_all_events_empties_queue)
{
    ReadyQueue queue(0u);
    for (uint32_t i = 0u; i < 50u; ++i)
    {
        Event evt = makeEvent(i);
        queue.push_event(evt);
    }
    Event high = makeEvent(100u, EventPriority::HighPrio);
    queue.push_event(high);

    queue.remove_all_events();
    EXPECT_FALSE(queue.has_pending());
    EXPECT_FALSE(queue.pop_event().is_valid());
}

//////////////////////////////////////////////////////////////////////////
// Doorbell wake-up
//////////////////////////////////////////////////////////////////////////

TEST(EventQueueTest, wait_event_wakes_on_push)
{
    ReadyQueue queue(0u);
    std::atomic<bool> woke{ false };
    std::thread consumer([&]
    {
        woke.store(queue.wait_event(areg::WAIT_INFINITE), std::memory_order_release);
    });

    std::this_thread::sleep_for(std::chrono::milliseconds(50));
    EXPECT_FALSE(woke.load(std::memory_order_acquire));  // still blocked: queue empty

    Event evt = makeEvent(1u);
    queue.push_event(evt);
    consumer.join();
    EXPECT_TRUE(woke.load(std::memory_order_acquire));
}

TEST(EventQueueTest, wait_event_wakes_on_exit)
{
    ReadyQueue queue(0u);
    std::atomic<bool> sawExit{ false };
    std::thread consumer([&]
    {
        queue.wait_event(areg::WAIT_INFINITE);
        sawExit.store(queue.is_exit_triggered(), std::memory_order_release);
    });

    std::this_thread::sleep_for(std::chrono::milliseconds(50));
    queue.exit_queue(true);
    consumer.join();
    EXPECT_TRUE(sawExit.load(std::memory_order_acquire));
}

TEST(EventQueueTest, armed_waiter_wakes_on_push_instead_of_doorbell)
{
    ReadyQueue queue(0u);
    CountingWaiter waiter;
    ASSERT_TRUE(queue.arm_waiter(waiter, true));

    Event evt = makeEvent(1u);
    queue.push_event(evt);
    EXPECT_EQ(waiter.wakes.load(), 1u);
    queue.disarm_waiter();

    // Nothing armed: a push reaches no waiter.
    Event other = makeEvent(2u);
    queue.push_event(other);
    EXPECT_EQ(waiter.wakes.load(), 1u);
}

TEST(EventQueueTest, arm_waiter_refuses_when_something_is_pending)
{
    ReadyQueue queue(0u);
    CountingWaiter waiter;
    Event evt = makeEvent(1u);
    queue.push_event(evt);

    EXPECT_FALSE(queue.arm_waiter(waiter, true));
    queue.disarm_waiter();

    // Without taking events a queued event does not end the wait, an exit does.
    EXPECT_TRUE(queue.arm_waiter(waiter, false));
    queue.disarm_waiter();
    queue.exit_queue(true);
    EXPECT_FALSE(queue.arm_waiter(waiter, false));
    queue.disarm_waiter();
    EXPECT_EQ(waiter.wakes.load(), 0u);
}

TEST(EventQueueTest, waiter_without_events_wakes_only_on_exit)
{
    ReadyQueue queue(0u);
    CountingWaiter waiter;
    ASSERT_TRUE(queue.arm_waiter(waiter, false));

    Event evt = makeEvent(1u);
    queue.push_event(evt);
    Event prio = makeEvent(2u, EventPriority::HighPrio);
    queue.push_event(prio);
    EXPECT_EQ(waiter.wakes.load(), 0u);

    queue.exit_queue(false);
    EXPECT_EQ(waiter.wakes.load(), 1u);
    queue.disarm_waiter();
}

//////////////////////////////////////////////////////////////////////////
// Multi-threaded stress
//////////////////////////////////////////////////////////////////////////

// The consumer blocks only in an armed waiter. A missed wake-up stalls it until the
// watchdog exit, leaving consumed < ITERS.
TEST(EventQueueTest, armed_waiter_no_lost_wakeup)
{
    ReadyQueue queue(0u);
    constexpr uint32_t ITERS{ 200000u };
    std::atomic<uint32_t> consumed{ 0u };
    CountingWaiter waiter;

    std::thread consumer([&]
    {
        for (;;)
        {
            if (queue.arm_waiter(waiter, true))
            {
                waiter.signal.lock(areg::WAIT_INFINITE);
            }

            queue.disarm_waiter();
            bool exit = false;
            for (;;)
            {
                Event evt = queue.pop_event();
                if (!evt.is_valid())
                    break;
                if (evt.is_exit_prio())
                {
                    exit = true;
                    break;
                }
                consumed.fetch_add(1u, std::memory_order_release);
            }
            if (exit)
                break;
        }
    });

    for (uint32_t i = 0u; i < ITERS; ++i)
    {
        Event evt = makeEvent(i);
        queue.push_event(evt);
    }

    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(30);
    while ((consumed.load(std::memory_order_acquire) < ITERS) && (std::chrono::steady_clock::now() < deadline))
        std::this_thread::yield();

    queue.exit_queue(true);
    consumer.join();

    EXPECT_EQ(consumed.load(std::memory_order_acquire), ITERS);
}


// Single producer drives one event at a time while the consumer blocks on
// wait_event(WAIT_INFINITE). A missed wake-up would stall the consumer until
// the watchdog exit fires, leaving consumed < ITERS and failing the test.
TEST(EventQueueTest, blocking_consumer_no_lost_wakeup)
{
    ReadyQueue queue(0u);
    constexpr uint32_t ITERS{ 200000u };
    std::atomic<uint32_t> consumed{ 0u };

    std::thread consumer([&]
    {
        for (;;)
        {
            queue.wait_event(areg::WAIT_INFINITE);
            bool exit = false;
            for (;;)
            {
                Event evt = queue.pop_event();
                if (!evt.is_valid())
                    break;
                if (evt.is_exit_prio())
                {
                    exit = true;
                    break;
                }
                consumed.fetch_add(1u, std::memory_order_release);
            }
            if (exit)
                break;
        }
    });

    for (uint32_t i = 0u; i < ITERS; ++i)
    {
        Event evt = makeEvent(i);
        queue.push_event(evt);
    }

    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(30);
    while ((consumed.load(std::memory_order_acquire) < ITERS) && (std::chrono::steady_clock::now() < deadline))
        std::this_thread::yield();

    queue.exit_queue(true);   // stop the consumer (real or watchdog wake-up)
    consumer.join();

    EXPECT_EQ(consumed.load(std::memory_order_acquire), ITERS);
}

// Many producers, single consumer: verify every event is delivered exactly once.
TEST(EventQueueTest, mpsc_stress_no_event_loss)
{
    constexpr uint32_t PRODUCERS{ 4u };
    constexpr uint32_t PER_PRODUCER{ 50000u };
    constexpr uint32_t TOTAL{ PRODUCERS * PER_PRODUCER };

    ReadyQueue queue(0u);   // unlimited capacity
    std::atomic<uint32_t> ready{ 0u };
    std::atomic<bool> go{ false };
    std::atomic<uint32_t> received{ 0u };
    std::atomic<bool> duplicate{ false };
    std::atomic<bool> outOfRange{ false };

    std::vector<std::thread> producers;
    for (uint32_t p = 0u; p < PRODUCERS; ++p)
    {
        producers.emplace_back([&, p]
        {
            ready.fetch_add(1u, std::memory_order_release);
            while (!go.load(std::memory_order_acquire))
                std::this_thread::yield();

            for (uint32_t i = 0u; i < PER_PRODUCER; ++i)
            {
                Event evt = makeEvent((p * PER_PRODUCER) + i);
                queue.push_event(evt);
            }
        });
    }

    std::vector<uint8_t> seen(TOTAL, 0u);   // consumer-thread-only; no data race
    std::thread consumer([&]
    {
        bool exit = false;
        while ((received.load(std::memory_order_relaxed) < TOTAL) && !exit)
        {
            queue.wait_event(areg::WAIT_INFINITE);
            for (;;)
            {
                Event evt = queue.pop_event();
                if (!evt.is_valid())
                    break;
                if (evt.is_exit_prio())
                {
                    exit = true;
                    break;
                }

                const uint32_t tag = evt.event_id();
                if (tag >= TOTAL)
                {
                    outOfRange.store(true, std::memory_order_relaxed);
                }
                else if (seen[tag] != 0u)
                {
                    duplicate.store(true, std::memory_order_relaxed);
                }
                else
                {
                    seen[tag] = 1u;
                    received.fetch_add(1u, std::memory_order_release);
                }
            }
        }
    });

    while (ready.load(std::memory_order_acquire) < PRODUCERS)
        std::this_thread::yield();
    go.store(true, std::memory_order_release);

    for (std::thread& t : producers)
        t.join();

    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(60);
    while ((received.load(std::memory_order_acquire) < TOTAL) && (std::chrono::steady_clock::now() < deadline))
        std::this_thread::yield();

    queue.exit_queue(true);   // stop the consumer (real or watchdog wake-up)
    consumer.join();

    EXPECT_FALSE(duplicate.load(std::memory_order_relaxed));
    EXPECT_FALSE(outOfRange.load(std::memory_order_relaxed));
    EXPECT_EQ(received.load(std::memory_order_acquire), TOTAL);
}

//////////////////////////////////////////////////////////////////////////
// Lane lifecycle
//////////////////////////////////////////////////////////////////////////

TEST(EventQueueTest, no_lanes_before_acquire)
{
    EventQueue queue(0u);
    Event evt = makeEvent(1u);

    EXPECT_FALSE(queue.push_event(evt));
    EXPECT_TRUE(evt.is_valid());            // rejected, so the caller keeps it
    EXPECT_FALSE(queue.has_pending());
    EXPECT_FALSE(queue.pop_event().is_valid());
}

TEST(EventQueueTest, acquire_lanes_reports_whether_the_queue_holds_its_lanes)
{
    EventQueue queue(32u);
    EXPECT_TRUE(queue.acquire_lanes());
    queue.close_lanes();
    EXPECT_TRUE(queue.acquire_lanes());
    Event event = makeEvent(5u);
    EXPECT_TRUE(queue.push_event(event));
    EXPECT_EQ(queue.pop_event().event_id(), 5u);

    struct NullQueue : public EventQueue
    {
        NullQueue() noexcept : EventQueue(areg::NullTag{}) { }
    } nullQueue;
    EXPECT_FALSE(nullQueue.acquire_lanes());
}

TEST(EventQueueTest, queue_without_lanes_ends_its_consumer_on_either_exit)
{
    for (bool exitNow : { false, true })
    {
        EventQueue queue(32u);
        EXPECT_FALSE(queue.has_pending());
        EXPECT_FALSE(queue.pop_event().is_valid());
        EXPECT_FALSE(queue.wait_event(0u));

        queue.exit_queue(exitNow);
        EXPECT_TRUE(queue.has_pending()) << "exitNow " << exitNow;
        EXPECT_TRUE(queue.wait_event(areg::WAIT_INFINITE)) << "exitNow " << exitNow;
        EXPECT_TRUE(queue.pop_event().is_exit_prio()) << "exitNow " << exitNow;
        Event output[2];
        ASSERT_EQ(queue.pop_events(output, 2u), 1u) << "exitNow " << exitNow;
        EXPECT_TRUE(output[0].is_exit_prio());
    }
}

TEST(EventQueueTest, batch_without_lanes_refuses_and_compacts_every_valid_event)
{
    EventQueue queue(32u, true);
    Event batch[4]
    {
          makeEvent(1u, EventPriority::CriticalPrio)
        , Event{ }
        , makeEvent(2u, EventPriority::HighPrio)
        , makeEvent(3u)
    };
    EXPECT_EQ(queue.push_events(batch, 4u), 3u);
    EXPECT_EQ(batch[0].event_id(), 1u);
    EXPECT_EQ(batch[1].event_id(), 2u);
    EXPECT_EQ(batch[2].event_id(), 3u);
    EXPECT_EQ(batch[1].event_priority(), EventPriority::HighPrio);
    EXPECT_FALSE(batch[3].is_valid());
    EXPECT_FALSE(queue.has_pending());

    Event empty[2]{ };
    EXPECT_EQ(queue.push_events(empty, 2u), 0u);
    EXPECT_EQ(queue.push_events(nullptr, 2u), 0u);
    EXPECT_EQ(queue.push_events(batch, 0u), 0u);
}

TEST(EventQueueTest, batch_skips_empty_slots_and_keeps_priorities_on_the_priority_lane)
{
    ReadyQueue queue(32u, true);
    Event normal = makeEvent(1u);
    ASSERT_TRUE(queue.push_event(normal));
    Event batch[5]
    {
          Event{ }
        , makeEvent(2u, EventPriority::CriticalPrio)
        , Event{ }
        , makeEvent(3u, EventPriority::HighPrio)
        , makeEvent(4u)
    };
    EXPECT_EQ(queue.push_events(batch, 5u), 0u);

    for (uint32_t expected : { 2u, 3u, 1u, 4u })
    {
        EXPECT_EQ(queue.pop_event().event_id(), expected);
    }

    EXPECT_FALSE(queue.has_pending());
}

TEST(EventQueueTest, batch_with_an_empty_slot_among_priority_events_queues_every_valid_event)
{
    ReadyQueue queue(32u, true);
    Event batch[3]{ makeEvent(1u, EventPriority::CriticalPrio), Event{ }, makeEvent(2u, EventPriority::HighPrio) };
    EXPECT_EQ(queue.push_events(batch, 3u), 0u);
    EXPECT_EQ(queue.pop_event().event_id(), 1u);
    EXPECT_EQ(queue.pop_event().event_id(), 2u);
    EXPECT_FALSE(queue.has_pending());
}

TEST(EventQueueTest, batch_of_empty_slots_queues_and_refuses_nothing)
{
    ReadyQueue queue(32u, true);
    Event batch[2]{ Event{ }, Event{ } };
    EXPECT_EQ(queue.push_events(batch, 2u), 0u);
    EXPECT_FALSE(queue.has_pending());
}

TEST(EventQueueTest, closed_queue_refuses_priority_events_of_a_try_push_and_a_batch_and_keeps_them_with_the_caller)
{
    ReadyQueue queue(32u, true);
    queue.exit_queue(false);
    ASSERT_TRUE(queue.is_closed());

    Event high = makeEvent(1u, EventPriority::HighPrio);
    EXPECT_EQ(queue.try_push_event(high), EventQueue::PushResult::Refused);
    EXPECT_TRUE(high.is_valid());
    EXPECT_EQ(high.event_id(), 1u);

    Event batch[2]{ makeEvent(2u, EventPriority::CriticalPrio), makeEvent(3u) };
    EXPECT_EQ(queue.push_events(batch, 2u), 2u);
    EXPECT_EQ(batch[0].event_id(), 2u);
    EXPECT_EQ(batch[1].event_id(), 3u);
    EXPECT_TRUE(queue.pop_event().is_exit_prio());
}

TEST(EventQueueTest, full_lossless_queue_with_a_requested_exit_refuses_a_try_push_instead_of_asking_to_wait)
{
    ReadyQueue queue(areg::QUEUE_MIN_RING_CAPACITY, false, FULL_WAIT_MS);
    for (uint32_t i = 0u; i < areg::QUEUE_MIN_RING_CAPACITY; ++i)
    {
        Event evt = makeEvent(i);
        ASSERT_TRUE(queue.push_event(evt));
    }

    queue.exit_queue(true);
    Event late = makeEvent(1000u);
    EXPECT_EQ(queue.try_push_event(late), EventQueue::PushResult::Refused);
    EXPECT_TRUE(late.is_valid());
}

TEST(EventQueueTest, batch_exit_after_an_empty_slot_sets_the_sticky_exit)
{
    ReadyQueue queue(32u, true);
    Event batch[3]
    {
          Event{ }
        , makeEvent(9u, EventPriority::ExitPrio)
        , makeEvent(1u)
    };
    EXPECT_EQ(queue.push_events(batch, 3u), 0u);
    EXPECT_TRUE(queue.is_exit_triggered());
    EXPECT_TRUE(queue.pop_event().is_exit_prio());
    queue.reset_exit();
    queue.acquire_lanes();
    EXPECT_EQ(queue.pop_event().event_id(), 1u);
    EXPECT_FALSE(queue.pop_event().is_valid());
}

TEST(EventQueueTest, try_push_without_lanes_preserves_the_refused_event)
{
    EventQueue queue(32u, true);
    Event event = makeEvent(73u, EventPriority::HighPrio);
    EXPECT_EQ(queue.try_push_event(event), EventQueue::PushResult::Refused);
    EXPECT_TRUE(event.is_valid());
    EXPECT_EQ(event.event_id(), 73u);
    EXPECT_EQ(event.event_priority(), EventPriority::HighPrio);
    EXPECT_FALSE(queue.has_pending());
}

TEST(EventQueueTest, try_push_exit_sets_sticky_exit_without_filling_a_lane)
{
    ReadyQueue queue(32u, true);
    Event normal = makeEvent(1u);
    ASSERT_TRUE(queue.push_event(normal));
    Event exit = makeEvent(99u, EventPriority::ExitPrio);
    EXPECT_EQ(queue.try_push_event(exit), EventQueue::PushResult::Queued);
    EXPECT_TRUE(queue.is_exit_triggered());
    EXPECT_TRUE(queue.pop_event().is_exit_prio());
    EXPECT_TRUE(queue.pop_event().is_exit_prio());
    queue.reset_exit();
    queue.acquire_lanes();
    EXPECT_EQ(queue.pop_event().event_id(), 1u);
    EXPECT_FALSE(queue.pop_event().is_valid());
}

TEST(EventQueueTest, mixed_batch_compacts_only_refused_normals_and_keeps_all_priorities)
{
    ReadyQueue queue(32u, true);
    for (uint32_t i = 0u; i < 31u; ++i)
    {
        Event event = makeEvent(100u + i);
        ASSERT_TRUE(queue.push_event(event));
    }
    Event batch[5]
    {
          makeEvent(1u, EventPriority::CriticalPrio)
        , makeEvent(2u, EventPriority::HighPrio)
        , makeEvent(3u)
        , makeEvent(4u)
        , makeEvent(5u)
    };
    ASSERT_EQ(queue.push_events(batch, 5u), 2u);
    EXPECT_EQ(batch[0].event_id(), 4u);
    EXPECT_EQ(batch[1].event_id(), 5u);
    EXPECT_EQ(batch[0].event_priority(), EventPriority::NormalPrio);
    EXPECT_EQ(batch[1].event_priority(), EventPriority::NormalPrio);
    Event output[35];
    ASSERT_EQ(queue.pop_events(output, 35u), 34u);
    EXPECT_EQ(output[0].event_id(), 1u);
    EXPECT_EQ(output[1].event_id(), 2u);
    for (uint32_t i = 0u; i < 31u; ++i)
    {
        EXPECT_EQ(output[2u + i].event_id(), 100u + i);
    }
    EXPECT_EQ(output[33].event_id(), 3u);
    EXPECT_FALSE(queue.has_pending());
}

TEST(EventQueueTest, remove_matching_class_from_both_lanes_preserves_survivor_order)
{
    ReadyQueue queue(32u, true);
    for (EventPriority priority : { EventPriority::HighPrio, EventPriority::CriticalPrio, EventPriority::NormalPrio })
    {
        Event removed = makeEvent(7u, priority);
        ASSERT_TRUE(queue.push_event(removed));
    }
    Event first = makeEvent(1u, EventPriority::HighPrio);
    Event second = makeEvent(2u, EventPriority::HighPrio);
    Event third = makeEvent(3u);
    ASSERT_TRUE(queue.push_event(first));
    ASSERT_TRUE(queue.push_event(second));
    ASSERT_TRUE(queue.push_event(third));
    queue.remove_events(7u);
    queue.remove_events(0xFFFFFFFFu);
    Event output[5];
    ASSERT_EQ(queue.pop_events(output, 5u), 3u);
    EXPECT_EQ(output[0].event_id(), 1u);
    EXPECT_EQ(output[1].event_id(), 2u);
    EXPECT_EQ(output[2].event_id(), 3u);
    EXPECT_FALSE(queue.has_pending());
}

TEST(EventQueueTest, remove_on_a_full_ring_keeps_the_survivors_ahead_of_a_blocked_producer)
{
    constexpr uint32_t REMOVED{ 0xFFFF'FFFEu };
    constexpr uint32_t LATE{ 1000u };
    ReadyQueue queue(areg::QUEUE_MIN_RING_CAPACITY, false, FULL_WAIT_MS);
    queue.set_consumer(areg::Thread::current_thread_id());
    for (uint32_t i = 0u; i < areg::QUEUE_MIN_RING_CAPACITY; ++i)
    {
        Event evt = makeEvent((i % 2u) == 0u ? REMOVED : i);
        ASSERT_TRUE(queue.push_event(evt));
    }

    std::atomic<bool> result{ false };
    std::thread producer([&]
    {
        Event evt = makeEvent(LATE);
        result.store(queue.push_event(evt), std::memory_order_release);
    });

    std::this_thread::sleep_for(std::chrono::milliseconds(100));
    queue.remove_events(REMOVED);
    producer.join();
    EXPECT_TRUE(result.load(std::memory_order_acquire));
    for (uint32_t i = 1u; i < areg::QUEUE_MIN_RING_CAPACITY; i += 2u)
    {
        EXPECT_EQ(queue.pop_event().event_id(), i);
    }

    EXPECT_EQ(queue.pop_event().event_id(), LATE);
    EXPECT_FALSE(queue.has_pending());
}

// Reproduces the defect: removing events took the kept ones out of the ring and pushed them back,
// so a producer could take the freed slots and a kept event had no place to return to.
TEST(EventQueueTest, remove_under_steady_producers_keeps_each_producer_in_order)
{
    constexpr uint32_t REMOVED{ 0xFFFF'FFFEu };
    constexpr uint32_t PRODUCERS{ 4u };
    constexpr uint32_t PER_PRODUCER{ 5'000u };
    ReadyQueue queue(areg::QUEUE_MIN_RING_CAPACITY, false, FULL_WAIT_MS);
    queue.set_consumer(areg::Thread::current_thread_id());
    std::vector<std::thread> producers;
    for (uint32_t id = 0u; id < PRODUCERS; ++id)
    {
        producers.emplace_back([&queue, id]
        {
            for (uint32_t i = 0u; i < PER_PRODUCER; ++i)
            {
                Event removed = makeEvent(REMOVED);
                Event kept = makeEvent((id << 24u) | i);
                static_cast<void>(queue.push_event(removed));
                static_cast<void>(queue.push_event(kept));
            }
        });
    }

    uint32_t next[PRODUCERS]{ };
    uint32_t received{ 0u };
    bool ordered{ true };
    while (received < (PRODUCERS * PER_PRODUCER))
    {
        queue.remove_events(REMOVED);
        const Event evt{ queue.pop_event() };
        if (evt.is_valid() && (evt.event_id() != REMOVED))
        {
            const uint32_t id{ (evt.event_id() >> 24u) % PRODUCERS };
            ordered = ordered && ((evt.event_id() & 0x00FF'FFFFu) == next[id]);
            ++next[id];
            ++received;
        }
    }

    for (std::thread & producer : producers)
    {
        producer.join();
    }

    EXPECT_TRUE(ordered);
}

TEST(EventQueueTest, remove_keeps_the_order_across_the_end_of_the_ring)
{
    constexpr uint32_t CAPACITY{ 32u };
    constexpr uint32_t REMOVED{ 0xFFFF'FFFEu };
    ReadyQueue queue(CAPACITY, true);
    for (uint32_t i = 0u; i < 20u; ++i)
    {
        Event evt = makeEvent(i);
        ASSERT_TRUE(queue.push_event(evt));
        EXPECT_TRUE(queue.pop_event().is_valid());
    }

    for (uint32_t i = 0u; i < CAPACITY; ++i)
    {
        Event evt = makeEvent((i % 3u) == 0u ? REMOVED : i);
        ASSERT_TRUE(queue.push_event(evt));
    }

    queue.remove_events(REMOVED);
    for (uint32_t i = 0u; i < CAPACITY; ++i)
    {
        if ((i % 3u) != 0u)
        {
            EXPECT_EQ(queue.pop_event().event_id(), i);
        }
    }

    EXPECT_FALSE(queue.has_pending());
}

TEST(EventQueueTest, remove_of_every_event_frees_the_whole_ring)
{
    constexpr uint32_t CAPACITY{ 32u };
    constexpr uint32_t REMOVED{ 0xFFFF'FFFEu };
    ReadyQueue queue(CAPACITY, true);
    for (uint32_t i = 0u; i < CAPACITY; ++i)
    {
        Event evt = makeEvent(REMOVED);
        ASSERT_TRUE(queue.push_event(evt));
    }

    queue.remove_events(REMOVED);
    EXPECT_FALSE(queue.has_pending());
    for (uint32_t i = 0u; i < CAPACITY; ++i)
    {
        Event evt = makeEvent(i);
        ASSERT_TRUE(queue.push_event(evt));
    }

    Event refused = makeEvent(CAPACITY);
    EXPECT_FALSE(queue.push_event(refused));
    for (uint32_t i = 0u; i < CAPACITY; ++i)
    {
        EXPECT_EQ(queue.pop_event().event_id(), i);
    }
}

TEST(EventQueueTest, remove_without_a_match_leaves_a_full_ring_full_and_in_order)
{
    constexpr uint32_t CAPACITY{ 32u };
    ReadyQueue queue(CAPACITY, true);
    for (uint32_t i = 0u; i < CAPACITY; ++i)
    {
        Event evt = makeEvent(i);
        ASSERT_TRUE(queue.push_event(evt));
    }

    queue.remove_events(0xFFFF'FFFEu);
    Event refused = makeEvent(CAPACITY);
    EXPECT_FALSE(queue.push_event(refused));
    for (uint32_t i = 0u; i < CAPACITY; ++i)
    {
        EXPECT_EQ(queue.pop_event().event_id(), i);
    }
}

TEST(EventQueueTest, remove_on_a_closed_ring_changes_nothing)
{
    constexpr uint32_t REMOVED{ 0xFFFF'FFFEu };
    ReadyQueue queue(32u, true);
    Event first = makeEvent(REMOVED);
    Event second = makeEvent(1u);
    ASSERT_TRUE(queue.push_event(first));
    ASSERT_TRUE(queue.push_event(second));
    queue.close_lanes();
    queue.remove_events(REMOVED);
    EXPECT_EQ(queue.pop_event().event_id(), REMOVED);
    EXPECT_EQ(queue.pop_event().event_id(), 1u);
}

TEST(EventQueueTest, remove_without_lanes_does_nothing)
{
    EventQueue queue(32u, true);
    queue.remove_events(7u);
    EXPECT_FALSE(queue.has_pending());
}

TEST(EventQueueTest, zero_count_batch_operations_leave_the_input_and_queue_unchanged)
{
    ReadyQueue queue(32u, true);
    Event input = makeEvent(7u);
    EXPECT_EQ(queue.push_events(&input, 0u), 0u);
    EXPECT_TRUE(input.is_valid());
    EXPECT_FALSE(queue.has_pending());
    ASSERT_TRUE(queue.push_event(input));
    Event output = makeEvent(99u);
    EXPECT_EQ(queue.pop_events(&output, 0u), 0u);
    EXPECT_EQ(output.event_id(), 99u);
    EXPECT_TRUE(queue.has_pending());
    EXPECT_EQ(queue.pop_event().event_id(), 7u);
}

TEST(EventQueueTest, closed_queue_refuses_a_mixed_batch_without_losing_input_ownership)
{
    ReadyQueue queue(32u, true);
    queue.close_lanes();
    Event batch[3]
    {
          makeEvent(1u, EventPriority::CriticalPrio)
        , makeEvent(2u, EventPriority::HighPrio)
        , makeEvent(3u)
    };
    EXPECT_EQ(queue.push_events(batch, 3u), 3u);
    for (uint32_t i = 0u; i < 3u; ++i)
    {
        EXPECT_TRUE(batch[i].is_valid());
        EXPECT_EQ(batch[i].event_id(), i + 1u);
    }
    EXPECT_FALSE(queue.has_pending());
    EXPECT_FALSE(queue.pop_event().is_valid());
}

TEST(EventQueueTest, release_lanes_stops_taking_events)
{
    ReadyQueue queue(0u);
    Event queued = makeEvent(7u);
    EXPECT_TRUE(queue.push_event(queued));

    queue.release_lanes();                  // drops the queued event with the ring

    Event evt = makeEvent(8u);
    EXPECT_FALSE(queue.push_event(evt));
    EXPECT_TRUE(evt.is_valid());
    EXPECT_FALSE(queue.pop_event().is_valid());
}

TEST(EventQueueTest, lanes_reacquired_after_release)
{
    ReadyQueue queue(0u);
    Event first = makeEvent(11u);
    EXPECT_TRUE(queue.push_event(first));

    queue.release_lanes();
    queue.acquire_lanes();
    queue.reset_exit();                     // the owner dispatcher does this when it restarts

    Event second = makeEvent(12u);
    EXPECT_TRUE(queue.push_event(second));

    Event out = queue.pop_event();
    ASSERT_TRUE(out.is_valid());
    EXPECT_EQ(out.event_id(), 12u);         // the pre-release event is gone
    EXPECT_FALSE(queue.pop_event().is_valid());
}

TEST(EventQueueTest, lanes_survive_a_restart_without_release)
{
    // A dispatcher that stops keeps its ring: the acquire on restart is a no-op and
    // the queue works again once the owner cleared the exit flag.
    ReadyQueue queue(0u);
    Event first = makeEvent(11u);
    EXPECT_TRUE(queue.push_event(first));
    EXPECT_TRUE(queue.pop_event().is_valid());

    queue.exit_queue(true);
    queue.reset_exit();
    queue.acquire_lanes();

    Event second = makeEvent(12u);
    EXPECT_TRUE(queue.push_event(second));

    Event out = queue.pop_event();
    ASSERT_TRUE(out.is_valid());
    EXPECT_EQ(out.event_id(), 12u);
}

TEST(EventQueueTest, start_after_a_drained_exit_keeps_the_queue_closed)
{
    // Reproduces the defect: a stop asked between the two starts of a component thread was
    // undone by the second start, so a steady producer kept the drained exit from ending.
    ReadyQueue queue(0u);
    Event first = makeEvent(1u);
    EXPECT_TRUE(queue.push_event(first));

    queue.exit_queue(false);
    EXPECT_TRUE(queue.acquire_lanes());
    EXPECT_TRUE(queue.is_closed());

    Event late = makeEvent(2u);
    EXPECT_FALSE(queue.push_event(late));
    EXPECT_TRUE(late.is_valid());
    EXPECT_EQ(queue.try_push_event(late), EventQueue::PushResult::Refused);

    Event out = queue.pop_event();
    ASSERT_TRUE(out.is_valid());
    EXPECT_EQ(out.event_id(), 1u);
    EXPECT_TRUE(queue.pop_event().is_exit_prio());
}

TEST(EventQueueTest, start_after_an_exit_now_keeps_the_queue_closed)
{
    // Reproduces the defect: a start after an immediate exit opened the queue again, so it
    // accepted events that the exit then dropped.
    ReadyQueue queue(0u);
    queue.exit_queue(true);
    EXPECT_TRUE(queue.acquire_lanes());
    EXPECT_TRUE(queue.is_closed());

    Event late = makeEvent(3u);
    EXPECT_FALSE(queue.push_event(late));
    EXPECT_TRUE(queue.pop_event().is_exit_prio());
}

TEST(EventQueueTest, exit_before_the_first_start_keeps_new_lanes_closed)
{
    // Reproduces the defect: lanes allocated after an exit request were open, so the queue
    // took events after its dispatcher was asked to stop.
    EventQueue queue(0u);
    queue.exit_queue(false);
    EXPECT_TRUE(queue.acquire_lanes());
    EXPECT_TRUE(queue.is_closed());

    Event late = makeEvent(4u);
    EXPECT_FALSE(queue.push_event(late));
    EXPECT_TRUE(queue.pop_event().is_exit_prio());

    queue.reset_exit();
    EXPECT_TRUE(queue.acquire_lanes());
    EXPECT_FALSE(queue.is_closed());
    EXPECT_TRUE(queue.push_event(late));
    EXPECT_EQ(queue.pop_event().event_id(), 4u);
}

TEST(EventQueueTest, start_racing_an_exit_always_ends_closed)
{
    // An exit and a start of the same queue run at the same time; the exit always wins.
    constexpr uint32_t ROUNDS{ 500u };
    for (uint32_t round = 0u; round < ROUNDS; ++round)
    {
        ReadyQueue queue(0u);
        queue.close_lanes();
        std::thread starter([&queue]()
        {
            static_cast<void>(queue.acquire_lanes());
        });

        queue.exit_queue((round & 1u) != 0u);
        starter.join();

        ASSERT_TRUE(queue.is_closed()) << "round " << round;
        Event late = makeEvent(round);
        ASSERT_FALSE(queue.push_event(late)) << "round " << round;
    }
}

TEST(EventQueueTest, close_lanes_shuts_out_live_producers)
{
    // The guarantee the owner dispatcher needs: once close_lanes() returns, no producer
    // is inside the ring and none can get in, even under a live push storm.
    constexpr uint32_t PRODUCERS{ 4u };
    constexpr uint32_t CLOSED_ATTEMPTS{ 64u };

    ReadyQueue               queue(64u, false, 50u);
    std::atomic<uint32_t>    ready{ 0u };
    std::atomic<uint32_t>    acceptedAfterClose{ 0u };
    std::atomic<bool>        closed{ false };
    std::vector<std::thread> producers;

    for (uint32_t p = 0u; p < PRODUCERS; ++p)
    {
        producers.emplace_back([&]()
        {
            ready.fetch_add(1u, std::memory_order_release);
            for (uint32_t attempts = 0u; attempts < CLOSED_ATTEMPTS; )
            {
                // Only pushes begun after observing closure must be refused.
                const bool beganClosed{ closed.load(std::memory_order_acquire) };
                Event evt = makeEvent(1u);
                const bool taken{ queue.push_event(evt) };
                if (beganClosed)
                {
                    ++attempts;
                    if (taken)
                        acceptedAfterClose.fetch_add(1u, std::memory_order_relaxed);
                }
            }
        });
    }

    while (ready.load(std::memory_order_acquire) < PRODUCERS)
        std::this_thread::yield();

    // Let the storm build, draining so the producers keep getting slots.
    for (uint32_t i = 0u; i < 2000u; ++i)
        static_cast<void>(queue.pop_event());

    queue.close_lanes();
    closed.store(true, std::memory_order_release);

    EXPECT_TRUE(queue.is_closed());
    Event evt = makeEvent(2u);
    EXPECT_FALSE(queue.push_event(evt));
    EXPECT_TRUE(evt.is_valid());                // refused, so the caller keeps it

    Event high = makeEvent(3u, EventPriority::HighPrio);
    EXPECT_FALSE(queue.push_event(high));       // the priority lane is shut too

    for (std::thread& t : producers)
        t.join();

    EXPECT_EQ(acceptedAfterClose.load(std::memory_order_relaxed), 0u);

    // Reopening restores service on the same ring.
    queue.acquire_lanes();
    EXPECT_FALSE(queue.is_closed());
    queue.remove_all_events();                  // the storm left the small ring full
    Event again = makeEvent(4u);
    EXPECT_TRUE(queue.push_event(again));
    EXPECT_EQ(queue.pop_event().event_id(), 4u);
}

TEST(EventQueueTest, mpsc_stress_across_lane_cycle)
{
    // release_lanes() is quiescent-only. Run a full many-producer round, release the
    // lanes while nothing is inside the queue, acquire them again and repeat: the
    // second round must lose nothing either.
    constexpr uint32_t PRODUCERS   { 4u };
    constexpr uint32_t PER_PRODUCER{ 20000u };
    constexpr uint32_t TOTAL       { PRODUCERS * PER_PRODUCER };

    ReadyQueue queue(0u);

    auto oneRound = [&queue]() -> uint32_t
    {
        std::atomic<uint32_t> received{ 0u };
        std::atomic<bool>     go      { false };

        std::thread consumer([&queue, &received]()
        {
            while (received.load(std::memory_order_relaxed) < TOTAL)
            {
                Event evt{ queue.pop_event() };
                if (evt.is_valid())
                    received.fetch_add(1u, std::memory_order_relaxed);
                else
                    std::this_thread::yield();
            }
        });

        std::vector<std::thread> producers;
        for (uint32_t p = 0u; p < PRODUCERS; ++p)
        {
            producers.emplace_back([&queue, &go]()
            {
                while (!go.load(std::memory_order_acquire))
                    std::this_thread::yield();

                for (uint32_t i = 0u; i < PER_PRODUCER; ++i)
                {
                    Event evt = makeEvent(i);
                    while (!queue.push_event(evt))
                        std::this_thread::yield();
                }
            });
        }

        go.store(true, std::memory_order_release);
        for (std::thread& t : producers)
            t.join();

        consumer.join();
        return received.load(std::memory_order_relaxed);
    };

    EXPECT_EQ(oneRound(), TOTAL);

    // Every producer joined and the consumer drained, so the queue is quiet here.
    queue.release_lanes();
    Event rejected = makeEvent(1u);
    EXPECT_FALSE(queue.push_event(rejected));

    queue.acquire_lanes();
    EXPECT_EQ(oneRound(), TOTAL);
}

//////////////////////////////////////////////////////////////////////////
// A dispatcher thread posting to its own full queue
//////////////////////////////////////////////////////////////////////////

//!< The value of an event posted to the self-posting dispatcher.
class SpData
{
public:
    SpData() = default;
    explicit SpData(int value) : mValue(value) {}
    SpData(const SpData & src) = default;
    SpData & operator = (const SpData & src) = default;

    inline int value() const { return mValue; }

private:
    int mValue{ 0 };
};

AREG_DECLARE_EVENT(SpData, SpEvent, SpEventConsumer);

namespace
{
    //!< How long a producer blocks on the full ring of the test dispatcher.
    constexpr uint32_t                  _selfWaitMs{ 120'000u };

    //!< A post that returns later than this has waited for a slot.
    constexpr long long                 _selfLimitMs{ _selfWaitMs / 2u };

    //!< A call that makes no progress for this long fails the test.
    constexpr std::chrono::seconds      _selfWaitLimit{ 60 };

    //!< Milliseconds since the given point.
    long long _since_ms(const std::chrono::steady_clock::time_point & start)
    {
        return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - start).count();
    }

    //!< A dispatcher thread with the smallest ring that blocks a producer when it is full.
    class SpDispatcher : public areg::DispatcherThread
    {
    public:
        explicit SpDispatcher(const char * name)
            : areg::DispatcherThread(name, areg::DEFAULT_STACK_SIZE, areg::QUEUE_MIN_RING_CAPACITY, areg::Bool::False, _selfWaitMs)
        {
        }

        bool post_event(areg::Event & eventElem) override
        {
            return areg::EventDispatcher::post_event(eventElem);
        }

        //! Starts the thread and waits until it accepts events.
        bool start_ready()
        {
            if (start(areg::WAIT_INFINITE) == false)
                return false;

            const auto until{ std::chrono::steady_clock::now() + _selfWaitLimit };
            while ((is_ready() == false) && (std::chrono::steady_clock::now() < until))
            {
                std::this_thread::yield();
            }

            return is_ready();
        }
    };

    //!< On the event with value 0, fills its own ring, posts once more, then keeps the ring full.
    class SpListener : public SpEventConsumer
    {
    public:
        explicit SpListener(SpDispatcher & dispatcher, std::shared_future<void> release)
            : mDispatcher   ( dispatcher )
            , mRelease      ( release )
        {
        }

        std::atomic<uint32_t>   mOwn        { 0u };
        std::atomic<uint32_t>   mForeign    { 0u };
        std::atomic<long long>  mPostMs     { -1 };
        std::atomic<uint32_t>   mFilled     { 0u };
        std::atomic<bool>       mPosted     { true };
        std::promise<void>      mFull;

        void process_event(const SpData & data) final
        {
            if (data.value() == 1)
            {
                mOwn.fetch_add(1u);
                return;
            }
            else if (data.value() == 2)
            {
                mForeign.fetch_add(1u);
                return;
            }

            for (uint32_t i = 0u; i < areg::QUEUE_MIN_RING_CAPACITY; ++i)
            {
                mFilled.fetch_add(SpEvent::send_event(SpData(1), *this, mDispatcher) ? 1u : 0u);
            }

            const auto start{ std::chrono::steady_clock::now() };
            mPosted = SpEvent::send_event(SpData(1), *this, mDispatcher);
            mPostMs = _since_ms(start);
            mFull.set_value();
            static_cast<void>(mRelease.wait_for(_selfWaitLimit));
        }

    private:
        SpDispatcher &              mDispatcher;
        std::shared_future<void>    mRelease;
    };
}

/**
 * \brief   A dispatcher thread that posts to its own full queue fails without waiting and send_event
 *          returns false, while another thread posting to the same full queue still waits.
 **/
TEST(EventQueueTest, dispatcher_post_to_own_full_queue_fails_at_once)
{
    SpDispatcher dispatcher("EqTest_selfpost");
    ASSERT_TRUE(dispatcher.start_ready());

    std::promise<void> release;
    SpListener listener(dispatcher, release.get_future().share());
    std::future<void> full{ listener.mFull.get_future() };

    ASSERT_TRUE(SpEvent::send_event(SpData(0), listener, dispatcher));
    ASSERT_EQ(full.wait_for(_selfWaitLimit), std::future_status::ready);
    EXPECT_LT(listener.mPostMs.load(), _selfLimitMs);
    EXPECT_EQ(listener.mFilled.load(), areg::QUEUE_MIN_RING_CAPACITY);
    EXPECT_FALSE(listener.mPosted.load());

    auto foreign = std::async(std::launch::async, [&listener, &dispatcher]()
        {
            return SpEvent::send_event(SpData(2), listener, dispatcher);
        });

    EXPECT_EQ(foreign.wait_for(std::chrono::milliseconds(100)), std::future_status::timeout);
    release.set_value();
    ASSERT_EQ(foreign.wait_for(_selfWaitLimit), std::future_status::ready);
    EXPECT_TRUE(foreign.get());

    // The foreign event is queued behind the own ones, so its arrival means all of them were delivered.
    const auto until{ std::chrono::steady_clock::now() + _selfWaitLimit };
    while ((listener.mForeign.load() == 0u) && (std::chrono::steady_clock::now() < until))
    {
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }

    EXPECT_EQ(listener.mForeign.load(), 1u);
    EXPECT_EQ(listener.mOwn.load(), areg::QUEUE_MIN_RING_CAPACITY);

    dispatcher.shutdown(areg::WAIT_INFINITE);
}

namespace
{
    //!< Offset of the enqueue cursor in an EventQueue, pinned by a static_assert in EventQueue.cpp.
    constexpr size_t    ENQUEUE_CURSOR_OFFSET   { 128u };

    //!< Top bit of the enqueue cursor, set while the queue is closed.
    constexpr size_t    CURSOR_CLOSED           { static_cast<size_t>(1u) << ((sizeof(size_t) * 8u) - 1u) };

    //!< Longest a close waits for a taken slot, EventQueue::CLOSE_WAIT_MS.
    constexpr long long CLOSE_BOUND_MS          { 1000 };

    //!< A close may use at most one part in this many of its wait as processor time.
    constexpr uint64_t  CLOSE_CPU_SHARE         { 5u };

    //!< Returns the enqueue cursor of a queue.
    std::atomic<size_t>& enqueue_cursor(EventQueue& queue)
    {
        return *reinterpret_cast<std::atomic<size_t>*>(reinterpret_cast<unsigned char*>(&queue) + ENQUEUE_CURSOR_OFFSET);
    }

    //!< Returns the processor time the calling thread has used, in microseconds.
    uint64_t close_thread_cpu_us()
    {
#if defined(_WIN32)
        FILETIME created{}, exited{}, kernel{}, user{};
        ::GetThreadTimes(::GetCurrentThread(), &created, &exited, &kernel, &user);
        const uint64_t k{ (static_cast<uint64_t>(kernel.dwHighDateTime) << 32) | kernel.dwLowDateTime };
        const uint64_t u{ (static_cast<uint64_t>(user.dwHighDateTime) << 32) | user.dwLowDateTime };
        return (k + u) / 10u;
#else   // !defined(_WIN32)
        struct timespec ts {};
        ::clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts);
        return static_cast<uint64_t>(ts.tv_sec) * 1000000u + static_cast<uint64_t>(ts.tv_nsec) / 1000u;
#endif  // defined(_WIN32)
    }
}

/**
 * \brief   A close waits for a producer that took a ring slot and has not filled it. It sleeps
 *          while it waits, gives up after its bound, and refuses every push from then on.
 **/
TEST(EventQueueTest, close_waits_for_a_slot_taken_before_it_until_the_bound_without_spinning)
{
    constexpr uint32_t PUSHED{ 3u };
    ReadyQueue queue(32u, true);
    for (uint32_t i = 0u; i < PUSHED; ++i)
    {
        Event evt = makeEvent(i);
        ASSERT_TRUE(queue.push_event(evt));
    }

    for (uint32_t i = 0u; i < PUSHED; ++i)
    {
        ASSERT_EQ(queue.pop_event().event_id(), i);
    }

    std::atomic<size_t>& cursor{ enqueue_cursor(queue) };
    ASSERT_EQ(cursor.load(), static_cast<size_t>(PUSHED));

    // A producer takes the next slot and has not filled it yet.
    cursor.fetch_add(1u);

    const uint64_t cpuStart { close_thread_cpu_us() };
    const auto     wallStart{ std::chrono::steady_clock::now() };
    queue.close_lanes();
    const long long wallMs  { std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - wallStart).count() };
    const uint64_t  cpuUs   { close_thread_cpu_us() - cpuStart };

    EXPECT_EQ(cursor.load(), static_cast<size_t>(PUSHED + 1u) | CURSOR_CLOSED);
    EXPECT_GE(wallMs, CLOSE_BOUND_MS);
    EXPECT_LE(cpuUs * CLOSE_CPU_SHARE, static_cast<uint64_t>(wallMs) * 1000u) << "cpu " << cpuUs << " us in " << wallMs << " ms";

    EXPECT_TRUE(queue.is_closed());
    Event late = makeEvent(9u);
    EXPECT_FALSE(queue.push_event(late));
    EXPECT_TRUE(late.is_valid());

    // The slot is given back, so releasing the lanes does not wait again.
    cursor.fetch_sub(1u);
}

namespace
{
    //!< The members of an EventQueue that lead to its ring, in the order they are declared.
    struct QueueHead
    {
        uint32_t            capacity;
        size_t              mask;
        bool                dropOnFull;
        uint32_t            waitMs;
        std::atomic<void*>  ring;
    };

    //!< The layout of one cell of the ring.
    struct alignas(AREG_MPSC_CELL_ALIGN) RingCell
    {
        std::atomic<size_t> sequence;
        Event               event;
#if defined(AREG_LATENCY_TRACE) && (AREG_LATENCY_TRACE)
        uint64_t            ltNs;
#endif  // defined(AREG_LATENCY_TRACE) && (AREG_LATENCY_TRACE)
    };

    //!< Returns the ring of a queue, or nullptr if the queue does not have the given capacity.
    RingCell* queue_ring(EventQueue& queue, uint32_t capacity)
    {
        const QueueHead& head{ *reinterpret_cast<const QueueHead*>(&queue) };
        if ((head.capacity != capacity) || (head.mask != static_cast<size_t>(capacity - 1u)))
            return nullptr;

        return static_cast<RingCell*>(head.ring.load());
    }
}

/**
 * \brief   A close returns only after a producer that took a ring slot before it has filled the
 *          slot, however long the producer takes.
 **/
TEST(EventQueueTest, close_returns_only_after_a_slot_taken_before_it_is_filled)
{
    constexpr uint32_t CAPACITY{ 32u };
    constexpr uint32_t PUSHED{ 3u };
    //!< The longest time the slot stays empty, several times the bound a close had on its wait.
    constexpr std::chrono::milliseconds HOLD{ 3 * CLOSE_BOUND_MS };

    ReadyQueue queue(CAPACITY, true);
    for (uint32_t i = 0u; i < PUSHED; ++i)
    {
        Event evt = makeEvent(i);
        ASSERT_TRUE(queue.push_event(evt));
    }

    for (uint32_t i = 0u; i < PUSHED; ++i)
    {
        ASSERT_EQ(queue.pop_event().event_id(), i);
    }

    RingCell* const ring{ queue_ring(queue, CAPACITY) };
    ASSERT_NE(ring, nullptr);
    for (uint32_t i = 0u; i < PUSHED; ++i)
    {
        ASSERT_EQ(ring[i].sequence.load(), static_cast<size_t>(i + CAPACITY));
    }

    ASSERT_EQ(ring[PUSHED].sequence.load(), static_cast<size_t>(PUSHED));

    std::atomic<size_t>& cursor{ enqueue_cursor(queue) };
    ASSERT_EQ(cursor.load(), static_cast<size_t>(PUSHED));

    // A producer takes the next slot and has not filled it yet.
    cursor.fetch_add(1u);

    std::atomic<bool> filled{ false };
    auto closer = std::async(std::launch::async, [&queue, &filled]()
        {
            queue.close_lanes();
            return filled.load(std::memory_order_acquire);
        });

    // The producer fills the slot when the close returns, or after the hold.
    static_cast<void>(closer.wait_for(HOLD));
    filled.store(true, std::memory_order_release);
    ring[PUSHED].sequence.store(static_cast<size_t>(PUSHED + 1u), std::memory_order_release);

    EXPECT_TRUE(closer.get()) << "the close returned while a slot taken before it was still empty";
    EXPECT_TRUE(queue.is_closed());
}
