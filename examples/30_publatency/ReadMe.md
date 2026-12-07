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
> are being timed. Measured on WSL2, `bc64` reports about 113 us with the console and about
> 80 us without it. Never compare a number taken with the console against one taken without.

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

**3. Run the consumer** with one mode per call, and save what it prints:

```bash
./30_pubconsumer.elf -m=pp64 -c=10000 -w=1000 -s=8 > pp64.txt
```

It prints one line per run and then quits, together with the provider. It ends with exit code `0`
when the runs finished and `2` when they did not. The router keeps running; stop it at the end.

```
run 1   mode pp64    samples 10000   min   151.923 p50   160.295 p95   208.798 p99 ... max ... mean ... dur ... ms rate ... msg/s
```

`min` to `mean` are in microseconds, `dur` is the measured time of the run, and `rate` is in messages
per second. For the next mode, start the provider again and run the consumer with the new `-m`.

**4. Keep the results in a file (optional).** Add `-f` to the consumer's command line. Every run
is appended as one line to `<YYYYmmdd>-latency.csv`, so calling the consumer once per mode collects
all modes of the day in one file:

```bash
./30_pubconsumer.elf -m=pp64 -c=10000 -w=1000 -s=8 -f
./30_pubconsumer.elf -m=bc64 -c=10000 -w=1000 -s=8 -f    # provider started again; appended to the same file
```

**For numbers that can be compared:** use the same `-c` and `-w` on both sides, restart all three
processes before changing the mode, and never compare a headless number with a console number.

### Saving the Results

| Command | Writes to | Effect |
|:--------|:----------|:-------|
| `-f` | `<YYYYmmdd>-latency.csv` | Appends every run, all modes, to one file |
| `-f=<name>` | `<name>.csv` | The same, into the file you name |
| `-f=auto` | `<YYYYmmdd>-latency-<mode>.csv` | One file per mode; `-m` switches to the file of the new mode |
| `-f=off` | – | Stops writing; the settings stay as they are |
| `-r` / `-r=off` | `<file>-samples.csv` | Also writes every measured sample, beside the result file |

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
`run,timestamp,mode,stop,count,warmup,req_dur_ms,target_msg_s,min_us,p50_us,p95_us,p99_us,max_us,mean_us,dur_ms,msg_s`

**Sample file** (`-r`), one line per measured sample:
`run,timestamp,mode,seq,t1_ns,t2_ns,t4_ns,rtt_ns,rtt_us`. `rtt_ns` is `t4_ns - t1_ns`. A sample
belongs to the run of the result file with the same `run` and `timestamp`.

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
| `-c=<N>`       | > 0              | Sample count. Alone: **count-bounded** run (collect exactly `N` samples at max rate). With `-d`: paced run of `N` messages |
| `-d=<ms>`      | > 0              | Duration in **milliseconds**. Alone: **duration-bounded** run (max rate for `N` ms). With `-c`: **paced** run -- `-c` messages spread across `N` ms (target rate = `-c`/`N` msg/ms, best-effort) |
| `-w=<N>`       | >= 0             | Warmup count -- excluded from statistics                 |
| `-s[=N]`       | `N > 0`          | Start test with current settings (`-s` == `-s=1`, `-s=0` == `-s=1`) |
| `-p=<ms>`      | `ms >= 0`        | Pause between batch cycles (`-s=N`)                      |
| `-p`           | --               | Stop running test                                        |
| `-i`           | --               | Show current settings                                    |
| `-f[=<name>]`  | name (optional)  | Append every run to `<YYYYmmdd>-latency.csv`, or to `<name>.csv` |
| `-f=auto`      | --               | Append every run to the file of its mode                 |
| `-f=off`       | --               | Stop writing the results                                 |
| `-r[=off]`     | --               | Also write every sample into `<file>-samples.csv`        |
| `-h`           | --               | Show help / redraw the console layout                    |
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

