# Areg SDK Examples

```
This document is part of the Areg SDK and describes its example projects.
Copyright (c) 2017-2026, Aregtech (Artak Avetyan)
Contact: info[at]areg.tech
Website: https://www.areg.tech
```

---

## Introduction

The **Areg SDK** is a framework for building **high-performance, real-time, and distributed applications**. It excels in:

* 🧵 **Multithreading** – Efficient handling of concurrent tasks within a single process.
* 🚀 **Multiprocessing / IPC** – Seamless inter-process communication across distributed systems.
* ⚙️ **Service Discovery & Fault-Tolerance** – Automatic service registration, recovery, and resilient operation.
* ⏱ **Event-Driven Architecture** – Real-time event handling with **timers**, **state-machines**, and **worker threads**.

This repository contains **example projects** illustrating Areg SDK capabilities. Each example provides practical insights into building scalable, robust, and efficient applications.

---

## Quick Start – Build & Run

> [!IMPORTANT]
> **Requirements:** Ensure you have **CMake 3.20+** or **MSVS 2019+**. Ensure you have **Java17+** on your machine for code generator.

1. **Clone the Repository**

```bash
git clone https://github.com/aregtech/areg-sdk.git
cd areg-sdk
```

2. **Build with CMake**

```bash
cmake -B ./build
cmake --build ./build -j 20
```

> [!NOTE]
> By default, `AREG_EXAMPLES` is `ON` to include examples. For advanced build options, see [Building Areg SDK with CMake](./../docs/wiki/01b-cmake-build.md).

3. **Build with Visual Studio**

```console
MSBuild ./areg-sdk.sln
```

### Developer Notes

* **IPC Projects**: Multiprocessing examples require **mtrouter** for inter-process communication.
* **Fault-Tolerance**: Services work reliably regardless of startup order due to automatic discovery and recovery.
* **Generated Projects**: Projects with names `NN_generated` are created from **Service Interface** (`.siml`) documents during build.
* **Windows-only Projects**: [20\_winchat](./20_winchat/) requires **MFC** and MSVC/ClangCL compilers.

---

## Example Projects

