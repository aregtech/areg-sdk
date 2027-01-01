# Areg Configuration File Reference (`areg.init`)

## Overview

`areg.init` is the single configuration file that controls the behavior of every Areg Framework application — logging, the message router and log collector endpoints, shared-buffer and message-queue defaults, and TCP/IP network tuning. It is a plain-text key-value file built on the Areg [persistence module](./../../framework/areg/persist).

This document is the **complete property reference**: every section and key, its purpose, type, valid values, default, and a usage example. If you are new to the file *syntax* and *storage model* (the `::`-separated keys, the read-only / writable / temporary tiers, wildcard resolution), read **[Key-Value Data Persistence](./05a-persistence-syntax.md)** first — this page assumes that foundation and focuses on *what each property does*.

The canonical, fully-commented default file ships at [`framework/areg/resources/areg.init`](./../../framework/areg/resources/areg.init).

---

## Table of Contents
1. [File Location and Loading](#1-file-location-and-loading)
2. [Key Anatomy and the Module Field](#2-key-anatomy-and-the-module-field)
3. [Quick Reference: All Properties](#3-quick-reference-all-properties)
4. [`config` Section — Global Runtime Settings](#4-config-section--global-runtime-settings)
5. [`log` Section — Logging](#5-log-section--logging)
6. [`service` / `router` / `logger` — Remote Services](#6-service--router--logger--remote-services)
7. [`net` Section — Network Tuning](#7-net-section--network-tuning)
8. [Worked Examples / Recipes](#8-worked-examples--recipes)
9. [Programmatic Access](#9-programmatic-access)
10. [Troubleshooting and Gotchas](#10-troubleshooting-and-gotchas)

---

## 1. File Location and Loading

By default the framework loads `./config/areg.init` (relative to the working directory) — the constant `areg::DEFAULT_CONFIG_FILE` in [`AppDefs.hpp`](./../../framework/areg/appbase/AppDefs.hpp).

Loading happens during application startup:

```cpp
Application::setup( /*startTracing*/ true
                  , /*startServicing*/ true
                  , /*startRouting*/ true
                  , /*startTimer*/ true
                  , /*startWatchdog*/ true
                  , /*configFile*/ areg::DEFAULT_CONFIG_FILE.data() );   // pass a custom path here
```

`Application::setup()` calls `Application::load_configuration()`, which reads the file into a [`ConfigManager`](./../../framework/areg/persist/ConfigManager.hpp). The parsed values are then consumed by:

| Consumer | Reads | Drives |
|----------|-------|--------|
| `LogConfiguration` | `log::…` | logging targets, layouts, scopes, file/remote settings |
| `ConnectionConfiguration` | `service::…`, `router::…`, `logger::…`, `net::…` | IPC endpoints, socket buffers |
| `Application` / dispatchers | `config::…` | shared-buffer block size, message-queue limits |

If the file is missing, applications fall back to the hard-coded compile-time defaults noted throughout this document, so an Areg application still runs without an `areg.init`.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 2. Key Anatomy and the Module Field

Every key is `section :: module :: property [:: position]`. The **module** field decides scope:

- `module = *` → **global default**, shared by all processes.
- `module = <process-name>` → **process-specific** value that overrides the global default for that one executable.
- A process loads only its own module entries plus the `*` entries; entries for *other* modules are ignored.
- `areg.init` is read-only: a process saves its changes to `<process-name>.init` in the same directory, and those values win over `areg.init` on the next start.

```text
log::*::scope::*           = DEBUG | SCOPE   # default for every application
log::mtrouter::scope::*    = NOTSET          # override: silence the router only
```

The `*` module is used for almost every key in the shipped file. You add process-specific overrides (`log::myapp::…`, `net::mtrouter::…`) below the globals. See [05a §4–5](./05a-persistence-syntax.md#4-storage-model-read-only-writable-temporary) for the precise resolution rules.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 3. Quick Reference: All Properties

| Key (with `*` module) | Value / type | Default | Purpose |
|---|---|---|---|
| `config::*::version` | version `x.y.z` | `2.0.0` | Configuration schema version |
| `config::*::default::blocksize` | bytes | `64` (0 = built-in) | SharedBuffer growth granularity |
| `config::*::queue::capacity` | count | `0` (built-in: 1024) | Dispatcher ring capacity. Bounds queued memory **and** small-message latency |
| `config::*::queue::timeout` | ms | `0` (built-in: 10000 release / unlimited debug) | How long a producer waits for a free slot |
| `config::*::queue::drop` | bool | `false` | Full-ring policy. `true` drops messages silently on **every** queue - prefer the per-thread parameter |
| `log::*::version` | version `x.y.z` | `2.0.0` | Logging schema version |
| `log::*::target` | list of `remote\|file\|debug\|db` | `remote\|file\|debug\|db` | Known/available log targets |
| `log::*::enable` | bool | `true` | Master logging switch for the module |
| `log::*::enable::remote` | bool | `true` | Enable remote (TCP) logging |
| `log::*::enable::file` | bool | `false` | Enable file logging |
| `log::*::enable::debug` | bool | `false` | Enable debug-console output |
| `log::*::enable::db` | bool | `false` | Enable database logging (effective for `logcollector` and `logobserver`, see §5.7) |
| `log::*::file::location` | path + masks | `./logs/%appname%_%time%.log` | Log file path |
| `log::*::file::append` | bool | `false` | Append vs. create-new on open |
| `log::*::remote::queue` | count | `100` (0 = no queue) | Buffered messages while collector offline |
| `log::*::remote::service` | service alias | `logger` | Which `service` block names the collector |
| `log::*::db::engine` … `password` | strings | (empty) | Database logging connection (see §5.7) |
| `log::logcollector::enable::db` | bool | `false` | Save the **collected** logs in a `.sqlog` database |
| `log::logcollector::db::engine` | engine name | `sqlite3` | Engine of the collector database |
| `log::logcollector::db::name` | file name + masks | `logcollector_%time%.sqlog` | File name of the collector database |
| `log::logcollector::db::location` | path | `./logs` | Directory of the collector database |
| `log::logobserver::enable::db` | bool | `true` | Save the observed logs in a `.sqlog` database |
| `log::logobserver::db::engine` | engine name | `sqlite3` | Engine of the observer database |
| `log::logobserver::db::name` | file name + masks | `log_%time%.sqlog` | File name of the observer database |
| `log::logobserver::db::location` | path | `./logs` | Directory of the observer database |
| `log::logobserver::db::queue` | MB | `256` | Received logs that may wait to be saved; when full, new logs are dropped and counted |
| `log::*::layout::enter` | format string | see §5.8 | Scope-entry line format |
| `log::*::layout::message` | format string | see §5.8 | Message line format |
| `log::*::layout::exit` | format string | see §5.8 | Scope-exit line format |
| `log::*::scope::<pattern>` | priorities | `DEBUG\|SCOPE` | Enable/disable scopes (see §5.9) |
| `service::*::list` | list of aliases | `router\|logger` | Remote services available to apps |
| `router::*::service` | executable name | `mtrouter` | Message-router process name |
| `router::*::connect` | transport list | `tcpip` | Supported router transports |
| `router::*::enable::tcpip` | bool | `true` | Enable router TCP/IP transport |
| `router::*::address::tcpip` | host/IP | `localhost` | Router address |
| `router::*::port::tcpip` | port | `8181` | Router TCP port |
| `logger::*::service` | executable name | `logcollector` | Log-collector process name |
| `logger::*::connect` | transport list | `tcpip` | Supported collector transports |
| `logger::*::enable::tcpip` | bool | `true` | Enable collector TCP/IP transport |
| `logger::*::address::tcpip` | host/IP | `localhost` | Collector address |
| `logger::*::port::tcpip` | port | `8282` | Collector TCP port |
| `net::MODULE::tcpip::sndbuf` | KB | 4096 (4 MB) | `SO_SNDBUF` size |
| `net::MODULE::tcpip::rcvbuf` | KB | 4096 (4 MB) | `SO_RCVBUF` size |
| `net::MODULE::tcpip::drain` | count | `128` | Send batch size, `0..128`. Bounds pinned batch memory; lowering it costs data rate |
| `net::MODULE::tcpip::pairs` | count | `0` (disabled) | Dedicated send/recv thread-pool pairs |
| `net::MODULE::tcpip::timeout` | ms | `0` (build default) | How long a peer that is reachable but takes no data keeps its connection. `0`: unlimited in a debug build, the `keepalive` time in a release build |
| `net::MODULE::tcpip::cache` | KB | `256` | Per-socket send/recv cache size |
| `net::MODULE::tcpip::keepalive` | s | `15` | Seconds until a silent peer is declared lost, idle or sending |

> "Default" is the value in the shipped `areg.init`; where the key is **absent**, the compile-time fallback (in parentheses) applies.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 4. `config` Section — Global Runtime Settings

### `config::*::version`
Schema version of the configuration file. Read with `ConfigManager::config_version()`. Used to validate/upgrade the file format. Current: `2.0.0`.

### `config::*::default::blocksize`
Growth granularity, **in bytes**, for [`SharedBuffer`](./../../framework/areg/base/SharedBuffer.hpp) allocations — the unit a buffer grows by, which reduces reallocation and fragmentation as event payloads are serialized.

- Shipped default: `64`.
- `0` → use the framework's built-in default block alignment.
- Accessor: `ConfigManager::buffer_block_size(module)`.

```text
config::*::default::blocksize  = 64    # align buffer growth to 64-byte blocks
```

### `config::*::queue::capacity`
Ring-buffer capacity of every dispatcher's event queue — the maximum number of events the queue can hold before it is considered full. The value is rounded up to the nearest power of two; the minimum enforced is 32.

- Shipped default: `0`.
- `0` → use the framework's built-in default (1024 slots).
- Accessor: `ConfigManager::queue_capacity(module)`.

```text
config::*::queue::capacity = 0    # built-in default (1024 slots)
config::*::queue::capacity = 512  # explicit 512-slot ring per dispatcher
```

**Out-of-range values.** Below 32 is raised to 32. Above 16,777,216 is treated as the "unlimited"
sentinel and resolves to the built-in default (1024) — not to the maximum. So `20000000` gives you
1024, not a huge ring.

**It is a memory setting.** The limit counts messages, not bytes, so the memory it bounds depends
entirely on your message size:

| capacity | with 1 KB messages | with 3 MB messages |
|---|---|---|
| 1024 (default) | ~1 MB | ~3 GB |

**It is also a latency setting, and this is easy to miss.** Messages leave the queue in order, so a
small message queued behind N large ones waits for all of them to reach the socket first:

```
worst-case delay of a small message  ~  capacity x message size / throughput
```

Measured with example 32 (`32_pubmixed`), a bulk stream of 1 048 576-byte blocks and small ping/pong on the
same connection:

| capacity | data queued ahead | bulk rate | ping p50 |
|---|---|---|---|
| 1024 (default) | 1.07 GB | 4046 MB/s | **258 ms** |
| 64 | 67 MB | 3728 MB/s | **39 ms** |

Lowering the ring 16x cut the small-message delay 6.6x and cost 7.9 % of the bulk rate.

**Recommendation.** If a connection carries large messages *and* small ones, compute
`capacity x message size / throughput` and lower `capacity` until that delay is acceptable. The
default of 1024 suits small messages; a service streaming megabyte blocks usually wants far less.

### `config::*::queue::timeout`
How long (in milliseconds) a producer blocks waiting for a free slot when the event queue is full, in **lossless** mode (`queue::drop = false`). After this timeout the producer is unblocked and the event is dropped as a last resort.

A thread that posts to **its own** full queue does not wait: only that thread frees a slot, so the event is dropped at once, an error is logged and `send_event` returns `false`. To post to your own thread when the queue may be full, use a high-priority event, which never waits for the ring.

- Shipped default: `0`.
- `0` → use the framework's built-in default: **10000 ms in a release build**, and effectively
  unlimited (~24 days) in a **debug** build, so that pausing a thread in the debugger cannot make
  the application lose a message.
- Has no effect when `queue::drop = true` (producers never block in drop-newest mode).
- Accessor: `ConfigManager::queue_wait_timeout(module)`.

```text
config::*::queue::timeout = 0      # built-in default
config::*::queue::timeout = 5000   # block up to 5 s before giving up
```

**Why the release default is 10 seconds.** A shorter wait is too close to normal operation:
example 32 under load recorded a producer waiting **4973 ms** for a free slot, which a 1000 ms limit
would have turned into a silently destroyed message. A connection whose peer takes no data at all
is closed after `net::*::tcpip::timeout` (release: the `keepalive` time, 15 s).

**Seeing it happen.** A wait longer than one second is reported in the log with its real duration.
Framework scopes are off by default, so enable them to see it:

```text
log::*::enable::file  = true
log::*::scope::areg_* = WARN | SCOPE ;
```

```text
WARN >>> Send queue was full: a producer waited [ 4973 ] ms for a free slot
```

That line is how you tell "a thread was paused in the debugger" apart from "the consumer is too
slow".

### `config::*::queue::drop`
Full-ring policy for every dispatcher's event queue.

| Value | Behaviour |
|---|---|
| `false` *(default)* | **Lossless** — producer blocks (up to `queue::timeout`) waiting for a free slot. Use when event delivery must be guaranteed. |
| `true` | **Drop-newest** — the incoming event is discarded when the ring is full; the producer never blocks. Use for high-rate telemetry or "latest-value wins" streams where losing intermediate events is acceptable. |

- Accessor: `ConfigManager::queue_drop_on_full(module)`.

```text
config::*::queue::drop = false   # lossless (default)
config::*::queue::drop = true    # drop-newest, producers never block
```

> **Leave this at `false` unless you know exactly what you are doing.** The key is global: it
> applies to *every* dispatcher queue in the process, including the ones carrying IPC service
> calls. Setting it to `true` to protect one high-rate telemetry stream also makes request,
> response and broadcast messages disappear silently, with every layer still reporting success.
>
> When only one thread should be best-effort, set it on **that thread** instead of globally: the
> `DispatcherThread`, `ComponentThread` and `WorkerThread` constructors take a `dropOnFull`
> parameter (`areg::Bool::True` / `False`), and an explicit value there overrides this key. That
> is the safe granularity; the configuration key is not.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 5. `log` Section — Logging

Logging is the largest section. Settings combine a **target** model (where logs go), **layouts** (how file lines are formatted), and **scopes** (which categories log, at what priority). For a task-oriented logging guide see **[Logging Configuration](./04a-logging-config.md)**.

### 5.1 `log::*::version`
Logging configuration schema version (`log_version()`). Current: `2.0.0`.

### 5.2 `log::*::target`
The set of log **targets** the build is aware of, as a `|`-list. Values: `remote`, `file`, `debug`, `db`. Read with `log_targets()`. This advertises the available outputs; whether each is *active* is controlled by the `enable::*` flags below.

```text
log::*::target = remote | file | debug | db
```

### 5.3 `log::*::enable` and `log::*::enable::<target>`

| Key | Meaning |
|---|---|
| `log::*::enable` | **Master** logging switch for the module (`logging_status()`). `false` silences everything. |
| `log::*::enable::remote` | Send logs to the remote log collector over TCP (`log_enabled(LogTarget::Remote)`). |
| `log::*::enable::file` | Write logs to a file (`log_enabled(LogTarget::File)`). |
| `log::*::enable::debug` | Emit to the platform debug console (Windows `OutputDebugString`, etc.). |
| `log::*::enable::db` | Write logs into a database (`log_enabled(LogTarget::Database)`). Effective for the **log collector** and the **log observer**; for an ordinary application see §5.7. |

```text
log::*::enable          = true     # master on
log::*::enable::remote  = true     # to log collector
log::*::enable::file    = false    # not to file
log::*::enable::debug   = false
log::*::enable::db      = false
```

Each flag is settable at runtime with `set_log_enabled(target, value, temporary)`.

### 5.4 `log::*::file::location`
Path of the log file when file logging is enabled. Supports **runtime masks** (see [§5.10](#510-file-path-masks)).

```text
log::*::file::location = ./logs/%appname%_%time%.log
```

### 5.5 `log::*::file::append`
`true` → append to an existing log file; `false` → create a fresh file on each start (`log_file_append()`).

### 5.6 Remote logging: `log::*::remote::queue`, `log::*::remote::service`

| Key | Default | Meaning |
|---|---|---|
| `log::*::remote::queue` | `100` | How many messages to buffer while the collector is unreachable. `0` = no queuing (drop/forward immediately). `remote_queue_size()`. |
| `log::*::remote::service` | `logger` | The `service` alias whose block (`logger::*::…`) holds the collector's address/port. |

### 5.7 Database logging: `log::*::db::*`

Database logging writes log records into an SQLite file with the extension `.sqlog` instead of a plain text file. The same key shape is used by three different kinds of process, and the outcome is **not** the same for all of them.

| Module | Effect of `enable::db = true` | Who writes the file |
|---|---|---|
| `logcollector` | ✅ Works. The **collected** logs of all connected applications are saved. | The log collector, see [Log Collector](./04d-logcollector.md) |
| `logobserver` | ✅ Works. The logs the observer received are saved. | The log observer, see [Log Observer](./04c-logobserver.md) |
| any other module | ⚠️ Nothing happens, unless the application registers a database engine itself in code with `areg::set_db_engine()`. The framework never registers one on its own. | Your application |

**Key positions**

| Position | Meaning | Used today |
|---|---|---|
| `engine` | Database engine. Only `sqlite3` is implemented, so always set it to `sqlite3`. Any other value switches the database off. | ✅ |
| `name` | File name of the database. Masks are allowed, e.g. `log_%time%.sqlog`. | ✅ |
| `location` | Directory of the file. Created if it is missing. Relative paths are resolved against the working directory of the process. | ✅ |
| `driver` | Driver library of a future engine. | ❌ reserved |
| `address` / `port` | Endpoint of a future database server. | ❌ reserved |
| `username` / `password` | Credentials of a future database server. | ❌ reserved |

Accessors: `log_database_property(position)` / `set_db_property(position, value)`.

> [!NOTE]
> The master switch of the module gates the database as well. If `log::<module>::enable = false`, then `enable::db = true` has no effect.

**Log collector: saving the collected logs**

```text
log::logcollector::enable::db   = true                        # switch the database on
log::logcollector::db::engine   = sqlite3                     # the only supported engine
log::logcollector::db::name     = logcollector_%time%.sqlog   # a new file on every start
log::logcollector::db::location = ./logs                      # directory of the file
```

The collector accepts a command line option that **overrides** `enable::db` for one run:

```bash
logcollector --log=db                                 # save, path taken from the file above
logcollector --log=db ./logs/session_%time%.sqlog     # save, explicit path
logcollector --log=nodb                               # never save, whatever the file says
```

Recording can also be started and stopped on a running collector with the console commands `--save [<path>]` and `--unsave`.

**Log observer: saving the observed logs**

```text
log::logobserver::enable::db   = true
log::logobserver::db::engine   = sqlite3
log::logobserver::db::name     = log_%time%.sqlog
log::logobserver::db::location = ./logs
```

Both files use the same table layout (`version`, `instances`, `scopes`, `logs`), so the same tools read both.

### 5.8 Layouts: `log::*::layout::{enter,message,exit}`

Layouts format **file** log output (they do not affect remote logging). Three layouts cover the message kinds: scope **enter**, normal **message**, scope **exit**.

```text
log::*::layout::enter   = %d: [ %t  %x.%z: Enter -->]%n
log::*::layout::message = %d: [ %t  %p >>> ] %m%n
log::*::layout::exit    = %d: [ %t  %x.%z: Exit <-- ]%n
```

**Format tokens**

| Token | Meaning | Example |
|------|---------|---------|
| `%a` | Logging object ID (assigned by collector) | `0x1234` |
| `%c` | Monotonic clock in milliseconds, unspecified start point | `123456` |
| `%d` | Date and time (full timestamp) | `2026-06-16 14:32:45` |
| `%e` | Module (process) ID | `5678` |
| `%m` | Message text (mutually exclusive with `%z`) | `Connection established` |
| `%n` | End-of-line (platform newline) | |
| `%p` | Priority | `INFO`, `DEBUG`, `WARN` |
| `%s` | Scope ID (numeric) | `42` |
| `%t` | Thread ID | `0x7f8a` |
| `%x` | Module / process name | `myapp` |
| `%y` | Thread name | `WorkerThread` |
| `%z` | Scope name (mutually exclusive with `%m`) | `myapp_Connection_connect` |

> If a layout is left unset, messages of that kind are not printed. The `logobserver` block in the shipped file uses an extended layout with `%a` to disambiguate sources when aggregating logs.

### 5.9 Log scopes and priorities: `log::*::scope::<pattern>`

A **scope** is a named logging category (typically `module_Class_method`). A scope key assigns one or more **priorities** to a scope or a family of scopes.

```text
log::*::scope::*                  = DEBUG | SCOPE   # all scopes, all apps
log::*::scope::areg_*             = NOTSET          # silence framework-internal scopes
log::myapp::scope::database_*     = INFO            # 'myapp' database scopes at INFO
log::myapp::scope::myapp_Conn_run = DEBUG | SCOPE   # one exact scope
```

**Priorities** (combine with `|`):

| Priority | Logs |
|---|---|
| `DEBUG` | DEBUG, INFO, WARN, ERROR, FATAL |
| `INFO` | INFO, WARN, ERROR, FATAL |
| `WARN` | WARN, ERROR, FATAL |
| `ERROR` | ERROR, FATAL |
| `FATAL` | FATAL only |
| `SCOPE` | Scope enter/exit boundaries (combine with a level, e.g. `DEBUG \| SCOPE`) |
| `NOTSET` | Disabled — silence the scope/group |

**Scope-name resolution** (most specific wins). For a scope `a_b_c_method`, `ScopeController` resolves its priority in this order:

1. **Exact** match — `log::*::scope::a_b_c_method`.
2. **Leaf-method group** (new `.`-form) — `log::*::scope::a_b_c.*`, where `.` separates the path from a snake_case method name so the method may itself contain underscores.
3. **Node groups**, right-to-left on `_` — `a_b_c_*`, then `a_b_*`, then `a_*`.
4. **Global** — `*`.

This means `areg_*` matches every scope beginning with `areg_`, and `*` is the catch-all default. Manage scopes programmatically with `module_log_scopes()`, `add_log_scope(name, prio)`, `remove_scope(name)`.

### 5.10 File path masks

Paths and file names in `file::location` and in the database `name` / `location` expand these at runtime:

| Mask | Expands to | Example result |
|---|---|---|
| `%appname%` | Application / module name | `myapp` |
| `%time%` | Current timestamp, `yyyy_mm_dd_hh_mm_ss_ms` | `2026_08_18_11_20_35_120` |
| `%user%` | Home directory of the current user | `C:\Users\alice`, `/home/alice` |

Each mask is expanded as often as it appears. They are the only three the framework expands; any other `%name%` is written into the path unchanged.

```text
./logs/%appname%_%time%.log          # relative, per-app, timestamped
%user%/logs/%appname%_%time%.log     # per-user, timestamped
/var/log/areg/%appname%.log          # absolute, per-app
```

> [!IMPORTANT]
> A relative path is resolved against the **working directory of the process**, not against the location of the executable. For a process started by systemd or by the Windows service manager, prefer an absolute path or `%user%`.

> [!NOTE]
> `%user%` resolves to the home directory of the account that **runs the process**. For a system service this is the service account (`SYSTEM` on Windows, `root` under systemd), not the interactive user. On a system that has no user home directory, `%user%` falls back to the current directory, so the mask never survives into the final path.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 6. `service` / `router` / `logger` — Remote Services

Areg's IPC relies on two infrastructure services: the **message router** (`mtrouter`, routes events between processes) and the **log collector** (`logcollector`, aggregates logs). Each is described by a *service block* referenced by an alias.

### `service::*::list`
The aliases of the remote services available to applications (`service_list()`).

```text
service::*::list = router | logger
```

### Service block shape
For each alias (`router`, `logger`, or your own), the following keys define the endpoint. These use the framework's generic `*::*::{service,connect,enable::*,address::*,port::*}` key shapes, so the same pattern works for any service alias:

| Key | router default | logger default | Meaning |
|---|---|---|---|
| `<alias>::*::service` | `mtrouter` | `logcollector` | Executable/process name of the service |
| `<alias>::*::connect` | `tcpip` | `tcpip` | Supported transport list (`tcpip` only today) |
| `<alias>::*::enable::tcpip` | `true` | `true` | Enable that transport |
| `<alias>::*::address::tcpip` | `localhost` | `localhost` | Host/IP of the service |
| `<alias>::*::port::tcpip` | `8181` | `8282` | TCP port |

```text
router::*::service        = mtrouter
router::*::connect        = tcpip
router::*::enable::tcpip  = true
router::*::address::tcpip = localhost     # 127.0.0.1 — change for a remote router
router::*::port::tcpip    = 8181

logger::*::service        = logcollector
logger::*::address::tcpip = localhost
logger::*::port::tcpip    = 8282
```

Accessors: `remote_service_name()`, `remote_service_connections()`, `remote_service_enable()`, `remote_service_address()`, `remote_service_port()` (and `set_service_*` mutators), addressable either by string alias or by `RemoteServiceKind` / `ConnectionType`. See **[Message Router](./03a-mtrouter.md)** for deployment details.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 7. `net` Section — Network Tuning

The `net` section tunes the TCP/IP transport. The key shape is:

```text
net :: MODULE :: TRANSPORT :: <knob>
```

- **MODULE** — a process name (`mtrouter`, `logcollector`) or `*` for all processes.
- **TRANSPORT** — `tcpip` (future: `udp`, `sm`). `*` matches any transport.

**Lookup order** for every `net` knob: module-specific entry → wildcard `*` entry → compile-time default.

| Knob | Unit | Shipped default | Compile-time fallback | Meaning |
|---|---|---|---|---|
| `sndbuf` | KB | `8192` (8 MB) for `mtrouter`/`*`; `2048` for `logcollector` | 4 MB | Socket `SO_SNDBUF` |
| `rcvbuf` | KB | same as `sndbuf` | 4 MB | Socket `SO_RCVBUF` |
| `drain` | count | `128` | `128` (`DEFAULT_DRAIN_LIMIT`) | Messages drained/sent per dispatcher wake-up |
| `pairs` | count | `0` | `0` | Dedicated send/recv thread-pair pool; `0` = shared threads |
| `timeout` | ms | `0` | `0`: unlimited in a debug build, `keepalive` in a release build | How long a peer that is reachable but takes no data keeps its connection |
| `cache` | KB | `256` | `256` (`DEFAULT_THREAD_CACHE`) | Per-socket send/recv cache size |
| `keepalive` | s | `15` | `15` (`SOCKET_KEEPALIVE_SEC`) | Seconds until a silent peer is declared lost, idle or sending, `6..3600` |

```text
net::mtrouter::tcpip::sndbuf     = 8192    # router 8 MB send buffer (raise for 3 MB+ frames)
net::mtrouter::tcpip::rcvbuf     = 8192
net::logcollector::tcpip::sndbuf = 2048    # log traffic is bursty but small
net::logcollector::tcpip::rcvbuf = 2048
net::*::tcpip::sndbuf            = 8192    # default for all other processes
net::*::tcpip::rcvbuf            = 8192
net::*::tcpip::drain             = 128
net::*::tcpip::pairs             = 0
net::*::tcpip::timeout           = 0       # build default
net::*::tcpip::cache             = 256
net::*::tcpip::keepalive         = 15
```

#### `drain` in detail - a memory setting, not a speed setting

`drain` is the largest number of messages a send thread may take out of its queue and write to the
socket in one go. Valid range is `0 .. 128`, where `0` means "use the built-in default" (128).
A larger value is clamped, because the batch arrays are fixed at that size and are never allocated.

One batch keeps **every message in it alive** until the whole batch has reached the socket, so a
send thread pins `drain x message size` of payload:

| drain | with 3 MB messages | with 64 KB messages |
|---|---|---|
| 128 (default) | ~400 MB | ~8 MB |
| 8 | ~24 MB | ~512 KB |

Lowering it therefore bounds memory, and **costs data rate**. Measured end to end on example 23:

| drain | cost vs default |
|---|---|
| 21 | about -2.6 % |
| 8 | about -3.0 % |
| 5 | about -3.6 % |
| 1 | about -14 % |

**Recommendation.** Leave it at `128` unless a target is memory constrained. Lower it only to bound
the pinned batch memory shown above, never in the hope of reducing latency - it does the opposite.
The value is resolved once, when a send thread starts, so changing it takes effect on the next
connection and costs nothing on the message path.

**Platform notes**

- `sndbuf`/`rcvbuf` are **not applied on Windows** — Windows TCP autotuning is used instead.
- On **Linux**, the kernel **doubles** the requested `SO_SNDBUF`/`SO_RCVBUF` internally; the value you set is the pre-doubling request.
- `timeout` is how long a peer that is reachable but takes no data keeps its connection: a process stopped in a debugger, or a router that stopped reading. `0`, the shipped value, is the build default: **unlimited in a debug build** and the `keepalive` time (15 s) in a release build. While debugging, the router's limit is the one that matters: a debug `mtrouter` never disconnects a paused application, and a release `mtrouter` serving an application that is being debugged needs `net::mtrouter::tcpip::timeout = 3600000`. The other way round, an application on Linux that is sending to a paused `mtrouter` is closed after the `keepalive` time even in a debug build, unless its own `timeout` is set: the same bound tells it that the router's host is gone. When the limit passes, the connection is closed and the application reconnects; every message that was not sent is reported as failed, and none arrives cut short.
- `mtrouter` never waits on one slow client. What a client's socket cannot take waits for that client alone, in order, while every other client is served at full rate. When a client's waiting data grows beyond its `sndbuf`, the router stops reading only from the applications whose messages go to that client, until the client has taken half of it. Nothing is lost, and every application that sends to other clients runs at full speed. A client beyond its `sndbuf` that takes nothing for one second is closed before `timeout` passes, and the applications that sent to it go on; it reconnects. So the memory the router spends on one slow client stays close to its `sndbuf`, plus the messages already queued for it.
- `logcollector` never holds back its log sources or its other observers for one slow observer. While an observer's waiting data is beyond its `sndbuf`, the log rows for that observer alone are dropped and counted, until it has taken half of it; it then receives a warning row from the log collector with the number of rows it missed. Other messages to an observer (connected instances, scopes, source states) are never dropped, and an observer is not disconnected for being slow.
- `keepalive` is the time after which a connection whose peer stopped answering is closed, idle or sending, the same on Linux, macOS and Windows. An idle connection finds out by keepalive probes. The framework sends 5 TCP keepalive probes: the first after `keepalive - 5 x interval` seconds of silence, then one every `interval = (keepalive - 5) / 5` seconds. A network outage shorter than about 80% of `keepalive - 5` is survived (about 8 s at the default 15). Raise it on links that drop out for longer (Wi-Fi roaming, VPN reconnects); lower it to notice a dead host sooner. A connection that is sending finds out when its data stays unacknowledged for `keepalive` seconds (on Linux `TCP_USER_TIMEOUT` in an application and a `TCP_INFO` check in `mtrouter`, `TCP_RXT_CONNDROPTIME` on macOS, `TCP_MAXRT` on Windows); without that bound Linux retransmits for about 15 minutes. A peer that answers but keeps its receive window closed, such as a process stopped in a debugger, is not a lost peer: `timeout` decides how long it keeps its connection.

Accessors: `network_sndbuf()`, `network_rcvbuf()`, `network_drain_limit()`, `network_pool_pairs()`, `network_timeout()`, `network_cache()`, `network_keepalive()`. See **[Network Tuning Troubleshooting](./07d-troubleshooting-network-tunning.md)**.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 8. Worked Examples / Recipes

### Enable file logging for one application
```text
# Globals keep file logging off; turn it on for 'myapp' only.
log::*::enable::file        = false
log::myapp::enable::file    = true
log::myapp::file::location  = ./logs/myapp_%time%.log
log::myapp::file::append    = false
```

### Quiet the framework, verbose your code
```text
log::*::scope::*            = NOTSET            # silence everything by default
log::myapp::scope::myapp_*  = DEBUG | SCOPE     # full detail for your own scopes
log::myapp::scope::areg_*   = NOTSET            # keep framework internals quiet
```

### Keep a permanent copy of all collected logs on disk
```text
# The log collector saves everything it receives, even when no observer is connected.
log::logcollector::enable::db   = true
log::logcollector::db::engine   = sqlite3
log::logcollector::db::name     = logcollector_%time%.sqlog
log::logcollector::db::location = /var/log/areg       # absolute: the service has its own working directory
```
For a single session, without editing the file: `logcollector --log=db ./logs/session_%time%.sqlog`.

### Point a process at a router on another host
```text
# Only this process talks to a remote router; others keep the localhost default.
router::myclient::address::tcpip = 192.168.1.50
router::myclient::port::tcpip    = 8181
```

### Tune socket buffers for large (multi-MB) frames
```text
net::mtrouter::tcpip::sndbuf = 16384   # 16 MB
net::mtrouter::tcpip::rcvbuf = 16384
net::myapp::tcpip::sndbuf    = 16384
net::myapp::tcpip::rcvbuf    = 16384
```

### Shared config for several processes
```text
# One file, conservative globals, selective per-app overrides.
log::*::scope::*           = NOTSET
log::*::enable::remote     = true
log::server::scope::*      = INFO | SCOPE
log::worker::scope::*      = WARN
log::mtrouter::scope::*    = NOTSET     # infrastructure stays silent
```

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 9. Programmatic Access

Every property has a typed accessor on [`ConfigManager`](./../../framework/areg/persist/ConfigManager.hpp), reachable via `Application::config_manager()`:

| Property family | Read | Write |
|---|---|---|
| Versions | `config_version()`, `log_version()` | — |
| Buffer block size | `buffer_block_size()` | — |
| Queue settings | `queue_capacity()`, `queue_wait_timeout()`, `queue_drop_on_full()` | — |
| Logging master / targets | `logging_status()`, `log_targets()`, `log_enabled()` | `set_logging_status()`, `set_log_enabled()` |
| Log file | `log_file_location()`, `log_file_append()` | `set_file_location()`, `set_file_append()` |
| Remote logging | `remote_queue_size()` | `set_remote_queue_size()` |
| Layouts | `log_layout_enter/message/exit()` | `set_layout_enter/message/exit()` |
| Scopes | `module_log_scopes()` | `add_log_scope()`, `remove_scope()` |
| DB | `log_database_property()` | `set_db_property()` |
| Services | `service_list()`, `remote_service_name/address/port/enable()` | `set_service_address/port/enable()` |
| Network | `network_sndbuf/rcvbuf/drain_limit/pool_pairs/timeout/cache()` | — |

For arbitrary keys (including your own), use the generic `property_value()` / `set_module_property()` calls and pass `temporary = true` for session-only changes. See **[05a §6–7](./05a-persistence-syntax.md#6-reading-and-writing-with-configmanager)**.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 10. Troubleshooting and Gotchas

- **Comment not recognized / line ignored** — comments must be `# ` (hash **+ space**). `#comment` is treated as a blank line. Inline comments need a space too: `port = 8181 # ok`.
- **My module's setting is ignored** — only `*` (global) and entries for the *running* process are loaded. A `log::otherapp::…` line is invisible to every process except `otherapp`.
- **My change wasn't saved** — entries set with `temporary = true` are intentionally excluded from `save_config()`. Also, setting a value *equal* to the read-only default removes the override (override-collapse) — that is expected and keeps the file minimal.
- **`db` logging does nothing in my application** — the `log::*::db::*` keys take effect only for `logcollector` and `logobserver`, which register an SQLite engine themselves. Any other process needs `areg::set_db_engine()` in its own code. See §5.7.
- **No `.sqlog` file appears for the collector** — check that the keys use the `logcollector` module and not `*`, that `db::engine` is `sqlite3`, that the master switch `log::logcollector::enable` is not `false`, and that the relative `location` points where you are looking. `logcollector --log=db` switches it on without editing the file.
- **Socket buffer size seems wrong on Windows** — `sndbuf`/`rcvbuf` are ignored there (OS autotuning). On Linux the kernel doubles your value.
- **Disconnects while debugging** — a debug build never disconnects a paused peer (`net::*::tcpip::timeout = 0`). A release `mtrouter` does, after the `keepalive` time: set `net::mtrouter::tcpip::timeout = 3600000` for the debugging session.
- **Values as lists** — use `|` for multi-value entries (`DEBUG | SCOPE`, `remote | file`). A trailing `;` is allowed but optional.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Further Reading

- **[Key-Value Data Persistence](./05a-persistence-syntax.md)** — syntax, storage model, and the `ConfigManager` API
- **[Logging Configuration](./04a-logging-config.md)** — scopes and priorities in practice
- **[Message Router (`mtrouter`)](./03a-mtrouter.md)** — IPC routing service
- **[Log Collector](./04d-logcollector.md)** · **[Log Observer](./04c-logobserver.md)** — log aggregation and monitoring
- **[Network Tuning](./07d-troubleshooting-network-tunning.md)** — socket buffer and throughput tuning
- **Default file**: [framework/areg/resources/areg.init](./../../framework/areg/resources/areg.init)
- **Keys source of truth**: [PersistenceDefs.hpp](./../../framework/areg/persist/PersistenceDefs.hpp)

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

Copyright © 2026-2027, Aregtech (Artak Avetyan), www.areg.tech, email: info[at]areg.tech
