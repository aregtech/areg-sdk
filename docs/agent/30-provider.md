# Implement a service provider

Reference for a hand-written provider, and the sections `51-debug.md` cites. Not for
filling a marker: `gen_skeleton.py --app` wrote the provider.

A provider is your class inheriting `areg::Component` and the generated
`<Name>ProviderBase`: the component is the service, reached by its role name, and the
base is the interface it implements. It implements every request and answers with a
response.

Complete, working provider for the `HelloService` document in `20-service-interface.md`:
> `gen_skeleton.py --app` writes this class already, split the way the project is
> laid out: the declaration in `<Class>.hpp` and the bodies in `<Class>.cpp`, both in
> the process's own folder. The one block below is for reading, not for copying.


```cpp
#include "areg/base/areg_global.h"
#include "areg/appbase/Application.hpp"
#include "areg/component/Component.hpp"
#include "areg/component/ComponentThread.hpp"
#include "areg/logging/areg_log.h"
#include "src/services/HelloServiceProviderBase.hpp"

GLOBAL_LOG_SCOPE(hello_ServiceProvider, log);

class ServiceProvider final : public    areg::Component
                            , protected HelloServiceProviderBase
{
public:
    ServiceProvider(const areg::ComponentEntry & entry, areg::ComponentThread & owner)
        : areg::Component(entry, owner)
        , HelloServiceProviderBase(static_cast<areg::Component &>(*this))
    { }

protected:
    void request_hello_service(const areg::String & client) final
    {
        GLOBAL_INFO("Hello, %s", client.as_string());
        response_hello_service(true);
    }

private:
    inline ServiceProvider & self()
    {   return (*this); }
};
```

That is the whole pattern. Everything below is detail.

---

## 1. The two fixed parts

**The constructor signature is fixed.** The framework constructs your component
through the model, and passes exactly these two arguments:

```cpp
ServiceProvider(const areg::ComponentEntry & entry, areg::ComponentThread & owner)
```

**The provider base takes the component itself**, as `*this`:

```cpp
, HelloServiceProviderBase(static_cast<areg::Component &>(*this))
```

Copy both lines as they are. **A base initialiser takes `*this`, never `self()`**: a
member call made while a base is still being initialised is undefined behaviour, and
a sanitizer reports it. `self()` belongs in a *member* initialiser -- a timer, a
state machine -- which runs after every base.

---

## 2. What you must and may write

| Generated member | Obligation |
|---|---|
| `void request_<name>(params)` | **Must override.** It is pure virtual: the class does not compile until every request is implemented. |
| `void response_<name>(params)` | Call it to answer a request. |
| `void request_<name>_reject()` | Reject the call: the consumer's `request_<name>_failed` gets `RequestError`; `request_<name>_cancel()` cancels every open call (`RequestCanceled`). Only for a request with a response. |
| `void broadcast_<name>(params)` | Call it to notify every subscriber. |
| `void set_<attribute>(value)` | Call it to publish a new attribute value. |
| `bool is_<attribute>_valid()` | Ask whether the attribute has been set at least once. |
| `void invalidate_<attribute>()` | Mark the attribute invalid; subscribers are told. |
| `bool consumer_connected(const areg::ProxyAddress & client, areg::ServiceConnectionState status)` | May override; call the base first and return its result. Runs for each consumer that connects or leaves: `Disconnected` when it released its client, `ConnectionLost` (`areg::is_connection_lost`) when its process died or its connection broke. A generated provider gets it from the `"consumers"` block of its interface in `design.json`. |

Names come from the rule in `20-service-interface.md` section 3. Do not open the
generated header to find them.

---

## 3. Answering a request

A request handler may answer immediately, later, or never.

```cpp
void request_read_file(const areg::String & path) final
{
    // immediately
    response_read_file(read(path));
}
```

### Answering later

To answer after the handler has returned, the request must first be **released**.

**Only a request that declares a `Response` blocks**, and only until that response is
sent: a second call of it meanwhile, from any consumer including the same one, is
refused with `RequestBusy` and never reaches the handler. A request with no `Response`
never blocks and may be called again at once, so it needs none of what follows.

```cpp
void request_read_file(const areg::String & path) final
{
    const areg::SessionID session{ unblock_current_request() };  // let the next client in
    hand_to_worker(path, session);                               // returns at once
}

void on_worker_done(const areg::String & text, areg::SessionID session)
{
    if (prepare_response(session))      // false: the session was cancelled
    {
        response_read_file(text);
    }
}
```

`unblock_current_request()` returns the session (an `areg::SessionID`, a `uint32_t`)
that identifies this call; carry it
with the work and give it back to `prepare_response()` before sending the answer.
Both are `areg::StubBase` members, so a provider already has them.

**The session names one caller, and it is spent once.** `response_read_file()` after
`prepare_response(session)` reaches the client that opened that session and no other,
however many are waiting, and the session is invalid afterwards. Never keep proxy
addresses to route an answer yourself.

**Answer before returning, or unblock.** A handler that sends its response before it
returns -- including one that runs a state machine trigger, which is synchronous --
needs nothing. A handler that hands the work on and returns must unblock first, or
the second client is refused and nothing in the build says so. Worked examples:
`recipes/07-worker-events/`, and `examples/24_pubunblock` answers several clients
from a timer.

**Do not block inside a handler.** Handlers run on the component's dispatcher
thread, one at a time. A sleep or a long loop inside one handler stops every
component registered in that thread. Use a `Timer` or hand the work to another
thread and answer when it finishes.

---

## 4. Attributes

An attribute is a value the provider owns and consumers subscribe to. Setting it
notifies subscribers automatically; there is nothing to send.

```cpp
set_service_provider_state(PubSub::RunState::Running);   // subscribers are notified
```

Whether a subscriber hears about every `set_` or only about changes is decided in the
document by `Notify="Always"` or `Notify="OnChange"`, not in this code. Under
`OnChange`, setting an attribute to the value it already holds notifies nobody, so an
attribute a consumer waits on as an event wants `Always`.

Set every attribute once during startup. Until it is set it is invalid, and a
consumer that subscribes receives the state as invalid rather than a value.

---

## 5. One component, several services

A component may provide more than one service, and may provide and consume at the
same time. Inherit each base class:

```cpp
class Mixed final : public    areg::Component
                  , protected HelloServiceProviderBase
                  , protected StatusServiceProviderBase
                  , protected LoggerConsumerBase
```

Each provided service is declared with its own `REGISTER_IMPLEMENT_SERVICE` line in
the model. See `32-model.md`. Bases sharing a member name, or services sharing one
state machine: providers as members, `24-component.md`.

---

## 6. Before you move on

- [ ] Every `request_` of the document is overridden and marked `final`.
- [ ] The constructor takes `(const areg::ComponentEntry &, areg::ComponentThread &)`.
- [ ] The provider base is constructed with `static_cast<areg::Component &>(*this)`,
      not with `self()`.
- [ ] No handler blocks, sleeps, or loops for a long time.
- [ ] Every attribute is set at least once during startup.

Next: `32-model.md` to register the component.