| Project                                | Scope              | Highlights                         | Key Feature / Solution                                                                                              |
| -------------------------------------- | ------------------ | ---------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| [01\_minimalrpc](./01_minimalrpc/)     | 🧵 Multithreading  | Object RPC, Minimal Setup          | Minimal thread-to-thread RPC with auto-discovery; provider handles request and signals app quit.                    |
| [02\_minimalipc](./02_minimalipc/)     | 🚀 Multiprocessing | IPC, Minimal Setup                 | Demonstrates minimal inter-process communication setup; illustrates message exchange across processes via mtrouter. |
| [03\_helloservice](./03_helloservice/) | 🚀 Multiprocessing | Service/Client, Threading Model    | Introduces service creation and client-server interactions; flexible threading and process models for IPC.          |
| [04\_hellothread](./04_hellothread/)   | 🧵 Multithreading  | Thread Lifecycle                   | Demonstrates thread creation, management, and synchronization; prints "Hello World!" in a separate thread.          |
| [05\_buffer](./05_buffer/)             | 🧵 Multithreading  | Shared Memory, Serialization       | Shows how to serialize data into a shared buffer, pass it between threads, and deserialize it in another thread.    |
| [06\_file](./06_file/)                 | 🧵 Multithreading  | File Handling                      | Demonstrates reading, writing, copying, and deleting files in text and binary formats across threads.               |
| [07\_logging](./07_logging/)           | 🧵 Multithreading  | Logging, Tracing                   | Shows application method call tracing and message logging for debugging and runtime analysis.                       |
| [08\_timer](./08_timer/)               | 🧵 Multithreading  | Timers, Real-Time Events           | Demonstrates one-shot, periodic, and continuous timers for real-time event handling in threads.                     |
| [09\_threads](./09_threads/)           | 🧵 Multithreading  | Event Dispatching, Threads         | Illustrates creating custom event dispatching threads for real-time multithreaded applications.                     |
| [10\_sync](./10_sync/)                 | 🧵 Multithreading  | Mutex, Events                      | Demonstrates synchronization primitives (mutexes, events) for safe multithreaded operations.                        |
| [11\_service](./11_service/)           | 🧵 Multithreading  | Service Provider                   | Shows single-threaded service provider creation and deployment within an application model.                         |
| [12\_svcmulti](./12_svcmulti/)         | 🧵 Multithreading  | Service Reuse                      | Demonstrates service reuse across multiple threads and processes within an application model.                       |
| [13\_locsvc](./13_locsvc/)             | 🧵 Multithreading  | Local Service                      | Introduces a local service; demonstrates Service Provider and Consumer communication in a single process.           |
| [14\_locmesh](./14_locmesh/)           | 🧵 Multithreading  | Service Mesh                       | Shows a mesh of local services communicating across multiple threads for real-time interactions.                    |
| [15\_pubsvc](./15_pubsvc/)             | 🚀 Multiprocessing | Public Service, IPC                | Demonstrates a public service provider and client communication across processes using Object RPC.                  |
| [16\_pubmesh](./16_pubmesh/)           | 🚀 Multiprocessing | Mesh of Public Services            | Illustrates a networked mesh of public and local services with IPC and process-level integration.                   |
| [17\_pubtraffic](./17_pubtraffic/)     | 🚀 Multiprocessing | Dynamic Model, Events              | Demonstrates dynamic application model creation and event handling in a multi-process IPC system.                   |
| [18\_pubworker](./18_pubworker/)       | 🚀 Multiprocessing | Worker Threads, Custom Events      | Shows worker thread usage for handling custom events in multithreaded IPC scenarios.                                |
| [19\_pubfsm](./19_pubfsm/)             | 🚀 Multiprocessing | FSM, State-Driven                  | Implements a finite state machine to control public service behavior with IPC support.                              |
| [20\_winchat](./20_winchat/)           | 🚀 Multiprocessing | Windows Chat, Real-Time            | Demonstrates a Windows-based chat application using IPC with fault-tolerant public services.                        |
| [21\_locwatchdog](./21_locwatchdog/)   | 🧵 Multithreading  | Watchdog, Fault-Tolerance          | Implements a local service watchdog to monitor threads and automatically restart failed services.                   |
| [22\_pubwatchdog](./22_pubwatchdog/)   | 🚀 Multiprocessing | Watchdog, IPC                      | Extends watchdog functionality to monitor public services across processes, ensuring fault-tolerant operations.     |
| [23\_pubdatarate](./23_pubdatarate/)   | 🚀 Multiprocessing | Data Rate, IPC                     | Measures data transfer rates between public services and clients; useful for performance benchmarking. → [Benchmark results](../docs/wiki/08b-areg-sdk-performance-benchmarks.md) |
| [24\_pubunblock](./24_pubunblock/)     | 🚀 Multiprocessing | Manual Unblocking, Throughput      | Demonstrates manually unblocking service requests to optimize handling in asynchronous communication.               |
| [25\_pubsub](./25_pubsub/)             | 🚀 Multiprocessing | Pub/Sub, IPC                       | Implements the Publish/Subscribe pattern with notifications on change or on every update for subscribed clients.    |
| [26\_pubsubmix](./26_pubsubmix/)       | 🚀 Multiprocessing | Hybrid Pub/Sub, Fault-Tolerance    | Shows mixed Pub/Sub configuration across threads and processes; maintains reliability during network interruptions. |
| [27\_pubsubmulti](./27_pubsubmulti/)   | 🚀 Multiprocessing | Multi-Subscriber, Efficient Events | Optimizes Pub/Sub with multiple subscribers per thread, reducing event overhead and improving efficiency.           |
| [28\_stlsync](./28_stlsync/)           | 🧵 Multithreading  | Synchronization Event and STL      | Event-based synchronization with STL threads for safe multithreading.                                               |
| [29_syncevent](./29_syncevent/)        | 🧵 Multithreading  | Auto-Reset Events, Signal Persistence | Demonstrates reliable Areg `SyncEvent` signaling: events stay signaled until locked, no spurious wakeups, works the same on Windows and Linux. |
| [30_publatency](./30_publatency/)      | 🚀 Multiprocessing | Latency Benchmark, RTT, OWT           | Measures full-stack IPC latency across payload sizes using ping-pong RTT and broadcast one-way tests. → [Benchmark results](../docs/wiki/08b-areg-sdk-performance-benchmarks.md) |
| [31_loclatency](./31_loclatency/)      | 🧵 Multithreading  | Local Latency Benchmark, RTT, OWT     | Measures in-process latency for the same payload sizes: provider and consumer in one thread, and in two threads. Needs no router, runs unattended, and is the local counterpart of `30_publatency`. |
| [32_pubmixed](./32_pubmixed/)          | 🚀 Multiprocessing | Mixed Traffic, Head-of-Line Latency   | Runs a bulk stream and small request/response on the **same** connection and measures what the bulk costs the small messages. Shows how `queue::capacity` bounds both memory and small-message latency. |
| [33_tempalarm](./33_tempalarm/)        | 🚀 Multiprocessing | AI-built, Attributes, Broadcasts      | Built entirely by an AI agent: a temperature monitor publishes readings and raises a threshold alarm; an operator process subscribes and reacts. |
| [34_coffeemachine](./34_coffeemachine/)| 🚀 Multiprocessing | AI-built, State Machine               | Built entirely by an AI agent: a coffee machine service driven by a generated state machine (`.fsml`), with a simulated user in a second process. |
| [35_loglatency](./35_loglatency/)      | 🚀 Multiprocessing | Logging Benchmark, Call Time, Trip    | Measures the cost of logging: the time of one `LOG_DBG` call in the application, and the trip of a message through `logcollector` to a log observer, at full speed and paced. |


