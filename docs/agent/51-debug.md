# When it does not work

Find the symptom. The first cause listed for it is by far the most common. Starting
and stopping `mtrouter`, `logcollector` and `logobserver` is `50-running.md`.

---

## Look up the message you actually got

Match the text of the error, not your guess at its meaning. Each row is a substring
of what the tool printed.

| The message contains | Cause | Go to |
|---|---|---|
| `is not recognized`, or `command not found`, for `java`, `cmake` or a compiler | a prerequisite is missing | `../../AGENTS.md` section 3 |
| `CMake 3.25 or higher is required` | CMake is too old | `../../AGENTS.md` section 3 |
| `Could not find a package configuration file provided by "areg"` | the project does not find the SDK | `10-new-project.md`, or `../wiki/02b-cmake-integrate.md` |
| `Unknown CMake command "addServiceInterface"` | the areg CMake package was never included | `../wiki/02b-cmake-integrate.md` |
| `Nothing is generated`, or `Nothing was generated from the document`, before the compiler ran | the generator refused the document | "The generator refused the document" below |
| `cannot declare variable to be of abstract type` | a request is not implemented | "The provider does not compile" below |
| `no member named 'request_`, `no member named 'broadcast_`, `no member named 'set_` | the member name is invented, not derived | `20-service-interface.md` section 3 |
| `marked 'override' but does not override`, or `marked 'final'` on a member | the signature or the name does not match the generated one | `20-service-interface.md` section 3 |
| `no member named 'begin'`, or `'begin' was not declared`, on an areg container | areg containers have no iterators | `40-base-api.md` |
| `no member named` a camelCase name (`getValue`, `toString`) on an areg type | 2.0.0 made every public name snake_case | `api_help.py <Type> --class` |
| `undefined reference to \`areg::` | headers and library are different builds | "The build links against the wrong framework" below |
| `undefined reference` to **your own** class or function, from a file that plainly defines it | the `.cpp` defining it is named on no `addExecutable` line, so nothing compiled it | `10-new-project.md` section 3, and `check_contract.py` rule `P-15` |
| `No such file or directory` for a `...Base.hpp` | the generator did not run, or the path is wrong | "The generated code does not match the document" below |
| `No such file or directory` for **your own** header, spelt `src/Yours.hpp` | only generated headers carry a `src/` prefix; they live in a mirror tree. Include your own by name alone: `#include "Yours.hpp"` | `20-service-interface.md` section 3 |
| nothing at all: the consumer prints nothing and does not exit | it never connected | "The consumer never connects" below |
| nothing at all: a worker thread, a custom event handler or a watchdog never runs | it was never wired to a name that exists | "A worker thread or a custom event does nothing" below |
| an action on a nested `Final` state sees the composite's data, not the state the machine goes to | the `Final` entry runs before the `OnFinal` event leaves the composite | `22-state-machine.md`, and `check_contract.py` rule `108` |
| a component with several timers where `process_timer` runs but every branch is skipped | the branches compare `timer.name()` to the constructor string; the name is generated from it and never equal. Compare `&timer` to the member | `33-timers.md` section 2 |
| `RequestBusy` in a `request_*_failed` handler | the provider answers later without releasing the request first | `30-provider.md` section 3 |
| `RequestUnsupported` in a `request_*_failed` handler | provider and consumer were not built from one definition of the interface | `build_project.py`; restart every process |
| `MessageUndelivered` in a `request_*_failed` handler | the request did not reach the provider: the router connection is not up, a send failed, or the provider is not started, already stopped, or its queue refused it | "The consumer never connects" below |
| any other reason in a `request_*_failed` handler | -- | `api_help.py <reason>`: its cause, and whether to retry |
| a run that is correct up to one step and then stalls there, waiting for an attribute update | the value waited for is the one already held, or the phase waited for is not a value of the attribute at all: `OnChange` sent nothing | "An attribute update that is never sent" below |
| `Failed to bind`, or a second router that routes nothing | port 8181 is already held | `50-running.md` |
| a multi process run fails while `run_scenarios.py` says a router it did not start serves the port | that router may come from another areg build, which is not detected | stop it, use the project's own `build/bin/mtrouter` |

---
## Working out where it broke

Take these in order. Each one costs less than the one after it.

1. **Read the output.** A consumer that never prints has never connected; go to the
   first section of this page. A provider that never prints was never reached.
   `run_scenarios.py --verbose` prints every line each process wrote, and `--only
   <name>` narrows it to one scenario. That is how a temporary diagnostic printout
   comes back; starting the processes by hand to see it costs turns and leaves them
   running.