> Test configuration: `count=10000 warmup=1000` for RTT (`ppX`); `count=5000 warmup=1000` for OWT (`bcX`).
> Values in **μs** (microseconds). Build: `Release`, `AREG_LOGGING=OFF`.
>
> **Current reference (Linux):** bare TTY (no desktop GUI), `mtrouter`/provider/consumer each
> pinned to a dedicated physical core via `taskset`, all three processes restarted before
> switching test modes, 10 cycles per mode averaged. See
> [08b §2.1](../../docs/wiki/08b-areg-sdk-performance-benchmarks.md#21-measurement-environment-terminal-restart-protocol-and-absolute-floor)
> for why a desktop terminal session or unpinned cores read measurably higher.
>
> Raw data behind these numbers:
> → **[areg-latency-benchmark-20260705.csv](../../docs/wiki/areg-latency-benchmark-20260705.csv)** (bare TTY, current reference)
> → **[areg-latency-benchmark-20260629.txt](../../docs/wiki/areg-latency-benchmark-20260629.txt)** (`gnome-terminal`, earlier round, 8 runs, no restart between runs)
>
> Full methodology, timestamp placement, and interpretation:
> → **[areg-sdk Performance Benchmarks](../../docs/wiki/08b-areg-sdk-performance-benchmarks.md)**
> → **[areg-sdk vs ZMQ / NanoMsg / NNG](../../docs/wiki/08c-areg-vs-hitachi-benchmark.md)**
> → **[areg-sdk Framework Rankings](../../docs/wiki/08d-areg-framework-rankings.md)**

### Cross-Platform Summary

> bc64 = 204 B one-way (OWT). pp64 = 204+212 B round-trip (RTT). Full service stack active on all platforms.

| Platform | OWT Min | OWT P50 | RTT Min | RTT P50 | RTT P99 |
|:---------|:-------:|:-------:|:-------:|:-------:|:-------:|
| **Linux** ¹ | **9.6 μs** | **~9.9 μs** | **19.1 μs** | **~19.6 μs** | ~20.9 μs |
| **macOS M3 Pro** | 21.6 μs | 31.4 μs | 46.0 μs | 62.5 μs | 78.3 μs |
| **Windows 11** | 32.5 μs | 40.3 μs | 64.0 μs | 82.5 μs | 107.8 μs |

> ¹ Same i7-13700H / 32 GB DDR4 laptop as Windows, Ubuntu 26.04, **Performance** power mode,
> bare TTY, cores pinned via `taskset`. The single lowest sample observed to date is 9.14 μs
> (OWT) / 18.34 μs (RTT). A `gnome-terminal` desktop session reads ~0.9–1.4 μs higher; not
> pinning cores at all adds a further ~2–4 μs on top of either dataset.
> macOS: Apple M3 Pro, 32 GB LPDDR5. All three platforms tested on native SSD.
>
> Latency is **payload-insensitive up to 4 KB**: Linux Min increases only 1.0 μs over a
> 20× size range (bc64 to bc4096).
>
> For comparison: gRPC C++ sequential RTT **~116–167 μs** over Unix domain socket (no service dispatch).
> Source: [MPI-HD, F. Werner, 2021](https://www.mpi-hd.mpg.de/personalhomes/fwerner/research/2021/09/grpc-for-ipc/)

---

### Linux – Ubuntu 26.04, Intel i7-13700H (mobile), 32 GB DDR4

> **Performance** power mode, bare TTY (no desktop GUI), cores pinned via `taskset`, all
> three processes restarted before each mode switch. Values are averages across 10
> consecutive cycles per mode. Min and P50 are tight and stable across cycles.

#### Ping-Pong RTT (μs)

| Mode    | Total msg size       | Min    | P50    | P95    | P99    | Mean   |
|:--------|:--------------------:|:------:|:------:|:------:|:------:|:------:|
| `pp0`   | 140 / 148 B          | 18.7   | 19.2   | 19.6   | 20.6   | 19.3   |
| `pp8`   | 148 / 156 B          | 18.9   | 19.2   | 19.7   | 20.7   | 19.3   |
| `pp16`  | 156 / 164 B          | 18.8   | 19.2   | 19.7   | 20.6   | 19.3   |
| `pp32`  | 172 / 180 B          | 19.0   | 19.3   | 19.8   | 20.7   | 19.4   |
| `pp64`  | 204 / 212 B          | 19.1   | 19.5   | 20.1   | 20.9   | 19.6   |
| `pp128` | 268 / 276 B          | 19.2   | 19.6   | 20.5   | 21.1   | 19.7   |
| `pp256` | 396 / 404 B          | 19.6   | 20.0   | 21.0   | 21.5   | 20.1   |
| `pp512` | 652 / 660 B          | 20.2   | 20.6   | 21.8   | 22.3   | 20.8   |
| `pp1024`| 1 164 / 1 172 B      | 19.8   | 20.6   | 21.8   | 22.5   | 20.8   |
| `pp4096`| 4 236 / 4 244 B      | 21.3   | 22.2   | 24.0   | 24.6   | 22.5   |
| `pp65536`| 65 676 / 65 684 B   | 60.7   | 63.4   | 65.0   | 67.3   | 62.9   |

#### Broadcast One-Way (μs)

| Mode      | Total msg size | Min    | P50   | P95   | P99   | Mean  |
|:----------|:--------------:|:------:|:-----:|:-----:|:-----:|:-----:|
| `bc0`     | 140 B          | 9.4    | 9.7   | 9.8   | 10.8  | 9.7   |
| `bc8`     | 148 B          | 9.4    | 9.7   | 9.9   | 10.9  | 9.8   |
| `bc16`    | 156 B          | 9.4    | 9.7   | 9.9   | 10.8  | 9.8   |
| `bc32`    | 172 B          | 9.4    | 9.7   | 9.9   | 10.8  | 9.8   |
| `bc64`    | 204 B          | 9.6    | 9.9   | 10.1  | 11.0  | 9.9   |
| `bc128`   | 268 B          | 9.6    | 9.9   | 10.1  | 11.0  | 9.9   |
| `bc256`   | 396 B          | 9.8    | 10.1  | 10.4  | 11.2  | 10.1  |
| `bc512`   | 652 B          | 10.1   | 10.4  | 11.1  | 11.6  | 10.5  |
| `bc1024`  | 1 164 B        | 10.0   | 10.4  | 11.4  | 11.6  | 10.5  |
| `bc4096`  | 4 236 B        | 10.6   | 11.0  | 12.3  | 13.0  | 11.2  |
| `bc65536` | 65 676 B       | 26.0   | 26.7  | 28.2  | 31.0  | 26.9  |

> Earlier `gnome-terminal` desktop-session dataset (8 runs, no restart between runs) reads
> ~0.9–1.4 μs higher at every mode – see
> [areg-latency-benchmark-20260629.txt](../../docs/wiki/areg-latency-benchmark-20260629.txt) and
> [08b §2.1](../../docs/wiki/08b-areg-sdk-performance-benchmarks.md#21-measurement-environment-terminal-restart-protocol-and-absolute-floor).

---

### Windows 11 – Intel i7-13700H (mobile), 32 GB DDR4

> Native SSD install. Results are stable – no bimodal distribution.

#### Ping-Pong RTT (μs)

| Mode      | Total msg size       | Min    | P50    | P95    | P99    | Mean   |
|:----------|:--------------------:|:------:|:------:|:------:|:------:|:------:|
| `pp0`     | 140 / 148 B          | 63.0   | 81.9   | 84.6   | 104.9  | 81.9   |
| `pp32`    | 172 / 180 B          | 63.5   | 82.0   | 84.8   | 108.0  | 82.3   |
| `pp64`    | 204 / 212 B          | 64.0   | 82.5   | 85.2   | 107.8  | 82.5   |
| `pp128`   | 268 / 276 B          | 64.5   | 82.5   | 89.3   | 133.0  | 83.5   |
| `pp256`   | 396 / 404 B          | 64.5   | 82.5   | 85.0   | 108.8  | 82.5   |
| `pp512`   | 652 / 660 B          | 65.0   | 84.1   | 87.0   | 113.5  | 84.5   |
| `pp1024`  | 1 164 / 1 172 B      | 65.3   | 83.0   | 85.8   | 112.5  | 83.5   |
| `pp4096`  | 4 236 / 4 244 B      | 69.1   | 85.3   | 89.6   | 114.1  | 86.7   |
| `pp65536` | 65 676 / 65 684 B    | 115.6  | 142.5  | 204.8  | 242.9  | 152.8  |

#### Broadcast One-Way (μs)

| Mode      | Total msg size | Min    | P50    | P95    | P99    | Mean   |
|:----------|:--------------:|:------:|:------:|:------:|:------:|:------:|
| `bc0`     | 140 B          | 32.0   | 39.5   | 41.9   | 57.1   | 40.1   |
| `bc64`    | 204 B          | 32.5   | 40.3   | 43.3   | 60.0   | 41.2   |
| `bc128`   | 268 B          | 33.0   | 40.5   | 43.5   | 53.6   | 40.5   |
| `bc256`   | 396 B          | 33.4   | 41.6   | 46.3   | 72.0   | 42.2   |
| `bc512`   | 652 B          | 33.5   | 41.4   | 46.0   | 68.6   | 42.0   |
| `bc1024`  | 1 164 B        | 33.8   | 41.8   | 45.8   | 60.4   | 42.9   |
| `bc4096`  | 4 236 B        | 36.4   | 46.7   | 49.8   | 67.4   | 46.1   |
| `bc65536` | 65 676 B       | 57.6   | 72.8   | 76.9   | 104.3  | 73.7   |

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
| **areg-sdk** | TCP, 2-hop broker (Linux, bare TTY, pinned) | OWT **9.6 μs** Min / **~9.9 μs** P50 | Full: serialization + routing + dispatch | Measured – this example |
| **areg-sdk** | TCP, 2-hop broker (Linux, bare TTY, pinned) | RTT **19.1 μs** Min / **~19.6 μs** P50 | Full: broker + dispatch + thread affinity | Measured – this example |
| **areg-sdk** | TCP, 2-hop broker (Windows) | RTT **82.5 μs** P50 | Full: broker + dispatch + thread affinity | Measured – this example |
| **areg-sdk** | TCP, 2-hop broker (macOS M3) | RTT **62.5 μs** P50 | Full: broker + dispatch + thread affinity | Measured – this example |
| NanoMsg | TCP, direct (Linux) | OWT **18.0 μs** Min / **21.9 μs** Avg | Raw transport, no dispatch | [Hitachi Energy, arXiv:2508.07934v1](https://arxiv.org/abs/2508.07934) |
| ZMQ | TCP, direct (Linux) | OWT **22.0 μs** Min / **27.5 μs** Avg | Raw transport, no dispatch | [Hitachi Energy, arXiv:2508.07934v1](https://arxiv.org/abs/2508.07934) |
| NNG | TCP, direct (Linux) | OWT **24.3 μs** Min / **34.9 μs** Avg | Raw transport, no dispatch | [Hitachi Energy, arXiv:2508.07934v1](https://arxiv.org/abs/2508.07934) |
| gRPC C++ | UDS, direct (Linux) | RTT **116 μs** median (other core) | Full RPC, HTTP/2 + protobuf | [MPI-HD, F. Werner, 2021](https://www.mpi-hd.mpg.de/personalhomes/fwerner/research/2021/09/grpc-for-ipc/) |

> **areg-sdk on Linux (OWT, TCP, 2-hop, bare TTY, pinned cores)** achieves lower Min, Mean,
> *and* tail latency than NanoMsg, ZMQ, and NNG (raw TCP, direct, isolated cores, low load) –
> while routing through a centralized broker and including full typed serialization and
> dispatch on both sides. No metric – Min, Avg, or tail – favors the raw competitors at
> this dataset; see [08c](../../docs/wiki/08c-areg-vs-hitachi-benchmark.md) for the full
> per-payload-size breakdown.
>
> **RTT floor claim:** areg-sdk pp64 RTT Min (19.1 μs) < 2 × NanoMsg direct OWT Min (18.0 × 2 = 36 μs).
> The complete service framework adds less overhead than a second raw TCP hop.
>
> Raw output of these exact runs:
> [areg-latency-benchmark-20260705.csv](../../docs/wiki/areg-latency-benchmark-20260705.csv) (bare TTY, current) ·
> [areg-latency-benchmark-20260629.txt](../../docs/wiki/areg-latency-benchmark-20260629.txt) (`gnome-terminal`, earlier round)
>
> For the full competitive analysis, see:
> → **[areg-sdk vs ZMQ / NanoMsg / NNG](../../docs/wiki/08c-areg-vs-hitachi-benchmark.md)**
> → **[areg-sdk Framework Rankings](../../docs/wiki/08d-areg-framework-rankings.md)**
