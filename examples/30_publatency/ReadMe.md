# 30_publatency

**Type:** IPC / Multi-Process

## Overview

**30_publatency** measures the real-world latency of AREG SDK's IPC stack across
two communication patterns and a range of payload sizes.

- **Ping-Pong (RTT)** -- Consumer sends a timestamped request; provider echoes it back.
  RTT = *t4 - t1* on the same consumer clock. Covers the full path: serialization,
  TCP loopback, `mtrouter` routing, thread dispatch, and deserialization on both sides.

- **Broadcast (One-Way)** -- Provider sends timestamped messages; consumer records
  delivery latency (*t4 - t1*). Both processes share the same machine hardware clock --
  no clock synchronization needed.

All measurements run over the full AREG SDK service stack: service discovery,
automatic reconnection, type-safe IPC, and built-in threading are all active.
**What you measure here is what your production system gets.**

> [!NOTE]
> This example requires **Multi-Target Router (`mtrouter`)** running before
> starting the provider or consumer.

---

## Message Format

Every message carries a fixed base header regardless of mode.
The suffix `n` in mode names (`pp64`, `bc128`, etc.) denotes **additional bytes as parameters**.

| Mode        | Extra payload | Request total | Response total |
|:------------|:-------------:|:-------------:|:--------------:|
| `pp0`/`bc0` | 0 B           | 140 B         | 148 B / N/A    |
| `pp64`/`bc64`   | 64 B      | 204 B         | 212 B / N/A    |
| `pp128`/`bc128` | 128 B     | 268 B         | 276 B / N/A    |
| `pp256`/`bc256` | 256 B     | 396 B         | 404 B / N/A    |
| `pp512`/`bc512` | 512 B     | 652 B         | 660 B / N/A    |

Base header: 128 (message header) + 4 (method ID) + 8 (sequence) = **140 bytes**.

---

## Build

Build with logging disabled to eliminate background thread noise from measurements:

```bash
cmake -B ./build -DCMAKE_BUILD_TYPE=Release -DAREG_COMPILER_FAMILY=gnu -DAREG_LOGGING=OFF
cmake --build ./build
```

> [!NOTE]
> Executable extensions differ by platform: `.exe` on Windows, `.elf` on Linux,
> `.mac` on macOS.

---

## Run

Three terminals are required. Start them in this order.

> [!NOTE]
> All binaries are placed in the `bin/` directory of the build, `build/bin/`.
> `cd` into that directory first, or run each binary with its full path.

**Terminal 1 -- Start `mtrouter`:**
```bash
./mtrouter.elf          # Linux
./mtrouter.mac          # macOS
.\mtrouter.exe          # Windows
```

**Terminal 2 -- Start the provider:**
```bash
./30_pubprovider.elf    # Linux
./30_pubprovider.mac    # macOS
.\30_pubprovider.exe    # Windows
```

**Terminal 3 -- Start the consumer:**
```bash
./30_pubconsumer.elf    # Linux
./30_pubconsumer.mac    # macOS
.\30_pubconsumer.exe    # Windows
```

### Run without a console (for scripts)

The three terminals above are for looking at the benchmark while it runs. To measure from a
script there is a second way of running, called **headless**: nothing is drawn, no key is
read, and both applications end by themselves.

```bash
./mtrouter.elf &                                    # still needed: this is an IPC benchmark
./30_pubprovider.elf -n &                           # -n: no console, just serve
./30_pubconsumer.elf -m=pp64 -c=20000 -w=2000 -s=3  # measure, print, quit
```