2. **Ask the generator.** A build that failed before the compiler ran means the
   generator refused the document: "The generator refused the document" below.
3. **Check the contract.** `check_contract.py` reads the same rules the pages state
   and reports the ones a build cannot see: a dependency string that matches no role,
   a request called in a constructor, a blocking handler, an invented member name.
4. **Turn on a scope.** Logging is off until a configuration file says otherwise, and
   that file is the one `main()` names, under `build/bin/config/` -- inside a `config/`
   subdirectory, not beside the executable. See `34-logging.md`. `log::*::scope::areg_calls_* = DEBUG ;`
   logs every service call with one number in both processes: the last line with it shows
   where the call was lost. If the handler ran, its logic is wrong: switch on its scope.
5. **Check the wiring, not the code.** Most silent failures are a role name that does
   not match, a `Category` that does not reach, or a missing `mtrouter` -- none of
   which the compiler can see.
6. **Compare with something that works.** Copy the nearest `recipes/` recipe, confirm
   it runs, then move your document into it one piece at a time.

Every command here has a Windows form: `python` for `python3`, and `.exe` after a program name.

---

## The generator refused the document

The generator validates a document before generating, so this is a defect in the
`.siml`, `.fsml` or `.dtml` file and never in the build.

Every finding opens `file:line:col:` and names its rule, so open the document there
rather than searching it for the named element. A `fix:` line follows where the tool
can compute something specific.

```
src/services/BadService.siml:10:71: error[6/RULE_UNRESOLVED_TYPE]: a data type that resolves to nothing
  the parameter [ thing ] of the request [ do_thing ] is declared as [ NoSuchType ]
  fix: declare it in a data type document, or use one of: bool, char, uint8, ...
```

`--format=json` writes the run as one document on stdout and nothing else, so the
stream always parses; each finding carries `rule`, `severity`, `line`, `column`,
`message`, `element` and `fix`. Use it rather than parsing the prose.

For the whole rule, give it the number in the brackets:

```bash
python3 <areg-sdk>/tools/explain_rule.py 6
python3 <areg-sdk>/tools/explain_rule.py --search "resolves to nothing"
```

The number carries the severity: bare is an error, plus 100 a warning, plus 200
information, so 4, 104 and 204 are different rules. `--list --document fsml` shows
every rule for one document type.

Without Python, the same registry is `tools/schema/rules.xml`, keyed by the number.

---

## The consumer never connects

`service_connected` is never called with a connected state. There is no error
message: this failure is silent by design.

| Cause | Check | Fix |
|---|---|---|
| The dependency string does not match the role name | Compare `REGISTER_DEPENDENCY("X")` with `BEGIN_REGISTER_COMPONENT("X", ...)` character for character | Make them equal |
| Multi process, and the router is not running | Is `mtrouter` running? | Start it before the applications |
| Multi process, but the service is `Private` | `Category` in the `.siml` | Set `Public`, regenerate, rebuild |
| The provider is not registered | Is there a `REGISTER_IMPLEMENT_SERVICE` line? | Add it |
| Two components claim one role name | Search the model for the name | Give each a unique name, or `areg::generate_name()` |
| A public provider is never served; both processes log `Duplicate role name` | Another process provides the same public role name | Give one of them another role name |

---

## The provider does not compile

```
error: cannot declare variable to be of abstract type 'ServiceProvider'
note: because the following virtual functions are pure within ...
```

Every request in the document is pure virtual in the generated base. The note names
the one you have not implemented, or whose signature does not match.

| Cause | Fix |
|---|---|
| A request is not overridden | Implement it; the name is `request_` plus the document's name as written |
| The signature differs | Copy the parameter types from the note; do not guess |
| The document changed and the code did not | Implement the new request, delete the removed one |

---

## Nothing happens and the application never exits

| Cause | Fix |
|---|---|
| Nothing ends the application | Call `quit_with(code)` when the work is done -- or `areg::Application::signal_quit()` in a program with no `quit_with()` |
| The consumer is waiting for a provider that never appears | See "The consumer never connects" |
| A handler is blocking | See below |

---

## An attribute update that is never sent

The step before it worked, so the connection and the subscription are fine. Under
`Notify="OnChange"` -- the default -- a `set_` to the value already held notifies
nobody. Nothing reports it: the documents generate, the code compiles, the run stops.

