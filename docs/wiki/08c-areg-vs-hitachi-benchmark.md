# areg-sdk vs ZMQ / NanoMsg / NNG
## TCP Loopback Latency – Direct Benchmark Comparison
### Reference: Hitachi Energy Research, arXiv:2508.07934v1 (August 2025)

---

## 1. Scope and Purpose

This document compares areg-sdk OWT (one-way) and RTT (round-trip) latency
against ZeroMQ, NanoMsg, and NNG as measured in a benchmark published by
Hitachi Energy Research as an arXiv preprint (arXiv:2508.07934v1, August 2025).
Raw data source: https://github.com/hitachienergy/messaging-libraries-benchmark/blob/main/results/results.csv

All measurements are same-machine TCP loopback only.
No cross-machine or real-network numbers appear anywhere in this document.

---

## 2. Measurement Methodology

### 2.1 Competitors (Hitachi Energy paper)

| Parameter | Value |
|-----------|-------|
| Hardware | Intel Xeon w3-2435, 8 cores, 3.1 GHz base / 4.5 GHz max turbo (Intel specification), 64 GB RAM |
| OS | Linux, native SSD install |
| Core isolation | Yes – publisher and subscriber pinned to dedicated isolated cores |
| Transport | TCP loopback (127.0.0.1), direct 1-hop connection |
| Send rate | T=1000 μs – 1 message per millisecond, one message in flight |
| Latency type | One-way: publisher embeds timestamp (CLOCK_REALTIME); subscriber records delta |
| Sample count | 5000 messages, 4 repetitions |
| Metrics | Min / Avg / P90 / P99 (nanosecond precision in CSV) |
| Framework scope | Raw transport layer only – no service dispatch, no method call, no routing |

### 2.2 areg-sdk