The consumer takes exactly the text that would be typed into its console (see
[Consumer Commands](#consumer-commands)), runs it as soon as the provider is reachable,
prints one plain line per finished run, and then quits. It also asks the provider to quit, so
nothing is left running.

```
run 1   mode pp64    samples 20000   min   151.923 p50   160.295 p95   208.798 ...
run 2   mode pp64    samples 20000   min   149.111 p50   160.085 p95   202.753 ...
run 3   mode pp64    samples 20000   min   150.571 p50   160.290 p95   207.840 ...
```

Exit code `0` means the runs finished, `2` means something went wrong: the command line was
not understood, the provider never became reachable within 30 seconds, or the benchmark got
stuck. An unattended run can therefore never wait for ever.

> [!IMPORTANT]
> Headless is also the **more accurate** way to measure. With the console, both applications
> repaint the screen and run a display thread once per second, next to the very messages that
> are being timed. Never compare a number taken with the console against one taken without.

To run it as part of the example test suite, together with example 31:

```bash
python3 tools/intern/run-all-examples.py --tier perf --only 30_owt,30_rtt,31_locsame,31_loccross --perf
```

### Running Tests

All test parameters are set interactively in the consumer console.
**Parameters persist between runs** -- set them once, then use `-s` (or `-s=N`) to start runs.

Recommended session for reproducible results (8 consecutive runs):

```
# Set parameters once:
-m=pp64 -c=10000 -w=1000

# Then run 8 cycles with the default 1000 ms pause between cycles:
-s=8
```

The consumer displays a scrolling table of the last 8 results.
For broadcast (one-way) tests:

```
-m=bc64 -c=5000 -w=1000
-s
...
```

**Three ways to run**, chosen by which of `-c` / `-d` you give on the start line:

- `-c=<N>` only -- **count-bounded**: send at maximum rate, stop after `N` measured samples.
- `-d=<ms>` only -- **duration-bounded**: send at maximum rate for `N` **milliseconds** of measured
  time, then report how many samples ran.
- `-c=<N>` **and** `-d=<ms>` together -- **paced**: send exactly `N` messages spread across `<ms>`
  milliseconds, i.e. a target rate of `N / <ms>` msg/ms. Example: `-c=1000 -d=1000` ≈ 1 msg/ms
  (≈ 1000 msg/s). Stops by count, like `-c` alone.

In **every** mode the run reports the **actual measured duration** (`Dur(ms)`, derived from the
sample timestamps -- not the requested value -- so it is exact despite OS timer jitter) and the
**throughput** (`Msg/s`) in the live summary, the results table, and the CSV. Latency sampling is
never perturbed: the count/duration stop reuses a timestamp already taken on the receive path (no
extra clock read), and the paced delay is a one-shot timer that waits **between** messages -- it sits
entirely outside the measured round-trip, so it changes the spacing of sends, never the latency of a
sample.

Pacing is **best-effort**: the timer resolution is whole milliseconds, and if the requested rate is
faster than the link can actually sustain (the natural rate is the ceiling) the run simply proceeds
at maximum rate. Either way the reported `Dur(ms)` / `Msg/s` reflect what really happened. Examples:

```
-m=pp64 -d=2000 -w=1000          (duration: run ping-pong for 2 s, then read off the round-trip count)
-s
...
-m=pp64 -c=2000 -d=2000 -w=500   (paced: 2000 messages over 2000 ms = ~1000 msg/s)
-s
```

By default nothing is written to a file. Type `-f` once and every run that follows is appended
to one CSV file, whatever the mode, until `-f=off`. See [Saving the Results](#saving-the-results).

```
-f -m=bc0 -c=5000 -w=1000 -s=10
-m=pp0 -c=10000 -s=10 -p=2000
-f=off
```

---

## Taking Measurements

Take numbers **headless** (see [Run without a console](#run-without-a-console-for-scripts)):
it is the more accurate way, and it ends by itself.

**1. Build** in `Release` with `AREG_LOGGING=OFF` (see [Build](#build)), then `cd` into the
`bin/` directory of the build.

**2. Start the router and the provider:**

```bash
./mtrouter.elf &
./30_pubprovider.elf -n &
```

**3. Run the consumer** with one mode, a list of modes or `-m=all`, and save what it prints:

```bash
./30_pubconsumer.elf -m=pp64 -c=10000 -w=1000 -s=8 > pp64.txt
./30_pubconsumer.elf -m=pp64,bc64 -c=10000 -w=1000 -s=8 > both.txt   # provider started again
```

It prints one line per run and then quits, together with the provider. It ends with exit code `0`
when the runs finished and `2` when they did not. The router keeps running; stop it at the end.

```
run 1   mode pp64    samples 10000   min   151.923 p50   160.295 p95   208.798 p99 ... max ... mean ... dur ... ms rate ... msg/s
```

`min` to `mean` are in microseconds, `dur` is the measured time of the run, and `rate` is in messages
per second. A list of modes runs `-s` runs of every mode, one after another, in the same session.
The consumer quits after the last run of the last mode.

**4. Keep the results in a file (optional).** Add `-f` to the consumer's command line. Every run
is appended as one line to `<YYYYmmdd>-latency.csv`; with `-f=auto` every mode gets its own file:

```bash
./30_pubconsumer.elf -m=all -c=5000 -w=1000 -s=10 -f        # every mode, one file
./30_pubconsumer.elf -m=all -c=5000 -w=1000 -s=10 -f=auto   # every mode, one file per mode
```

**For numbers that can be compared:** use the same `-c` and `-w` on both sides, run every mode in one
session with `-m=all` or a list, and never compare a headless number with a console number.
Published figures follow the [Benchmark Measurement Rules](../../docs/wiki/08g-benchmark-measurement-rules.md).

### Saving the Results

| Command | Writes to | Effect |
|:--------|:----------|:-------|
| `-f` | `<YYYYmmdd>-latency.csv` | Appends every run, all modes, to one file |
| `-f=<name>` | `<name>.csv` | The same, into the file you name |
| `-f=auto` | `<YYYYmmdd>-latency-<mode>.csv` | One file per mode; `-m` switches to the file of the new mode |
| `-f=off` | – | Stops writing; the settings stay as they are |
| `-r` / `-r=off` | `<file>-samples.csv` | Also writes every measured sample, beside the result file |
| `-l=<label>` | the `label` column | Tags the following runs, for example with the machine or the build; `-l` alone clears it |

- 📌 **A file is never overwritten.** An existing file gets the new runs appended; a new file gets
  the header line first. The date in the default name keeps one file per day, across restarts.
- 🔁 **`-f` stays on** until `-f=off`. Typing `-s` again, or changing `-m`, `-c` or `-w`, keeps
  writing to the same file (with `-f=auto`, a new `-m` moves to that mode's file).
- 📂 **Where:** beside the executable. A relative `<name>` is relative to the directory of the
  executable, not of the shell, because the application changes its working directory at start.
  Pass an absolute path to put the file somewhere else.
- ⚡ **Nothing is written while a run measures.** The result line is written once, after the run
  ends. The samples are kept in memory, reserved for the expected count before the run starts,
  and written after it ends, in blocks of 256 KB.

**Result file**, one line per run:
`timestamp,label,run,mode,stop,samples,warmup,req_dur_ms,target_msg_s,min_us,p50_us,p90_us,p95_us,p99_us,p999_us,max_us,mean_us,duration_ms,msg_per_sec`

**Sample file** (`-r`), one line per measured sample:
`timestamp,label,run,mode,seq,t1_ns,t2_ns,t4_ns,rtt_ns,rtt_us`. `rtt_ns` is `t4_ns - t1_ns`. A sample
belongs to the run of the result file with the same `run` and `timestamp`.

- 🕒 `timestamp` is the local time the run ended, `YYYY-MM-DD HH:MM:SS.mmm`.
- 🏷️ `label` is the text of `-l`, at most 32 characters, no comma or quote; empty without `-l`.
- 🔗 The latency columns have the same names as in
  [31_loclatency](../31_loclatency/ReadMe.md), so the files of both can be read by one script.

### Running All Modes with the Script

`run-benchmarks.py` starts the three processes once, runs every mode in that session and reports
the median of the runs per mode next to the published figures. Start it in the `bin/` directory:

```bash
python3 <areg-sdk>/tools/intern/run-benchmarks.py 30                          # all 22 modes
python3 <areg-sdk>/tools/intern/run-benchmarks.py 30 --modes bc0,bc64,pp0,pp64
```

All options and the result files:
[Running the Benchmarks with a Script](../README.md#running-the-benchmarks-with-a-script).

---

## How It Works

### Ping-Pong (RTT)

```
30_pubconsumer              mtrouter            30_pubprovider
      |                          |                        |
      |-- request_ping_pong ---->|-- TCP send() --------->|  t1 = consumer send
      |   (id, t1)               |                        |
      |                          |<-- response_ping_pong--|
      |<-- TCP send() -----------|   (id, t1, t2)         |
      |                          |                        |  t4 = consumer receive
      |                          |                        |
      |   RTT   = t4 - t1  (exact: same consumer clock)   |
```

The consumer sends one request at a time. The full 4-hop path (Client->Router->Service->Router->Client)
is measured in every RTT sample.

### Broadcast (One-Way)

```
30_pubprovider              mtrouter            30_pubconsumer
      |                          |                        |
      |-- broadcast_message ---->|-- TCP send() --------->|  t1 = provider send
      |   (id, t1)               |                        |  t4 = consumer receive
      |                          |                        |
      |   one-way = t4 - t1  (shared machine hardware clock)
```

---

## Consumer Commands

| Command        | Values           | Description                                              |
|:---------------|:-----------------|:---------------------------------------------------------|
| `-m=<mode>`    | See modes below  | Test mode: ping-pong or broadcast, with payload size     |
| `-m=<m1,m2>`   | Modes, comma list | Several modes, measured one after another in one session; `-s=N` runs each `N` times |
| `-m=all`       |                  | Every mode, one-way modes first, in one session          |
| `-c=<N>`       | > 0              | Sample count. Alone: **count-bounded** run (collect exactly `N` samples at max rate). With `-d`: paced run of `N` messages |
| `-d=<ms>`      | > 0              | Duration in **milliseconds**. Alone: **duration-bounded** run (max rate for `N` ms). With `-c`: **paced** run -- `-c` messages spread across `N` ms (target rate = `-c`/`N` msg/ms, best-effort) |
| `-w=<N>`       | >= 0             | Warmup count -- excluded from statistics                 |
| `-s[=N]`       | `N > 0`          | Start test with current settings (`-s` == `-s=1`, `-s=0` == `-s=1`) |
| `-p=<ms>`      | `ms >= 0`        | Pause between batch cycles (`-s=N`)                      |
| `-p`           | --               | Stop running test                                        |
| `-f[=<name>]`  | name (optional)  | Append every run to `<YYYYmmdd>-latency.csv`, or to `<name>.csv` |
| `-f=auto`      | --               | Append every run to the file of its mode                 |
| `-f=off`       | --               | Stop writing the results                                 |
| `-r[=off]`     | --               | Also write every sample into `<file>-samples.csv`        |
| `-l=<label>`   | ≤ 32 characters  | Text of the `label` column in the files; `-l` alone clears it |
| `-h`           | --               | Redraw the console layout; headless: print the usage     |
| `-q`           | --               | Quit consumer and provider                               |
| `-q=1`         | --               | Quit consumer only                                       |

**Available modes:**

| RTT modes | Extra payload | | OWT modes | Extra payload |
|:----------|:-------------:|-|:----------|:-------------:|
| `pp0`     | 0 B           | | `bc0`     | 0 B           |
| `pp8`     | 8 B           | | `bc8`     | 8 B           |
| `pp16`    | 16 B          | | `bc16`    | 16 B          |
| `pp32`    | 32 B          | | `bc32`    | 32 B          |
| `pp64`    | 64 B          | | `bc64`    | 64 B          |
| `pp128`   | 128 B         | | `bc128`   | 128 B         |
| `pp256`   | 256 B         | | `bc256`   | 256 B         |
| `pp512`   | 512 B         | | `bc512`   | 512 B         |
| `pp1024`  | 1 024 B       | | `bc1024`  | 1 024 B       |
| `pp4096`  | 4 096 B       | | `bc4096`  | 4 096 B       |
| `pp65536` | 65 536 B      | | `bc65536` | 65 536 B      |

---

## Benchmark Results

> Test configuration: `count=5000 warmup=1000`, 10 runs per mode, all modes in one session
> without restarting `mtrouter`, provider and consumer. Each value is the median of the 10 runs.
> Values in **μs** (microseconds). Build: `Release`, `AREG_LOGGING=OFF`.
> How every figure is measured: [Benchmark Measurement Rules](../../docs/wiki/08g-benchmark-measurement-rules.md).
>
> Raw data behind these numbers (December 2026, same laptop):
> → **[areg-latency-benchmark-linux-20261207.csv](../../docs/wiki/areg-latency-benchmark-linux-20261207.csv)** (Ubuntu 26.04, bare TTY)
> → **[areg-latency-benchmark-win-20261207.csv](../../docs/wiki/areg-latency-benchmark-win-20261207.csv)** (Windows 11)
>
> Full methodology, timestamp placement, and interpretation:
> → **[areg-sdk Performance Benchmarks](../../docs/wiki/08b-areg-sdk-performance-benchmarks.md)**
> → **[areg-sdk vs ZMQ / NanoMsg / NNG](../../docs/wiki/08c-areg-vs-hitachi-benchmark.md)**
> → **[areg-sdk Framework Rankings](../../docs/wiki/08d-areg-framework-rankings.md)**

### Cross-Platform Summary

> bc64 = 204 B one-way (OWT). pp64 = 204+212 B round-trip (RTT). Full service stack active on all platforms.

| Platform | OWT Min | OWT P50 | RTT Min | RTT P50 | RTT P99 |
|:---------|:-------:|:-------:|:-------:|:-------:|:-------:|
| **Linux** ¹ | **7.3 μs** | **~7.6 μs** | **14.4 μs** | **~15.0 μs** | **~18.3 μs** |
| **macOS M3 Pro** | 21.6 μs | 31.4 μs | 46.0 μs | 62.5 μs | 78.3 μs |
| **Windows 11** ² | 25.2 μs | 27.1 μs | 52.4 μs | 54.3 μs | 69.1 μs |

> ¹ Measured in December 2026 on the same i7-13700H / 32 GB DDR5-5200 laptop as Windows,
> Ubuntu 26.04, **Performance** power mode, from a bare TTY (no desktop session), cores not pinned.
> ² Measured in December 2026, Windows 11 Pro with default settings, same i7-13700H / 32 GB DDR5-5200 laptop.
> macOS: Apple M3 Pro, 32 GB LPDDR5. All three platforms tested on native SSD.
>
> Latency is **payload-insensitive up to 4 KB**: Linux Min increases 1.4 μs over a
> 20× size range (bc64 to bc4096).
>
> For comparison: gRPC C++ sequential RTT **~116–167 μs** over Unix domain socket (no service dispatch).
> Source: [MPI-HD, F. Werner, 2021](https://www.mpi-hd.mpg.de/personalhomes/fwerner/research/2021/09/grpc-for-ipc/)

---

### Linux – Ubuntu 26.04, Intel i7-13700H (mobile), 32 GB DDR5-5200

> Measured in December 2026. **Performance** power mode, bare TTY (no desktop session), cores
> not pinned, no network tuning. Values are the median of 10 runs per mode. `pp256` and `bc256`
> were not measured. A few single runs read up to twice the median; the median of ten keeps
> them from moving the published value. Raw data:
> [areg-latency-benchmark-linux-20261207.csv](../../docs/wiki/areg-latency-benchmark-linux-20261207.csv).

#### Ping-Pong RTT (μs)

| Mode    | Total msg size       | Min    | P50    | P95    | P99    | Mean   |
|:--------|:--------------------:|:------:|:------:|:------:|:------:|:------:|
| `pp0`   | 140 / 148 B          | 14.4   | 15.0   | 15.7   | 17.8   | 15.2   |
| `pp8`   | 148 / 156 B          | 14.4   | 14.8   | 15.6   | 17.4   | 15.3   |
| `pp16`  | 156 / 164 B          | 14.4   | 15.3   | 16.2   | 18.2   | 15.5   |
| `pp32`  | 172 / 180 B          | 14.5   | 15.1   | 16.0   | 18.1   | 15.2   |
| `pp64`  | 204 / 212 B          | 14.4   | 15.0   | 15.9   | 18.3   | 15.2   |
| `pp128` | 268 / 276 B          | 15.4   | 16.0   | 17.3   | 18.4   | 16.4   |
| `pp512` | 652 / 660 B          | 15.7   | 17.2   | 20.8   | 25.9   | 17.5   |
| `pp1024`| 1 164 / 1 172 B      | 15.9   | 16.7   | 18.2   | 21.5   | 17.2   |
| `pp4096`| 4 236 / 4 244 B      | 17.8   | 18.9   | 20.9   | 22.7   | 19.4   |
| `pp65536`| 65 676 / 65 684 B   | 64.6   | 67.1   | 69.0   | 73.2   | 67.5   |

#### Broadcast One-Way (μs)

| Mode      | Total msg size | Min    | P50   | P95   | P99   | Mean  |
|:----------|:--------------:|:------:|:-----:|:-----:|:-----:|:-----:|
| `bc0`     | 140 B          | 7.2    | 7.7   | 8.1   | 9.6   | 7.8   |
| `bc8`     | 148 B          | 7.3    | 7.8   | 8.6   | 9.4   | 7.9   |
| `bc16`    | 156 B          | 7.3    | 7.7   | 8.3   | 9.4   | 7.9   |
| `bc32`    | 172 B          | 7.3    | 7.6   | 7.8   | 9.6   | 7.7   |
| `bc64`    | 204 B          | 7.3    | 7.6   | 7.8   | 9.0   | 7.6   |
| `bc128`   | 268 B          | 7.4    | 7.7   | 8.0   | 8.9   | 7.7   |
| `bc512`   | 652 B          | 7.7    | 8.0   | 8.9   | 11.1  | 8.3   |
| `bc1024`  | 1 164 B        | 7.7    | 8.2   | 9.1   | 9.7   | 8.3   |
| `bc4096`  | 4 236 B        | 8.7    | 9.4   | 10.6  | 13.2  | 9.7   |
| `bc65536` | 65 676 B       | 32.1   | 32.9  | 34.5  | 36.7  | 33.4  |

---

### Windows 11 – Intel i7-13700H (mobile), 32 GB DDR5-5200

> Native SSD install, measured in December 2026 with default settings. Results are stable – no bimodal distribution.
> Cores not pinned, no network tuning. Values are the median of 10 runs per mode (20 for `pp8`). Raw data:
> [areg-latency-benchmark-win-20261207.csv](../../docs/wiki/areg-latency-benchmark-win-20261207.csv).

#### Ping-Pong RTT (μs)

| Mode      | Total msg size       | Min    | P50    | P95    | P99    | Mean   |
|:----------|:--------------------:|:------:|:------:|:------:|:------:|:------:|
| `pp0`     | 140 / 148 B          | 52.6   | 54.0   | 57.9   | 72.8   | 54.9   |
| `pp8`     | 148 / 156 B          | 52.9   | 54.1   | 56.8   | 69.9   | 54.8   |
| `pp16`    | 156 / 164 B          | 52.6   | 53.9   | 57.2   | 73.7   | 54.7   |
| `pp32`    | 172 / 180 B          | 52.7   | 54.0   | 56.4   | 68.3   | 54.7   |
| `pp64`    | 204 / 212 B          | 52.4   | 54.3   | 56.7   | 69.1   | 55.0   |
| `pp128`   | 268 / 276 B          | 53.5   | 54.9   | 59.5   | 80.1   | 56.1   |
| `pp512`   | 652 / 660 B          | 55.0   | 56.7   | 62.6   | 80.8   | 58.0   |
| `pp1024`  | 1 164 / 1 172 B      | 54.5   | 55.8   | 60.3   | 78.4   | 56.8   |
| `pp4096`  | 4 236 / 4 244 B      | 57.5   | 60.6   | 64.9   | 85.6   | 61.4   |
| `pp65536` | 65 676 / 65 684 B    | 120.5  | 142.4  | 206.0  | 241.5  | 154.7  |

#### Broadcast One-Way (μs)

| Mode      | Total msg size | Min    | P50    | P95    | P99    | Mean   |
|:----------|:--------------:|:------:|:------:|:------:|:------:|:------:|
| `bc0`     | 140 B          | 25.7   | 27.3   | 29.2   | 36.4   | 27.6   |
| `bc8`     | 148 B          | 25.6   | 27.1   | 28.8   | 36.0   | 27.4   |
| `bc16`    | 156 B          | 24.7   | 26.9   | 28.6   | 34.8   | 27.6   |
| `bc32`    | 172 B          | 25.1   | 27.2   | 28.5   | 34.0   | 27.6   |
| `bc64`    | 204 B          | 25.2   | 27.1   | 29.9   | 35.6   | 27.7   |
| `bc128`   | 268 B          | 26.1   | 27.7   | 29.2   | 35.6   | 27.9   |
| `bc512`   | 652 B          | 26.6   | 28.0   | 29.7   | 36.3   | 28.3   |
| `bc1024`  | 1 164 B        | 25.8   | 27.9   | 29.4   | 35.5   | 28.3   |
| `bc4096`  | 4 236 B        | 28.2   | 30.8   | 33.4   | 43.2   | 31.1   |
| `bc65536` | 65 676 B       | 56.9   | 59.2   | 66.9   | 89.9   | 60.9   |

---

### macOS – Apple M3 Pro, 32 GB LPDDR5 (native SSD)

> P99 consistency is exceptional: bc65536 P99 spread = 0.8 μs across 8 runs.

#### Ping-Pong RTT (μs)

| Mode      | Total msg size       | Min    | P50    | P95    | P99    |
|:----------|:--------------------:|:------:|:------:|:------:|:------:|
| `pp0`     | 140 / 148 B          | 46.4   | 63.3   | 74.8   | 78.1   |
| `pp64`    | 204 / 212 B          | 46.0   | 62.5   | 74.6   | 78.3   |
| `pp128`   | 268 / 276 B          | 48.1   | 65.4   | 75.7   | 79.0   |
| `pp256`   | 396 / 404 B          | 47.8   | 66.2   | 76.6   | 80.0   |
| `pp512`   | 652 / 660 B          | 48.8   | 69.5   | 78.0   | 81.0   |
| `pp1024`  | 1 164 / 1 172 B      | 47.9   | 65.5   | 75.7   | 79.0   |
| `pp4096`  | 4 236 / 4 244 B      | 49.5   | 70.3   | 78.6   | 81.8   |
| `pp65536` | 65 676 / 65 684 B    | 82.1   | 95.9   | 102.2  | 106.0  |

#### Broadcast One-Way (μs)

| Mode      | Total msg size | Min    | P50    | P95    | P99    |
|:----------|:--------------:|:------:|:------:|:------:|:------:|
| `bc0`     | 140 B          | 21.7   | 31.7   | 38.3   | 41.3   |
| `bc64`    | 204 B          | 21.6   | 31.4   | 37.8   | 40.6   |
| `bc128`   | 268 B          | 22.4   | 32.9   | 38.3   | 41.2   |
| `bc512`   | 652 B          | 22.8   | 34.3   | 39.5   | 42.9   |
| `bc1024`  | 1 164 B        | 23.0   | 33.4   | 39.3   | 42.6   |
| `bc4096`  | 4 236 B        | 23.2   | 34.5   | 40.1   | 43.2   |
| `bc65536` | 65 676 B       | 41.8   | 49.5   | 53.8   | 56.6   |

---

## Interpreting Results

| Metric   | Meaning                                                                 |
|:---------|:------------------------------------------------------------------------|
| **Min**  | Best-case -- OS scheduler and TCP cooperated perfectly                  |
| **P50**  | Median -- the typical case; half of all messages were faster            |
| **P95**  | 5% of messages took longer than this                                    |
| **P99**  | Tail latency -- use this for real-time deadline analysis                |
| **Max**  | Worst-case -- single OS scheduling or TCP ACK hiccup                   |
| **Mean** | Arithmetic average; skewed by outliers; less useful than P50            |

> [!TIP]
> Design real-time systems to **P99**, not P50. The gap between P50 and P99
> reveals how much jitter the OS scheduler and TCP stack introduce on your platform.

The RTT covers the full 4-hop path through `mtrouter`:

```
consumer serialize -> TCP write -> mtrouter receive -> mtrouter route -> TCP write ->
provider receive -> provider deserialize -> handler -> response serialize ->
TCP write -> mtrouter receive -> mtrouter route -> TCP write ->
consumer receive -> consumer deserialize -> response handler
```

Payload size has near-zero impact on latency up to at least 512 bytes --
the constant framing, routing, and dispatch overhead dominates.

---

## Competitive Context

These numbers are produced by a **full-stack framework** – centralized broker routing,
guaranteed thread affinity, and service dispatch are all active and included in every
measurement. This is not a raw transport benchmark.

Timestamps are taken **before serialization** (sender) and **after deserialization + dispatch**
(receiver) – the full production call path is inside the measured window.

| Framework | Transport | OWT / RTT | Metric | Source |
|:----------|:---------:|:---------:|:------:|:-------|
| **areg-sdk** | TCP, 2-hop broker (Linux, bare TTY, not pinned) | OWT **7.3 μs** Min / **~7.6 μs** P50 | Full: serialization + routing + dispatch | Measured – this example |
| **areg-sdk** | TCP, 2-hop broker (Linux, bare TTY, not pinned) | RTT **14.4 μs** Min / **~15.0 μs** P50 | Full: broker + dispatch + thread affinity | Measured – this example |
| **areg-sdk** | TCP, 2-hop broker (Windows) | RTT **54.3 μs** P50 | Full: broker + dispatch + thread affinity | Measured – this example |
| **areg-sdk** | TCP, 2-hop broker (macOS M3) | RTT **62.5 μs** P50 | Full: broker + dispatch + thread affinity | Measured – this example |
| NanoMsg | TCP, direct (Linux) | OWT **18.0 μs** Min / **21.9 μs** Avg | Raw transport, no dispatch | [Hitachi Energy, arXiv:2508.07934v1](https://arxiv.org/abs/2508.07934) |
| ZMQ | TCP, direct (Linux) | OWT **22.0 μs** Min / **27.5 μs** Avg | Raw transport, no dispatch | [Hitachi Energy, arXiv:2508.07934v1](https://arxiv.org/abs/2508.07934) |
| NNG | TCP, direct (Linux) | OWT **24.3 μs** Min / **34.9 μs** Avg | Raw transport, no dispatch | [Hitachi Energy, arXiv:2508.07934v1](https://arxiv.org/abs/2508.07934) |
| gRPC C++ | UDS, direct (Linux) | RTT **116 μs** median (other core) | Full RPC, HTTP/2 + protobuf | [MPI-HD, F. Werner, 2021](https://www.mpi-hd.mpg.de/personalhomes/fwerner/research/2021/09/grpc-for-ipc/) |

> **areg-sdk on Linux (OWT, TCP, 2-hop, bare TTY, cores not pinned)** achieves lower Min, Mean,
> *and* tail latency than NanoMsg, ZMQ, and NNG (raw TCP, direct, isolated cores, low load) –
> while routing through a centralized broker and including full typed serialization and
> dispatch on both sides. No metric favors the raw competitors; the one tie is the Min at
> 64 KB, equal to NanoMsg's. See [08c](../../docs/wiki/08c-areg-vs-hitachi-benchmark.md) for the
> full per-payload-size breakdown.
>
> **RTT floor claim:** areg-sdk pp64 RTT Min (14.4 μs) < 2 × NanoMsg direct OWT Min (18.0 × 2 = 36 μs).
> The complete service framework adds less overhead than a second raw TCP hop.
>
> Raw output of these exact runs:
> [areg-latency-benchmark-linux-20261207.csv](../../docs/wiki/areg-latency-benchmark-linux-20261207.csv) (Linux) ·
> [areg-latency-benchmark-win-20261207.csv](../../docs/wiki/areg-latency-benchmark-win-20261207.csv) (Windows)
>
> For the full competitive analysis, see:
> → **[areg-sdk vs ZMQ / NanoMsg / NNG](../../docs/wiki/08c-areg-vs-hitachi-benchmark.md)**
> → **[areg-sdk Framework Rankings](../../docs/wiki/08d-areg-framework-rankings.md)**