---

## Benchmark Examples

Four examples are benchmarks. Each ReadMe has a **Taking Measurements** section that says how to start it and where the numbers are. To run them unattended, see [Running the Benchmarks with a Script](#running-the-benchmarks-with-a-script).

| Example | Measures | Router | Numbers into a file |
|---------|----------|--------|---------------------|
| [23\_pubdatarate](./23_pubdatarate/ReadMe.md#taking-measurements) | Data rate and message rate between processes | `mtrouter` | No: live values in the consoles, once per second |
| [30\_publatency](./30_publatency/ReadMe.md#taking-measurements) | Latency between processes: round trip (`pp`) and one way (`bc`) | `mtrouter` | Yes: one summary line per run on the output; per-sample CSV with `-f`; summary CSV with `-b` / `-e` (console only) |
| [31\_loclatency](./31_loclatency/ReadMe.md#taking-measurements) | Latency inside one process: one thread and two threads | none | Yes: the table on the output; CSV appended with `-o` |
| [35\_loglatency](./35_loglatency/ReadMe.md#taking-measurements) | Cost of a log call, and the trip through `logcollector` to an observer | `logcollector` | Plain result lines on the output; redirect them to a file |

Build them in `Release`. Build 23, 30 and 31 with `AREG_LOGGING=OFF`. 35 measures logging, so it needs logging on.
A relative file path given to 30 or 31 is relative to the directory of the executable, not to the shell's directory.

### Running the Benchmarks with a Script

`tools/intern/run-benchmarks.py` starts the processes of one benchmark, waits until they end, stops what it started and summarizes the result files. It needs Python 3 and nothing else. Start it in the `bin/` directory of the build, and name the benchmark by its example number:

```bash
cd <build>/bin
python3 <areg-sdk>/tools/intern/run-benchmarks.py 30                        # latency, all 22 modes
python3 <areg-sdk>/tools/intern/run-benchmarks.py 31                        # local latency, both topologies
python3 <areg-sdk>/tools/intern/run-benchmarks.py 23 --series data          # data-rate series
python3 <areg-sdk>/tools/intern/run-benchmarks.py 35 --sources 5 --database # 5 log sources at once
```

On Windows call `python` or `py`. Every option has a default, so pass only the ones to change. `--plan` prints the steps and how long they take, and runs nothing: use it to check a command first.

| Scenario | Word | Starts | One step |
|:--------:|------|--------|----------|
| `23` | `rate` | `mtrouter`, `23_pubclient -n`, `23_pubservice -n -d` | One setting of the provider; the series lowers the asked rate step by step |
| `30` | `latency` | `mtrouter`, `30_pubprovider -n`, `30_pubconsumer` | Every mode in one session, processes started once |
| `31` | `local` | `31_loclatency` | One topology, every mode |
| `35` | `logging` | `logcollector`, `35_logsink`, N × `35_logsource` | One number of sources writing at the same time |

**Options of every scenario:**

| Option | Default | Meaning |
|--------|---------|---------|
| `--bin <dir>` | current directory | directory of the binaries |
| `--out <dir>` | `<bin>/benchmarks/<scenario>-<date>_<time>` | result directory; no space in the path |
| `--label <text>` | `win`, `linux` or `macos` | text of the `label` column; at most 32 characters, no comma or quote |
| `--tuning <text>` | `none` | operating system tuning, written into the raw data file |
| `--reference <file>` | `auto` | published raw data file to compare with: `auto` takes the newest of this platform in `docs/wiki/`, `none` compares with nothing |
| `--plan` | off | print the steps, run nothing |

**`23`: data rate or message rate.** The series starts at a high asked rate and lowers it by `--step` percent per step. Each step first runs a short probe. A probe that keeps up is repeated as a long confirmation test, and the first confirmed step ends the series. A test keeps up when the client rates it `stable`, no second stalled, and the mean is at least `--keep-up` percent of the asked rate. The provider is stopped when the client or the router uses more memory than `--max-memory`.

| Option | Default | Meaning |
|--------|---------|---------|
| `--series data\|msg` | required | `data`: 1024 × 1024 × 1024 images, GB/s; `msg`: 128 × 128 × 1, M msg/s |
| `--start <rate>` | Windows 5, Linux and macOS 10 GB/s; Windows 5, Linux and macOS 8 M msg/s | asked rate of the first step |
| `--lowest <rate>` | a quarter of `--start` | lowest asked rate to try |
| `--step <percent>` | 5 | how much the asked rate goes down per step |
| `--probe <s>` / `--confirm <s>` | 35 / 180 | length of the probe and of the confirmation |
| `--keep-up <percent>` | 95 | share of the asked rate a stable test must deliver |
| `--pixel-range <ns>` | `20-60` | pixel times the steps may use; `-t=25` is preferred |
| `--max-memory <GB>` | 40 % of the RAM | memory limit of the client and the router |

**`30`: latency between processes.**

| Option | Default | Meaning |
|--------|---------|---------|
| `--modes <list>` | all 22 | modes, for example `bc0,bc64,pp0,pp64` |
| `--count` / `--warmup` / `--runs` | 5000 / 1000 / 10 | `-c`, `-w` and `-s` of the consumer |
| `--retries <n>` | 1 | more attempts for a mode that failed |
| `--timeout <s>` | 300 | longest time of one mode |
| `--samples` | off | also write every sample (`-r`) |

**`31`: latency inside one process.**

| Option | Default | Meaning |
|--------|---------|---------|
| `--topologies <list>` | `same,cross` | one thread, two threads |
| `--modes <list>` | `all` | `-m` of the example |
| `--count` / `--warmup` / `--repeat` | 5000 / 1000 / 10 | `-c`, `-w` and `-r` of the example |
| `--timeout <s>` | 1800 | longest time of one topology |

**`35`: logging.** Needs a build with logging on. All sources get the same start time; the sink waits for the messages of all of them.

| Option | Default | Meaning |
|--------|---------|---------|
| `--sources <list>` | `1,2,4` | numbers of sources; `5` runs one case, `1,2,4` three cases one after another |
| `--count` / `--warmup` / `--threads` | 1500000 / 0 / 1 | `-c`, `-w` and `-t` of each source |
| `--period <ms>` / `--burst <n>` | Windows 10 / 500, Linux and macOS 16 / 800 | `-p` and `-b`: about 50 000 messages per second per thread |
| `--rounds <n>` | 1 | repeat each case |
| `--database` | off | the sink also saves the messages in a `.sqlog` file |
| `--keep-db` | off | keep the `.sqlog` files; they are deleted otherwise |
| `--sink-cpus <list>` | any | CPUs the sink may run on, for example `0-11` for the performance cores of a hybrid CPU |

**Results.** The result directory holds `summary.md` and `summary.csv` (the table the script prints at the end), `raw/` with the files the examples wrote, `logs/` with the output of every process, and `run.log` with every command line and process id. `23`, `30` and `31` also write the raw data file `areg-<kind>-benchmark-<os>-<date>.csv` in the format of [the measurement rules](../docs/wiki/08g-benchmark-measurement-rules.md), and their summary compares with the published figures.

Before it starts, the script stops when `mtrouter` or `logcollector` is already running (port 8181 or 8282 in use). A run on battery is discarded. Measure on a quiet machine: other applications raise the tail latency and lower the rates.

| Exit code | Meaning |
|:---------:|---------|
| `0` | Every step produced its data |
| `1` | Bad option, missing binary, or a check before the start failed |
| `2` | A step failed |
| `3` | The machine went on battery |

---

## Conclusion

These examples demonstrate **Areg SDK's core strengths**:

* Scalable **multithreaded** and **multi-process** applications
* **Fault-tolerant** services with automatic recovery
* **Real-time, event-driven** systems
* Complex **Publish/Subscribe** and **service mesh** architectures

Use them as **practical references** for understanding patterns, best practices, and high-performance solutions provided by Areg SDK.
