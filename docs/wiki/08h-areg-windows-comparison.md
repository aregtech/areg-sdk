# areg-sdk on Windows – Comparison with Other Frameworks
## Figures measured on Windows, over the network stack, with the hardware behind each one

This page compares areg-sdk with figures that other projects published for Windows. It
states the machine areg-sdk was measured on, estimates what the same tests give on other
processors, and places every third-party figure next to the hardware it came from.

Only transports that go through the operating system's network or IPC stack are compared:
TCP, UDP and named pipes. Shared memory is left out (see [§7](#7-not-compared)), because
areg-sdk uses TCP on every topology and a shared-memory figure measures a different thing.

Linux figures are in [areg-sdk on Linux](./08i-areg-linux-comparison.md), macOS figures in
[Performance Benchmarks](./08b-areg-sdk-performance-benchmarks.md) and [Framework Rankings](./08d-areg-framework-rankings.md).

---

## Table of Contents

1. [Results at a Glance](#1-results-at-a-glance)
2. [Test Machine](#2-test-machine)
3. [What to Expect on Your PC](#3-what-to-expect-on-your-pc)
4. [Latency](#4-latency)
5. [Data Rate](#5-data-rate)
6. [Message Rate and Call Rate](#6-message-rate-and-call-rate)
7. [Not Compared](#7-not-compared)
8. [Cyclone DDS and Fast DDS: Data Read from the Charts](#8-cyclone-dds-and-fast-dds-data-read-from-the-charts)
9. [Side by Side on the Test Machine](#9-side-by-side-on-the-test-machine)
10. [Sources](#10-sources)

---

## 1. Results at a Glance

| Measurement | Message | areg-sdk | Raw data |
|-------------|---------|----------|----------|
| ⏱️ One-way latency, P50 / Mean | 268 B (`bc128`) | 27.7 / 27.9 µs | [latency CSV](./areg-latency-benchmark-win-20261207.csv) |
| ⏱️ One-way latency, P50 / Mean | 1 164 B (`bc1024`) | 27.9 / 28.3 µs | same |
| ⏱️ One-way latency, P50 / Mean | 4 236 B (`bc4096`) | 30.8 / 31.1 µs | same |
| 🔁 Round trip, P50 / Mean | 204 / 212 B (`pp64`) | 54.3 / 55.0 µs | same |
| 🔁 Round trip, P50 / Mean | 268 / 276 B (`pp128`) | 54.9 / 56.1 µs | same |
| 🔁 Calls one after another | 204 / 212 B (`pp64`) | 18.2K calls/s | same |
| 📦 Data rate, sustained / peak | ~3 MB | 2.39 / 3.18 GB/s | [data-rate CSV](./areg-datarate-benchmark-win-20261207.csv) |
| ✉️ Message rate, sustained / peak | 428 B | 2.44M / 3.74M msg/s | [message-rate CSV](./areg-msgrate-benchmark-win-20261207.csv) |

Every areg-sdk figure goes **through the `mtrouter` broker**: 2 TCP hops one way, 4 per round
trip. It includes serialization, routing, dispatch to the component thread, deserialization
and the method call. Latency values are the median of 10 runs of 5 000 messages each, sent
back to back; rates are measured at the consumer. Method:
[Benchmark Measurement Rules](./08g-benchmark-measurement-rules.md).

| Compared with | As published | Estimated on the test machine ([§9](#9-side-by-side-on-the-test-machine)) |
|---------------|--------------|-----------------------------------------------------------------------------|
| Cyclone DDS, UDP, one way | areg-sdk **6–14× lower** | ✅ areg-sdk **3–7× lower** |
| ZeroMQ, TCP direct, one way | areg-sdk 1.6× lower | ⚖️ ZeroMQ 1.1–1.3× lower, with half the hops |
| NNG, TCP direct, round trip | NNG 1.3× lower | ⚖️ NNG 1.3–2.4× lower, with half the hops |
| gRPC C++, data rate | areg-sdk **~8× higher** | ✅ areg-sdk **4.6–6.1× higher** |
| gRPC .NET, data rate | areg-sdk **4.8–24× higher** | ✅ areg-sdk **2.5–32× higher** |
| Cyclone DDS, UDP, data rate | areg-sdk 1.7–2.8× higher | ❔ not conclusive: from Cyclone DDS 1.2× higher to areg-sdk 1.4× higher |
| gRPC .NET, message rate | areg-sdk **5–6× higher** | ✅ areg-sdk **2.6–8× higher** |

> [!NOTE]
> No framework below was measured on this machine. The estimates convert each published
> figure to the test machine with the method of [§3](#3-what-to-expect-on-your-pc). Where a
> source does not name its CPU, the conversion uses the range of processors it could have run
> on, and the result is a range. All comparisons are **indicative only**: a fair ranking needs
> every framework measured on one machine with one method, and that has not been done.

---

## 2. Test Machine

All areg-sdk figures on this page come from this one laptop, read from the machine on
7 December 2026, the day of the measurement.

### 2.1 Hardware

| Part | Value |
|------|-------|
| 💻 Model | Lenovo ThinkBook 16 G6 IRL (21KH), BIOS MMCN49WW (January 2026) |
| 🧠 CPU | Intel Core i7-13700H, 13th generation (Raptor Lake), mobile, 45 W base power |
| 🧩 Cores | 14 cores, 20 threads: 6 performance cores (P-cores, with Hyper-Threading) and 8 efficient cores (E-cores) |
| ⏲️ Clock | 2.4 GHz base. Measured under a one-thread load on a P-core: **~4.76 GHz**. Intel's rated maximum is 5.0 GHz, which this laptop does not reach |
| 🗄️ Cache | L2 11.5 MB in total, L3 24 MB shared |
| 🧮 Memory | 32 GB, 2 × 16 GB SK Hynix HMCG78AGBSA092N, dual channel, DDR5, rated 5600 MT/s, running at **5200 MT/s** |
| 💾 Storage | WD PC SN740 NVMe SSD, 1 TB (not used by the tests) |
| 🌐 Network | none: every test uses TCP loopback `127.0.0.1` |

### 2.2 Software and Settings

| Setting | Value |
|---------|-------|
| 🪟 OS | Windows 11 Pro 26H2, build 26300 |
| 🔌 Power | on AC, power mode **Best performance** |
| 🛡️ Security | Virtualization-based security and memory integrity (HVCI) on, Microsoft Defender real-time protection on: the Windows 11 defaults |
| 🌐 Network stack | default Windows TCP/IP settings, no tuning |
| 🧵 Scheduling | cores not pinned, no priority change |
| 🛠️ Build | `Release`, `AREG_LOGGING=OFF` |

> [!TIP]
> To read the same data on your machine, run in PowerShell:
> `Get-CimInstance Win32_Processor, Win32_PhysicalMemory | Format-List Name, PartNumber, Speed, ConfiguredClockSpeed, SMBIOSMemoryType`.
> A `SMBIOSMemoryType` of 34 means DDR5, 26 means DDR4. CPU-Z shows the same in its
> **Memory** and **SPD** tabs.

### 2.3 Where This Machine Stands

The [PassMark](https://www.cpubenchmark.net/) ratings below place the test laptop among
common processors. **Single Thread** is the rating that matters most for latency, **CPU
Mark** uses all cores.

| CPU | Class | Released | Single Thread | CPU Mark |
|-----|-------|----------|---------------|----------|
| Intel Core i9-14900K | desktop, high end | 2023 | 4 689 | 58 138 |
| AMD Ryzen 9 7950X | desktop, high end | 2022 | 4 251 | 62 112 |
| **Intel Core i7-13700H** | **laptop, this machine** | **2023** | **3 549** | **25 764** |
| Intel Core Ultra 7 155H | laptop | 2023 | 3 395 | 24 389 |
| AMD Ryzen 5 5600X | desktop, mid range | 2020 | 3 366 | 21 819 |
| Intel Core i7-1185G7 | thin laptop | 2020 | 2 741 | 9 833 |
| Intel Core i7-7700HQ | laptop | 2017 | 2 047 | 6 893 |
| Intel N100 | mini PC, low power | 2023 | 1 879 | 5 305 |
| Intel Core i5-8250U | thin laptop | 2017 | 1 868 | 5 780 |
| Intel Core i7-4700MQ | laptop (eProsima's Windows machine) | 2013 | 1 759 | 5 362 |

The test laptop is an upper mid-range machine: a current desktop is up to 1.3× faster on one
thread, a 2017 laptop about 1.7× slower.

---

## 3. What to Expect on Your PC

> [!IMPORTANT]
> The values in this section are **estimates**, not measurements. Use them to know the
> order of magnitude to expect before you run the examples yourself.

### 3.1 Method

areg-sdk's latency on one machine is set by a short chain of single-threaded work:
serialization, a TCP send and receive through the kernel, the broker, a thread wake-up and the
dispatch. Each step runs on one core, so the figures follow the **Single Thread** rating:

```
estimated value = value on the test machine × (your Single Thread rating / 3 549)   for rates
estimated value = value on the test machine × (3 549 / your Single Thread rating)   for latency
```

Expect about **±30 %** around the estimate. These things move it:

| Factor | Effect |
|--------|--------|
| 🐧 Operating system | On Linux, the same laptop measures **7.7 µs** one way instead of 27.9 µs ([Performance Benchmarks §4.1](./08b-areg-sdk-performance-benchmarks.md)). This section is for Windows only |
| 🔋 Power | Battery or a power-saving mode can halve every rate and double every latency |
| 🧵 Fewer than 4 cores | The broker, the provider and the consumer each need their own core: rates drop more than the table shows |
| 🧮 Memory | The data rate copies large blocks: older DDR3 and DDR4 machines, and single-channel memory, fall below the table |
| 🔀 Hybrid CPUs | A thread placed on an efficient core runs about 30 % slower |
| 🛡️ Security software | Extra network filters add time to every TCP send and receive |

### 3.2 Estimates for Common Processors

Windows 11, AC power, best performance mode, same tests and settings as on the test machine.

| CPU | Single Thread vs this machine | One-way latency (`bc128`, mean) | Round trip (`pp64`, mean) | Message rate, sustained | Data rate, sustained |
|-----|-------------------------------|---------------------------------|---------------------------|-------------------------|----------------------|
| Intel Core i9-14900K | 1.32× | ~21 µs | ~42 µs | ~3.2M msg/s | ~3.2 GB/s |
| AMD Ryzen 9 7950X | 1.20× | ~23 µs | ~46 µs | ~2.9M msg/s | ~2.9 GB/s |
| **Intel Core i7-13700H** | **1.00× (measured)** | **27.9 µs** | **55.0 µs** | **2.44M msg/s** | **2.39 GB/s** |
| Intel Core Ultra 7 155H | 0.96× | ~29 µs | ~57 µs | ~2.3M msg/s | ~2.3 GB/s |
| AMD Ryzen 5 5600X | 0.95× | ~29 µs | ~58 µs | ~2.3M msg/s | ~2.3 GB/s |
| Intel Core i7-1185G7 | 0.77× | ~36 µs | ~71 µs | ~1.9M msg/s | ~1.8 GB/s |
| Intel Core i7-7700HQ | 0.58× | ~48 µs | ~95 µs | ~1.4M msg/s | ~1.4 GB/s ¹ |
| Intel N100 | 0.53× | ~53 µs | ~104 µs | ~1.3M msg/s ² | ~1.3 GB/s ¹ ² |
| Intel Core i5-8250U | 0.53× | ~53 µs | ~104 µs | ~1.3M msg/s | ~1.3 GB/s ¹ |
| Intel Core i7-4700MQ | 0.50× | ~56 µs | ~111 µs | ~1.2M msg/s | ~1.2 GB/s ¹ |

¹ DDR3 or DDR4 memory: the data rate is likely lower than shown.
² 4 efficient cores, no performance cores, usually single-channel memory: both rates are likely lower than shown.

To measure your own machine, follow [Benchmark Measurement Rules](./08g-benchmark-measurement-rules.md).

---

## 4. Latency

### 4.1 Figures

| Framework | Published | Windows | CPU | Transport | Message | Statistic | Published value | Adjusted to the test machine | areg-sdk, closest mode |
|-----------|-----------|---------|-----|-----------|---------|-----------|-----------------|------------------------------|------------------------|
| **areg-sdk** | 2026 | 11 Pro | i7-13700H | TCP, 2 hops via broker | 268 B | one way, mean | **27.9 µs** | – | – |
| Cyclone DDS ³ | 2021 | 10 Enterprise | i7-4700MQ | UDP loopback, direct, best effort, 30 msg/s | 256 B | one way, mean | 402 µs | ~199 µs | 27.9 µs: **~7× lower** |
| Cyclone DDS ³ | 2021 | 10 Enterprise | i7-4700MQ | UDP loopback, direct, best effort, 1 000 msg/s | 256 B | one way, mean | 179 µs | ~89 µs | 27.9 µs: **~3× lower** |
| Cyclone DDS ³ | 2021 | 10 Enterprise | i7-4700MQ | UDP loopback, direct, reliable, 1 000 msg/s | 256 B | one way, mean | 172 µs | ~85 µs | 27.9 µs: **~3× lower** |
| Cyclone DDS ³ | 2021 | 10 Enterprise | i7-4700MQ | UDP loopback, direct, best effort, rate not stated | 4 KB | one way, mean | ~400 µs | ~200 µs | 31.1 µs (`bc4096`): **~6× lower** |
| ZeroMQ ¹ | 2016 | 7 Pro | "i7 2.9 GHz laptop", model not stated | TCP 127.0.0.1, direct | 256 B | one way, mean | 45 µs | not possible | 27.9 µs: 1.6× lower |
| NNG 1.5.2 ² | 2021 | 11 | not stated | TCP 127.0.0.1, direct, req/rep | 128 B | round trip, mean | 44.1 µs | not possible | 56.1 µs (`pp128`): 1.3× higher, over **twice the hops** |
| NNG 1.5.2 ² | 2021 | 11 | not stated | `ipc` (named pipes), req/rep | 128 B | round trip, mean | 51.2 µs | not possible | 56.1 µs (`pp128`): 1.1× higher |

The adjusted Cyclone DDS values divide the published value by 2.02, the ratio of the two
CPUs' Single Thread ratings ([§2.3](#23-where-this-machine-stands)).

**No framework, raw socket only** (the floor a TCP framework builds on):

| Baseline | Published | Windows | Message | Statistic | Value |
|----------|-----------|---------|---------|-----------|-------|
| Winsock, TCP 127.0.0.1 ¹ | 2016 | 7 Pro | 256 B | one way, mean | 8 µs |
| TCP socket, 127.0.0.1, C# ² | 2021 | 11 | 128 B | round trip, mean | 15.7 µs |

### 4.2 Reading the Figures

- ✅ **areg-sdk is 3–7× below Cyclone DDS after adjusting for the hardware**, and
  areg-sdk's path has a broker in it. Cyclone DDS was measured through ROS 2 (`rclcpp`),
  which adds its own serialization and executor, much like areg-sdk adds its dispatch.
- ⚠️ **Rate matters for Cyclone DDS.** Its latency falls from 402 µs at 30 messages per
  second to 179 µs at 1 000: at a low rate the receiving thread sleeps between messages
  and wakes up slowly. areg-sdk's figures are measured back to back, which favours it; the
  1 000 msg/s rows are the fairest comparison.
- ⚖️ **As published, areg-sdk one way through a broker (27.9 µs) is below ZeroMQ one way
  direct (45 µs), but the gap is the machine.** ZeroMQ ran on a 2016 laptop with a 2.9 GHz i7
  and Windows 7; converted to the test machine it lands at about 22–26 µs, slightly below
  areg-sdk, over half the hops ([§9](#9-side-by-side-on-the-test-machine)).
- ⚖️ **NNG's direct round trip (44.1 µs) is lower than areg-sdk's (56.1 µs), but NNG
  crosses 2 TCP hops and areg-sdk 4.** areg-sdk spends about 14 µs per hop, NNG about 22 µs.
- The raw TCP floor in these sources is 8 µs one way and 15.7 µs per round trip. Each
  framework adds its own work on top of it.

---

## 5. Data Rate

| Framework | Published | Windows | CPU | Transport | Message | Published value | areg-sdk, ~3 MB, sustained 2.39 GB/s |
|-----------|-----------|---------|-----|-----------|---------|-----------------|--------------------------------------|
| **areg-sdk** | 2026 | 11 Pro | i7-13700H | TCP via broker | ~3 MB | **2.39 GB/s** sustained, 3.18 GB/s peak | – |
| Cyclone DDS ³ | 2021 | 10 Enterprise | i7-4700MQ | UDP loopback, best effort, 1 subscriber | 2 MB | 1.43 GB/s | 1.7× higher |
| Cyclone DDS ³ | 2021 | 10 Enterprise | i7-4700MQ | UDP loopback, reliable, 1 subscriber | 2 MB | 0.86 GB/s | 2.8× higher |
| gRPC C++, streaming ⁴ | 2018 | 10 | "~3.0 GHz, 8 cores (4 logical), 32 GB", model not stated | not stated | 200–300 KB chunks | ~0.30 GB/s | **~8× higher** |
| gRPC .NET, GrpcDotNetNamedPipes ⁵ | not stated | 11 | not stated | named pipes | large, size not stated | ~0.50 GB/s | **~4.8× higher** |
| gRPC ASP.NET Core, HTTP ⁵ | not stated | 11 | not stated | HTTP | large, size not stated | ~0.10 GB/s | **~24× higher** |

- ✅ **areg-sdk sustains 2.39 GB/s, several times every gRPC figure published for Windows.**
  The gRPC C++ post reports 1.3 GB/s for the same test on Linux: on Windows, gRPC C++
  reached less than a quarter of its Linux rate.
- ⚠️ **The Cyclone DDS comparison is not conclusive.** Its test machine has about a third of
  the test laptop's memory bandwidth and a fifth of its CPU Mark, which is as large as the
  gap in the result. Its publisher was also limited to 1 000 messages per second (2.1 GB/s
  offered), so the chart shows whether a framework keeps up with that load, not its maximum.

---

## 6. Message Rate and Call Rate

| Framework | Published | Windows | Transport | Message | Measured | Value | areg-sdk |
|-----------|-----------|---------|-----------|---------|----------|-------|----------|
| **areg-sdk** | 2026 | 11 Pro | TCP via broker | 428 B | streamed messages, sustained | **2.44M msg/s** | – |
| gRPC .NET / ASP.NET Core ⁵ | not stated | 11 | named pipes, UDS, HTTP | not stated | streamed messages | ~400K–500K msg/s | 2.44M msg/s: **~5–6× higher** |
| **areg-sdk** | 2026 | 11 Pro | TCP via broker | 204 / 212 B | calls one after another | **18.2K calls/s** | – |
| NNG 1.5.2 ² | 2021 | 11 | TCP, req/rep | 128 B | calls one after another | 22.7K calls/s | 18.2K calls/s, over twice the hops |
| gRPC .NET / ASP.NET Core ⁵ | not stated | 11 | named pipes, UDS, HTTP | not stated | method calls, concurrency not stated | ~2.5K–8K calls/s | 18.2K calls/s: **2.3–7.3× higher** |

- ✅ **areg-sdk streams 2.44M small messages per second**, five to six times the gRPC .NET
  figures published for Windows 11. Neither source names its CPU.
- A call made only after the previous one returned is bounded by the round trip. areg-sdk's
  rate follows its 55 µs round trip, NNG's its 44 µs.

---

## 7. Not Compared

| Framework | Why |
|-----------|-----|
| Fast DDS | eProsima's 2021 Windows measurements exist ([§8](#8-cyclone-dds-and-fast-dds-data-read-from-the-charts)), but Fast DDS passes data between processes on one host through **shared memory** by default, and the profiles used in the report do not turn it off. Every Fast DDS curve in the report is therefore shared memory, with or without "data-sharing" |
| eCAL | Its published Windows latency (10 µs for 1 kB) is shared memory |
| iceoryx2 | Shared memory only; no published Windows figures found |
| RTI Connext DDS | RTI Perftest builds on Windows; no published Windows results found |
| gRPC C++ latency | gRPC's continuous benchmarks run on Linux only |

Shared memory skips the network stack: data does not cross a socket, and the transport only
works between processes on one host. areg-sdk sends over TCP on every topology, so the same
application runs between processes, between machines and between devices without change.

---

## 8. Cyclone DDS and Fast DDS: Data Read from the Charts

eProsima's [Fast DDS TSC RMW report 2021](https://github.com/eProsima/benchmarking/blob/tsc_rmw_report_2021/performance_results/TSC_RMW_report_2021/report.md)
publishes its Windows results as chart images only. The values below were read from the
eight Windows inter-process charts by locating each line's pixels against the chart's
gridlines.

### 8.1 Test Setup in the Report

| Item | Value |
|------|-------|
| Machine | Intel Core i7-4700MQ (4 cores, 8 threads, 2013), Windows 10 Enterprise |
| Tool | Apex.AI `performance_test` (eProsima's Windows fork), through ROS 2 `rclcpp` with a single-threaded executor |
| Measured | one-way latency (no round trip), mean; throughput at the subscriber |
| Run | 5 minutes per configuration, one value per second |
| Messages | 256 B, 4 KB, 2 MB |
| Publish rates | 30, 300 and 1 000 messages per second |
| Subscribers | 1, 3, 10 |
| QoS | best effort and reliable, volatile, keep last, depth 100 |
| Cyclone DDS | default configuration: UDP over loopback |
| Fast DDS | default transports (UDP and shared memory), synchronous or asynchronous publishing, with or without data-sharing |

### 8.2 Reading Accuracy

| Chart | Value per pixel | Expected error |
|-------|-----------------|----------------|
| latency by rate (0–0.7 ms) | 1.4 µs | ±3 µs |
| latency by subscribers (0–0.6 ms) | 1.2 µs | ±3 µs |
| latency by size (0–14 ms, 0–7 ms) | 29 µs, 14 µs | ±30 µs, ±15 µs |
| throughput (0–2 500 MB/s) | 5 MB/s | ±10 MB/s |

### 8.3 One-Way Latency, 256 B, 1 Subscriber, by Publish Rate (µs)

| Framework | Transport | QoS | 30 msg/s | 300 msg/s | 1 000 msg/s |
|-----------|-----------|-----|----------|-----------|-------------|
| **Cyclone DDS** | **UDP** | best effort | **402** | **286** | **179** |
| **Cyclone DDS** | **UDP** | reliable | **408** | **278** | **172** |
| Fast DDS sync | shared memory | best effort | 339 | 291 | 214 |
| Fast DDS async | shared memory | best effort | 421 | 460 | 566 |
| Fast DDS sync, data-sharing | shared memory | best effort | 368 | 275 | 231 |
| Fast DDS async, data-sharing | shared memory | best effort | 429 | 456 | 578 |
| Fast DDS sync | shared memory | reliable | 366 | 254 | ~200 ⁶ |
| Fast DDS async | shared memory | reliable | 434 | 466 | ~575 ⁶ |
| Fast DDS sync, data-sharing | shared memory | reliable | 371 | 247 | 202 |
| Fast DDS async, data-sharing | shared memory | reliable | 432 | 464 | 575 |

### 8.4 One-Way Latency, 256 B, 30 msg/s, by Number of Subscribers (µs)

| Framework | Transport | QoS | 1 | 3 | 10 |
|-----------|-----------|-----|---|---|----|
| **Cyclone DDS** | **UDP** | best effort | **402** | **416** | **553** |
| **Cyclone DDS** | **UDP** | reliable | **408** | **429** | **267** |
| Fast DDS sync | shared memory | best effort | 340 | 322 | 441 |
| Fast DDS async | shared memory | best effort | 421 | ~391 ⁶ | 485 |
| Fast DDS sync, data-sharing | shared memory | best effort | 368 | 339 | 437 |
| Fast DDS async, data-sharing | shared memory | best effort | 429 | 391 | 487 |
| Fast DDS sync | shared memory | reliable | 367 | 351 | 477 |
| Fast DDS async | shared memory | reliable | 434 | 389 | 525 |
| Fast DDS sync, data-sharing | shared memory | reliable | 370 | 345 | 15 ⁷ |
| Fast DDS async, data-sharing | shared memory | reliable | 432 | 392 | 522 |

### 8.5 One-Way Latency by Message Size (µs)

The report does not say which rate and subscriber count these charts use.

| Framework | Transport | QoS | 256 B | 4 KB | 2 MB |
|-----------|-----------|-----|-------|------|------|
| **Cyclone DDS** | **UDP** | best effort | **~400** | **~400** | **13 290** |
| **Cyclone DDS** | **UDP** | reliable | **~620** | **~590** | **6 100** |
| Fast DDS sync | shared memory | best effort | – ⁸ | – ⁸ | ~3 100 ⁶ |
| Fast DDS async | shared memory | best effort | – ⁸ | – ⁸ | 3 170 |
| Fast DDS sync, data-sharing | shared memory | best effort | ~330 | ~340 | 3 070 |
| Fast DDS async, data-sharing | shared memory | best effort | – ⁸ | – ⁸ | 3 700 |
| Fast DDS sync | shared memory | reliable | ~560 | ~560 | 2 560 |
| Fast DDS async | shared memory | reliable | ~660 | ~650 | 2 790 |
| Fast DDS sync, data-sharing | shared memory | reliable | ~530 | ~530 | 1 160 |
| Fast DDS async, data-sharing | shared memory | reliable | – ⁸ | ~610 | 1 240 |

### 8.6 Throughput, 2 MB, by Number of Subscribers (MB/s as published)

| Framework | Transport | QoS | 1 | 3 | 10 |
|-----------|-----------|-----|---|---|----|
| **Cyclone DDS** | **UDP** | best effort | **1 360** | **487** | **176** |
| **Cyclone DDS** | **UDP** | reliable | **819** | **355** | **84** |
| Fast DDS sync | shared memory | best effort | ~1 990 ⁶ | 1 202 | 500 |
| Fast DDS async | shared memory | best effort | ~1 990 ⁶ | 1 436 | 487 |
| Fast DDS sync, data-sharing | shared memory | best effort | 1 997 | 1 383 | 533 |
| Fast DDS async, data-sharing | shared memory | best effort | 1 952 | 1 398 | 515 |
| Fast DDS sync | shared memory | reliable | 1 990 | 1 184 | 283 |
| Fast DDS async | shared memory | reliable | 1 901 | 946 | ~295 ⁶ |
| Fast DDS sync, data-sharing | shared memory | reliable | 1 977 | 1 365 | 546 |
| Fast DDS async, data-sharing | shared memory | reliable | 1 849 | 893 | 299 |

The report does not state the publish rate of these charts. The values top out at 2 000,
which is a 2 MB message (2 097 152 bytes) published 1 000 times per second counted in
binary megabytes. On that reading, 1 360 equals 1.43 GB/s and 819 equals 0.86 GB/s.

⁶ Drawn exactly under another line at this point: the value of the line it lies under.
⁷ As drawn in the chart. The value is far below every other point and is likely an error in the source.
⁸ Hidden under other lines; the exact value cannot be read. In the best-effort chart these lines lie between 0.3 and 0.4 ms.

---

## 9. Side by Side on the Test Machine

> [!IMPORTANT]
> **Every value in this section is an estimate.** Each third-party figure is converted to the
> test machine (i7-13700H, Windows 11) with the method of [§3](#3-what-to-expect-on-your-pc):
> latency is multiplied, and a rate divided, by the ratio of the two CPUs' PassMark Single
> Thread ratings. Only the areg-sdk column is measured. Differences between Windows 7, 10 and
> 11 are not adjusted.

### 9.1 The Machines Behind the Figures

Where a source does not name its CPU, the conversion uses the range of processors it could
have run on, so the estimate is a range.

| Source | What the source says | CPUs assumed | Single Thread | Ratio to the test machine |
|--------|----------------------|--------------|---------------|---------------------------|
| Cyclone DDS ³ | i7-4700MQ, Windows 10 Enterprise | i7-4700MQ | 1 759 | 0.50 |
| ZeroMQ ¹ | "i7 2.9Ghz 10gb eth Win 7 64 pro 4GB RAM laptop", 2016 | the 2.9 GHz laptop i7 models of 2012–2016: i7-3520M, i7-4600M, i7-4910MQ, i7-6920HQ | 1 727 – 2 045 | 0.49 – 0.58 |
| NNG ² | Windows 11 x64, November 2021, no CPU | Windows 11 supports Intel 8th generation and later: from i5-8250U to i9-11900K ¹¹ | 1 868 – 3 500 | 0.53 – 0.99 |
| gRPC C++ ⁴ | "~3.0Ghz, 8 cores (4 logical), 32.0 GB RAM", Windows 10, 2018 | 4-core, 8-thread Intel of 2015–2018 near 3 GHz: from i7-6920HQ to i7-7700K | 2 042 – 2 698 | 0.58 – 0.76 |
| gRPC .NET ⁵ | Windows 11, .NET 8 (2023 or later), no CPU | from i5-8250U to i9-14900K | 1 868 – 4 689 | 0.53 – 1.32 |

¹¹ The i9-12900K was released two weeks before the NNG post. Had NNG run on it, its converted
latency would be higher and its lead smaller than the table shows.

### 9.2 Latency

| Framework | Transport | Message | Statistic | Published | On the test machine | areg-sdk, measured | Result |
|-----------|-----------|---------|-----------|-----------|---------------------|--------------------|--------|
| Cyclone DDS | UDP, direct, best effort, 30 msg/s | 256 B | one way, mean | 402 µs | ~199 µs | 27.9 µs (`bc128`) | ✅ areg-sdk **~7× lower** |
| Cyclone DDS | UDP, direct, best effort, 1 000 msg/s | 256 B | one way, mean | 179 µs | ~89 µs | 27.9 µs (`bc128`) | ✅ areg-sdk **~3.2× lower** |
| Cyclone DDS | UDP, direct, reliable, 1 000 msg/s | 256 B | one way, mean | 172 µs | ~85 µs | 27.9 µs (`bc128`) | ✅ areg-sdk **~3.1× lower** |
| Cyclone DDS | UDP, direct, best effort | 4 KB | one way, mean | ~400 µs | ~198 µs | 31.1 µs (`bc4096`) | ✅ areg-sdk **~6× lower** |
| ZeroMQ | TCP, direct, 1 hop | 256 B | one way, mean | 45 µs | 22–26 µs | 27.9 µs (`bc128`), 2 hops | ⚖️ ZeroMQ 1.1–1.3× lower |
| NNG | TCP, direct, 2 hops | 128 B | round trip, mean | 44.1 µs | 23–43 µs | 56.1 µs (`pp128`), 4 hops | ⚖️ NNG 1.3–2.4× lower |
| NNG | named pipes, 2 hops | 128 B | round trip, mean | 51.2 µs | 27–50 µs | 56.1 µs (`pp128`), 4 hops | ⚖️ NNG 1.1–2.1× lower |
| Raw Winsock, no framework | TCP, 1 hop | 256 B | one way, mean | 8 µs | 3.9–4.6 µs | – | the floor |
| Raw C# socket, no framework | TCP, 2 hops | 128 B | round trip, mean | 15.7 µs | 8.3–15.5 µs | – | the floor |

- ✅ **Against Cyclone DDS, the one framework in this list with a known CPU, areg-sdk stays
  3–7× lower** after the conversion, with a broker in its path.
- ⚖️ **ZeroMQ and NNG come out ahead after the conversion, with half the hops.** Per TCP
  hop, ZeroMQ spends about 22–26 µs, NNG about 12–22 µs, areg-sdk about 14 µs. On the same
  machine the three are in the same range per hop; areg-sdk's path carries the broker and
  the full dispatch.

### 9.3 Data Rate

| Framework | Transport | Message | Published | On the test machine | areg-sdk, measured, sustained | Result |
|-----------|-----------|---------|-----------|---------------------|-------------------------------|--------|
| Cyclone DDS | UDP, reliable, 1 subscriber | 2 MB | 0.86 GB/s | ~1.7 GB/s, up to ~2.8 GB/s ⁹ | 2.39 GB/s, ~3 MB | ❔ from Cyclone DDS 1.2× higher to areg-sdk 1.4× higher |
| Cyclone DDS | UDP, best effort, 1 subscriber | 2 MB | 1.43 GB/s | at least 2.1 GB/s ¹⁰ | 2.39 GB/s, ~3 MB | ❔ cannot be told |
| gRPC C++ | streaming, transport not stated | 200–300 KB | ~0.30 GB/s | 0.39–0.52 GB/s | 2.39 GB/s, ~3 MB | ✅ areg-sdk **4.6–6.1× higher** |
| gRPC .NET, GrpcDotNetNamedPipes | named pipes | large | ~0.50 GB/s | 0.38–0.95 GB/s | 2.39 GB/s, ~3 MB | ✅ areg-sdk **2.5–6.3× higher** |
| gRPC ASP.NET Core | HTTP | large | ~0.10 GB/s | 0.08–0.19 GB/s | 2.39 GB/s, ~3 MB | ✅ areg-sdk **13–32× higher** |

⁹ ~1.7 GB/s scaled by the Single Thread rating; ~2.8 GB/s scaled by memory bandwidth, which is
3.25× higher on the test machine if the i7-4700MQ machine had dual-channel DDR3L-1600, the
fastest memory that CPU supports. The report does not state its memory.
¹⁰ Converted, the value exceeds the 2.1 GB/s the publisher offered, so on the test machine it
would keep up with the offered load. How far above that it could go was not measured.

### 9.4 Message Rate and Call Rate

| Framework | Transport | Message | Measured | Published | On the test machine | areg-sdk, measured | Result |
|-----------|-----------|---------|----------|-----------|---------------------|--------------------|--------|
| gRPC .NET / ASP.NET Core | named pipes, UDS, HTTP | not stated | streamed messages | 400K–500K msg/s | 0.30M–0.95M msg/s | 2.44M msg/s, 428 B | ✅ areg-sdk **2.6–8× higher** |
| NNG | TCP, req/rep | 128 B | calls one after another | 22.7K calls/s | 23K–43K calls/s | 18.2K calls/s, `pp64` | ⚖️ NNG 1.3–2.4× higher, with half the hops |
| gRPC .NET / ASP.NET Core | named pipes, UDS, HTTP | not stated | method calls | 2.5K–8K calls/s | 1.9K–15.2K calls/s | 18.2K calls/s, `pp64` | ✅ areg-sdk **1.2–9.6× higher** |

### 9.5 Summary

| | Latency | Data rate | Message rate |
|-|---------|-----------|--------------|
| ✅ areg-sdk ahead | Cyclone DDS (3–7×) | gRPC C++ (4.6–6.1×), gRPC .NET (2.5–32×) | gRPC .NET (2.6–8×) |
| ⚖️ Other framework ahead, with half the hops | ZeroMQ (1.1–1.3×), NNG (1.1–2.4×) | – | NNG calls (1.3–2.4×) |
| ❔ Cannot be told | – | Cyclone DDS | – |

To turn these estimates into measurements, every framework has to run on the same machine
with the same method ([Benchmark Measurement Rules](./08g-benchmark-measurement-rules.md)).

---

## 10. Sources

| Ref | Data | Source |
|-----|------|--------|
| ¹ | ZeroMQ `local_lat` / `remote_lat` (reports half the average round trip), 256 B, 10 000 round trips, Release build; raw Winsock with the same test | [libzmq issue #2038](https://github.com/zeromq/libzmq/issues/2038), June 2016 |
| ² | NNG 1.5.2 req/rep through a C# wrapper, 128 B, 100 000 calls; raw TCP socket and named pipe servers | [nng issue #1528](https://github.com/nanomsg/nng/issues/1528), November 2021 |
| ³ | Cyclone DDS and Fast DDS through ROS 2, Apex.AI `performance_test`, Windows 10, i7-4700MQ; values read from the charts ([§8](#8-cyclone-dds-and-fast-dds-data-read-from-the-charts)); test configuration in the [scripts](https://github.com/eProsima/benchmarking/tree/tsc_rmw_report_2021/scripts/TSC_RMW_report_2021) | [Fast DDS TSC RMW report 2021](https://github.com/eProsima/benchmarking/blob/tsc_rmw_report_2021/performance_results/TSC_RMW_report_2021/report.md) |
| ⁴ | gRPC C++ synchronous streaming, float arrays in ~200–300 KB chunks | [grpc-io group thread](https://groups.google.com/g/grpc-io/c/Mz_nHRcYLwU), August 2018 |
| ⁵ | GrpcDotNetNamedPipes and ASP.NET Core gRPC (UDS, named pipes, HTTP), .NET 8 | [grpc-dotnet-namedpipes README](https://github.com/cyanfish/grpc-dotnet-namedpipes) |
| – | CPU ratings: PassMark Single Thread Rating and CPU Mark, read December 2026 | [cpubenchmark.net](https://www.cpubenchmark.net/) |
| – | areg-sdk, Windows 11 Pro, December 2026 | [latency](./areg-latency-benchmark-win-20261207.csv), [data rate](./areg-datarate-benchmark-win-20261207.csv), [message rate](./areg-msgrate-benchmark-win-20261207.csv) |
