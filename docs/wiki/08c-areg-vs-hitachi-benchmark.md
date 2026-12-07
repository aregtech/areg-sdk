# areg-sdk vs ZMQ / NanoMsg / NNG
## TCP Loopback Latency – Direct Benchmark Comparison
### Reference: Hitachi Energy Research, arXiv:2508.07934v1 (August 2025)

---

## 1. Scope and Purpose

This document compares areg-sdk OWT (one-way) and RTT (round-trip) latency
against ZeroMQ, NanoMsg, and NNG as measured in a peer-reviewed benchmark
published by Hitachi Energy Research (arXiv:2508.07934v1, August 2025).
Raw data source: https://github.com/hitachienergy/messaging-libraries-benchmark/blob/main/results/results.csv

All measurements are same-machine TCP loopback only.
No cross-machine or real-network numbers appear anywhere in this document.

---

## 2. Measurement Methodology

### 2.1 Competitors (Hitachi Energy paper)

| Parameter | Value |
|-----------|-------|
| Hardware | Intel Xeon w3-2435, 8 cores, 3.1 GHz base / 4.2 GHz boost, 64 GB RAM |
| OS | Linux, native SSD install |
| Core isolation | Yes – publisher and subscriber pinned to dedicated isolated cores |
| Transport | TCP loopback (127.0.0.1), direct 1-hop connection |
| Send rate | T=1000 μs – 1 message per millisecond (low load) |
| Latency type | One-way: publisher embeds timestamp (CLOCK_REALTIME); subscriber records delta |
| Sample count | 5000 messages, 4 repetitions |
| Metrics | Min / Avg / P90 / P99 (nanosecond precision in CSV) |
| Framework scope | Raw transport layer only – no service dispatch, no method call, no routing |

### 2.2 areg-sdk

