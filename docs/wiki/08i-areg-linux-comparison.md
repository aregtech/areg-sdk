# areg-sdk on Linux – Comparison with Other Frameworks
## Figures measured on Linux, over the network stack, with the hardware behind each one

This page compares areg-sdk with figures that other projects published for Linux. It states
the machine areg-sdk was measured on, estimates what the same tests give on other processors,
and places every third-party figure next to the hardware it came from.

Only transports that go through the operating system's network or IPC stack are compared:
TCP, UDP and Unix domain sockets. Shared memory is left out (see [§7](#7-not-compared)),
because areg-sdk uses TCP on every topology and a shared-memory figure measures a different
thing.

Windows figures are in [areg-sdk on Windows](./08h-areg-windows-comparison.md), macOS figures
in [Performance Benchmarks](./08b-areg-sdk-performance-benchmarks.md).

---

## Table of Contents

1. [Results at a Glance](#1-results-at-a-glance)
2. [Test Machine](#2-test-machine)
3. [What to Expect on Your PC](#3-what-to-expect-on-your-pc)
4. [Latency](#4-latency)
5. [Data Rate](#5-data-rate)
6. [Message Rate](#6-message-rate)
7. [Not Compared](#7-not-compared)
8. [Side by Side on the Test Machine](#8-side-by-side-on-the-test-machine)
9. [Sources](#9-sources)

---

## 1. Results at a Glance

| Measurement | Message | areg-sdk | Raw data |
|-------------|---------|----------|----------|
| ⏱️ One-way latency, P50 / Mean | 268 B (`bc128`) | 7.7 / 7.7 µs | [latency CSV](./areg-latency-benchmark-linux-20261207.csv) |
| ⏱️ One-way latency, P50 / Mean | 1 164 B (`bc1024`) | 8.2 / 8.3 µs | same |
| ⏱️ One-way latency, P50 / Mean | 4 236 B (`bc4096`) | 9.4 / 9.7 µs | same |
| ⏱️ One-way latency, P50 / Mean | 65 676 B (`bc65536`) | 32.9 / 33.4 µs | same |
| 🔁 Round trip, P50 / Mean | 204 / 212 B (`pp64`) | 15.0 / 15.2 µs | same |
| 🔁 Round trip, P50 / Mean | 268 / 276 B (`pp128`) | 16.0 / 16.4 µs | same |
| 🔁 Calls one after another | 204 / 212 B (`pp64`) | 65.7K calls/s | same |
| 📦 Data rate, sustained / peak | ~3 MB | 5.88 / 8.31 GB/s | [data-rate CSV](./areg-datarate-benchmark-linux-20261207.csv) |
| ✉️ Message rate, sustained / peak | 428 B | 3.76M / 4.99M msg/s | [message-rate CSV](./areg-msgrate-benchmark-linux-20261207.csv) |

Every areg-sdk figure goes **through the `mtrouter` broker**: 2 TCP hops one way, 4 per round
trip. It includes serialization, routing, dispatch to the component thread, deserialization
and the method call. Latency values are the median of 10 runs of 5 000 messages each, sent
back to back; rates are measured at the consumer. Method:
[Benchmark Measurement Rules](./08g-benchmark-measurement-rules.md).

| Compared with | As published | Estimated on the test machine ([§8](#8-side-by-side-on-the-test-machine)) |
|---------------|--------------|----------------------------------------------------------------------------|
| ZeroMQ, NanoMsg, NNG, TCP direct, one way, 1–4 KB | areg-sdk **2.5–4.2× lower** | ✅ areg-sdk **2.3–3.9× lower** |
| ZeroMQ, NanoMsg, NNG, TCP direct, one way, 64 KB | areg-sdk 1.5–5.1× lower; NanoMsg's Min equal | ✅ areg-sdk 1.4–4.8× lower; ⚖️ NanoMsg's Min 1.1× lower |
| ZeroMQ, NanoMsg, NNG, Unix domain socket, one way, 1 KB | areg-sdk **2.0–3.4× lower** | ✅ areg-sdk **1.8–3.2× lower** |
| Zenoh brokered, MQTT, Kafka, through a broker like areg-sdk | areg-sdk **2.8–9.6× lower** | ✅ areg-sdk **2.3–9.3× lower** |
| Zenoh peer to peer, direct | areg-sdk 1.3× lower | ✅ areg-sdk 1.1–1.3× lower, with twice the hops |
| Cyclone DDS, UDP multicast, direct | level | ⚖️ level: from Cyclone DDS 1.15× lower to areg-sdk 1.03× lower |
| Zenoh-pico, UDP multicast, direct | Zenoh-pico 1.5× lower | ⚖️ Zenoh-pico 1.6–1.9× lower, with half the hops |
| gRPC C++, Unix domain socket, round trip | areg-sdk **7.7× lower** | ✅ areg-sdk **4.3× lower** |
| Fast-RTPS and Cyclone DDS, UDP, round trip | other 1.1–2.2× lower | ⚖️ other 1.8–3.5× lower, with half the hops |
| OpenSplice, UDP, round trip | areg-sdk 1.6–2.0× lower | ✅ areg-sdk 1.02–1.23× lower |
| Zenoh peer to peer, data rate | Zenoh 1.4× higher | ⚖️ Zenoh 1.5–2.3× higher, with half the hops |
| Zenoh brokered, data rate | areg-sdk 1.3× higher | ❔ not conclusive: from Zenoh 1.3× higher to areg-sdk 1.2× higher |
| Cyclone DDS, data rate | areg-sdk 1.8× higher | ✅ areg-sdk 1.1–1.8× higher |
| ZeroMQ, NNG, NanoMsg, TCP, data rate | areg-sdk **2.0–3.9× higher** | ✅ areg-sdk **1.9–3.6× higher** |
| MQTT, Kafka, data rate | areg-sdk **5–16× higher** | ✅ areg-sdk **3.2–15× higher** |
| Zenoh peer to peer, message rate | Zenoh 1.1× higher | ⚖️ Zenoh 1.1–1.3× higher, with 8 B messages against 428 B |
| Cyclone DDS, message rate | areg-sdk 1.9× higher | ✅ areg-sdk 1.6–1.8× higher |
| MQTT, Kafka, message rate | areg-sdk **60–118× higher** | ✅ areg-sdk **49–114× higher** |

> [!NOTE]
> No framework below was measured on this machine. The estimates convert each published
> figure to the test machine with the method of [§3](#3-what-to-expect-on-your-pc). Where a
> source runs its CPU at a fixed clock, the conversion uses a range, and the result is a range.
> All comparisons are **indicative only**: a fair ranking needs every framework measured on one
> machine with one method, and that has not been done.

---

## 2. Test Machine

All areg-sdk figures on this page come from this one laptop, the same one that measured the
[Windows figures](./08h-areg-windows-comparison.md#2-test-machine), on 7 December 2026.

### 2.1 Hardware

| Part | Value |
|------|-------|
| 💻 Model | Lenovo ThinkBook 16 G6 IRL (21KH) |
| 🧠 CPU | Intel Core i7-13700H, 13th generation (Raptor Lake), mobile, 45 W base power |
| 🧩 Cores | 14 cores, 20 threads: 6 performance cores (P-cores, with Hyper-Threading) and 8 efficient cores (E-cores) |
| ⏲️ Clock | 2.4 GHz base. Measured under a one-thread load on a P-core: **~4.76 GHz**. Intel's rated maximum is 5.0 GHz, which this laptop does not reach |
| 🗄️ Cache | L2 11.5 MB in total, L3 24 MB shared |
| 🧮 Memory | 32 GB, 2 × 16 GB, dual channel, DDR5, rated 5600 MT/s, running at **5200 MT/s** |
| 🌐 Network | none: every test uses TCP loopback `127.0.0.1` |

### 2.2 Software and Settings

| Setting | Value |
|---------|-------|
| 🐧 OS | Ubuntu 26.04 LTS, installed natively on the laptop |
| 🖥️ Session | bare TTY, no desktop session running |
| 🔌 Power | on AC, power profile **Performance** |
| 🌐 Network stack | default Linux TCP/IP settings, no tuning |
| 🧵 Scheduling | cores not pinned, no priority change |
| 🛠️ Build | `Release`, `AREG_LOGGING=OFF` |

> [!TIP]
> To read the same data on your machine, run `lscpu` for the CPU and
> `sudo dmidecode --type memory` for the memory: `Type` shows DDR4 or DDR5, `Configured Memory
> Speed` the speed it runs at.

### 2.3 Where This Machine Stands

The [PassMark](https://www.cpubenchmark.net/) ratings below place the test laptop among
common processors and the machines behind the third-party figures. **Single Thread** is the
rating that matters most for latency, **CPU Mark** uses all cores.

| CPU | Class | Released | Single Thread | CPU Mark |
|-----|-------|----------|---------------|----------|
| Intel Core i9-14900K | desktop, high end | 2023 | 4 689 | 58 138 |
| AMD Ryzen 9 7950X | desktop, high end | 2022 | 4 251 | 62 112 |
| **Intel Core i7-13700H** | **laptop, this machine** | **2023** | **3 549** | **25 764** |
| AMD Ryzen 7 5800X | desktop (Zenoh, MQTT, Kafka, Cyclone DDS figures) | 2020 | 3 449 | 27 648 |
| Intel Core Ultra 7 155H | laptop | 2023 | 3 395 | 24 389 |
| AMD Ryzen 5 5600X | desktop, mid range | 2020 | 3 366 | 21 819 |
| Intel Xeon w3-2435 | workstation (ZeroMQ, NanoMsg, NNG figures) | 2023 | 3 294 | 26 093 |
| Intel Core i7-1185G7 | thin laptop | 2020 | 2 741 | 9 833 |
| Intel Xeon E3-1230 v6 | server (Fast-RTPS, Cyclone DDS, OpenSplice figures) | 2017 | 2 221 | 8 095 |
| Intel Core i7-7700HQ | laptop | 2017 | 2 047 | 6 893 |
| AMD EPYC 7402P | server (gRPC figures) | 2019 | 1 992 | 43 288 |
| Intel N100 | mini PC, low power | 2023 | 1 879 | 5 305 |
| Intel Core i5-8250U | thin laptop | 2017 | 1 868 | 5 780 |

The test laptop is an upper mid-range machine: a current desktop is up to 1.3× faster on one
thread, a 2017 laptop about 1.7× slower. The machines behind the third-party figures range
from about as fast (Ryzen 7 5800X, Xeon w3-2435) to about 1.8× slower (Xeon E3-1230 v6,
EPYC 7402P) on one thread.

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
| 🪟 Operating system | On Windows, the same laptop measures **27.9 µs** one way instead of 7.7 µs ([areg-sdk on Windows](./08h-areg-windows-comparison.md)). This section is for Linux only |
| 🖥️ Session | The figures come from a bare TTY. A desktop session runs a compositor and a terminal emulator next to the benchmark; its effect was not measured here |
| 🔋 Power | Battery or a power-saving profile can halve every rate and double every latency |
| 🧵 Fewer than 4 cores | The broker, the provider and the consumer each need their own core: rates drop more than the table shows |
| 🧮 Memory | The data rate copies large blocks: older DDR3 and DDR4 machines, and single-channel memory, fall below the table |
| 🔀 Hybrid CPUs | A thread placed on an efficient core runs about 30 % slower |

### 3.2 Estimates for Common Processors

Linux, AC power, performance power profile, same tests and settings as on the test machine.

| CPU | Single Thread vs this machine | One-way latency (`bc128`, mean) | Round trip (`pp64`, mean) | Message rate, sustained | Data rate, sustained |
|-----|-------------------------------|---------------------------------|---------------------------|-------------------------|----------------------|
| Intel Core i9-14900K | 1.32× | ~5.8 µs | ~11.5 µs | ~5.0M msg/s | ~7.8 GB/s |
| AMD Ryzen 9 7950X | 1.20× | ~6.4 µs | ~12.7 µs | ~4.5M msg/s | ~7.0 GB/s |
| **Intel Core i7-13700H** | **1.00× (measured)** | **7.7 µs** | **15.2 µs** | **3.76M msg/s** | **5.88 GB/s** |
| Intel Core Ultra 7 155H | 0.96× | ~8.0 µs | ~15.9 µs | ~3.6M msg/s | ~5.6 GB/s |
| AMD Ryzen 5 5600X | 0.95× | ~8.1 µs | ~16.0 µs | ~3.6M msg/s | ~5.6 GB/s ¹ |
| Intel Core i7-1185G7 | 0.77× | ~10.0 µs | ~19.7 µs | ~2.9M msg/s | ~4.5 GB/s ¹ |
| Intel Core i7-7700HQ | 0.58× | ~13.3 µs | ~26.4 µs | ~2.2M msg/s | ~3.4 GB/s ¹ |
| Intel N100 | 0.53× | ~14.5 µs | ~28.7 µs | ~2.0M msg/s ² | ~3.1 GB/s ¹ ² |
| Intel Core i5-8250U | 0.53× | ~14.6 µs | ~28.9 µs | ~2.0M msg/s | ~3.1 GB/s ¹ |

¹ DDR4 memory or older: the data rate is likely lower than shown.
² 4 efficient cores, no performance cores, usually single-channel memory: both rates are likely lower than shown.

To measure your own machine, follow [Benchmark Measurement Rules](./08g-benchmark-measurement-rules.md).

---

## 4. Latency

### 4.1 One Way: ZeroMQ, NanoMsg, NNG

The ZeroMQ, NanoMsg and NNG figures come from one study ¹ that measured all three with the same
program: publisher and subscriber on one Linux machine, pinned to isolated cores, one message
every 1 000 µs, one subscriber, the time taken one way from a timestamp in the message. Its
"1 KB", "4 KB" and "64 KB" are 1 000, 4 000 and 64 000 bytes. Values are Min / Avg / P90 / P99,
in µs; areg-sdk gives Min / Mean / P95 / P99.

| Framework | Transport | Message | Published | areg-sdk, closest mode |
|-----------|-----------|---------|-----------|------------------------|
| NanoMsg | TCP 127.0.0.1, direct | 1 KB | 18.0 / 21.9 / 22.3 / 24.8 | `bc1024`: 7.7 / 8.3 / 9.1 / 9.7 |
| ZeroMQ | TCP 127.0.0.1, direct | 1 KB | 22.0 / 27.5 / 28.5 / 31.6 | same |
| NNG | TCP 127.0.0.1, direct | 1 KB | 24.3 / 34.9 / 39.7 / 48.4 | same |
| NanoMsg | TCP 127.0.0.1, direct | 4 KB | 19.3 / 24.5 / 26.3 / 28.0 | `bc4096`: 8.7 / 9.7 / 10.6 / 13.2 |
| ZeroMQ | TCP 127.0.0.1, direct | 4 KB | 23.9 / 29.3 / 31.0 / 34.1 | same |
| NNG | TCP 127.0.0.1, direct | 4 KB | 27.0 / 35.6 / 39.8 / 50.2 | same |
| NanoMsg | TCP 127.0.0.1, direct | 64 KB | 32.1 / 171.1 / 303.9 / 307.3 | `bc65536`: 32.1 / 33.4 / 34.5 / 36.7 |
| ZeroMQ | TCP 127.0.0.1, direct | 64 KB | 43.6 / 52.6 / 53.4 / 59.5 | same |
| NNG | TCP 127.0.0.1, direct | 64 KB | 39.9 / 49.4 / 55.6 / 65.2 | same |
| NanoMsg | Unix domain socket (`ipc://`), direct | 1 KB | 13.0 / 16.2 / 16.5 / 17.9 | `bc1024` over TCP: 7.7 / 8.3 / 9.1 / 9.7 |
| ZeroMQ | Unix domain socket (`ipc://`), direct | 1 KB | 20.4 / 25.8 / 26.4 / 28.4 | same |
| NNG | Unix domain socket (`ipc://`), direct | 1 KB | 20.0 / 28.4 / 32.9 / 43.3 | same |

- ✅ **areg-sdk is lower on every statistic at 1 KB and 4 KB**, 2.5–4.2× on the mean, over twice
  the hops and with the dispatch in its path. The same holds against the Unix-domain-socket
  figures, which skip the TCP stack.
- ⚖️ **At 64 KB, NanoMsg's Min equals areg-sdk's** (32.1 µs), while its mean is five times
  higher. ZeroMQ and NNG stay 1.5× above areg-sdk on the mean.
- ⚠️ **The send pattern differs.** The study sends one message per millisecond, so the
  receiving thread may sleep between messages; areg-sdk sends the next message as soon as the
  previous one arrives. At the study's highest rate (no delay between messages) ZeroMQ's 1 KB
  figures barely change (19.6 / 25.3 / 28.1 / 30.3 µs), NNG's P99 rises to 542.8 µs and NanoMsg's
  mean to 452.8 µs.

### 4.2 Half the Round Trip: Zenoh, Cyclone DDS, MQTT, Kafka

One study ² measured these on one machine over `localhost`, with a ping-pong test: 64 B
payload, messages back to back, latency = round trip / 2. The paper calls the value the average
of the round trips, the blog version of the same study the median; both print the same
single-machine values. areg-sdk's counterpart is the `pp64` round trip / 2: **7.6 µs** (mean
15.2 µs / 2).

| Framework | Transport | Path | Published | areg-sdk, `pp64` / 2 |
|-----------|-----------|------|-----------|----------------------|
| Zenoh-pico | UDP multicast | direct | 5 µs | 7.6 µs: Zenoh-pico 1.5× lower |
| Cyclone DDS | UDP multicast, reliable | direct | 8 µs | 7.6 µs: level |
| Zenoh 0.7, peer mode | `localhost`, transport not stated | direct | 10 µs | 7.6 µs: **1.3× lower** |
| Zenoh 0.7, client mode | `localhost`, through the `zenohd` router | broker | 21 µs | 7.6 µs: **2.8× lower** |
| MQTT (Mosquitto 2.0.15, QoS 0) | TCP, through the broker | broker | 27 µs | 7.6 µs: **3.6× lower** |
| Kafka 3.2.1 (`acks=0`) | TCP, through the broker | broker | 73 µs | 7.6 µs: **9.6× lower** |
| Linux `ping`, no framework | ICMP | – | 1 µs | the floor |

- ✅ **Against the frameworks that route through a broker, the same topology as areg-sdk,
  areg-sdk is 2.8–9.6× lower.**
- ⚖️ **The direct UDP-multicast transports are level or ahead with half the hops:** Cyclone
  DDS level, Zenoh-pico 1.5× lower. Zenoh's own peer mode stays above areg-sdk.

### 4.3 Round Trip: gRPC

One study ³ measured gRPC C++ 1.40 unary calls over a Unix domain socket, 1 million calls
per setting, the request a single 64-bit integer. "Other core" means a core that does not
share the L3 cache with the server. Values are median / P95 / P99.

| Framework | Transport | Placement | Published | areg-sdk `pp64`, P50 / P95 / P99 |
|-----------|-----------|-----------|-----------|----------------------------------|
| gRPC C++ | Unix domain socket, direct | other core | 116 / 129 / 142 µs | 15.0 / 15.9 / 18.3 µs: **7.7× lower** |
| gRPC C++ | Unix domain socket, direct | same core | 167 / 178 / 200 µs | same: **11× lower** |
| Unix domain socket, no framework | blocking I/O, direct | other core | 11 / 12 / 13 µs | the floor |
| Unix domain socket, no framework | blocking I/O, direct | same core | 4 / 5 / 6 µs | the floor |

### 4.4 Round Trip: Fast-RTPS, Cyclone DDS, OpenSplice

eProsima ⁴ measured three DDS implementations in 2019 between two processes on one machine,
UDPv4 over loopback, reliable QoS, with the Fast-RTPS latency tool. Values are the mean round
trip.

| Framework | 64 B | 128 B | 1 024 B | 4 096 B |
|-----------|------|-------|---------|---------|
| Fast-RTPS | 7.95 µs | 7.97 µs | 8.20 µs | 9.00 µs |
| Cyclone DDS | 11 µs | 11 µs | 12 µs | 17 µs |
| OpenSplice | 27 µs | 27.5 µs | 28 µs | 38 µs |
| **areg-sdk**, mean (`pp64`, `pp128`, `pp1024`, `pp4096`) | **15.2 µs** | **16.4 µs** | **17.2 µs** | **19.4 µs** |

- ⚖️ **Fast-RTPS (1.9–2.2×) and Cyclone DDS (1.1–1.5×) are lower, with half the hops.** Their
  round trip crosses 2 UDP hops, areg-sdk's 4 TCP hops and a broker.
- ✅ **areg-sdk is 1.6–2.0× below OpenSplice** at every size.

---

## 5. Data Rate

| Framework | Published | CPU | Transport | Message | Published value | areg-sdk, ~3 MB, sustained 5.88 GB/s |
|-----------|-----------|-----|-----------|---------|-----------------|--------------------------------------|
| **areg-sdk** | 2026 | i7-13700H | TCP via broker | ~3 MB | **5.88 GB/s** sustained, 8.31 GB/s peak | – |
| Zenoh 0.7, peer mode ² | 2023 | Ryzen 7 5800X at 4.0 GHz | `localhost`, direct | 4 KB and larger | 67 Gbit/s = 8.38 GB/s | Zenoh 1.4× higher |
| Zenoh 0.7, client mode ² | 2023 | same | `localhost`, through the router | not stated | 37 Gbit/s = 4.63 GB/s | 1.3× higher |
| Cyclone DDS ² | 2023 | same | UDP multicast, reliable | not stated | 26 Gbit/s = 3.25 GB/s | 1.8× higher |
| MQTT (Mosquitto) ² | 2023 | same | TCP via broker | 32 KB | 8–9 Gbit/s = 1.00–1.13 GB/s ⁵ | **5.2–5.9× higher** |
| Kafka ² | 2023 | same | TCP via broker | 16 KB and larger | 3–5 Gbit/s = 0.38–0.63 GB/s ⁵ | **9–16× higher** |
| ZeroMQ ¹ | 2025 | Xeon w3-2435 | TCP, direct | 512 KB | 2.93 GB/s | **2.0× higher** |
| NNG ¹ | 2025 | same | TCP, direct | 512 KB | 2.02 GB/s | **2.9× higher** |
| NanoMsg ¹ | 2025 | same | TCP, direct | 128 KB | 1.52 GB/s | **3.9× higher** |
| `iperf`, no framework ² | 2023 | Ryzen 7 5800X at 4.0 GHz | TCP | – | 76 Gbit/s = 9.5 GB/s | the floor |

⁵ The paper gives up to 8 Gbit/s for MQTT and 3–4 Gbit/s for Kafka, the blog version ~9 and
4–5 Gbit/s.

- ✅ **areg-sdk sustains more than every TCP framework and broker in this list**, and more
  than Cyclone DDS.
- ⚖️ **Zenoh's peer mode is the one figure above areg-sdk's sustained rate.** It is a direct
  connection, 1 hop against areg-sdk's 2, at its best message size; areg-sdk's peak (8.31 GB/s)
  is level with it.
- The ZeroMQ, NNG and NanoMsg values are the best of each library across the message sizes the
  study tried, with no delay between messages.

---

## 6. Message Rate

| Framework | Published | Transport | Message | Measured | Value | areg-sdk, 428 B, sustained 3.76M msg/s |
|-----------|-----------|-----------|---------|----------|-------|----------------------------------------|
| **areg-sdk** | 2026 | TCP via broker | 428 B | streamed messages, sustained / peak | **3.76M / 4.99M msg/s** | – |
| Zenoh 0.7, peer mode ² | 2023 | `localhost`, direct | 8 B | streamed messages | more than 4M msg/s | Zenoh 1.1× higher, with 8 B messages |
| Cyclone DDS ² | 2023 | UDP multicast | small, size not stated | streamed messages | up to 2M msg/s | 1.9× higher |
| Kafka ² | 2023 | TCP via broker | below 2 KB | streamed messages | 53K–63K msg/s ⁶ | **60–71× higher** |
| MQTT ² | 2023 | TCP via broker | below 32 KB | streamed messages | 32K–38K msg/s ⁶ | **99–118× higher** |

⁶ Range over the message sizes; the paper and the blog version differ by up to 3K msg/s.

- ✅ **areg-sdk streams 3.76M messages per second of 428 B**, about twice Cyclone DDS's peak
  and 60–118 times the brokers MQTT and Kafka.
- ⚖️ **Zenoh's peer mode reports more than 4M msg/s with 8 B messages**, direct. areg-sdk's
  peak of 4.99M msg/s is above it, with messages 50 times larger.

---

## 7. Not Compared

| Framework | Why |
|-----------|-----|
| Aeron IPC, Chronicle Queue | Shared memory or memory-mapped files between processes on one host |
| iceoryx, iceoryx2 | Shared memory only |
| eCAL | Its default transport between processes on one host is shared memory |
| Fast DDS 2.0 and later | Uses shared memory between processes on one host by default. The UDP figures of [§4.4](#44-round-trip-fast-rtps-cyclone-dds-opensplice) come from its predecessor, Fast-RTPS |
| Aeron UDP | The published post states neither the machine, the operating system nor the message size, and does not define its "baseline" latency |
| ZeroMQ, NanoMsg, NNG message rate | In the study ¹ all three stay near 18K msg/s for every message size up to 16 KB, a limit of the test program, not of the libraries |
| gRPC `grpc_bench` | Measures 1 000 concurrent requests in flight, not one call after another |

Shared memory skips the network stack: data does not cross a socket, and the transport only
works between processes on one host. areg-sdk sends over TCP on every topology, so the same
application runs between processes, between machines and between devices without change.

---

## 8. Side by Side on the Test Machine

> [!IMPORTANT]
> **Every value in this section is an estimate.** Each third-party figure is converted to the
> test machine (i7-13700H, Ubuntu 26.04) with the method of [§3](#3-what-to-expect-on-your-pc):
> latency is multiplied, and a rate divided, by the ratio of the two CPUs' PassMark Single
> Thread ratings. Only the areg-sdk column is measured. Differences between Linux kernels and
> distributions are not adjusted.

### 8.1 The Machines Behind the Figures

| Source | What the source says | Single Thread | Ratio to the test machine |
|--------|----------------------|---------------|---------------------------|
| ZeroMQ, NanoMsg, NNG ¹ | Xeon w3-2435, 64 GB, Linux, cores isolated | 3 294 | 0.93 |
| Zenoh, Cyclone DDS, MQTT, Kafka ² | Ryzen 7 5800X **at a fixed 4.0 GHz**, 32 GiB DDR4-3200, Ubuntu 20.04.3 | 2 935 – 3 449 ⁷ | 0.83 – 0.97 |
| gRPC ³ | EPYC 7402P, CentOS 8, `latency-performance` profile | 1 992 | 0.56 |
| Fast-RTPS, Cyclone DDS, OpenSplice ⁴ | Xeon E3-1230 v6 @ 3.50 GHz, Ubuntu 18.04.2 | 2 221 | 0.63 |

⁷ PassMark rates the Ryzen 7 5800X at its own clocks, up to 4.7 GHz: 3 449. Fixed at 4.0 GHz,
the rating scaled by the clock is about 2 935. The range covers both.

### 8.2 Latency

Hitachi values are Min / Avg / P90 / P99, against areg-sdk's Min / Mean / P95 / P99.

| Framework | Transport | Message | Statistic | Published | On the test machine | areg-sdk, measured | Result |
|-----------|-----------|---------|-----------|-----------|---------------------|--------------------|--------|
| NanoMsg | TCP, direct, 1 hop | 1 KB | one way | 18.0 / 21.9 / 22.3 / 24.8 µs | 16.7 / 20.3 / 20.7 / 23.0 µs | 7.7 / 8.3 / 9.1 / 9.7 µs (`bc1024`), 2 hops | ✅ areg-sdk **2.4× lower** on the mean |
| ZeroMQ | TCP, direct, 1 hop | 1 KB | one way | 22.0 / 27.5 / 28.5 / 31.6 µs | 20.4 / 25.5 / 26.5 / 29.3 µs | same | ✅ areg-sdk **3.1× lower** |
| NNG | TCP, direct, 1 hop | 1 KB | one way | 24.3 / 34.9 / 39.7 / 48.4 µs | 22.6 / 32.4 / 36.8 / 44.9 µs | same | ✅ areg-sdk **3.9× lower** |
| NanoMsg | TCP, direct, 1 hop | 4 KB | one way | 19.3 / 24.5 / 26.3 / 28.0 µs | 17.9 / 22.7 / 24.4 / 26.0 µs | 8.7 / 9.7 / 10.6 / 13.2 µs (`bc4096`) | ✅ areg-sdk **2.3× lower** |
| ZeroMQ | TCP, direct, 1 hop | 4 KB | one way | 23.9 / 29.3 / 31.0 / 34.1 µs | 22.2 / 27.2 / 28.8 / 31.6 µs | same | ✅ areg-sdk **2.8× lower** |
| NNG | TCP, direct, 1 hop | 4 KB | one way | 27.0 / 35.6 / 39.8 / 50.2 µs | 25.1 / 33.0 / 36.9 / 46.6 µs | same | ✅ areg-sdk **3.4× lower** |
| NanoMsg | TCP, direct, 1 hop | 64 KB | one way | 32.1 / 171.1 / 303.9 / 307.3 µs | 29.8 / 158.8 / 282.1 / 285.2 µs | 32.1 / 33.4 / 34.5 / 36.7 µs (`bc65536`) | ✅ areg-sdk 4.8× lower on the mean; ⚖️ NanoMsg's Min 1.1× lower |
| ZeroMQ | TCP, direct, 1 hop | 64 KB | one way | 43.6 / 52.6 / 53.4 / 59.5 µs | 40.5 / 48.8 / 49.6 / 55.2 µs | same | ✅ areg-sdk 1.5× lower |
| NNG | TCP, direct, 1 hop | 64 KB | one way | 39.9 / 49.4 / 55.6 / 65.2 µs | 37.0 / 45.9 / 51.6 / 60.5 µs | same | ✅ areg-sdk 1.4× lower |
| NanoMsg | Unix domain socket, direct | 1 KB | one way | 13.0 / 16.2 / 16.5 / 17.9 µs | 12.1 / 15.0 / 15.3 / 16.6 µs | 7.7 / 8.3 / 9.1 / 9.7 µs (`bc1024`), TCP | ✅ areg-sdk **1.8× lower** |
| ZeroMQ | Unix domain socket, direct | 1 KB | one way | 20.4 / 25.8 / 26.4 / 28.4 µs | 18.9 / 23.9 / 24.5 / 26.4 µs | same | ✅ areg-sdk **2.9× lower** |
| NNG | Unix domain socket, direct | 1 KB | one way | 20.0 / 28.4 / 32.9 / 43.3 µs | 18.6 / 26.4 / 30.5 / 40.2 µs | same | ✅ areg-sdk **3.2× lower** |
| Zenoh-pico | UDP multicast, direct | 64 B | round trip / 2 | 5 µs | 4.1–4.9 µs | 7.6 µs (`pp64` / 2), via broker | ⚖️ Zenoh-pico 1.6–1.9× lower |
| Cyclone DDS | UDP multicast, direct | 64 B | round trip / 2 | 8 µs | 6.6–7.8 µs | same | ⚖️ level: from Cyclone DDS 1.15× lower to areg-sdk 1.03× lower |
| Zenoh, peer mode | `localhost`, direct | 64 B | round trip / 2 | 10 µs | 8.3–9.7 µs | same | ✅ areg-sdk 1.1–1.3× lower |
| Zenoh, client mode | `localhost`, via router | 64 B | round trip / 2 | 21 µs | 17.4–20.4 µs | same | ✅ areg-sdk **2.3–2.7× lower** |
| MQTT | TCP, via broker | 64 B | round trip / 2 | 27 µs | 22.3–26.2 µs | same | ✅ areg-sdk **2.9–3.4× lower** |
| Kafka | TCP, via broker | 64 B | round trip / 2 | 73 µs | 60.4–70.9 µs | same | ✅ areg-sdk **7.9–9.3× lower** |
| gRPC C++ | Unix domain socket, direct, other core | 8 B | round trip, median / P95 / P99 | 116 / 129 / 142 µs | 65.1 / 72.4 / 79.7 µs | 15.0 / 15.9 / 18.3 µs (`pp64`), 4 hops | ✅ areg-sdk **4.3× lower** |
| gRPC C++ | Unix domain socket, direct, same core | 8 B | round trip, median / P95 / P99 | 167 / 178 / 200 µs | 93.7 / 99.9 / 112.3 µs | same | ✅ areg-sdk **6.2× lower** |
| Fast-RTPS | UDP, direct, 2 hops | 64 B – 4 KB | round trip, mean | 7.95 – 9.00 µs | 5.0 – 5.6 µs | 15.2 – 19.4 µs (`pp64` – `pp4096`), 4 hops | ⚖️ Fast-RTPS 3.0–3.5× lower |
| Cyclone DDS | UDP, direct, 2 hops | 64 B – 4 KB | round trip, mean | 11 – 17 µs | 6.9 – 10.6 µs | same | ⚖️ Cyclone DDS 1.8–2.4× lower |
| OpenSplice | UDP, direct, 2 hops | 64 B – 4 KB | round trip, mean | 27 – 38 µs | 16.9 – 23.8 µs | same | ✅ areg-sdk 1.02–1.23× lower |
| Unix domain socket, no framework | direct, other core | 8 B | round trip, median | 11 µs | 6.2 µs | – | the floor |
| Linux `ping`, no framework | ICMP | 64 B | round trip / 2 | 1 µs | 0.8–1.0 µs | – | the floor |

- ✅ **Against every TCP framework and every broker, areg-sdk stays lower after the
  conversion**: 2.3–3.9× below ZeroMQ, NanoMsg and NNG up to 4 KB, 2.3–9.3× below Zenoh's
  router, MQTT and Kafka, 4.3× below gRPC.
- ⚖️ **Direct UDP transports come out ahead, with half the hops.** Fast-RTPS and Cyclone DDS
  over UDP unicast are 1.8–3.5× lower per round trip, Zenoh-pico and Cyclone DDS over UDP
  multicast level to 1.9× lower. OpenSplice ends level with areg-sdk up to 1 KB.
- ⚖️ **At 64 KB, NanoMsg's best case is 1.1× lower**; its mean is still 4.8× higher.

### 8.3 Data Rate

| Framework | Transport | Message | Published | On the test machine | areg-sdk, measured, sustained | Result |
|-----------|-----------|---------|-----------|---------------------|-------------------------------|--------|
| Zenoh, peer mode | `localhost`, direct | 4 KB and larger | 8.38 GB/s | 8.6–10.1 GB/s, up to ~13.6 GB/s ⁸ | 5.88 GB/s, ~3 MB | ⚖️ Zenoh 1.5–2.3× higher, with half the hops |
| Zenoh, client mode | `localhost`, via router | not stated | 4.63 GB/s | 4.8–5.6 GB/s, up to ~7.5 GB/s ⁸ | same | ❔ from Zenoh 1.3× higher to areg-sdk 1.2× higher |
| Cyclone DDS | UDP multicast, reliable | not stated | 3.25 GB/s | 3.3–3.9 GB/s, up to ~5.3 GB/s ⁸ | same | ✅ areg-sdk 1.1–1.8× higher |
| MQTT | TCP, via broker | 32 KB | 1.00–1.13 GB/s | 1.0–1.4 GB/s, up to ~1.8 GB/s ⁸ | same | ✅ areg-sdk **3.2–5.7× higher** |
| Kafka | TCP, via broker | 16 KB and larger | 0.38–0.63 GB/s | 0.39–0.76 GB/s, up to ~1.0 GB/s ⁸ | same | ✅ areg-sdk **5.8–15× higher** |
| ZeroMQ | TCP, direct | 512 KB | 2.93 GB/s | 3.16 GB/s | same | ✅ areg-sdk **1.9× higher** |
| NNG | TCP, direct | 512 KB | 2.02 GB/s | 2.17 GB/s | same | ✅ areg-sdk **2.7× higher** |
| NanoMsg | TCP, direct | 128 KB | 1.52 GB/s | 1.64 GB/s | same | ✅ areg-sdk **3.6× higher** |

⁸ The first range is scaled by the Single Thread rating; "up to" is scaled by memory speed,
1.63× higher on the test machine (DDR5-5200 against DDR4-3200) if the Ryzen machine ran dual
channel, which the source does not state. A large-message data rate copies memory, so the true
value lies between the two. The Xeon w3-2435's memory is not stated, so the ZeroMQ, NNG and
NanoMsg rows are scaled by the rating only.

### 8.4 Message Rate

| Framework | Transport | Message | Published | On the test machine | areg-sdk, measured | Result |
|-----------|-----------|---------|-----------|---------------------|--------------------|--------|
| Zenoh, peer mode | `localhost`, direct | 8 B | more than 4M msg/s | more than 4.1M–4.8M msg/s | 3.76M sustained, 4.99M peak msg/s, 428 B | ⚖️ Zenoh at least 1.1–1.3× higher than the sustained rate, with 8 B messages |
| Cyclone DDS | UDP multicast | small | up to 2M msg/s | 2.1M–2.4M msg/s | same | ✅ areg-sdk 1.6–1.8× higher |
| Kafka | TCP, via broker | below 2 KB | 53K–63K msg/s | 55K–76K msg/s | same | ✅ areg-sdk **49–69× higher** |
| MQTT | TCP, via broker | below 32 KB | 32K–38K msg/s | 33K–46K msg/s | same | ✅ areg-sdk **82–114× higher** |

### 8.5 Summary

| | Latency | Data rate | Message rate |
|-|---------|-----------|--------------|
| ✅ areg-sdk ahead | ZeroMQ, NanoMsg, NNG over TCP (2.3–3.9× up to 4 KB, 1.4–4.8× at 64 KB) and over Unix domain sockets (1.8–3.2×); Zenoh router (2.3–2.7×), MQTT (2.9–3.4×), Kafka (7.9–9.3×); gRPC (4.3×); Zenoh peer mode (1.1–1.3×); OpenSplice (1.02–1.23×) | Cyclone DDS (1.1–1.8×), ZeroMQ, NNG, NanoMsg (1.9–3.6×), MQTT (3.2–5.7×), Kafka (5.8–15×) | Cyclone DDS (1.6–1.8×), Kafka (49–69×), MQTT (82–114×) |
| ⚖️ Level, or other framework ahead with half the hops | Cyclone DDS over UDP multicast (level), Zenoh-pico (1.6–1.9×), Cyclone DDS over UDP unicast (1.8–2.4×), Fast-RTPS (3.0–3.5×), NanoMsg's Min at 64 KB (1.1×) | Zenoh peer mode (1.5–2.3×) | Zenoh peer mode (1.1–1.3×, with 8 B messages) |
| ❔ Cannot be told | – | Zenoh router | – |

To turn these estimates into measurements, every framework has to run on the same machine
with the same method ([Benchmark Measurement Rules](./08g-benchmark-measurement-rules.md)).

---

## 9. Sources

| Ref | Data | Source |
|-----|------|--------|
| ¹ | ZeroMQ, NanoMsg and NNG over TCP and Unix domain sockets, Xeon w3-2435, Linux, cores isolated; one-way latency and data rate per message size | Hitachi Energy Research, *Performance Evaluation of Brokerless Messaging Libraries*, [arXiv:2508.07934](https://arxiv.org/abs/2508.07934), August 2025; [raw CSV](https://github.com/hitachienergy/messaging-libraries-benchmark/blob/main/results/results.csv) |
| ² | Zenoh 0.7, Cyclone DDS, Mosquitto 2.0.15, Kafka 3.2.1 on one machine, Ryzen 7 5800X at a fixed 4.0 GHz, Ubuntu 20.04.3; ping-pong latency (64 B) and throughput | W.-Y. Liang, Y. Yuan, H.-J. Lin, *A Performance Study on the Throughput and Latency of Zenoh, MQTT, Kafka, and DDS*, [arXiv:2303.09419](https://arxiv.org/abs/2303.09419), March 2023; blog version [zenoh.io](https://zenoh.io/blog/2023-03-21-zenoh-vs-mqtt-kafka-dds/) |
| ³ | gRPC C++ 1.40 unary calls and plain blocking I/O over a Unix domain socket, EPYC 7402P, CentOS 8 | F. Werner, *gRPC for local IPC*, [MPI for Nuclear Physics](https://www.mpi-hd.mpg.de/personalhomes/fwerner/research/2021/09/grpc-for-ipc/), September 2021 |
| ⁴ | Fast-RTPS, Cyclone DDS, OpenSplice, UDPv4, reliable, between two processes, Xeon E3-1230 v6, Ubuntu 18.04.2, mean round trip | eProsima benchmarking repository, [`dds_vendors_comparisons/latency/localhost`](https://github.com/eProsima/benchmarking/tree/tsc_rmw_report_2021/performance_results/dds_vendors_comparisons/latency/localhost), September 2019 |
| – | CPU ratings: PassMark Single Thread Rating and CPU Mark, read December 2026 | [cpubenchmark.net](https://www.cpubenchmark.net/) |
| – | areg-sdk, Ubuntu 26.04, December 2026 | [latency](./areg-latency-benchmark-linux-20261207.csv), [data rate](./areg-datarate-benchmark-linux-20261207.csv), [message rate](./areg-msgrate-benchmark-linux-20261207.csv) |
