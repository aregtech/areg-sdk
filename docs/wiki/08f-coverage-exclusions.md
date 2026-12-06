# areg-sdk – Code coverage exclusions
## Which framework lines are left out of the coverage count, and why

Coverage counts a line only when a test runs it. A few lines can never run in a test, and the
framework marks them with `GCOVR_EXCL_START` ... `GCOVR_EXCL_STOP`. Logic is never excluded: a
line that a test can reach, with a fault injected if needed, stays in the count.

The share of excluded lines is kept below 1.5 % of the `framework/areg` lines.

---

## 1. What is excluded

A `default:` arm of a `switch` over an enumeration, whose only statement is `ASSERT(false)`. Every
enumerator has its own `case`, so the arm runs only when a caller passes a value outside the
enumeration, which the API forbids.

| File | Block | Platform |
|---|---|---|
| `ipc/private/ServiceEventConsumer.cpp` | two `default` arms of the client and server command switches | all |
| `ipc/private/RouterClient.cpp` | `default` arm of the registration notification switch | all |
| `logging/private/LoggingEvent.hpp` | `default` arm of `LoggingEventData::as_string()` | all |
| `logging/private/NetTcpLogger.cpp` | `default` arm of the received message switch | all |
| `logging/private/FileLogger.cpp` | `default` arm of the logged message type switch | all |
| `appbase/private/Application.cpp` | `default` arm of the application state switch | all |

### 1.1 Destructors of objects that live until the process ends

The service manager, the log manager, the timer and watchdog managers, the null dispatcher, the
logger client of the observer library and the router application are created once and never
deleted. Their destructors, and the destructors of the objects they hold as members, never run.

| File | Block | Platform |
|---|---|---|
| `component/private/ServiceManager.hpp` | `~ServiceManager()` | all |
| `component/private/SystemController.cpp` | `~SystemController()`, a member of the service manager | all |
| `ipc/private/RouterClient.hpp` | `~RouterClient()`, a member of the service manager | all |
| `logging/private/LogManager.hpp` | `~LogManager()` | all |
| `logging/private/NetTcpLogger.hpp` | `~NetTcpLogger()`, a member of the log manager | all |
| `component/private/TimerManagerBase.cpp` | `~TimerManagerBase()`, base of the timer and watchdog managers | all |
| `component/private/DispatcherThread.cpp` | `~NullDispatcherThread()` | all |
| `areglogger/client/private/LoggerClient.hpp` | `~LoggerClient()` | all |
| `mtrouter/app/MultitargetRouter.hpp` | `~MultitargetRouter()` | all |

### 1.2 Code with no caller

| File | Block | Why nothing reaches it | Platform |
|---|---|---|---|
| `logging/private/DebugOutputLogger.cpp` | `write(const SharedBuffer&)`, `ensure_size()`, `write_view()` | protected overrides of a final class; the layouts call only `write(const uint8_t*, uint32_t)` | all |
| `component/private/ServiceManagerEvents.cpp` | `write(const SharedBuffer&)`, `flush()`, `ensure_size()`, `write_view()` of the checked stream | the types streamed into it write only raw bytes | all |
| `base/private/posix/SocketMultiplexerPosix.cpp` | the wakeup arm of the cached batch in `wait()` | the batch is filled only from registered sockets, and `register_socket()` refuses the wakeup pipe | Cygwin and other POSIX without epoll or kqueue |
| `base/private/win32/SocketMultiplexerWin32.cpp` | the wakeup arm of the cached batch in `wait()` | the batch is filled only from registered sockets, and `register_socket()` refuses the wakeup socket | Windows |

## 2. What is not excluded

- A branch after a failing system call or a failing allocation. The tests in
  `tests/fault-inject` make `socket`, `bind`, `listen`, `connect`, `send`, `recv`, `epoll_ctl`,
  `open`, `read`, `write`, `pthread_create`, `posix_spawnp` and `operator new(std::nothrow)`
  fail on Linux, and the branch is counted when the test reaches it.
- The lines of `win32/` and `macos/`. They are excluded only when the coverage of their own
  platform proves them unreachable.

## 3. Marker format

```cpp
default:
    // GCOVR_EXCL_START: unreachable default arm
    ASSERT(false);
    break;
    // GCOVR_EXCL_STOP
```
