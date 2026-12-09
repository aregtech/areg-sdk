# 23_pubdatarate

🚀 **Type:** IPC / Multi-Process

## Overview

Distributed systems demand frameworks that stay out of the way when data moves fast.
**23_pubdatarate** stress-tests exactly that: a **Public Service Provider** streams
continuous bitmap payloads to one or more **Service Consumers** across process
boundaries, while the framework routes, delivers, and tracks every message – all
without a dedicated networking library underneath.

> [!TIP]
> The `mtrouter` console shows **network-layer throughput** – the most accurate signal.
> The provider and consumer consoles show send/receive rates at the application level,
> which differ slightly. See [Interpreting Results](#interpreting-results).

---

### Data Rate – Large Payload (~3 MB per message)

| Platform       | Peak          | Sustained      |
|----------------|---------------|----------------|
| Linux ¹        | **~8.3 GB/s** | ~5.9 GB/s      |
| macOS M3 Pro   | ~7.3 GB/s     | ~6.8 GB/s      |
| Windows 11 ²   | **~3.2 GB/s** | ~2.4 GB/s      |

---

### Message Rate – Very Small Payload (~0.5 KB per message)

| Platform     | Peak            | Sustained     |
|--------------|-----------------|---------------|
| Linux ¹      | **~5.0M msg/s** | ~3.8M msg/s   |
| macOS M3 Pro | **~3.0M msg/s** | ~2.5M msg/s   |
| Windows 11 ² | **~3.7M msg/s** | ~2.4M msg/s   |

All x86 rows: same physical machine, Intel i7-13700H, 32 GB DDR5-5200. macOS: Apple M3 Pro, 32 GB LPDDR5.
Decimal units, 1 GB = 10⁹ bytes. Figures measured before December 2026 were read in 2²⁰-byte
megabytes and are converted (× 1.048576).

¹ Measured in December 2026 at the consumer with `-f=auto`, Ubuntu 26.04 from a bare TTY, **Performance** power mode,
cores not pinned, no network tuning: data rate 5.88 GB/s stable for 240 s (`-w=1024 -h=1024 -l=1024 -t=25 -c=49`),
message rate 3.76M msg/s stable for 180 s (`-w=128 -h=128 -l=1 -t=25 -c=12`); peak = best one-second reading.
Raw data: [data rate](../../docs/wiki/areg-datarate-benchmark-linux-20261207.csv), [message rate](../../docs/wiki/areg-msgrate-benchmark-linux-20261207.csv);
[per-setting tables](../../docs/wiki/08b-areg-sdk-performance-benchmarks.md#71-linux--ubuntu-2604-lts-performance-mode-i7-13700h-32-gb-ddr5-5200-bare-tty).  
² Measured in December 2026 at the consumer with `-f=auto`, default Windows settings (no network tuning):
data rate 2.39 GB/s stable for 180 s (`-w=1024 -h=1024 -l=1024 -t=25 -c=20`), message rate 2.44M msg/s
stable for 240 s (`-w=128 -h=128 -l=1 -t=25 -c=8`); peak = best one-second reading.
Raw data: [data rate](../../docs/wiki/areg-datarate-benchmark-win-20261207.csv), [message rate](../../docs/wiki/areg-msgrate-benchmark-win-20261207.csv);
[per-setting tables](../../docs/wiki/08b-areg-sdk-performance-benchmarks.md#73-windows-11--i7-13700h-32-gb-ddr5-5200).

**Methodology:**
- TCP `localhost`, 1:1 connection (single provider → single consumer) via `mtrouter`.
- All tests use Areg SDK with full service dispatch, built-in threading, and automatic framing.
- macOS measured at `mtrouter` – the highest-accuracy measurement point (see [Interpreting Results](#interpreting-results));
  Linux and Windows measured at `23_pubclient`, recorded with `-f=auto` (footnotes ¹ and ²).
- Reported ranges reflect the most frequently observed values; occasional peak readings may exceed the upper bound.

These numbers come from a full-stack, service-oriented pipeline – location-transparent
service discovery, type-safe IPC, automatic reconnection – none of which is stripped
away for the benchmark. **What you measure here is what your production system gets.**

---

**Use this example to:**

- **Stress-test** your hardware ceiling – when the consumer dispatch saturates, memory
  grows unbounded, giving you a clear upper bound for your hardware configuration.
- **Profile** data-intensive pipelines before committing to an architecture.
- **Validate** that the framework overhead is negligible for your use case.
- **Experiment** with payload sizes, timing, and channel counts to find your system's ceiling.

> [!NOTE]
> This example requires **Multi-Target Router (`mtrouter`)** for inter-process message routing.
> Ensure `mtrouter` is running before starting provider or consumer processes.
> The `areg.init` file must have the correct IP address and port configured.

---

## Table of Contents

- [Concepts Shown](#concepts-shown)
- [Sub-Projects](#sub-projects)
- [How It Works](#how-it-works)
- [Building the project](#building-the-project)
- [Running the Benchmark](#running-the-benchmark)
  - [Step 1: Start mtrouter](#step-1-start-mtrouter)
  - [Step 2: Start the Consumer](#step-2-start-the-consumer)
  - [Step 3: Start the Provider](#step-3-start-the-provider)
  - [Provider Command Reference](#provider-command-reference)
  - [Benchmark Recipes](#benchmark-recipes)
- [Taking Measurements](#taking-measurements)
  - [Recording the Rates to a File](#recording-the-rates-to-a-file)
  - [Running Without the Console](#running-without-the-console)
- [Interpreting Results](#interpreting-results)
- [Use Cases](#use-cases)

---

## Concepts Shown

- **Real-Time Data Rate Monitoring** – Measure and display network throughput for
  communications between provider and consumers.
- **Service Interface Automation** – Uses the Areg SDK code generator to automate
  **Object RPC** message creation and dispatching.
- **Efficient Large Data Transfer** – Demonstrates sending and receiving bitmap
  images over IPC using the full service stack.
- **Fault-Tolerant Communication** – Ensures reliable delivery of messages even
  under process restart or network interruption.

---

## Sub-Projects

| Sub-Project | Role | Description |
|---|---|---|
| **[23_generated](./services/LargeData.siml)** | Generated code | Object RPC stubs auto-generated from `LargeData.siml` – provides the full IPC infrastructure |
| **[23_pubservice](./pubservice/)** | Provider | Generates bitmap frames, streams them to consumers, displays real-time send rates |
| **[23_pubclient](./pubclient/)** | Consumer | Receives bitmap frames, dispatches RPC calls, displays real-time receive rates, records them into CSV files on request |

---

## How It Works

```
23_pubservice                mtrouter               23_pubclient
      |                          |                        |
      |-- TCP send() ----------->|                        |
      |   (raw buffer, no        |-- TCP send() --------->|
      |    re-serialization)     |   (same raw buffer)    |
      |                          |                        |
      |<-- scope control --------|<-- connect/subscribe --|
```

The provider serializes a bitmap frame once and sends it to `mtrouter` as a raw buffer.
The router forwards the **same buffer** to every connected consumer without re-serialization –
it is a buffer relay, not a message broker. The consumer's socket pump receives the raw
buffer and queues it for the dispatch thread, which deserializes and executes the RPC call.

Both the provider and the consumer independently measure and display transfer rates.
The `mtrouter` console shows incoming and outgoing byte rates simultaneously – the
most accurate throughput signal, because it uses a high-precision timer and sees
both directions at the socket boundary.

The Areg Framework handles reconnection after process restart and thread dispatch on the consumer side automatically.

---

## Building the Project

For best benchmark results, build in `Release` configuration with no logging:
```bash
cmake -B ./build -DCMAKE_BUILD_TYPE=Release -DAREG_COMPILER_FAMILY=gnu -DAREG_LOGGING=OFF -DAREG_TESTS=OFF
cmake --build ./build --parallel
```

---

## Running the Benchmark

> [!IMPORTANT]
> Executable extensions differ by platform: `.exe` on Windows, `.elf` on Linux,
> `.mac` on macOS. For example: `mtrouter.exe` / `mtrouter.elf` / `mtrouter.mac`.
> The commands below include extensions – adjust if your build uses different conventions.

---

### Step 1: Start `mtrouter`

Start the router first. It must be running before provider or consumer attempt to connect.

```bash
# Linux
./mtrouter.elf

# macOS
./mtrouter.mac

# Windows
.\mtrouter.exe
```

Leave the `mtrouter` console visible – it shows live byte rates and provides
the most accurate throughput signal of the three processes.

---

### Step 2: Start the Consumer

Start one or more consumer instances in separate terminals. The consumer waits
for the provider to connect and begin broadcasting.

```bash
# Linux
./23_pubclient.elf

# macOS
./23_pubclient.mac

# Windows
.\23_pubclient.exe
```

Multiple consumers can connect simultaneously. Each receives the full broadcast
stream independently.

To keep the measured rates in a file, start the consumer with **`-f`** (for example
`.\23_pubclient.exe -f`), or type `-f` in its console. See
[Recording the Rates to a File](#recording-the-rates-to-a-file).

---

### Step 3: Start the Provider

Start the provider in its own terminal. Configure parameters first, then type `-s` to start.

```bash
# Linux
./23_pubservice.elf

# macOS
./23_pubservice.mac

# Windows
.\23_pubservice.exe
```

> [!WARNING]
> **At high throughput rates, `23_pubclient` will exhaust memory and be killed by the OS.**
> This is expected – it defines the hardware ceiling. Before this happens:
> - Type **`-p`** in the `23_pubservice` console to **pause** the stream, or
> - Type **`-q`** to **quit** the provider entirely.
> Stop the stream before `23_pubclient` runs out of memory, especially when scaling
> channels (`-c`) beyond the stable dispatch ceiling.

---

### Provider Command Reference

All commands are entered interactively in the `23_pubservice` console while running.

| Command    | Long form        | Range       | Description                                                                         |
|------------|------------------|-------------|-------------------------------------------------------------------------------------|
| `-w=<N>`   | `--width=<N>`    | 32 – 32768  | Frame width in pixels                                                               |
| `-h=<N>`   | `--height=<N>`   | 32 – 32768  | Frame height in pixels                                                              |
| `-l=<N>`   | `--lines=<N>`    | 1 – height  | Lines per transmitted block; set equal to height to send one full frame per message |
| `-t=<N>`   | `--time=<N>`     | 0, 10 – 100000 | Time in nanoseconds to generate one pixel; `0` = full speed, 1 to 9 become 10                         |
| `-c=<N>`   | `--channels=<N>` | 1 – 96      | Parallel channels – primary multiplier for throughput and message rate              |
| `-d=<N>`   | `--duration=<N>` | 1 – 86400   | Stream for N seconds once a consumer is connected, then quit; `-p` cancels the count, `-s` starts it again |
| `-i`       | `--info`         | –           | Display current configuration                                                       |
| `-h`       | `--help`         | –           | Display help message                                                                |
| `-s`       | `--start`        | –           | Start streaming                                                                     |
| `-p`       | `--stop`         | –           | Stop streaming                                                                      |
| `-q`       | `--quit`         | –           | Quit the application                                                                |

> [!NOTE]
> `-h=<N>` (with `=` and a value) sets frame height. `-h` alone (no `=`) displays help.
> Parameters `-w`, `-h=`, `-l`, `-t`, `-c` must be set **before** typing `-s`.
> To change parameters mid-run: stop with `-p`, reconfigure, then restart with `-s`.

**How channels scale throughput:**

Each channel (`-c`) is an independent data stream modeled as a pixel scanner:
one pixel (`bytes_per_pixel` bytes) is generated every `pixel_time_ns` nanoseconds.
Increasing `-c` scales both data rate and message rate proportionally.

Theoretical throughput:

```
data_rate_bytes_per_sec = (1e9 / pixel_time_ns) × bytes_per_pixel × channels

message_rate_per_sec    = (1e9 / (width × lines_per_block × pixel_time_ns)) × channels
```

In practice, measured rates are slightly below theoretical due to scheduling
jitter and socket buffer behavior.

---

### Benchmark Recipes

> [!IMPORTANT]
> **Monitor `23_pubclient` memory usage during high-rate tests.** When message rate
> exceeds the stable dispatch ceiling (~3.8M msg/s on Linux, ~2.4M msg/s on Windows, ~500–600K on macOS),
> the consumer queue grows unbounded and memory climbs until the OS terminates the process.
> **Before this happens, type `-p` (pause) or `-q` (quit) in the `23_pubservice` console.**
> Read `mtrouter` output just before stopping – that is your hardware's throughput ceiling.

Enter the parameters in the `23_pubservice` console, then type `-s` to start.

> [!TIP]
> Watch all three consoles simultaneously: provider shows send rate, consumer
> shows receive rate, `mtrouter` shows network-layer rate. The three values
> differ slightly – see [Interpreting Results](#interpreting-results).
>
> The `23_pubservice` application prints the computed theoretical rates whenever
> you change parameters, before you type `-s`. Use this to confirm your
> configuration matches the expected values.

---

#### Recipe 1 – Large payload data rate (~3 MB per message)

> **Target:** Measure maximum data throughput with large bitmap frames.

```
-w=1024 -h=1024 -l=1024 -t=25 -c=20
```

**What this does:** Sends full 1024×1024 frames as single ~3 MB blocks.
One frame takes ~26 ms to generate (1024 × 1024 × 25 ns), producing 38 frames/sec
and ~120 MB/s per channel. With `-c=20`, the theoretical total is **~2.40 GB/s**
at 762 messages/sec.

**Scaling with `-c`:**

| `-c` | Data Rate   |
|------|-------------|
| 10   | ~1.2 GB/s   |
| 30   | ~3.6 GB/s   |
| 50   | ~6.0 GB/s   |

You can fine-tune the data rate by adjusting `-t`. Smaller `-t` → higher rate.
For example, `-c=25 -t=28` produces ~2.68 GB/s:

```
-w=1024 -h=1024 -l=1024 -c=25 -t=28
```

---

#### Recipe 2 – Small payload message rate (~3 KB per message)

> **Target:** Measure maximum message throughput with small frames.

```
-w=1024 -h=1024 -l=1 -t=25 -c=4
```

**What this does:** Sends single-line slices of a 1024-wide frame (~3 KB each).
`-c=4` produces ~156K messages/sec.

**Scaling with `-c` and `-t`:**

Tune 3MB message rate by changing number of channels and pixel time:

| `-c` | `-t` | 1024 x 1024 (~3MB) |
|------|------|--------------------|
| 4    |  25  | ~156K msg/s        |
| 8    |  26  | ~300K msg/s        |
| 15   |  29  | ~505K msg/s        |

---

#### Recipe 3 – Very small payload message rate (~0.5 KB per message)

> **Target:** Measure per-message overhead with minimal payload.

```
-w=128 -h=128 -l=1 -t=25 -c=1
```

**What this does:** Sends single-line slices of a 128×128 frame.
Each block is `128 × 1 × 3 = 384 bytes` (~0.5KB message is `image data` + `message header` + `routing info`). `-t=25` with `-c=1` produces ~312K messages/sec.

**Scaling with `-c` and `-t`:**

Tune the message rate by changing number of channels and pixel time:

| `-c` | `-t` | 128 x 128 (~0.5 KB) |
|------|------|--------------------|
| 1    |  25  | ~312K msg/s        |
| 2    |  31  | ~504K msg/s        |
| 4    |  26  | ~1.2M msg/s        |

> [!NOTE]
> The `23_pubservice` application prints the computed rates whenever you change
> parameters. Example output for `-w=128 -h=128 -l=1 -c=4 -t=26`:
>
> ```
> Input options. Or type '-q' to quit application, or type '-h' to read help:
>
> ---------------------------------------
> Printing image current options:
> The large data state is : STOPPED
>        Width ...........:     128 pix.
>        Height ..........:     128 pix.
>        Lines per Block .:       1 lns.
>        Pixel Time ......:      26 ns.
>        Channels ........:       4 ch.
>        Time per Block ..:    3.33 us.
>        Block Size ......:  384.00  B.
>        Block Rate ......:  300480 blocks/sec/ch.
>        Theoretical rate.:  115.38 MB / sec (per channel)
>        Total Block Rate : 1201923 blocks/sec
>        Total rate ......:  461.54 MB / sec (all channels)
>        Connected client :       1 clients.
> ---------------------------------------
> ```

---

## Taking Measurements

The rates are live values, redrawn once per second in the three consoles. The steps below
read them off the consoles. To keep them, let the consumer write them into CSV files:
see [Recording the Rates to a File](#recording-the-rates-to-a-file).

**1. Build** in `Release` with `AREG_LOGGING=OFF` (see [Building the Project](#building-the-project)),
then `cd` into the `bin/` directory of the build.

**2. Start the three processes** in three terminals, in this order:

```bash
./mtrouter.elf
./23_pubclient.elf
./23_pubservice.elf -w=1024 -h=1024 -l=1024 -t=25 -c=20 -s
```

The provider takes the same options on its command line as in its console. With `-s` it
starts streaming at once, without typing anything. Without `-s`, type the options and
then `-s` in its console.

**3. Read the numbers** once the values have settled, after a few seconds:

| Console | Line | Unit |
|---------|------|------|
| `mtrouter` | `Send data rate`, `Recv data rate` | the unit printed on the line, for example `GB / sec.` |
| `mtrouter` | `Send messages`, `Recv messages` | messages per second |
| `23_pubclient` | `Network receive rate ..: data [ ... ] GB / sec, message [ ... ] blocks/sec.` | the unit printed, messages per second |
| `23_pubservice` | `Total rate`, `Total Block Rate` | the **theoretical** rate of the settings, not a measurement |

Note two numbers per setting: the **peak**, which is the highest value seen, and the
**sustained** rate, which is the value it keeps for the rest of the run. Figures to publish
are computed from the consumer's recording, by the
[Benchmark Measurement Rules](../../docs/wiki/08g-benchmark-measurement-rules.md).

**4. Stop** with `-p` (pause) or `-q` (quit) in the `23_pubservice` console. Do it before
`23_pubclient` runs out of memory (see the warning in [Step 3](#step-3-start-the-provider)).
Change the settings only after `-p`, then start again with `-s`.

**Keeping a log (Linux, macOS).** If the output of a console is redirected to a file, the
file holds the screen control sequences as well as the text. The rate lines can be extracted
from it:

```bash
./23_pubclient.elf > client.log
# after the run:
tr -d '\033' < client.log | sed 's/\[[0-9;]*[A-Za-z]//g' | grep -a "Network receive rate"
```

### Recording the Rates to a File

`23_pubclient` can write what it **actually receives** into CSV files: one row per test,
and on request one row per second, together with the provider's settings and the rate those
settings should produce. The consumer is the right place to measure: it counts what was
delivered, not what was queued for sending.

**Start recording** in one of two ways:

```bash
./23_pubclient.elf -f          # from the start, on the command line (scripts, Windows, Linux, macOS)
```

or type `-f` in the consumer's console while it runs.

**Consumer commands.** Typed in the `23_pubclient` console, or given on its command line:

| Command | Long form | Description |
|---------|-----------|-------------|
| `-f` | `--file` | Append one row per test to `<YYYYmmdd>-datarate.csv` |
| `-f=<name>` | `--file=<name>` | Append to `<name>.csv` |
| `-f=auto` | `--file=auto` | Append to one file per settings, `<YYYYmmdd>-datarate-<W>x<H>-l<L>-t<T>-c<C>.csv` |
| `-f=off` | `--file=off` | Stop recording and write the files |
| `-r` / `-r=off` | `--raw` | Also write one row per second, into `<file>-samples.csv` |
| `-q` | `--quit` | Quit; a running recording is written first |
| `-h` | `--help` | Print the commands |

> [!NOTE]
> The commands are also read from a redirected input, one per line, so a script can pipe
> them in. Or give `-f` on the command line: the recording is then written when the consumer
> quits, which it does when the provider quits.

**The files** are in the directory of `23_pubclient` (the application makes it its working
directory at start). A relative `<name>` is relative to that directory.

| File | Content | Written |
|------|---------|---------|
| `<YYYYmmdd>-datarate.csv` | One row per test | always, while recording |
| `<YYYYmmdd>-datarate-samples.csv` | One row per second | with `-r` |

- 📌 **A file is never overwritten.** An existing file gets the new rows appended; a new file
  gets the header line first. The date in the default name keeps one file per day, across
  restarts, so the tests of several sessions end up in one file.
- 🔁 **Recording stays on** until `-f=off` or quit. With `-f=auto` every new setting of the
  provider (`-w`, `-h`, `-l`, `-t`, `-c`) moves to the file of that setting.
- 🔗 A row of the samples file belongs to the test of the summary file with the same `test`
  and `timestamp`.

**What a test is.** A test is a stretch of time with data and unchanged settings. It starts
with the first second that receives data and ends when the provider's settings change, when
no data arrives for 3 seconds (`-p` in the provider; longer for a stream slower than one
block per second), or when the recording ends. Each
change of `-w`, `-h`, `-l`, `-t` or `-c` therefore starts a new test. The rows are kept in
memory and written when a test ends, so the files are written on every pause, every change
of settings and on quit; a long test is also written every 600 seconds. The rows are written
in blocks, not one by one.

**Samples file columns** (`<file>-samples.csv`, with `-r`):

| Column | Meaning |
|--------|---------|
| `time_s` | Seconds since the recording started, at the end of the row's interval |
| `test` | The number of the test, counted from 1 in each recording |
| `timestamp` | The local date and time the test started, `YYYY-MM-DD HH:MM:SS.mmm` |
| `flag` | Empty for a full second; `start`, `end`, `zero` or `edge`, see below |
| `window_ms` | The measured length of the interval; rates are divided by it, not by 1 second |
| `msg_s`, `bytes_s` | Image blocks and their bytes delivered to the consumer, per second |
| `net_msg_s`, `net_bytes_s` | Messages and bytes received from the network, per second, headers included |
| `exp_msg_s`, `exp_bytes_s` | The rates the settings produce; empty when the pixel time is 0 (full speed) |
| `msg_pct`, `bytes_pct` | The measured rate in percent of the expected rate |
| `block_bytes` | The size of one image block message |
| `width` … `channels` | The provider's settings: `-w`, `-h`, `-l`, `-t`, `-c` |

| `flag` | Meaning | In the summary |
|--------|---------|----------------|
| *(empty)* | A full second with data | yes |
| `start` | The first second of a test; the stream started within it | no |
| `end` | The last second with data; the stream stopped within it | no |
| `zero` | A second without data | yes, as 0, if data follows (a stall); no at the end of a test |
| `edge` | The part of a second measured when the test ended | no |

**Data rate or message rate.** Within one test both rates move together, because every
message carries one block of the same size. Which of them is the result depends on the block
size (`block_bytes`): large blocks (`-w=1024 -h=1024 -l=1024`, about 3 MB) measure the
**data rate**, small blocks (`-w=128 -h=128 -l=1`, 428 bytes) measure the **message rate**. The difference between
`net_bytes_s` and `bytes_s` is the cost of the message headers, which grows as blocks get
smaller.

**Summary file columns** (`<YYYYmmdd>-datarate.csv`):

| Column | Meaning |
|--------|---------|
| `test`, `timestamp` | The test and the date and time it started |
| `start_s`, `end_s` | The time span of the test, in seconds since the recording started |
| `seconds` | The number of seconds the summary is computed from |
| `width` … `exp_bytes_s` | The settings, the block size and the expected rates |
| `msg_s_mean`, `_min`, `_max`, `_stddev` | Image blocks per second |
| `bytes_s_mean`, `_min`, `_max`, `_stddev` | Bytes per second |
| `msg_cv_pct`, `bytes_cv_pct` | Coefficient of variation: standard deviation in percent of the mean |
| `worst_pct` | The slowest second in percent of the mean |
| `msg_pct`, `bytes_pct` | The mean in percent of the expected rate |
| `stall_s` | Seconds without data inside the test |
| `stability` | The verdict, see below |

| `stability` | Condition |
|-------------|-----------|
| `stable` | Coefficient of variation up to 5 % |
| `variable` | Coefficient of variation above 5 % and up to 15 % |
| `unstable` | Coefficient of variation above 15 % |
| `stalled` | At least one second without data inside the test |
| `short` | Fewer than 3 seconds to judge |

A test that keeps its rate but stays below 100 % of the expected rate is **stable but
limited**: the settings ask for more than the system delivers. Compare `msg_pct` and
`bytes_pct` with `stability` to tell the two apart.

**Drawing a graph.** The samples file opens in a spreadsheet as it is. With Python:

```python
import pandas as pd, matplotlib.pyplot as plt
df = pd.read_csv("20261207-datarate-samples.csv")
df = df[df.timestamp == df.timestamp.iloc[-1]]      # the last test only
ax = df.plot(x="time_s", y="msg_s", label="messages / s")
df.plot(x="time_s", y="bytes_s", secondary_y=True, ax=ax, label="bytes / s")
plt.show()
```

### Running Without the Console

For a script, both applications run **headless** with `-n` (`--headless`): they draw nothing,
read no key, print one line per event and quit on their own. The provider then needs `-s`
and `-d`, so every run has a known length.

```bash
./mtrouter.elf &
./23_pubclient.elf -n -f=run1 &
./23_pubservice.elf -n -w=1024 -h=1024 -l=1024 -t=25 -c=20 -d=180 -s
```

1. ⏳ Both wait up to **30 seconds** for each other.
2. ⏱️ The provider streams for `-d` seconds, counted from the moment the consumer is
   connected, then quits.
3. 💾 The consumer sees the provider leave, writes `run1.csv` and quits.

A series of settings is a loop over the provider's command line, one run per setting, while
the consumer appends every test to the same file. Each run takes `-d` seconds plus about one
second to connect, so the length of a whole series is known before it starts.

| Exit code | Provider | Consumer |
|:---------:|----------|----------|
| `0` | Ran for `-d` seconds | The provider quit, the files are written |
| `1` | Bad or missing option: `-s` and `-d` are required with `-n` | Unknown command |
| `2` | No consumer within 30 s | No provider within 30 s |
| `4` | – | A result file could not be opened |

> [!NOTE]
> `mtrouter` quits when its input closes. In a script, keep its input open, for example
> `sleep 3600 | ./mtrouter.elf &`.

### Running a Series with the Script

`run-benchmarks.py` runs a whole series headless: it starts high, lowers the asked rate step by
step, and confirms the first setting that keeps up with a long test. Start it in the `bin/`
directory:

```bash
python3 <areg-sdk>/tools/intern/run-benchmarks.py 23 --series data --plan   # show the steps
python3 <areg-sdk>/tools/intern/run-benchmarks.py 23 --series data          # data rate, GB/s
python3 <areg-sdk>/tools/intern/run-benchmarks.py 23 --series msg           # message rate, M msg/s
python3 <areg-sdk>/tools/intern/run-benchmarks.py 23 --series data --start 2.4 --lowest 2.4 --probe 180
```

The last line runs one setting (`-t=25 -c=20`, 2.4 GB/s) for 180 s. All options and the result
files: [Running the Benchmarks with a Script](../README.md#running-the-benchmarks-with-a-script).

---

## Interpreting Results

### Where to Read Throughput

| Console          | What it measures                              | Accuracy note                             |
|------------------|-----------------------------------------------|-------------------------------------------|
| `23_pubservice`  | Bytes/messages queued for send                | Slightly optimistic – leads actual socket |
| `23_pubclient`   | Bytes/messages delivered to dispatch thread   | Lags socket receipt by one dispatch cycle |
| `mtrouter`       | Raw bytes at the socket boundary, both directions | **Most accurate** – high-precision timer, full duplex |

---

### Network Layer vs Application Layer

The macOS figures in this README report **network-layer throughput** measured at `mtrouter`;
the Linux and Windows figures are measured at the consumer.
The consumer process receives data at this rate at the socket level, but the
**dispatch thread** – which deserializes and executes the RPC call – has a lower
stable throughput ceiling.

**Stable dispatch ceiling: ~3.8M msg/s on Linux (i7-13700H), ~2.0M msg/s on macOS (M3 pro) and ~2.4M on Windows (i7-13700H).**

Above this rate, the consumer's internal queue between the socket pump and the
dispatch thread grows faster than it drains. Memory climbs steadily and the OS
will eventually terminate the consumer. This is not a network or transport
limitation – it is a serialization and dispatch throughput characteristic.
Improvements to this ceiling are planned.

---

### Understanding the Memory Ceiling

When throughput exceeds the dispatch ceiling, use `mtrouter` to read the actual
network capacity while the consumer is still alive. The value just before the
consumer terminates is your hardware's practical upper bound.

---

### What Is Not Measured Here

This benchmark measures **throughput**, not **latency**. The round-trip time
from the provider calling `broadcast_image_block_acquired()` to the consumer
executing `on_broadcast_image_block_acquired()` involves two TCP loopback hops
(provider → mtrouter → consumer), thread dispatch on both sides, and
deserialization on the consumer. Dedicated latency measurement requires a
separate timestamped test.

---

## Use Cases

- **Throughput validation** – Confirm the framework imposes negligible overhead
  before committing to a service-oriented architecture for data-intensive pipelines.
- **Hardware profiling** – Determine the practical IPC ceiling of your target
  hardware before production deployment.
- **Architecture sizing** – Choose payload size, channel count, and consumer
  topology based on measured rather than theoretical numbers.
- **Scientific and industrial imaging** – Directly applicable to laser microscopy,
  X-ray, electron microscopy, and machine vision pipelines that move multi-MB
  frames continuously between acquisition and processing processes.

---

## Takeaway

**Transport ceiling (measured at `mtrouter`):**

| Platform     | ~3 MB peak/sustained | ~0.5 KB peak/sustained |
|--------------|----------------------|------------------------|
| Linux ¹      | ~8.3 / ~5.9 GB/s     | ~5.0M / ~3.8M msg/s    |
| macOS M3 Pro | ~7.3 / ~6.8 GB/s     | ~3.0M / ~2.5M msg/s    |
| Windows 11 ¹ | ~3.2 / ~2.4 GB/s     | ~3.7M / ~2.4M msg/s    |

¹ Linux and Windows: measured at `23_pubclient`, see the footnotes of the tables at the top.

**Stable end-to-end consumer dispatch (minutes of run):**

- Linux (i7-13700H): **~3.8M msg/s**
- macOS (M3 Pro): **~2.0M msg/s**
- Windows (i7-13700H): **~2.4M msg/s**

Above these rates, seconds or minutes later the dispatch thread becomes the bottleneck – serialization- and dispatch-bound.

These are not raw socket numbers. They include message routing, event dispatching, multithreading, and automatic framing.
**This is what your production system gets.**

> For full latency data, competitive analysis, and methodology:
> → **[areg-sdk Performance Benchmarks](../../docs/wiki/08b-areg-sdk-performance-benchmarks.md)**
> → **[areg-sdk vs ZMQ / NanoMsg / NNG](../../docs/wiki/08c-areg-vs-hitachi-benchmark.md)**
> → **[areg-sdk Framework Rankings](../../docs/wiki/08d-areg-framework-rankings.md)**