| Cause | Fix |
|---|---|
| The value returned to the one it already held | Wait on the response that caused it, not on the update |
| The phase waited for is no value of the attribute -- a `.fsml` state the enum does not name | Give the enum a value per phase a peer must tell apart. Once it names any of them `gen_docs.py` notes the rest |
| The update crossed the response that started the wait | Test the value in the response handler before waiting |

`Always` sends one on every `set_`, and is what an attribute waited on as an *event*
wants; `OnChange` is for one read as a *value*. `31-consumer.md` section 3.

---

## One thread stops responding

Every component in a thread shares one dispatcher. A handler that sleeps, loops, or
waits blocks all of them.

| Cause | Fix |
|---|---|
| A handler blocks | Move the work to a timer or another thread and answer later |
| A handler waits for another component in the same thread | Register them in different threads |

A request does not have to be answered inside its handler -- but releasing it first
is not optional. Call `unblock_current_request()`, carry the session it returns, and
give it to `prepare_response()` before the answer: `30-provider.md` section 3.

---

## The consumer quits whenever the provider restarts

The consumer treats a transient state as fatal. `Disconnected`, `ConnectionLost` and
`Failed` are transient and the framework reconnects by itself. Only `Rejected` and
`Shutdown` are terminal. See `31-consumer.md` section 3.

---

## An attribute or broadcast never arrives

| Cause | Fix |
|---|---|
| Never subscribed | Call `notify_on_<attribute>_update(true)` or `notify_on_broadcast_<name>(true)` inside `service_connected` |
| Subscribed before connecting | Subscribe only after `areg::is_service_connected(status)` is true |
| The provider never set the attribute | Set it once at startup |
| A broadcast fired once, before the subscription reached the provider | `notify_on_broadcast_<name>(true)` only **queues** the request; a broadcast sent before it arrives is gone, and the consumer waits for the next that never comes. State a consumer must not miss is an attribute: `05-design.md` |
| The value looks wrong on the first callback | The first notification can report the value as not valid. Check `areg::DataState` before using it |
| Resubscription after a reconnect | `service_connected` runs again; subscribe there, not once at construction |
| The line is missing and the process exited 0 | The consumer quit before the message arrived. Queued events are still delivered; one still crossing the router is not. Quit from the handler of the **last** message the step needs: `20-service-interface.md` |

---

## A worker thread or a custom event does nothing

Nothing here reports an error. Every one of these compiles, starts, and stays silent.

| Cause | Check | Fix |
|---|---|---|
| The worker consumer name is not the one the component answers to | Does the consumer take its name from `entry.mWorkerThreads[i].mConsumerName`? The component is asked for `<role>:<name>` | Take it from there. An unknown name returns `nullptr` and no worker starts |
| A custom event has no listener | Is there an `add_listener` for that event, in the thread that should receive it? | Register in the consumer's own thread; see `23-events.md` |
| A custom event is sent before its listener registers | Is `add_listener` after the service starts, or a worker's in `register_event_consumers()`? | `38-workers.md` |
| `AREG_DECLARE_EVENT_EX` names a thread that is not in the model | Compare the macro's thread name with `BEGIN_REGISTER_THREAD` | Make them equal; the automatic registration silently finds no thread |
| A watchdog timeout never bites | Does `areg::Application::setup()` start the service manager (its second argument, true by default) or pass `startWatchdog` true? | The watchdog manager starts with either; without both a timeout does nothing: `37-threads.md` section 1 |

`python3 <sdk>/tools/agent/check_contract.py . --strict` reports the first of these as `P-11`
and the last as `P-10` without building anything.

---

## The build links against the wrong framework

```
undefined reference to `areg::ScopeMessage::log_message(...) const'
```

The library and the headers come from different versions. A symbol exists but its
signature differs, so the mangled name does not match.

| Cause | Fix |
|---|---|
| A stale prebuilt library | Rebuild the framework, or point the project at the SDK you compiled against |
| Mixed build directories | Remove the build directory and configure again |

---

## The generated code does not match the document

Delete the generate directory (`build/generate/`) and build again. The generator skips files that are already
current, so a partial or interrupted run can leave old code in place. Passing `--force`
to the generator has the same effect.

---

## Getting more out of the application

Scopes: `34-logging.md` section 2, in full `../wiki/04a-logging-config.md`. Collected logs are plain SQLite; any
client can query them: `35-sqlog.md`, or `../wiki/04e-log-database-format.md`.
