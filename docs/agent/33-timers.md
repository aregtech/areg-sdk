# Periodic and delayed work

Any component and any worker may own timers; each fires on its owner's thread. A generated
one declares them in `design.json`, `"timers": [{"name": "Retry", "timeout": 500,
"repeat": 1, "start": false}]`, and the generator writes the rest, and a `timer_<name>`
worksheet section. A provider's are on its interface, a consumer's there too with
`"owner": "consumer"`; with `"programs"`, a component that drives or watches has them on
its own entry, and a worker always on its `"workers"` entry. Delays that overlap, one per
key such as a request's session, are its `"instances"`: `gen_docs.py --rules timers`.

By hand, the owner has an `areg::Timer` member and inherits `areg::TimerConsumer`:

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
| `start_timer(ms, count)` | Fires on the calling thread, a dispatcher (component or worker); on any other, such as `main()`, returns false |
| `start_timer(ms, thread, count)` | Fires on the named dispatcher thread; callable from any thread |
| `stop_timer()` | Stops it; safe whether or not it is running |

`count` is how many times it fires: `areg::TimerBase::CONTINUOUSLY` until stopped,
without drift, or `areg::TimerBase::ONE_TIME` for one delayed call; one restarted in its
callback adds the callback's time to each period.

In a component prefer the three argument form with the owning `ComponentThread`. The
constructor is handed that thread; anywhere else it is `master_thread()`
(`42-runtime-api.md` section 3).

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
  == "Watchdog"` is never true; `timer.name() == mWatchdog.name()` is.
- **Do not block in `process_timer`**: it stops every component of its thread.
- **A restart is one `start_timer()`.** On a running timer it cancels the previous
  run first, so no `stop_timer()` comes before it. A deadline on silence is a one-shot
  restarted on each arrival, not a short repeat polling a clock.
- **The timer must outlive its firing.** Keep it as a member, never a local. Destroyed in
  its own `process_timer`, or with a firing queued, it aborts the process.
- **A firing already queued still arrives after `stop_timer()` or a restart.** Of a
  continuous timer, `timer.is_active()` is then false after a stop, and you decide. A
  one-shot is inactive in its normal firing too: check your own state or deadline.
- **The delay is a minimum, not a guarantee**: the callback arrives on a queue.

---

## 3. What a timer is for

| Use it for | Do not use it for |
|---|---|
| Polling something that has no notification | Polling for a response; it arrives on its own |
| Retrying after a failed request | Sleeping inside a handler |
| Publishing an attribute on a schedule | Long computation; that belongs on its own thread |
| Giving up on what took too long, a response too | Ordering messages; the framework preserves order |