| Parameter | Value |
|-----------|-------|
| Hardware | Lenovo ThinkBook 16 G6, i7-13700H mobile (14C/20T, ~4.8 GHz P-core boost measured, 5.0 GHz rated), 32 GB DDR5-5200 |
| OS tested | Ubuntu 26.04 LTS (`Performance` power mode) / Windows 11 (native SSD) / macOS M3 Pro (native) |
| Core isolation | None: cores not pinned, no `taskset`, no kernel isolation |
| Terminal | Bare TTY – see [08b §2.1](./08b-areg-sdk-performance-benchmarks.md#21-measurement-environment) |
| Transport | TCP loopback (127.0.0.1), through centralized mtrouter broker (2 hops) |
| Send mode | Closed-loop sequential pipeline – 1 message in flight at all times |
| Artificial spacing | None – next message fires immediately on receipt; component thread idle during transit |
| Queue depth | Pinned to 1 by construction (confirmed by source code analysis) |
| Latency type | One-way (bc): provider embeds timestamp; consumer records delta. Same-machine clock. |
| Sample count | 5000 per run, warmup=1000, 10 runs per mode; all modes in one session, without restarting `mtrouter`, provider and consumer. Each value is the median of the 10 runs. |
| Metrics | Min / P50 (median) / P95 / P99 / Mean |
| Build | Release, AREG_LOGGING=OFF |
| Framework scope | Full stack: serialize → TCP send → broker route → TCP send → dispatch → deserialize → method call |

## 2.3 What Is Inside the Measured Window

Timestamp placement is critical for interpreting these numbers.
The following is confirmed by source code inspection of example 30.

### areg-sdk: timestamp taken BEFORE serialization / AFTER deserialization

**OWT (bc mode) – one measurement cycle:**

```
t1 = now_ns()                           ← stamped BEFORE any serialization
│
├─ serialize(seq, t1, payload)          payload serialized field-by-field (typed)
├─ dispatch: route communication channel → TCP send queue
├─ TCP send: consumer → mtrouter
├─ mtrouter: TCP receive → identify target
├─ mtrouter: route to target → TCP send (→ provider)
├─ TCP receive: provider → route to component thread queue
├─ dispatch: route raw bytes to component thread queue
├─ dispatch: find subscribers and method
├─ deserialize(seq, t1, payload)        on the component thread – after dispatch
└─ method call invoked with typed params
   └─ t4 = now_ns()                     ← stamped AFTER deserialize + call

OWT = t4 − t1
    = serialize(sender)
    + TCP × 2 hops
    + broker route
    + dispatch × 3
    + deserialize(receiver, on component thread)
    + method invocation
```

Note: **dispatch precedes deserialization**, by design. Raw (still serialized) message
bytes are routed to the correct component thread first – this is how areg-sdk enforces
thread affinity. Deserialization and the method call then happen on that thread, eliminating
data races by architecture, not locking.

**RTT (pp mode) – one full cycle, both directions:**

```
t1 = now_ns()                           ← BEFORE serialization (consumer)
│
├─ serialize(seq, t1, payload)
├─ dispatch: route communication channel → TCP send queue
├─ TCP × 2 → provider
├─ dispatch: route raw bytes to provider component thread
├─ dispatch: find subscribers and method
├─ deserialize(seq, t1, payload)        on provider component thread
└─ request_handler() invoked
    └─ t_mid = now_ns()                 ← AFTER deserialize (provider)
    ├─ serialize(seq, t1, t_mid, payload)
    ├─ dispatch: route communication channel → TCP send queue
    ├─ TCP × 2 → consumer
    ├─ dispatch: route raw bytes to consumer component thread
    ├─ dispatch: find subscribers and method
    ├─ deserialize(seq, t1, t_mid, payload)  on consumer component thread
    └─ response_handler() invoked
        └─ t4 = now_ns()               ← AFTER deserialize (consumer)

RTT = t4 − t1
    = 2 × (serialize + TCP × 2 + route + dispatch × 3 + deserialize + call)
```

### Competitor benchmarks (ZMQ / NanoMsg / NNG): raw buffer transfer only

```
publisher:  t1 = now() → lib_send(socket, buf, N)   ← timestamp before send
subscriber: lib_recv(socket, buf, N) → t2 = now()   ← timestamp after receive
            (no field parsing, no type reconstruction, no dispatch)
```

`socket` here is the library's socket (a ZeroMQ, NanoMsg or NNG socket), not the OS socket:
`lib_send` / `lib_recv` stand for `zsock` send / receive, `nn_send` / `nn_recv` and
`nng_send` / `nng_recvmsg`. The message is a text timestamp followed by filler bytes.

### Scope comparison

| Component | areg-sdk (measured) | ZMQ / NanoMsg / NNG (measured) |
|-----------|---------------------|-------------------------------|
| Serialize payload (sender) | ✅ Inside window | ❌ Not measured |
| TCP kernel send | ✅ Inside window | ✅ Inside window |
| Broker / router hop | ✅ Inside window (2 hops) | ❌ Direct connection (1 hop) |
| TCP kernel receive | ✅ Inside window | ✅ Inside window |
| Dispatch (route raw msg → component thread, thread wake) | ✅ Inside window | ❌ Not measured |
| Deserialize payload on component thread | ✅ Inside window | ❌ Not measured |
| Method / callback invocation | ✅ Inside window | ❌ Not measured |

**areg-sdk's published latency numbers include every component of the production call path:**
typed, field-by-field serialization, not a flat buffer.
**Competitor numbers include only the transfer of raw bytes from one library socket to another over TCP.**

### 2.4 Methodology Differences

| Factor | Competitors | areg-sdk |
|--------|-------------|---------|
| CPU | Xeon w3-2435, 3.1 GHz base, 4.5 GHz max turbo | i7-13700H, 5.0 GHz max turbo, ~4.8 GHz measured |
| Core isolation | Yes (kernel isolcpus) | None: cores not pinned |
| Power / OS state | Native SSD | Native SSD; `Performance` power mode (Linux) |
| Sending | 1 message every 1000 μs, one message in flight | next message when the previous one arrives, one message in flight |
| TCP hops | 1 direct | 2 via broker |
| Timed span | library send to library receive, raw bytes | API call to method call, typed data |

### 2.5 Column Mapping

| Paper metric | areg-sdk metric | Notes |
|---|---|---|
| Min | Min | Direct equivalent – best-case single message |
| Avg | Mean | Arithmetic mean on both sides |
| P90 | P95 | Different percentile – not directly comparable, shown for reference |
| P99 | P99 | Direct match |

---

## 3. Message Size Reference

areg-sdk carries a fixed 140-byte base header regardless of mode.
The suffix `n` in mode names denotes additional parameter bytes.

| areg mode | Extra | Request total | Response total | Closest paper size |
|-----------|-------|--------------|----------------|-------------------|
| bc0 / pp0 | 0 B | 140 B | 148 B | – (paper min = 1 KB) |
| bc64 / pp64 | 64 B | 204 B | 212 B | – |
| bc128 / pp128 | 128 B | 268 B | 276 B | – |
| bc512 / pp512 | 512 B | 652 B | 660 B | – |
| bc1024 / pp1024 | 1024 B | 1164 B | 1172 B | 1 KB (1000 B) |
| bc4096 / pp4096 | 4096 B | 4236 B | 4244 B | 4 KB (4000 B) |
| bc65536 / pp65536 | 65536 B | 65676 B | 65684 B | 64 KB (64000 B) |

---

## 4. OWT Latency – Linux vs Competitors

All competitor values from Hitachi CSV: TCP, T=1000 μs, 1 subscriber, Xeon w3-2435, isolated cores.
areg-sdk: Ubuntu 26.04 LTS, `Performance` power mode, i7-13700H, cores not pinned, bare TTY,
T=0 continuous, warmed (w=1000), median of 10 runs, December 2026.
All values in **μs**. **Bold** = wins against nearest competitor at similar message size.
Tables are sorted best-to-worst by Min (or Avg where Min is skewed by a transport anomaly).

### 4.1 Sub-1 KB – areg only (paper minimum is 1 KB)

| Framework | Mode | Total size | Min | P50 | P95 | P99 | Mean |
|-----------|------|-----------|-----|-----|-----|-----|------|
| **areg-sdk Linux** | bc0 | 140 B | **7.2** | **7.7** | 8.1 | 9.6 | **7.8** |
| **areg-sdk Linux** | bc64 | 204 B | **7.3** | **7.6** | 7.8 | 9.0 | **7.6** |
| **areg-sdk Linux** | bc128 | 268 B | **7.4** | **7.7** | 8.0 | 8.9 | **7.7** |
| **areg-sdk Linux** | bc512 | 652 B | **7.7** | 8.0 | 8.9 | 11.1 | 8.3 |

> No competitor data below 1 KB exists in the reference benchmark.
> The comparison at ~1 KB follows in §4.2: areg bc1024 Min is 7.7 μs against NanoMsg's 18.0 μs,
> with full service dispatch and an additional TCP broker hop included.

---

### 4.2 ~1 KB – areg bc1024 (1164 B) vs paper 1 KB (1000 B)

| Framework          | Transport  | Size   | Min      | Avg/Mean        | P90/P95        | P99      | Conditions                         |
|--------------------|------------|--------|----------|-----------------|----------------|----------|------------------------------------|
| **areg-sdk Linux** | TCP bc1024 | 1164 B | **7.7** | **8.3** (Mean) | **9.1** (P95) | **9.7** | Perf. mode, T=0, TTY, not pinned, 2-hop, full stack |
| NanoMsg            | TCP direct | 1000 B | 18.0     | 21.9 (Avg)      | 22.3 (P90)     | 24.8     | Xeon, T=1000μs, isolated, raw      |
| ZMQ                | TCP direct | 1000 B | 22.0     | 27.5 (Avg)      | 28.5 (P90)     | 31.6     | same                               |
| NNG                | TCP direct | 1000 B | 24.3     | 34.9 (Avg)      | 39.7 (P90)     | 48.4     | same                               |

**areg-sdk wins every metric**: Min (−10.3 μs), Mean vs Avg (−13.6 μs), P95 vs P90 (−13.2 μs),
P99 (−15.1 μs).
> bc1024 Min across the 10 runs: 7.53–7.93 μs (0.40 μs total).

---

### 4.3 ~4 KB – areg bc4096 (4236 B) vs paper 4 KB (4000 B)

| Framework | Transport | Size | Min | Avg/Mean | P90/P95 | P99 | Conditions |
|-----------|-----------|------|-----|----------|---------|-----|-----------|
| **areg-sdk Linux** | TCP bc4096 | 4236 B | **8.7** | **9.7** (Mean) | **10.6** (P95) | **13.2** | Perf. mode, T=0, TTY, not pinned, 2-hop, full stack |
| NanoMsg | TCP direct | 4000 B | 19.3 | 24.5 (Avg) | 26.3 (P90) | 28.0 | Xeon, T=1000μs, isolated, raw |
| ZMQ | TCP direct | 4000 B | 23.9 | 29.3 (Avg) | 31.0 (P90) | 34.1 | same |
| NNG | TCP direct | 4000 B | 27.0 | 35.6 (Avg) | 39.8 (P90) | 50.2 | same |

**areg-sdk wins every metric**: Min (−10.6 μs), Mean vs Avg (−14.8 μs), P95 vs P90 (−15.7 μs),
P99 (−14.8 μs).
> bc4096 Min across the 10 runs: 8.56–8.95 μs (0.39 μs total).

---

### 4.4 ~64 KB – areg bc65536 (65676 B) vs paper 64 KB (64000 B)

| Framework | Transport | Size | Min | Avg/Mean | P90/P95 | P99 | Conditions |
|-----------|-----------|------|-----|----------|---------|-----|-----------|
| **areg-sdk Linux** | TCP bc65536 | 65676 B | **32.1** | **33.4** (Mean) | **34.5** (P95) | **36.7** | Perf. mode, T=0, TTY, not pinned, 2-hop, full stack |
| NNG | TCP direct | 64000 B | 39.9 | 49.4 (Avg) | 55.6 (P90) | 65.2 | Xeon, T=1000μs, isolated, raw |
| ZMQ | TCP direct | 64000 B | 43.6 | 52.6 (Avg) | 53.4 (P90) | 59.5 | same |
| NanoMsg | TCP direct | 64000 B | **32.1** | 171.1 | 303.9 | 307.3 | same, Nagle on |

**areg-sdk wins Mean/Avg, P90/P95 and P99.** Its Min equals NanoMsg's (32.1 vs 32.1 μs)
and is below NNG (−7.8 μs) and ZMQ (−11.5 μs).
**NanoMsg and `TCP_NODELAY`:** the benchmark leaves NanoMsg's `NN_TCP_NODELAY` option at its
default, 0, so Nagle's algorithm is on for NanoMsg's TCP connections. ZeroMQ and NNG switch it
off by default. At 64 KB NanoMsg's Avg is 171 μs against a Min of 32.1 μs.

---

### 4.5 OWT Win/Lose Summary

| Size | areg vs best competitor | Min | Mean/Avg | P90/P95 | P99 |
|------|------------------------|-----|----------|---------|-----|
| ~1 KB | vs NanoMsg TCP | ✅ areg −10.3 μs | ✅ areg −13.6 μs | ✅ areg −13.2 μs | ✅ areg −15.1 μs |
| ~4 KB | vs NanoMsg TCP | ✅ areg −10.6 μs | ✅ areg −14.8 μs | ✅ areg −15.7 μs | ✅ areg −14.8 μs |
| ~64 KB | vs NNG/ZMQ/NanoMsg | 🟰 tie 0.0 μs (vs NanoMsg) | ✅ areg −16.0 μs (vs NNG) | ✅ areg −18.9 μs (vs ZMQ) | ✅ areg −22.8 μs (vs ZMQ) |

**Pattern:** areg-sdk wins every metric at 1 KB and 4 KB, and Mean/Avg, P90/P95 and P99 at
64 KB, where its Min ties NanoMsg's. The measurement conditions of both sides are listed
in [§2.4](#24-methodology-differences).

---

## 5. RTT Latency (pp modes) – areg-sdk Only (paper does not measure RTT)

Full round-trip: Consumer → mtrouter → Provider → mtrouter → Consumer (4 TCP hops).
Both sides fully processed: serialize, dispatch, method call, response.

### Linux (Ubuntu 26.04, `Performance` power mode, i7-13700H, DDR5-5200, bare TTY, cores not pinned)

| Mode | Total size | Min | P50 | P95 | P99 | Mean |
|------|-----------|-----|-----|-----|-----|------|
| pp0 | 140+148 B | **14.4 μs** | 15.0 μs | 15.7 μs | 17.8 μs | 15.2 μs |
| pp64 | 204+212 B | **14.4 μs** | **15.0 μs** | 15.9 μs | 18.3 μs | 15.2 μs |
| pp128 | 268+276 B | 15.4 μs | 16.0 μs | 17.3 μs | 18.4 μs | 16.4 μs |
| pp512 | 652+660 B | 15.7 μs | 17.2 μs | 20.8 μs | 25.9 μs | 17.5 μs |
| pp1024 | 1164+1172 B | **15.9 μs** | 16.7 μs | 18.2 μs | 21.5 μs | 17.2 μs |
| pp4096 | 4236+4244 B | 17.8 μs | 18.9 μs | 20.9 μs | 22.7 μs | 19.4 μs |

> Measured in December 2026, bare TTY, cores not pinned; each value is the median of 10 runs –
> see [08b §2.1](./08b-areg-sdk-performance-benchmarks.md#21-measurement-environment).
> From `bc1024`/`pp1024` upward the provider uses pre-allocated buffers, eliminating
> heap allocation from the hot path.
>
> pp1024 RTT Min (15.9 μs) = full 4-hop round-trip at ~1 KB.
> NanoMsg OWT at 1 KB = 18.0 μs. 2 × NanoMsg OWT = 36 μs.
> **areg full 4-hop brokered RTT (15.9 μs) < 2 × NanoMsg direct OWT (36 μs)**, and below even
> one NanoMsg direct OWT.

---

## 6. IPC Reference (Hitachi CSV – Unix socket, same machine)

Provided for context. areg-sdk does not use IPC/Unix socket transport.

| Framework | Min | Avg | P90/P95 | P99 | Source |
|-----------|-----|-----|-----|-----|--------|
| **areg-sdk Linux TCP, bc1024 (1164 B)** | **7.7** | **8.3** | **9.1** | **9.7** | ✅ Measured, bare TTY, cores not pinned |
| NanoMsg IPC, 1000 B | 13.0 | 16.2 | 16.5 | 17.9 | ✅ Hitachi CSV, T=1000 μs, Xeon |
| ZMQ IPC, 1000 B | 20.4 | 25.8 | 26.4 | 28.4 | ✅ Hitachi CSV |
| NNG IPC, 1000 B | 20.0 | 28.4 | 32.9 | 43.3 | ✅ Hitachi CSV |

**areg-sdk TCP is below NanoMsg IPC, ZMQ IPC, and NNG IPC on every metric – Min, Mean/Avg,
P90/P95, and P99** – with TCP against a Unix domain socket, 2 hops through a broker against a
direct connection, and full dispatch against raw bytes; one message in flight on both sides.

---

## 7. No Pause Between Messages (T=0)

At T=0 the competitors' publisher sends the next message without waiting 1 ms. The Hitachi CSV
records 16 500–18 000 messages per second at 1 KB, about one message every 55–60 μs.
areg-sdk sends the next message when the previous one arrives, so one message is in flight.

| Framework | 1 KB T=0 Avg | 1 KB T=0 P99 | Received |
|-----------|-------------|-------------|----------|
| **areg-sdk Linux** | **8.3 μs** | **9.7 μs** | all ¹ |
| ZMQ TCP | 25.3 μs | 30.3 μs | 5 000 of 5 000 |
| NNG TCP | 42.8 μs | 542.8 μs | 4 993.75 of 5 000 (mean of 4 runs) |
| NanoMsg TCP, Nagle on | 452.8 μs | 867.1 μs | 5 000 of 5 000 |

¹ Each run collects exactly 5 000 samples, and the next message leaves only after the previous
one has arrived; all 10 runs completed.

areg-sdk is below ZMQ on both Mean (8.3 vs 25.3 μs) and P99 (9.7 vs 30.3 μs). NanoMsg runs with
`NN_TCP_NODELAY` at its default, 0: its Min is 21.0 μs and its Avg 452.8 μs.

---

## 8. Payload Sensitivity

areg-sdk latency is nearly flat from 140 B to 4 KB. Framework overhead dominates.

| areg mode | Total size | Min | Mean | Delta Min from bc64 |
|-----------|-----------|-----|------|---------------------|
| bc64 | 204 B | 7.3 μs | 7.6 μs | baseline |
| bc128 | 268 B | 7.4 μs | 7.7 μs | +0.1 μs (+1%) |
| bc512 | 652 B | 7.7 μs | 8.3 μs | +0.4 μs (+5%) |
| bc1024 | 1164 B | 7.7 μs | 8.3 μs | +0.4 μs (+5%) |
| bc4096 | 4236 B | 8.7 μs | 9.7 μs | +1.4 μs (+19%) |
| bc65536 | 65676 B | 32.1 μs | 33.4 μs | +24.8 μs (+340%) |

From 204 B to 4236 B (20× size increase): Min increases 1.4 μs.
Jump at 65 KB is due to TCP segmentation (~45 segments per message).

NanoMsg comparison (T=1000 μs): 1 KB → 4 KB: +1.3 μs (+7%). areg: +1.0 μs (+13%) over the same range.

---

## 9. Throughput

### areg-sdk OWT throughput (bc mode Msg/s column, from output table)

| Mode | Total size | Msg/s (Linux) |
|------|-----------|--------------|
| bc1024 (~1 KB) | 1164 B | ~62.7K |
| bc4096 (~4 KB) | 4236 B | ~56.8K |
| bc65536 (~64 KB) | 65676 B | ~24.1K |

> The `bc` mode used for latency testing is closed-loop and reactive: for 
> every broadcast received, the consumer pushes a `request_message_next()` 
> call before the provider pushes the next message.
> One round trip per measured message is the same as RTT = 2 × OWT).
> It measures one message in flight, not sustained throughput. 
> The Msg/s column above is a byproduct of the latency test, not a
> stress test: the median `msg_s` of the 10 runs per mode in the raw CSV.
> The paper's message rates are not listed here: they are set by its publisher's send interval
> and poll timeout, not by the libraries, and do not measure the same thing.
>
> **The actual throughput ceiling is measured separately**, in the dedicated `23_pubdatarate`
> benchmark with parallel channels, on the same Linux hardware and in the same configuration
> (bare TTY, cores not pinned): **5.88 GB/s** and **3.76M msg/s** sustained, single seconds up to
> **8.31 GB/s** and **4.99M msg/s** – see
> [areg-sdk Performance Benchmarks §8.1](./08b-areg-sdk-performance-benchmarks.md#81-linux--ubuntu-2604-lts-performance-mode-i7-13700h-32-gb-ddr5-5200-bare-tty).

---

## 10. Platform Analysis – areg-sdk Across Three Platforms

Tested on same hardware (i7-13700H, DDR5-5200) for Windows and Linux.
Raw data: [Linux](./areg-latency-benchmark-linux-20261207.csv), [Windows](./areg-latency-benchmark-win-20261207.csv).
macOS on MacBook Pro M3 Pro, LPDDR5.

### 10.1 OWT Latency by Platform (bc64, 204 B)

| Platform | OS | Min | P50 | P95 | P99 | Mean | Notes |
|----------|----|-----|-----|-----|-----|------|-------|
| **Linux Ubuntu** | `Performance` mode, bare TTY, cores not pinned, December 2026 | **7.3** | **7.6** | **7.8** | **9.0** | **7.6** | Median of 10 runs |
| **macOS M3 Pro** | Native LPDDR5 | 21.6 | 31.4 | 37.8 | 40.6 | 31.6 | Excellent consistency |
| **Windows 11** | Native SSD, default settings, December 2026 | 25.2 | 27.1 | 29.9 | 35.6 | 27.7 | Stable |

### 10.2 RTT Latency by Platform (pp64, 204+212 B)

| Platform | Min | P50 | P95 | P99 | Mean |
|----------|-----|-----|-----|-----|------|
| **Linux** (`Performance` mode, bare TTY, cores not pinned, December 2026) | **14.4 μs** | **15.0 μs** | **15.9 μs** | **18.3 μs** | **15.2 μs** |
| **macOS M3 Pro** | 46.0 μs | 62.5 μs | 74.6 μs | 78.3 μs | 62.9 μs |
| **Windows 11** (December 2026) | 52.4 μs | 54.3 μs | 56.7 μs | 69.1 μs | 55.0 μs |

### 10.3 Throughput by Platform

| Platform | Msg/s peak | Msg/s sustained | Data rate peak | Data rate sustained |
|----------|------------|----------------|----------------|--------------------|
| **macOS M3 Pro** | – | ~2.5M | – | **~7.0–7.3 GB/s** |
| **Linux Ubuntu 26.04** ¹ | **~5.0M** | **~3.8M** | **~8.3 GB/s** | ~5.9 GB/s |
| **Windows 11** ² | ~3.7M | ~2.4M | ~3.2 GB/s | ~2.4 GB/s |

Decimal units, 1 GB = 10⁹ bytes. macOS figures were read in 2²⁰-byte megabytes and are converted (× 1.048576).
¹ Measured in December 2026 at the consumer, bare TTY, cores not pinned: 5.88 GB/s stable for 240 s and 3.76M msg/s stable for 180 s;
peak = best one-second reading. Raw CSV: [data rate](./areg-datarate-benchmark-linux-20261207.csv), [message rate](./areg-msgrate-benchmark-linux-20261207.csv).
² Measured in December 2026 at the consumer with default settings: 2.39 GB/s stable for 180 s and 2.44M msg/s stable for 240 s;
peak = best one-second reading. Raw CSV: [data rate](./areg-datarate-benchmark-win-20261207.csv), [message rate](./areg-msgrate-benchmark-win-20261207.csv).

### 10.4 Platform Profiles

**Linux (Ubuntu 26.04, `Performance` power mode, bare TTY, cores not pinned):**
- Strongest latency: Min 7.3 μs, P50 7.6 μs – fastest single-message delivery
- P99 (9.0 μs) the lowest of all three platforms, well below macOS (40.6 μs)
- Highest message rate of all three platforms: 3.76M msg/s sustained, 4.99M msg/s peak
- Highest peak data rate of all three platforms: 8.31 GB/s; 5.88 GB/s sustained
- Best for: latency-critical applications, maximum responsiveness, high message rates

**macOS M3 Pro (LPDDR5, native):**
- Higher typical latency (P50 ~31 μs) due to macOS TCP stack overhead
- Exceptional P99 consistency: bc65536 P99 spread = 0.8 μs across 8 runs
- Highest *sustained* data rate: 7.0–7.3 GB/s vs 5.88 GB/s on Linux
- Best for: real-time systems requiring guaranteed latency bounds; high-throughput pipelines

**Windows 11 (native SSD, default settings, no network tuning):**
- Highest Min latency (25.2 μs OWT, 52.4 μs RTT); P50 27.1 μs OWT, 54.3 μs RTT
- Stable and predictable – no bimodal distribution
- Lowest *sustained* data rate (2.4 GB/s stable) vs 5.9–7.3 GB/s on Linux/macOS; peak reaches 3.2 GB/s
- Message rate 2.4M msg/s sustained, single seconds up to 3.7M msg/s
- Best for: Windows-native production deployments; development and testing

### 10.5 Platform Comparison vs Competitors

areg-sdk bc1024 (1164 B) against the competitors at 1000 B. Each cell is the areg-sdk value
minus the competitor's: negative means lower latency for areg-sdk.

| Comparison | Linux (Min 7.7, Mean 8.3) | macOS M3 (Min 23.0, Mean 33.2) | Windows (Min 25.8, Mean 28.3) |
|------------|-------|----------|---------|
| vs NanoMsg TCP Min (18.0 μs) | **−10.3 μs** | +5.0 μs | +7.8 μs |
| vs NanoMsg TCP Avg (21.9 μs) | **−13.6 μs** | +11.3 μs | +6.4 μs |
| vs ZMQ TCP Avg (27.5 μs) | **−19.2 μs** | +5.7 μs | +0.8 μs |
| vs NNG TCP Avg (34.9 μs) | **−26.6 μs** | **−1.7 μs** | **−6.6 μs** |

Linux areg-sdk (bare TTY, cores not pinned) is below all three competitors on Min and Mean.
macOS M3 areg-sdk is below NNG and above NanoMsg and ZMQ.
Windows areg-sdk is below NNG, 0.8 μs above ZMQ and above NanoMsg.

---

## 11. Defensible Claims

The following claims are directly supported by measured data:

> *"areg-sdk on Linux TCP achieves Min 7.7 μs and Mean 8.3 μs one-way for ~1 KB
> messages (1164 B) – lower than ZMQ (27.5 μs Avg), NanoMsg (21.9 μs Avg) on TCP, and
> NanoMsg's Unix-domain-socket IPC (16.2 μs Avg) – routing through a centralized broker,
> with full service dispatch, over TCP, one message in flight, cores not pinned.
> Competitor numbers: Hitachi Energy Research, arXiv:2508.07934v1
> (August 2025), 1000 B, TCP T=1000 μs, Xeon w3-2435, isolated cores."*

> *"Full 4-hop brokered RTT at ~1 KB (15.9 μs Min, Linux, bare TTY, cores not pinned) is
> lower than 2× NanoMsg direct one-way at 1 KB (36 μs). The complete areg-sdk service
> framework adds less overhead than a second raw TCP hop."*

> *"With no pause between messages (T=0, 1 KB): areg-sdk Mean 8.3 μs, P99 9.7 μs;
> ZMQ 25.3 / 30.3 μs; NNG 42.8 / 542.8 μs with 6.25 of 5 000 messages lost on average;
> NanoMsg, with Nagle on, 452.8 / 867.1 μs. (Source: Hitachi CSV, T=0 data.)"*

---

## Sources

| Data | Source |
|------|--------|
| Competitor latency / IPC data | arXiv:2508.07934v1, CSV: github.com/hitachienergy/messaging-libraries-benchmark |
| Competitor architecture | utils.c, source: github.com/hitachienergy/messaging-libraries-benchmark |
| areg-sdk Linux latency | Measured December 2026, i7-13700H, 32 GB DDR5-5200, Ubuntu 26.04, `Performance` power mode, bare TTY, cores not pinned, all modes in one session without restarting the processes, median of 10 runs – [raw CSV](./areg-latency-benchmark-linux-20261207.csv) |
| areg-sdk Linux data rate | Measured December 2026, same machine and configuration, `23_pubdatarate` ~3 MB blocks, `-c=49` to `-c=70` – [raw CSV](./areg-datarate-benchmark-linux-20261207.csv) |
| areg-sdk Linux message rate | Measured December 2026, same machine and configuration, `23_pubdatarate` 428-byte blocks, `-w=128 -h=128 -l=1` – [raw CSV](./areg-msgrate-benchmark-linux-20261207.csv) |
| areg-sdk Windows latency | Measured December 2026, i7-13700H, 32 GB DDR5-5200, Windows 11 SSD, default settings – [raw CSV](./areg-latency-benchmark-win-20261207.csv) |
| areg-sdk Windows data rate | Measured December 2026, same machine, `23_pubdatarate` ~3 MB blocks, `-c=19` to `-c=28` – [raw CSV](./areg-datarate-benchmark-win-20261207.csv) |
| areg-sdk Windows message rate | Measured December 2026, same machine, `23_pubdatarate` 428-byte blocks, `-w=128 -h=128 -l=1` – [raw CSV](./areg-msgrate-benchmark-win-20261207.csv) |
| areg-sdk macOS latency | Measured June 2026, MacBook Pro M3 Pro, 32 GB LPDDR5 |
| areg-sdk queuing model | Example 30 source code analysis (closed-loop, reactive push confirmed) |

*All latency values: same-machine TCP loopback only. Build: Release, AREG_LOGGING=OFF.*
