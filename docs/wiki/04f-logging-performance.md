# Areg SDK Logging Performance: Logs per Second, Latency and Loss

How many log messages areg can deliver per second from an application to a log observer, how long one log call takes, and how to measure it on your own machine with the example [`35_loglatency`](../../examples/35_loglatency/).

> [!NOTE]
> Logging is a debugging and testing aid in areg, not a messaging channel. It never blocks the application: when a queue on the way is full, a log message is dropped. The numbers below show the rates at which nothing is dropped.

---

## Table of Contents

1. [The Short Answer](#the-short-answer)
2. [What Is Measured](#what-is-measured)
3. [Results](#results)
4. [Why Messages Are Lost and What Helps](#why-messages-are-lost-and-what-helps)
5. [Measure It Yourself](#measure-it-yourself)
6. [Method and Limits](#method-and-limits)
7. [Machine-Readable Summary](#machine-readable-summary)

---

## The Short Answer

Windows 11 and native Linux on the same Intel i7-13700H laptop, several applications logging at the same time, 30 seconds per run:

| Question | Windows 11 | Linux (Ubuntu 26.04) |
|---|---|---|
| Logs per second **saved in a database without loss** | **300 000** from 6 applications (4 of 4 runs); 400 000 in 1 of 3 runs | **500 000** from 10 applications (3 of 3 runs) |
| Logs per second that **reach the observer without loss** | **800 000** from 16 applications (highest measured) | **800 000** from 16 applications (highest measured) |
| Time of one log call in the application, median | **0.3-0.9 µs**; P99 0.9-3.8 µs | **0.2-0.5 µs**; P99 0.9-3.0 µs |
| Time from the log call until the observer has it, median | **0.3-0.8 ms** up to 300 000 msg/s; P99 0.8-1.7 ms | **0.3-0.6 ms** up to 300 000 msg/s; P99 0.7-1.3 ms |

- The **database** is the slowest step: every message becomes one row in a `.sqlog` file. With the database on, the rows it cannot save are dropped and counted.
- macOS figures will follow.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## What Is Measured

One log message travels this way:

```text
application ──TCP──► logcollector ──TCP──► log observer ──► .sqlog database (optional)
 (LOG_DBG call)       (forwards)          (35_logsink, same library as logobserver and Lusan)
```

- **Log call:** the time `LOG_DBG` takes in the application thread. This is what logging costs the application.
- **Trip time:** the time from the `LOG_DBG` call until the observer receives the message.
- **Received / saved:** how many messages arrived at the observer, and how many of them the database stored, out of how many were written.
- **Rate:** messages per second that arrived at the observer.

| Size of one message | Bytes |
|---|---|
| Text of the test message, for example `msg alpha bravo charlie 4936 1024 65535` | ~41 |
| On the network, per hop | ~350 |
| One row in the `.sqlog` database, with indexes | ~160 |

At 300 000 messages per second, that is about **105 MB/s** on each TCP hop and about **47 MB/s** written to the database.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Results

Every application writes about **50 000 messages per second**, 500 messages every 10 ms on Windows and 800 every 16 ms on Linux, for 30 seconds; N applications write at the same time. "Lossless" means every message arrived and, with the database on, every message was saved. Each case ran 3 times, the 6-application case with the database on Windows 4 times; the tables give the range.

### Windows 11, with the database

| Applications | Rate, msg/s | Received | Saved | Trip P50 | Trip P99 | Log call P50 / P99 |
|---:|---:|---|---|---:|---:|---:|
| 1 | 50 000 | 100% | **100%** | 0.48-0.53 ms | 0.96-1.25 ms | 0.5-0.8 / 2.1-2.4 µs |
| 2 | 100 000 | 100% | **100%** | 0.34-0.47 ms | 0.87-0.91 ms | 0.4-0.5 / 1.6-1.8 µs |
| 3 | 150 000 | 100% | **100%** | 0.45-0.52 ms | 1.03-1.09 ms | 0.4 / 1.3-1.5 µs |
| 4 | 200 000 | 100% | **100%** | 0.26-0.58 ms | 0.87-1.17 ms | 0.3 / 0.9-3.8 µs |
| 5 | 250 000 | 100% | **100%** | 0.30-0.68 ms | 0.97-1.39 ms | 0.3 / 1.3-3.8 µs |
| 6 | 300 000 | 100% | **100%** (4 runs) | 0.43-0.76 ms | 1.42-1.73 ms | 0.4-0.6 / 1.4-1.9 µs |
| 8 | 400 000 | 100% | 87-100% (100% in 1 of 3) | 0.68-1.11 ms | 1.7-5.3 ms | 0.6-0.8 / 1.8-2.1 µs |
| 10 | 500 000 | 100% | 66-77% | 0.98-1.30 ms | 4.8-6.2 ms | 0.7-0.8 / 1.7-1.8 µs |
| 12 | 600 000 | 100% | 51-59% | 0.85-1.41 ms | 5.0-6.4 ms | 0.8-0.9 / 1.7-1.8 µs |
| 16 | 800 000 | 100% | 35-39% | 1.19-1.61 ms | 6.6-6.9 ms | 0.8-0.9 / 1.7-2.1 µs |

- **The limit is the database writer**, one thread in the observer. Above ~300 000 msg/s its queue fills up (256 MB), and it drops the rows it cannot save, counts them, and writes a row `Dropped [ N ] log messages` into the file. It saved 280 000-400 000 rows per second of the run, fewer in later runs of a series, when the drive had already written many gigabytes.
- **Nothing is lost before the observer:** at every rate up to 800 000 msg/s, all messages arrived.
- The 6-application file was checked: all 9 000 000 rows are in it, spread over 30.0 seconds, and SQLite's integrity check passes.
- On long runs the drive's sustained write speed becomes the limit: this laptop's drive writes ~1 GB/s for the first ~9 GB, then 40-75 MB/s.

### Windows 11, without the database

| Applications | Rate, msg/s | Received | Trip P50 | Trip P99 | Log call P50 / P99 |
|---:|---:|---|---:|---:|---:|
| 1 | 50 000 | **100%** | 0.48-0.52 ms | 0.79-0.88 ms | 0.8 / 1.7-2.2 µs |
| 2 | 100 000 | **100%** | 0.54-0.55 ms | 0.87-0.96 ms | 0.7-0.8 / 1.7-1.8 µs |
| 4 | 200 000 | **100%** | 0.73-0.74 ms | 1.35-1.38 ms | 0.8 / 2.1-2.3 µs |
| 6 | 300 000 | **100%** | 0.45-0.83 ms | 1.10-1.57 ms | 0.5-0.8 / 1.6-2.8 µs |

Higher rates were measured with the database on: all messages reached the observer up to 800 000 msg/s.

### Linux (Ubuntu 26.04, native), with the database

| Applications | Rate, msg/s | Received | Saved | Trip P50 | Trip P99 | Log call P50 / P99 |
|---:|---:|---|---|---:|---:|---:|
| 1 | 50 000 | 100% | **100%** | 0.49-0.52 ms | 0.68-0.78 ms | 0.2 / 0.9-1.1 µs |
| 2 | 100 000 | 100% | **100%** | 0.47 ms | 0.78-0.81 ms | 0.2-0.3 / 1.4-1.7 µs |
| 3 | 150 000 | 100% | **100%** | 0.37-0.50 ms | 0.80-0.89 ms | 0.3 / 1.6-1.9 µs |
| 4 | 200 000 | 100% | **100%** | 0.33-0.43 ms | 0.82-0.93 ms | 0.3 / 1.8-2.3 µs |
| 5 | 250 000 | 100% | **100%** | 0.42-0.48 ms | 1.03-1.12 ms | 0.3-0.4 / 2.3-2.7 µs |
| 6 | 300 000 | 100% | **100%** | 0.46-0.58 ms | 1.18-1.26 ms | 0.4 / 2.6-3.0 µs |
| 8 | 400 000 | 100% | **100%** | 0.65-0.73 ms | 1.75-1.83 ms | 0.4 / 2.8-2.9 µs |
| 10 | 500 000 | 100% | **100%** | 0.88-0.94 ms | 2.50-2.73 ms | 0.5 / 2.5-2.7 µs |
| 12 | 600 000 | 100% | 84-92% | 1.13-1.22 ms | 6.3-6.6 ms | 0.5 / 2.3-2.5 µs |
| 16 | 800 000 | 100% | 63-66% | 1.18-1.44 ms | 7.4-7.6 ms | 0.5 / 2.5-2.6 µs |

- **The limit is the database writer** here too. Above ~500 000 msg/s its queue fills up (256 MB) and it drops the rows it cannot save. It saved 500 000-550 000 rows per second of the run, fewer in later runs of a series. At 500 000 msg/s its queue peaked at 9-46 MB, so that rate is close to the limit.
- **Nothing is lost before the observer:** at every rate up to 800 000 msg/s, all messages arrived.

### Linux (Ubuntu 26.04, native), without the database

| Applications | Rate, msg/s | Received | Trip P50 | Trip P99 | Log call P50 / P99 |
|---:|---:|---|---:|---:|---:|
| 1 | 50 000 | **100%** | 0.45-0.48 ms | 0.68-0.79 ms | 0.3-0.4 / 1.2-1.9 µs |
| 2 | 100 000 | **100%** | 0.45-0.50 ms | 0.74-0.77 ms | 0.2-0.3 / 1.4-1.6 µs |
| 4 | 200 000 | **100%** | 0.34-0.42 ms | 0.76-0.91 ms | 0.3 / 1.8-2.0 µs |
| 6 | 300 000 | **100%** | 0.43-0.56 ms | 1.16-1.21 ms | 0.3 / 2.5-2.8 µs |

Higher rates were measured with the database on: all messages reached the observer up to 800 000 msg/s.

### The time of one log call

A log call takes **0.3-0.9 µs** (median) in the application thread on Windows and **0.2-0.5 µs** on Linux, P99 0.9-3.8 µs and 0.9-3.0 µs, at every rate measured. It is faster under load: at a low rate the logging thread is asleep, and the application thread pays to wake it up.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Why Messages Are Lost and What Helps

A log message is dropped in two cases:

1. **The rate stays above what the slowest step can do.** With the database on, that is the observer writing the `.sqlog` file. A bigger buffer does not help: it only fills up later.
2. **A burst is larger than the logging queue** of the application (1 024 messages).

What helps:

- **Log less in hot loops.** Lower the priority of busy scopes, or switch them off in `areg.init` ([Logging Configuration](./04a-logging-config.md)). Lusan can change scope priorities while the application runs ([Live Logging](./06f-lusan-live-logging.md)).
- **Put the `.sqlog` file on a fast local disk.** The database rate depends mostly on how fast the disk confirms a write.
- **Do not raise `log::*::remote::queue` for this.** That queue only keeps messages while the log collector is not connected yet, or after the connection is lost.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Measure It Yourself

Build areg with the examples and with logging on ([Examples and Tests](./08a-examples-and-tests.md)), and go to the `bin/` directory of the build. Executables end in `.elf` on Linux, `.exe` on Windows, `.mac` on macOS.

**With the script.** It starts the collector, the sink and N sources with the same start time, and writes a summary table; this is how the tables above were made:

```bash
python3 <areg-sdk>/tools/intern/run-benchmarks.py 35 --sources 1,2,4,6 --database
```

All options: [Running the Benchmarks with a Script](../../examples/README.md#running-the-benchmarks-with-a-script).

**By hand**, in three terminals:

**1. Start the log collector:**
```bash
./logcollector.elf --console
```

**2. Start the observer (sink).** `-c` is the number of messages to expect; `-d` saves them in a database file:
```bash
./35_logsink.elf -c=750000 -d=test.sqlog
```

**3. When the sink prints `connected`, start the application (source).** `-p=1 -b=150` writes 150 messages every millisecond, which is 150 000 per second; `-c=750000` runs for 5 seconds; `-w=0` sends no warm-up messages:
```bash
./35_logsource.elf -c=750000 -w=0 -p=1 -b=150
```

On Windows the timer of the source fires about every 10 ms, so `-p=1` writes its bursts in groups. Use `-p=10 -b=500` there (50 000 per second), keep `-b` below 1 000, and start several sources for more.

**Read the result** in the sink: `received` and `lost` say whether the rate was lossless, `rate` is how fast the messages arrived, `log trip` is the trip time. The source prints the time of one log call and the rate it reached.

| What you want to know | Source options | Sink options |
|---|---|---|
| Highest steady rate, with or without a database | `-p=1 -b=<n>`, `-c=<5000*n>`, `-w=0` | `-c=<same>`, plus `-d=<file>` for the database |
| Trip time of a quiet system | `-p=1 -b=1 -c=10000` | `-c=11000` (adds the 1 000 warm-up messages) |
| Cost of a log call at full speed | `-c=100000` | `-c=101000` |

For more load, start several sources at once and give the sink their sum. All options: [example ReadMe](../../examples/35_loglatency/ReadMe.md).

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Method and Limits

- **Machine:** laptop, Intel i7-13700H, 20 threads, 32 GB, otherwise idle (about 1% CPU), on mains power, the same machine for both systems, measured on 9 December 2026. Runs in WSL are slower than native Linux and are not included.
  - Windows 11 (build 26300), MSVC x64.
  - Ubuntu 26.04.1 LTS, native (kernel 7.0.0-48-generic), GCC 15.2, power profile Performance; started from a text console, the desktop session idle on another console.
- **Build:** Release, examples on, logging on, default `areg.init`.
- **Processes:** `logcollector`, `35_logsink` and N × `35_logsource` on one machine over TCP `localhost`, one writing thread per application, started by `tools/intern/run-benchmarks.py` with their output in files. The sink runs on the performance cores (CPUs 0-11); the sources start at the same moment. A real network adds its own delay: at ~350 bytes per message, 100 Mbit/s carries at most ~35 000 messages per second, 1 Gbit/s ~357 000.
- **Message:** `msg alpha bravo charlie <counter> 1024 65535`, the default of `35_logsource` (`-s=3 -n=3`); 1 500 000 messages per application, no warm-up, `-p=10 -b=500` on Windows and `-p=16 -b=800` on Linux.
- **Log call time:** measured around each `LOG_DBG` call with `std::chrono::steady_clock`; each sample contains one clock reading, whose cost the source prints. The tables give the median of the applications (P50) and the highest of them (P99).
- **Trip time:** arrival time at the sink minus the time stamp the log call wrote into the message. Both processes read the same clock.
- **Rate at the sink:** messages received divided by the time from the first to the last arrival.
- **Received:** the sink counts every message; it stops when all arrived, or 3 seconds after the last one. **Saved:** received minus the rows the database writer dropped and counted.
- **Database:** the sink saves every message the way `logobserver` does, in WAL mode, from a writer thread of its own that commits up to 16 384 messages or every 100 ms. A fresh `.sqlog` on the internal NVMe drive per run; ext4 on Linux.
- **Repeats:** every case 3 times, in rounds over all cases, so a slow moment of the machine does not hit one case only.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Machine-Readable Summary

One row per measured case, Windows 11 and native Linux. A range covers the runs of the case. `saved_pct` is empty without the database; `call_*_ns` is the time of one log call.

```csv
platform,database,applications,offered_msg_s,received_pct,saved_pct,trip_p50_us,trip_p99_us,call_p50_ns,call_p99_ns,lossless,runs
windows,on,1,50000,100,100,476-525,960-1246,500-800,2100-2400,yes,3
windows,on,2,100000,100,100,339-474,874-906,400-500,1600-1800,yes,3
windows,on,3,150000,100,100,448-522,1026-1090,400,1300-1500,yes,3
windows,on,4,200000,100,100,256-581,867-1173,300,900-3800,yes,3
windows,on,5,250000,100,100,296-680,965-1394,300,1300-3800,yes,3
windows,on,6,300000,100,100,427-759,1423-1728,400-600,1400-1900,yes,4
windows,on,8,400000,100,86.8-100,683-1111,1681-5251,550-800,1800-2100,1 of 3,3
windows,on,10,500000,100,66.1-77.2,983-1301,4790-6171,700-800,1700-1800,no,3
windows,on,12,600000,100,50.9-59.1,845-1407,5020-6443,750-900,1700-1800,no,3
windows,on,16,800000,100,34.8-38.9,1192-1605,6553-6865,800-900,1700-2100,no,3
windows,off,1,50000,100,,484-522,789-884,800,1700-2200,yes,3
windows,off,2,100000,100,,537-549,870-962,700-800,1700-1800,yes,3
windows,off,4,200000,100,,732-740,1353-1379,800,2100-2300,yes,3
windows,off,6,300000,100,,452-826,1100-1569,500-800,1600-2800,yes,3
linux,on,1,50000,100,100,486-524,678-784,225-235,876-1117,yes,3
linux,on,2,100000,100,100,465-471,775-806,240-260,1359-1724,yes,3
linux,on,3,150000,100,100,370-501,799-891,252-328,1633-1915,yes,3
linux,on,4,200000,100,100,329-432,821-930,286-314,1801-2329,yes,3
linux,on,5,250000,100,100,421-478,1027-1118,304-351,2331-2692,yes,3
linux,on,6,300000,100,100,460-584,1175-1263,358-377,2616-2958,yes,3
linux,on,8,400000,100,100,653-733,1753-1834,394-423,2848-2943,yes,3
linux,on,10,500000,100,100,878-935,2500-2728,457-470,2481-2693,yes,3
linux,on,12,600000,100,83.8-92.2,1133-1223,6264-6599,457-488,2319-2507,no,3
linux,on,16,800000,100,62.7-65.8,1184-1443,7353-7619,474-500,2500-2574,no,3
linux,off,1,50000,100,,451-481,675-789,289-351,1228-1909,yes,3
linux,off,2,100000,100,,447-495,741-774,248-254,1378-1568,yes,3
linux,off,4,200000,100,,336-419,755-907,284-308,1800-2004,yes,3
linux,off,6,300000,100,,427-557,1162-1208,334-339,2485-2771,yes,3
```

Constants behind the numbers: logging queue 1 024 messages per application, a full queue drops and never blocks; database writer queue 256 MB; database writer limit on Windows ~300 000 msg/s lossless, 280 000-400 000 msg/s saved when overloaded; on Linux ~500 000 msg/s lossless, 500 000-550 000 msg/s saved when overloaded.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>
