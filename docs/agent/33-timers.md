# Periodic and delayed work

A generated provider declares its own in `design.json`, as `"timers"` of its interface,
`[{"name": "Retry", "timeout": 500, "repeat": 1, "start": false}]`: the generator writes
the rest, and a `timer_<name>` worksheet section. Delays that overlap, one per key such
as a request's session, are its `"instances"`: `gen_docs.py --rules timers`.

A component that has to do something repeatedly, or after a delay, owns a
`areg::Timer` and inherits `areg::TimerConsumer`. The timer fires on a dispatcher
thread, so the callback obeys the same rule as every handler: it must not block.

```cpp
#include "areg/component/Component.hpp"
#include "areg/component/ComponentThread.hpp"

#include "areg/component/Timer.hpp"
#include "areg/component/TimerConsumer.hpp"

class Worker final : public  areg::Component
                   , private areg::TimerConsumer
{
public:
    Worker(const areg::ComponentEntry & entry, areg::ComponentThread & owner)
        : areg::Component(entry, owner)
        , areg::TimerConsumer()
        , mTimer(static_cast<areg::TimerConsumer &>(self()), "WorkerTimer")
    {
        mTimer.start_timer(1000, static_cast<areg::DispatcherThread &>(owner),
                           areg::TimerBase::CONTINUOUSLY);
    }

protected:
    void process_timer(areg::Timer & timer) final
    {
        // Runs every 1000 ms on the component's own thread.
    }

private:
    areg::Timer mTimer;

    inline Worker & self()
    {   return (*this); }
};
```

---

## 1. Starting a timer

| Call | Meaning |
|---|---|
| `start_timer(ms, count)` | Fires on the thread that calls it |
| `start_timer(ms, thread, count)` | Fires on the named dispatcher thread |
| `stop_timer()` | Stops it; safe whether or not it is running |

`count` is how many times it fires: `areg::TimerBase::CONTINUOUSLY` until stopped,
without drift, or `areg::TimerBase::ONE_TIME` for one delayed call; one restarted in its
callback adds the callback's time to each period.

In a component prefer the three argument form with the owning `ComponentThread`:
it states where the callback runs. The constructor is handed that thread; anywhere
else, a component reaches its own with `master_thread()` -- `42-runtime-api.md` section 3,
which also gives a component's role name and address.

---

## 2. Rules

- **One `process_timer` for all timers, and you tell them apart by address.** A
  component with several timers gets one callback. Compare `&timer` against each member:

  ```cpp
  void process_timer(areg::Timer & timer) final
  {
      if      (&timer == &mWatchdog)    { ... }
      else if (&timer == &mResumeDelay) { ... }
  }
  ```

  **By name only as a fallback, and never against the string you constructed the timer
  with.** The constructor passes that string through `areg::generate_name()`, which
  appends a stamp, so `name()` returns `Watchdog_00065b1f_25d8fd3f` and `timer.name()
  == "Watchdog"` is never true. The two spellings that do work, when the address is
  not at hand:

  ```cpp
  if      (timer.name() == mWatchdog.name())     { ... }   // the name it holds
  else if (timer.name().starts_with("Watchdog")) { ... }   // the prefix you gave it
  ```

  Prefer the address: prefixes can collide.
- **Do not block in `process_timer`.** It runs on a dispatcher thread and stops every
  component of that thread while it runs.
- **A restart is one `start_timer()`.** On a running timer it cancels the previous
  run first, so no `stop_timer()` comes before it. A deadline on silence is a one-shot
  restarted on each arrival, not a short repeat polling a clock.
- **The timer must outlive its firing.** Keep it as a member, never a local.
- **A one-shot timer is not an alarm clock.** The callback arrives on a queue, so the
  delay is a minimum, not a guarantee.

---

## 3. What a timer is for

| Use it for | Do not use it for |
|---|---|
| Polling something that has no notification | Polling for a response; it arrives on its own |
| Retrying after a failed request | Sleeping inside a handler |
| Publishing an attribute on a schedule | Long computation; that belongs on its own thread |
| Giving up on what took too long, a response too | Ordering messages; the framework preserves order |

---

## 4. Before you move on

- [ ] The timer is a member of the component, not a local.
- [ ] The component inherits `areg::TimerConsumer` and overrides `process_timer`.
- [ ] `process_timer` does not block, sleep or loop for long.
- [ ] Several timers are told apart by address, never by a literal name.