| Parameter | Value |
|-----------|-------|
| Hardware | Lenovo ThinkBook 16 G6, i7-13700H mobile (14C/20T, ~4.8 GHz P-core boost measured, 5.0 GHz rated), 32 GB DDR5-5200 |
| OS tested | Ubuntu 26.04 LTS (`Performance` power mode) / Windows 11 (native SSD) / macOS M3 Pro (native) |
| Core isolation | Pinned via `taskset` (not kernel-isolated) |
| Terminal | Bare TTY, no desktop session (primary dataset, this document); `gnome-terminal` desktop session (secondary dataset, ~0.9–1.4 μs higher) – see [08b §2.1](./08b-areg-sdk-performance-benchmarks.md#21-measurement-environment-terminal-restart-protocol-and-absolute-floor) |
| Transport | TCP loopback (127.0.0.1), through centralized mtrouter broker (2 hops) |
| Send mode | Closed-loop sequential pipeline – 1 message in flight at all times |
| Artificial spacing | None – next message fires immediately on receipt; component thread idle during transit |
| Queue depth | Pinned to 1 by construction (confirmed by source code analysis) |
| Latency type | One-way (bc): provider embeds timestamp; consumer records delta. Same-machine clock. |
| Sample count | 5000 per run (bc) / 5000–10000 per run (pp), warmup=1000. Primary (TTY) dataset: 10 cycles per mode, full process restart before each mode switch. Secondary (`gnome-terminal`) dataset: 8 runs, no restart. |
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
publisher:  memcpy → write(fd, buf, N)   ← timestamp here (Hitachi paper)
subscriber: read(fd, buf, N)             ← timestamp here
            (no field parsing, no type reconstruction, no dispatch)
```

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
**Competitor numbers include only raw TCP socket transfer.**

### 2.4 Methodology Differences – Every Factor Favors Competitors

| Factor | Competitors | areg-sdk | Impact on areg |
|--------|-------------|---------|----------------|
| CPU boost clock | 4.2 GHz | ~4.8 GHz measured (5.0 GHz rated) | areg slight advantage |
| Core isolation | Yes (kernel isolcpus) | Pinned via `taskset` (not kernel-isolated) | reduced but not eliminated scheduling exposure |
| Power / OS state | Native SSD | Native SSD; `Performance` power mode (Linux) | comparable |
| Send rate | T=1000 μs (1 msg/ms) | Natural rate (~5–50K msg/s) | Higher scheduling exposure |
| TCP hops | 1 direct | 2 via broker | +1 TCP round-trip |
| Overhead | None | Full stack | +10–20 μs vs raw transport |

**Most conditions still favor the competitor (send rate, hops, framework overhead, true kernel
isolation vs `taskset` pinning). areg-sdk results are produced under harder conditions on every
dimension except CPU clock.**

### 2.5 Column Mapping

| Paper metric | areg-sdk metric | Notes |
|---|---|---|
| Min | Min | Direct equivalent – best-case single message |
| Avg | Mean | Paper: low load; areg: continuous load |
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
areg-sdk: Ubuntu 26.04 LTS, `Performance` power mode, i7-13700H, cores pinned via `taskset`
(not kernel-isolated), bare TTY (primary dataset), T=0 continuous, warmed (w=1000).
All values in **μs**. **Bold** = wins against nearest competitor at similar message size.
Tables are sorted best-to-worst by Min (or Avg where Min is skewed by a transport anomaly).

### 4.1 Sub-1 KB – areg only (paper minimum is 1 KB)

| Framework | Mode | Total size | Min | P50 | P95 | P99 | Mean |
|-----------|------|-----------|-----|-----|-----|-----|------|
| **areg-sdk Linux** | bc0 | 140 B | **9.4** | **9.7** | 9.8 | 10.8 | **9.7** |
| **areg-sdk Linux** | bc64 | 204 B | **9.6** | **9.9** | 10.1 | 11.0 | **9.9** |
| **areg-sdk Linux** | bc128 | 268 B | **9.6** | **9.9** | 10.1 | 11.0 | **9.9** |
| **areg-sdk Linux** | bc512 | 652 B | **10.1** | 10.4 | 11.1 | 11.6 | 10.5 |

> No competitor data below 1 KB exists in the reference benchmark.
> areg bc0 Min (9.4 μs) is already faster than NanoMsg at 1 KB (18.0 μs),
> with full service dispatch and an additional TCP broker hop included.

---

### 4.2 ~1 KB – areg bc1024 (1164 B) vs paper 1 KB (1000 B)

| Framework          | Transport  | Size   | Min      | Avg/Mean        | P90/P95        | P99      | Conditions                         |
|--------------------|------------|--------|----------|-----------------|----------------|----------|------------------------------------|
| **areg-sdk Linux** | TCP bc1024 | 1164 B | **10.0** | **10.5** (Mean) | **11.4** (P95) | **11.6** | Perf. mode, T=0, TTY, pinned, 2-hop, full stack |
| NanoMsg            | TCP direct | 1000 B | 18.0     | 21.9 (Avg)      | 22.3 (P90)     | 24.8     | Xeon, T=1000μs, isolated, raw      |
| ZMQ                | TCP direct | 1000 B | 22.0     | 27.5 (Avg)      | 28.5 (P90)     | 31.6     | same                               |
| NNG                | TCP direct | 1000 B | 24.3     | 34.9 (Avg)      | 39.7 (P90)     | 48.4     | same                               |

**areg-sdk wins every metric**: Min (−8.0 μs), Mean vs Avg (−11.4 μs), P95 vs P90 (−10.9 μs),
P99 (−13.2 μs). No caveat remains at this size – the earlier tail-latency trade-off is gone
with the TTY dataset (§2.2).
> bc1024 Min spread across 10 cycles: 9.84–10.20 μs (0.36 μs total).

---

### 4.3 ~4 KB – areg bc4096 (4236 B) vs paper 4 KB (4000 B)

| Framework | Transport | Size | Min | Avg/Mean | P90/P95 | P99 | Conditions |
|-----------|-----------|------|-----|----------|---------|-----|-----------|
| **areg-sdk Linux** | TCP bc4096 | 4236 B | **10.6** | **11.2** (Mean) | **12.3** (P95) | **13.0** | Perf. mode, T=0, TTY, pinned, 2-hop, full stack |
| NanoMsg | TCP direct | 4000 B | 19.3 | 24.5 (Avg) | 26.3 (P90) | 28.0 | Xeon, T=1000μs, isolated, raw |
| ZMQ | TCP direct | 4000 B | 23.9 | 29.3 (Avg) | 31.0 (P90) | 34.1 | same |
| NNG | TCP direct | 4000 B | 27.0 | 35.6 (Avg) | 39.8 (P90) | 50.2 | same |

**areg-sdk wins every metric**: Min (−8.7 μs), Mean vs Avg (−13.3 μs), P95 vs P90 (−14.0 μs),
P99 (−15.0 μs). The tail-latency trade-off at 4 KB reported in earlier rounds no longer
holds with the TTY dataset (§2.2).
> bc4096 Min spread across 10 cycles: 10.54–10.80 μs (0.26 μs total).

---

### 4.4 ~64 KB – areg bc65536 (65676 B) vs paper 64 KB (64000 B)

| Framework | Transport | Size | Min | Avg/Mean | P90/P95 | P99 | Conditions |
|-----------|-----------|------|-----|----------|---------|-----|-----------|
| **areg-sdk Linux** | TCP bc65536 | 65676 B | **26.0** | **26.9** (Mean) | **28.2** (P95) | **31.0** | Perf. mode, T=0, TTY, pinned, 2-hop, full stack |
| NNG | TCP direct | 64000 B | 39.9 | 49.4 (Avg) | 55.6 (P90) | 65.2 | Xeon, T=1000μs, isolated, raw |
| ZMQ | TCP direct | 64000 B | 43.6 | 52.6 (Avg) | 53.4 (P90) | 59.5 | same |
| NanoMsg | TCP direct | 64000 B | 32.1 | 171.1 ⚠️ | 303.9 ⚠️ | 307.3 ⚠️ | Nagle failure |

**areg-sdk wins outright at every metric**, including Min vs NanoMsg's clean pre-Nagle reading
(26.0 vs 32.1, −6.1 μs).
**NanoMsg at 64 KB:** Nagle algorithm failure – Avg=171 μs vs Min=32.1 μs (5.3× degradation).
areg-sdk Mean (26.9 μs) is 6.4× better than NanoMsg average at this size.

---

### 4.5 OWT Win/Lose Summary

| Size | areg vs best competitor | Min | Mean/Avg | P90/P95 | P99 |
|------|------------------------|-----|----------|---------|-----|
| ~1 KB | vs NanoMsg TCP | ✅ areg −8.0 μs | ✅ areg −11.4 μs | ✅ areg −10.9 μs | ✅ areg −13.2 μs |
| ~4 KB | vs NanoMsg TCP | ✅ areg −8.7 μs | ✅ areg −13.3 μs | ✅ areg −14.0 μs | ✅ areg −15.0 μs |
| ~64 KB | vs NNG/ZMQ/NanoMsg | ✅ areg −6.1 μs (vs NanoMsg) | ✅ areg −22.5 μs (vs NNG) | ✅ areg −25.2 μs (vs ZMQ) | ✅ areg −28.5 μs (vs ZMQ) |

**Pattern:** with the TTY dataset (§2.2), areg-sdk now wins every metric – Min, Mean/Avg,
P90/P95, and P99 – at every size tested, with no remaining tail-latency caveat. This holds
under conditions still harder than the competitors': max send rate vs T=1000 μs, 2-hop
broker vs direct, full dispatch vs raw, mobile CPU vs Xeon workstation, pinned-but-not-
isolated cores vs isolated cores. The earlier `gnome-terminal` dataset still trails NanoMsg's
P99 at 1 KB and 4 KB – see [08b §2.1](./08b-areg-sdk-performance-benchmarks.md#21-measurement-environment-terminal-restart-protocol-and-absolute-floor)
for why the two datasets differ.

---

## 5. RTT Latency (pp modes) – areg-sdk Only (paper does not measure RTT)

Full round-trip: Consumer → mtrouter → Provider → mtrouter → Consumer (4 TCP hops).
Both sides fully processed: serialize, dispatch, method call, response.

### Linux (Ubuntu 26.04, `Performance` power mode, i7-13700H, DDR5-5200, bare TTY, pinned cores)

| Mode | Total size | Min | P50 | P95 | P99 | Mean |
|------|-----------|-----|-----|-----|-----|------|
| pp0 | 140+148 B | **18.7 μs** | 19.2 μs | 19.6 μs | 20.6 μs | 19.3 μs |
| pp64 | 204+212 B | **19.1 μs** | **19.5 μs** | 20.1 μs | 20.9 μs | 19.6 μs |
| pp128 | 268+276 B | **19.2 μs** | 19.6 μs | 20.5 μs | 21.1 μs | 19.7 μs |
| pp512 | 652+660 B | 20.2 μs | 20.6 μs | 21.8 μs | 22.3 μs | 20.8 μs |
| pp1024 | 1164+1172 B | **19.8 μs** | 20.6 μs | 21.8 μs | 22.5 μs | 20.8 μs |
| pp4096 | 4236+4244 B | 21.3 μs | 22.2 μs | 24.0 μs | 24.6 μs | 22.5 μs |

> pp0 RTT Min (18.7 μs) and pp64 RTT Min (19.1 μs) are the confirmed average-of-10-cycles
> floor for this hardware, bare TTY, cores pinned via `taskset` – see
> [08b §2.1](./08b-areg-sdk-performance-benchmarks.md#21-measurement-environment-terminal-restart-protocol-and-absolute-floor).
> The single lowest RTT sample observed across all cycles is **18.34 μs** (`pp0`).
> From `bc1024`/`pp1024` upward the provider uses pre-allocated buffers, eliminating
> heap allocation from the hot path.
>
> pp1024 RTT Min (19.8 μs) = full 4-hop round-trip at ~1 KB.
> NanoMsg OWT at 1 KB = 18.0 μs. 2 × NanoMsg OWT = 36 μs.
> **areg full 4-hop brokered RTT (19.8 μs) < 2 × NanoMsg direct OWT (36 μs).**

---

## 6. IPC Reference (Hitachi CSV – Unix socket, same machine)

Provided for context. areg-sdk does not use IPC/Unix socket transport.

| Framework | Min | Avg | P90/P95 | P99 | Source |
|-----------|-----|-----|-----|-----|--------|
| **areg-sdk Linux TCP** | **9.6** | **9.9** | **10.1** | **11.0** | ✅ Measured, TTY, pinned cores |
| NanoMsg IPC | 13.0 | 16.2 | 16.5 | 17.9 | ✅ Hitachi CSV, T=1000 μs, Xeon |
| ZMQ IPC | 20.4 | 25.8 | 26.4 | 28.4 | ✅ Hitachi CSV |
| NNG IPC | 20.0 | 28.4 | 32.9 | 43.3 | ✅ Hitachi CSV |

**areg-sdk TCP now beats NanoMsg IPC, ZMQ IPC, and NNG IPC on every metric – Min, Mean/Avg,
P90/P95, and P99** – despite TCP vs Unix domain socket, 2-hop broker vs direct, full dispatch
vs raw transport, and max send rate vs low load (T=1000 μs). No caveat remains against IPC/UDS
transports at this size, including on tail latency.

---

## 7. Reliability at Maximum Send Rate (T=0)

At T=0 (maximum send rate, matching areg-sdk test conditions), competitor data from
Hitachi CSV shows severe reliability problems:

| Framework | 1 KB T=0 Avg | 1 KB T=0 P99 | Status |
|-----------|-------------|-------------|--------|
| **areg-sdk Linux** | **10.5 μs** | **11.6 μs** | **✅ Stable** |
| ZMQ TCP | 25.3 μs | 30.3 μs | ✅ Stable |
| NNG TCP | 42.8 μs | 542.8 μs | ❌ P99 broken |
| NanoMsg TCP | 452.8 μs | 867.1 μs | ❌ Nagle broken |

At the same send rate: areg-sdk is both the fastest and the most reliable framework of the four.
NanoMsg loses TCP_NODELAY effectiveness at high rates – Avg becomes 452 μs despite Min=21 μs.
areg-sdk now beats ZMQ on both Mean (10.5 vs 25.3 μs) and P99 (11.6 vs 30.3 μs) – no caveat
remains at maximum load.

---

## 8. Payload Sensitivity

areg-sdk latency is nearly flat from 140 B to 4 KB. Framework overhead dominates.

| areg mode | Total size | Min | Mean | Delta Min from bc64 |
|-----------|-----------|-----|------|---------------------|
| bc64 | 204 B | 9.6 μs | 9.9 μs | baseline |
| bc128 | 268 B | 9.6 μs | 9.9 μs | +0.0 μs |
| bc512 | 652 B | 10.1 μs | 10.5 μs | +0.5 μs (+5%) |
| bc1024 | 1164 B | 10.0 μs | 10.5 μs | +0.4 μs (+4%) |
| bc4096 | 4236 B | 10.6 μs | 11.2 μs | +1.0 μs (+10%) |
| bc65536 | 65676 B | 26.0 μs | 26.9 μs | +16.4 μs (+171%) |

From 204 B to 4236 B (20× size increase): Min increases only 1.0 μs.
Jump at 65 KB is due to TCP segmentation (~45 segments per message).
Same shape as the earlier `gnome-terminal` dataset – only the absolute floor shifted (§2.2).

NanoMsg comparison (T=1000 μs): 1 KB → 4 KB: +1.3 μs (+7%). areg: +0.6 μs (+6%) over the same range.

---

## 9. Throughput Comparison

### areg-sdk OWT throughput (bc mode Msg/s column, from output table)

| Mode | Total size | Msg/s (Linux) | Paper ZMQ | Paper NanoMsg | Paper NNG |
|------|-----------|--------------|-----------|--------------|-----------|
| bc1024 (~1 KB) | 1164 B | ~7.4K | 18.0K | 17.7K | 16.5K |
| bc4096 (~4 KB) | 4236 B | ~6.3K | 18.0K | 17.4K | 16.4K |
| bc65536 (~64 KB) | 65676 B | ~5.4K | 16.1K | 14.9K | 14.1K |

> The `bc` mode used for latency testing is closed-loop and reactive: for 
> every broadcast received, the consumer pushes a `request_message_next()` 
> call before the provider pushes the next message.
> One round trip per measured message is the same as RTT = 2 × OWT).
> It measures one message in flight, not sustained throughput. 
> The Msg/s column above is a byproduct of the latency test, not a
> stress test, and at this round's Performance-mode latencies it now sits below the paper's
> reference rates at all three sizes.
>
> **The actual throughput ceiling is measured separately**, in the dedicated `23_pubdatarate`
> benchmark with parallel channels: up to **~8.4 GB/s** and **~2.5M msg/s** on the same Linux
> hardware (Performance power mode, cores **not** pinned) – see
> [areg-sdk Performance Benchmarks](./08b-areg-sdk-performance-benchmarks.md).
> Pinning cores for the latency measurements above (as this document's numbers use) costs
> roughly **3×** on this throughput ceiling – the two are not simultaneously achievable; see
> [08b §2.1](./08b-areg-sdk-performance-benchmarks.md#21-measurement-environment-terminal-restart-protocol-and-absolute-floor).
> Note: paper throughput is also bounded by a polling architecture (10 ms poll timeout) –
> not representative of ZMQ/NNG's maximum throughput potential either.

---

## 10. Platform Analysis – areg-sdk Across Three Platforms

Tested on same hardware (i7-13700H, DDR5-5200) for Windows and Linux.
Raw data: [Linux](./areg-latency-benchmark-20260705.csv), [Windows](./areg-latency-benchmark-win-20261207.csv).
macOS on MacBook Pro M3 Pro, LPDDR5.

### 10.1 OWT Latency by Platform (bc64, 204 B)

| Platform | OS | Min | P50 | P95 | P99 | Mean | Notes |
|----------|----|-----|-----|-----|-----|------|-------|
| **Linux Ubuntu** | `Performance` mode, bare TTY, pinned cores | **9.4–10.1** | **9.7–10.4** | **9.8–11.1** | **10.8–11.6** | **9.7–10.5** | Min and P50 are stable across cycles. |
| **macOS M3 Pro** | Native LPDDR5 | 21.6 | 31.4 | 37.8 | 40.6 | 31.6 | Excellent consistency |
| **Windows 11** | Native SSD, default settings, December 2026 | 25.2 | 27.1 | 29.9 | 35.6 | 27.7 | Stable |

### 10.2 RTT Latency by Platform (pp64, 204+212 B)

| Platform | Min | P50 | P95 | P99 | Mean |
|----------|-----|-----|-----|-----|------|
| **Linux** (`Performance` mode, bare TTY, pinned cores) | **19.1 μs** | **19.5 μs** | **20.1 μs** | **20.9 μs** | **19.6 μs** |
| **macOS M3 Pro** | 46.0 μs | 62.5 μs | 74.6 μs | 78.3 μs | 62.9 μs |
| **Windows 11** (December 2026) | 52.4 μs | 54.3 μs | 56.7 μs | 69.1 μs | 55.0 μs |

### 10.3 Throughput by Platform

| Platform | Msg/s peak | Msg/s sustained | Data rate peak | Data rate sustained |
|----------|------------|----------------|----------------|--------------------|
| **macOS M3 Pro** | – | **~2.5M** | – | **~7.0–7.3 GB/s** |
| **Linux Ubuntu 26.04** | ~2.5M | ~2.0M | **~8.4 GB/s** | ~6.3–6.8 GB/s |
| **Windows 11** ¹ | **~3.7M** | ~2.4M | ~3.2 GB/s | ~2.4 GB/s |

Decimal units, 1 GB = 10⁹ bytes. Linux and macOS figures were read in 2²⁰-byte megabytes and are converted (× 1.048576).
¹ Measured in December 2026 at the consumer with default settings: 2.39 GB/s stable for 180 s and 2.44M msg/s stable for 240 s;
peak = best one-second reading. Raw CSV: [data rate](./areg-datarate-benchmark-win-20261207.csv), [message rate](./areg-msgrate-benchmark-win-20261207.csv).

### 10.4 Platform Profiles

**Linux (Ubuntu 26.04, `Performance` power mode, bare TTY, pinned cores):**
- Strongest latency: Min 9.6 μs, P50 9.9 μs – fastest single-message delivery
- P99 (11.0 μs) now the lowest of all three platforms, well below macOS (40.6 μs)
- Highest peak data rate of all three platforms: ~8.4 GB/s (unpinned; §2.2)
- Best for: latency-critical applications, maximum responsiveness

**macOS M3 Pro (LPDDR5, native):**
- Higher typical latency (P50 ~31 μs) due to macOS TCP stack overhead
- Exceptional P99 consistency: bc65536 P99 spread = 0.8 μs across 8 runs
- Highest confirmed *sustained* message rate: 2.5M msg/s vs 2.0M on Linux
- Best for: real-time systems requiring guaranteed latency bounds; high-throughput pipelines

**Windows 11 (native SSD, default settings, no network tuning):**
- Highest Min latency (25.2 μs OWT, 52.4 μs RTT); P50 27.1 μs OWT, 54.3 μs RTT
- Stable and predictable – no bimodal distribution
- Lowest *sustained* data rate (2.4 GB/s stable) vs 6.3–7.3 GB/s on Linux/macOS; peak reaches 3.2 GB/s
- Message rate 2.4M msg/s sustained, single seconds up to 3.7M msg/s
- Best for: Windows-native production deployments; development and testing

### 10.5 Platform Comparison vs Competitors

| Comparison | Linux | macOS M3 | Windows |
|------------|-------|----------|---------|
| vs NanoMsg TCP Min (18.0 μs) | **wins −8.4 μs** | **loses +3.6 μs** | **loses +7.2 μs** |
| vs NanoMsg TCP Avg (21.9 μs) | **wins −12.0 μs** | **loses +9.7 μs** | **loses +5.8 μs** |
| vs ZMQ TCP Avg (27.5 μs) | **wins −17.6 μs** | **loses +4.1 μs** | **ties +0.2 μs** |
| vs NNG TCP Avg (34.9 μs) | **wins −25.0 μs** | **wins −3.3 μs** | **wins −7.2 μs** |

Linux areg-sdk (bare TTY, pinned cores) beats all three competitors at all metrics, by the
widest margin measured to date.
macOS M3 areg-sdk beats ZMQ and NNG; is close to NanoMsg.
Windows areg-sdk beats NNG, is on par with ZMQ and is slower than NanoMsg.

---

## 11. Defensible Claims

The following claims are directly supported by measured data:

> *"areg-sdk on Linux TCP achieves Min 9.6 μs and Mean 9.9 μs one-way for 204-byte
> messages – faster than ZMQ (27.5 μs Avg), NanoMsg (21.9 μs Avg) on TCP, and even
> NanoMsg's Unix-domain-socket IPC (16.2 μs Avg) – despite routing through a centralized
> broker, full service dispatch, TCP (not UDS), maximum send rate, and cores pinned but
> not kernel-isolated. Competitor numbers: Hitachi Energy Research, arXiv:2508.07934v1
> (August 2025), TCP T=1000 μs, Xeon w3-2435, isolated cores."*

> *"Full 4-hop brokered RTT (19.1 μs Min, Linux, bare TTY, pinned cores) is lower than 2×
> NanoMsg direct one-way (36 μs). The complete areg-sdk service framework adds less overhead
> than a second raw TCP hop."*

> *"At maximum send rate (T=0): areg-sdk is both the fastest and the most stable
> framework among ZMQ, NanoMsg, NNG, and areg-sdk. NanoMsg and NNG show P99 of
> 542–867 μs at 1 KB; areg-sdk P99 remains at 11.6 μs with a Mean of 10.5 μs.
> (Source: Hitachi CSV, T=0 data.)"*

> *"The absolute lowest single-sample latency observed to date is 9.14 μs (OWT) and
> 18.34 μs (RTT), measured from a bare TTY session with cores pinned and processes
> restarted before each mode switch – see 08b §2.1 for full methodology."*

---

## Sources

| Data | Source |
|------|--------|
| Competitor latency / IPC data | arXiv:2508.07934v1, CSV: github.com/hitachienergy/messaging-libraries-benchmark |
| Competitor architecture | utils.c, source: github.com/hitachienergy/messaging-libraries-benchmark |
| areg-sdk Linux latency (primary, this document) | Measured July 2026, i7-13700H, 32 GB DDR5-5200, Ubuntu 26.04, `Performance` power mode, bare TTY, pinned cores via `taskset`, restart before each mode switch – [raw CSV](./areg-latency-benchmark-20260705.csv) |
| areg-sdk Linux latency (secondary, earlier round) | Measured June 2026, same hardware, `gnome-terminal` desktop session, pinned cores, no restart – [raw output](./areg-latency-benchmark-20260629.txt) |
| areg-sdk Windows latency | Measured December 2026, i7-13700H, 32 GB DDR5-5200, Windows 11 SSD, default settings – [raw CSV](./areg-latency-benchmark-win-20261207.csv) |
| areg-sdk Windows data rate | Measured December 2026, same machine, `23_pubdatarate` ~3 MB blocks, `-c=19` to `-c=28` – [raw CSV](./areg-datarate-benchmark-win-20261207.csv) |
| areg-sdk Windows message rate | Measured December 2026, same machine, `23_pubdatarate` 428-byte blocks, `-w=128 -h=128 -l=1` – [raw CSV](./areg-msgrate-benchmark-win-20261207.csv) |
| areg-sdk macOS latency | Measured June 2026, MacBook Pro M3 Pro, 32 GB LPDDR5 |
| areg-sdk queuing model | Example 30 source code analysis (closed-loop, reactive push confirmed) |
| Library maintenance status | arXiv:2508.07934v1, January–April 2025 activity scan |

*All latency values: same-machine TCP loopback only. Build: Release, AREG_LOGGING=OFF.*
