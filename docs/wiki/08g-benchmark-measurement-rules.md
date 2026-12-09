# areg-sdk – Benchmark Measurement Rules
## One method for latency, message rate and data rate on Linux, Windows and macOS

Every areg-sdk benchmark figure in this wiki, in `README.md` and in the example pages is
measured with the method on this page, on every platform. A figure measured differently
cannot be compared with the others and is not published next to them.

The page is written to be followed step by step, by a person or by an agent. Each rule says
what to do. Where a value is published, the page says how it is computed.

| Metric | Tool | Published values |
|--------|------|------------------|
| ⏱️ One-way latency (OWT) | [`30_publatency`](../../examples/30_publatency), `bcX` modes | Min, P50, P95, P99, Mean per mode, in µs |
| 🔁 Round-trip latency (RTT) | [`30_publatency`](../../examples/30_publatency), `ppX` modes | Min, P50, P95, P99, Mean per mode, in µs |
| 📦 Data rate, ~3 MB messages | [`23_pubdatarate`](../../examples/23_pubdatarate) | Sustained and peak, in GB/s |
| ✉️ Message rate, ~0.5 KB messages | [`23_pubdatarate`](../../examples/23_pubdatarate) | Sustained and peak, in msg/s |

---

## Table of Contents

1. [Environment](#1-environment)
2. [Latency](#2-latency)
3. [Data Rate and Message Rate](#3-data-rate-and-message-rate)
4. [Units and Rounding](#4-units-and-rounding)
5. [Raw Data Files](#5-raw-data-files)
6. [Publishing a New Dataset](#6-publishing-a-new-dataset)

---

## 1. Environment

The same rules hold on all three platforms. Only the way to set them differs.

| Rule | Linux | Windows | macOS |
|------|-------|---------|-------|
| 🛠️ Build | `Release`, `AREG_LOGGING=OFF` | same | same |
| 🔌 Power | AC power, power profile **Performance** | AC power, power mode **Best performance** | AC power, **Low Power Mode** off |
| 🧵 Core pinning | **none**: no `taskset`, no affinity, no priority change | **none**: no `start /affinity`, no priority change | none (not possible) |
| 🖥️ Session | a **bare TTY** (for example `Ctrl+Alt+F3`), no desktop session running | the normal desktop session | the normal desktop session |
| 🌐 Transport | TCP loopback `127.0.0.1`, default `areg.init` | same | same |
| 📍 Placement | `mtrouter`, provider and consumer on the same machine | same | same |

- 🖥️ **Linux runs from a bare TTY**, not from a terminal emulator in a desktop session: log out
  of the desktop or switch to a TTY on which no desktop session runs, log in and start the
  processes there. The published Linux figures have no desktop compositor, window manager or
  terminal emulator running next to the benchmark.
- 🔋 **AC power for the whole series.** A series of which any part ran on battery is
  discarded and measured again.
- 🧹 **Nothing else under load.** Close browsers, IDEs, virtual machines, video calls and
  other benchmarks before starting. Do not use the machine while it measures.
- 👁️ **Do not minimize the windows of the measured processes.** Some systems move the
  process of a minimized window to slower cores or lower its priority.
- 🌡️ **Start cool.** After a build or another heavy task, wait a minute before measuring.
- 📝 **Write down what differs from the defaults**, for example operating-system network
  tuning ([Network Tuning](./07d-troubleshooting-network-tunning.md)), into the metadata of
  the raw data file (see [Raw Data Files](#5-raw-data-files)).

---

## 2. Latency

### 2.1 Settings

| Setting | Value |
|---------|-------|
| Modes | `bc0 bc8 bc16 bc32 bc64 bc128 bc256 bc512 bc1024 bc4096 bc65536` and the same eleven `pp` modes |
| Measured samples per run | `-c=5000` |
| Warm-up samples per run | `-w=1000` |
| Runs per mode | `-s=10` |
| Way of running | headless: provider with `-n`, consumer with its commands on the command line |
| Processes | `mtrouter`, provider and consumer are all started fresh for every mode |

The other options of `30_pubconsumer` (`-d`, paced runs) are not used for published figures.

### 2.2 Procedure

For each mode, in the order of the table above:

1. Start `mtrouter`.
2. Start `30_pubprovider -n`.
3. Run `30_pubconsumer -m=<mode> -c=5000 -w=1000 -s=10 -f`. It measures ten runs, appends one
   line per run to `<YYYYmmdd>-latency.csv`, then quits and makes the provider quit.
4. Check the exit code: `0` means the ten runs finished. With any other code, measure the
   whole mode again.
5. Stop `mtrouter`.

**Linux and macOS** (use `.mac` instead of `.elf` on macOS), from the `bin/` directory of the build:

```bash
for m in bc0 bc8 bc16 bc32 bc64 bc128 bc256 bc512 bc1024 bc4096 bc65536 \
         pp0 pp8 pp16 pp32 pp64 pp128 pp256 pp512 pp1024 pp4096 pp65536; do
    ./mtrouter.elf & router=$!
    sleep 1
    ./30_pubprovider.elf -n &
    ./30_pubconsumer.elf -m=$m -c=5000 -w=1000 -s=10 -f || echo "mode $m failed: measure it again"
    kill $router; wait $router 2>/dev/null
    sleep 2
done
```

**Windows**, in PowerShell, from the `bin\` directory of the build:

```powershell
$modes = 'bc0','bc8','bc16','bc32','bc64','bc128','bc256','bc512','bc1024','bc4096','bc65536',
         'pp0','pp8','pp16','pp32','pp64','pp128','pp256','pp512','pp1024','pp4096','pp65536'
foreach ($m in $modes) {
    $router = Start-Process .\mtrouter.exe -PassThru
    Start-Sleep -Seconds 1
    Start-Process .\30_pubprovider.exe -ArgumentList '-n'
    .\30_pubconsumer.exe "-m=$m" -c=5000 -w=1000 -s=10 -f
    if ($LASTEXITCODE -ne 0) { Write-Host "mode $m failed: measure it again" }
    Stop-Process -Id $router.Id
    Start-Sleep -Seconds 2
}
```

### 2.3 Published values

- 📊 **Each published value is the median of the ten runs of its mode**, taken for every
  column on its own: the published P99 is the median of the ten P99 values, the published Min
  the median of the ten Min values, and so on.
- 🚫 **No run is removed by hand.** The median already keeps one disturbed run from moving
  the result. A mode is measured again only as a whole, with the same build.
- 🔁 **A mode measured again publishes the better of its two batches.** A disturbance outside
  the framework can lift a whole batch of ten runs. The batch with the better published values
  stays whole in the raw data file and the other batch is dropped. The metadata key
  `benchmark_remeasured` names the modes measured again and the batch kept for each.
- 📏 **Max is not published.** It is one sample of 5 000 and depends on chance more than on
  the framework. It stays in the raw data file.
- 🏷️ **Headline figures** (README, cross-platform tables, rankings) are `bc64` for one-way
  latency and `pp64` for round trip: Min and P50, and P99 where a table has a column for it.

---

## 3. Data Rate and Message Rate

### 3.1 Settings

The rate is measured as a **series**: several provider settings, each asking for a different
rate, around the rate at which the system stops delivering what is asked for.

| Series | Fixed: message size | Tuned: asked rate | Block | Example |
|--------|---------------------|-------------------|-------|---------|
| 📦 Data rate | `-w=1024 -h=1024 -l=1024` | `-t=<ns> -c=<N>` | 3 145 728 B of image, one frame per message | `-t=25`: +0.12 GB/s per channel |
| ✉️ Message rate | `-w=128 -h=128 -l=1` | `-t=<ns> -c=<N>` | 384 B of image, one line per message | `-t=25`: +312.5K msg/s per channel |

- 📏 **`-w`, `-h` and `-l` are fixed.** They set the size of a message, so every test of a
  series sends the same message.
- 🎛️ **`-t` and `-c` are free.** The pixel time `-t` in nanoseconds and the channel count `-c`
  set the asked rate and are chosen to reach the rate of interest: each channel asks for
  10⁹ / (w × l × t) messages per second. Changing `-t` gives a finer step near the limit.
  `-t` is never `0`: that streams without pause and asks for no rate.

The provider prints the rate a setting asks for (`Total rate`, `Total Block Rate`) before it starts.

The **consumer records** every test into CSV files with `-f=auto`: one file per setting, one
row per test. The published values come from these files only. The live values in the
consoles of `mtrouter`, `23_pubservice` and `23_pubclient` are for watching the run, not for
publishing.

### 3.2 Procedure

1. Start `mtrouter`.
2. Start `23_pubclient -f=auto`.
3. Start `23_pubservice`. Type the setting of the first step and `-s`.
4. Let the test run for the time below, then type `-p`. Wait until the consumer shows no more
   incoming data: the test ends 3 seconds after the last data.
5. Type the next setting and `-s`. Repeat from step 4.
6. At the end, type `-q` in the provider. The consumer writes its files and quits with it.
7. Stop `mtrouter`.

| Test | Minimum length |
|------|----------------|
| A setting that the system keeps up with (the per-second rate stays even) | **125 s** (gives at least 120 full seconds) |
| A setting that the system does not keep up with | **35 s** (gives at least 30 full seconds) |

- 🏁 **Order.** The settings may be measured from below or from above the rate expected to be
  sustained, and a setting may be added later between two others. The series is complete when
  it holds a `stable` test of 120 s or more and the next asked rate above it is measured.
- 🛑 **Where to stop.** Going up, stop after two settings in a row that are `unstable`, or
  after two settings in a row whose mean does not rise any more.
- 🧠 **Watch the consumer's memory.** Above the sustained rate the consumer receives more
  than it handles, and its memory grows. Type `-p` before the memory runs out. Such a test may
  then be shorter than 35 s; it counts only for the peak.
- 🔁 **One series per run of the processes.** Start all three processes fresh for each
  series. The data-rate series and the message-rate series are two series.

### 3.3 Published values

The recorded summary row of each test holds the columns used here. Their meaning is in
[Recording the Rates to a File](../../examples/23_pubdatarate/ReadMe.md#recording-the-rates-to-a-file).
For the data rate read the `bytes_s_*` columns, for the message rate the `msg_s_*` columns.

| Value | Rule |
|-------|------|
| ✅ **Sustained** | The highest `bytes_s_mean` (`msg_s_mean`) of a test that is `stable` (coefficient of variation up to 5 %), has `stall_s` = 0 and has `seconds` ≥ 120 |
| ⚡ **Peak** | The highest `bytes_s_max` (`msg_s_max`) of all tests of the series: the best single second |
| 📈 **Ceiling** (optional) | The highest `bytes_s_mean` (`msg_s_mean`) of any test with `seconds` ≥ 30 |

- **Sustained and peak are always published together.** A peak alone is not a rate the
  system keeps: the second after a peak can be far below it.
- **The sustained setting must be confirmed from above.** The next step up must not be
  `stable` with 120 s or more. If it is, that step is the sustained rate and the series goes on.
- A test that is `stable` but below 100 % of the asked rate (`bytes_pct` below 100) is still
  a valid sustained rate: it is what the system delivers steadily.
- **The per-setting table** of a dataset lists for every test: the setting (`-t`, `-c`), the asked rate, the mean, the
  mean in percent of the asked rate, the slowest and the fastest second, the coefficient of
  variation, the message rate, the length of the test and the verdict.

---

## 4. Units and Rounding

| Quantity | Unit | Tables | Headlines |
|----------|------|--------|-----------|
| Latency | µs | 1 decimal: `27.5 µs` | 1 decimal, `~` for P50: `~27.5 µs` |
| Data rate | GB/s, **1 GB = 10⁹ bytes** | 2 decimals: `2.40 GB/s` | 1 decimal: `~2.4 GB/s` |
| Message rate | msg/s | 2 decimals in millions: `2.44M`; below one million in thousands: `850K` | 1 decimal in millions: `~2.4M msg/s` |

- 📐 **Decimal units only:** 1 KB = 1 000 B, 1 MB = 10⁶ B, 1 GB = 10⁹ B. The areg-sdk
  consoles print the same units. KiB, MiB and GiB are not used for rates.
- 🧮 The raw data files hold bytes per second and messages per second. Every published
  figure is computed from them, never read off a console.
- ⏱️ **Test lengths are published rounded to the whole minute:** 197 s is shown as 180 s,
  42 s as 60 s. The raw data file keeps the exact `seconds`, and the 120 s and 30 s limits of
  [Published values](#33-published-values) apply to the exact value.

---

## 5. Raw Data Files

Every published dataset has its raw data file in `docs/wiki/`.

| Dataset | File name |
|---------|-----------|
| Latency | `areg-latency-benchmark-<os>-<YYYYmmdd>.csv` |
| Data rate | `areg-datarate-benchmark-<os>-<YYYYmmdd>.csv` |
| Message rate | `areg-msgrate-benchmark-<os>-<YYYYmmdd>.csv` |

`<os>` is `linux`, `win` or `macos`. The date is the day of the measurement.

**Content:**

1. Metadata lines first, each `# key=value`:

   | Key | Value |
   |-----|-------|
   | `benchmark_runs` | runs per mode, or tests per setting |
   | `benchmark_hardware` | CPU model, cores, RAM size and type |
   | `benchmark_os` | operating system and version |
   | `benchmark_power` | power source and power mode |
   | `benchmark_tuning` | `none`, or what was changed (for example network tuning) |
   | `benchmark_remeasured` | latency only: the modes measured again and the batch kept for each |
   | `<process>_run` | the exact command line of every process |
   | `exported_at` | `<YYYYmmdd>_<HHMMSS>` of the export |

2. Then the header line and the rows exactly as the tool wrote them: no rounding, no unit
   change, no row removed. For a rate series, all tests of the series, one row each, ordered
   by setting.

---

## 6. Publishing a New Dataset

- 🔄 **A new dataset replaces the old one of the same platform everywhere.** The old values are
  not kept beside the new ones, and the old raw data file is removed.
- 🗂️ **Update every place that shows the figures of that platform:**

  | Page | What |
  |------|------|
  | [`README.md`](../../README.md) | performance tables and their footnotes |
  | [Performance Benchmarks](./08b-areg-sdk-performance-benchmarks.md) | per-platform tables, cross-platform summary, platform profiles, raw data links |
  | [vs ZMQ / NanoMsg / NNG](./08c-areg-vs-hitachi-benchmark.md) | areg-sdk rows, comparisons computed from them, sources |
  | [Framework Rankings](./08d-areg-framework-rankings.md) | areg-sdk rows, ratios computed from them, sources |
  | [areg-sdk on Windows](./08h-areg-windows-comparison.md) | Windows only: areg-sdk rows and the ratios computed from them |
  | [areg-sdk on Linux](./08i-areg-linux-comparison.md) | Linux only: areg-sdk rows and the ratios computed from them |
  | [`30_publatency`](../../examples/30_publatency/ReadMe.md) | latency tables |
  | [`23_pubdatarate`](../../examples/23_pubdatarate/ReadMe.md) | rate tables and their footnotes |
  | [Network Tuning](./07d-troubleshooting-network-tunning.md) | figures quoted for the platform |

- ✔️ **Recompute every derived figure**: ratios between platforms, differences to other
  frameworks, ranks.
- 🧾 **State the method next to every table**: the date, the platform, "median of 10 runs"
  for latency, "sustained and peak per these rules" for rates, and the link to the raw data
  file.
