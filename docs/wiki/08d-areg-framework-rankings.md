# areg-sdk – Competitive Position Among All Known Frameworks
## Latency | Message Rate | Data Rate | Use Case Analysis

---

## 1.1 Measurement Scope – What Each Framework Actually Measures

This distinction is critical for interpreting all numbers in this document.

### areg-sdk: full production call path inside measurement window

Timestamps are taken **before serialization** (sender) and **after deserialization + dispatch** (receiver).
Every component of a real production call is inside the measured window:

| Component | Included in areg-sdk latency? | Order |
|-----------|-------------------------------|-------|
| Payload serialization – typed, field-by-field (sender) | ✅ Yes | 1st |
| TCP kernel send | ✅ Yes | 2nd |
| Centralized broker routing (2 hops total) | ✅ Yes | 3rd |
| TCP kernel receive | ✅ Yes | 4th |
| Dispatch: identify service/method, route raw bytes to component thread | ✅ Yes | 5th |
| Payload deserialization on component thread (after dispatch) | ✅ Yes | 6th |
| Method / callback invocation with typed parameters | ✅ Yes | 7th |

For RTT (pp modes): all of the above runs **twice** – once on the provider side
(dispatch → deserialize → serialize) and once on the consumer side
(dispatch → deserialize → call) – within every single RTT sample.

The dispatch-before-deserialize order is not incidental: by design, raw message bytes
are routed to the owning component thread first (enforcing thread affinity), and only
deserialized there – eliminating data races by architecture, not locking.

### Competitors (ZMQ / NanoMsg / NNG): library socket to library socket

Timestamps bracket the library's send and receive calls on its own socket (a ZeroMQ, NanoMsg
or NNG socket, not the OS socket). No serialization, no field parsing, no dispatch.
Payload is a text timestamp followed by filler bytes.

### Practical consequence

areg-sdk's published numbers include every component of a production service call:
typed, field-by-field serialization, not a flat buffer. They represent what a real
production service call costs end-to-end – not a synthetic transport floor.

### 1.2 Measurement Environment

areg-sdk's Linux figures in this document (latency, message rate and data rate) were measured
in December 2026 in one configuration: Ubuntu 26.04 from a bare TTY session, **Performance** power profile, cores not pinned, no network tuning, all
latency modes in one session, without restarting `mtrouter`, provider and consumer. Each latency value is
the median of 10 runs. Full method:
[08b §2.1](./08b-areg-sdk-performance-benchmarks.md#21-measurement-environment) and the
[Benchmark Measurement Rules](./08g-benchmark-measurement-rules.md).

---

## 2. Framework Classification

| Framework | Primary transport | Scope | Broker / router in path | Device-to-device | Language |
|-----------|-----------------|-------|-------------------------|-----------------|----------|
| **areg-sdk** | **TCP** | **⚙️ Full RPC/IPC** | **`mtrouter`** | **✅** | **C++** |
| gRPC | TCP / HTTP2 | ⚙️ Full RPC | – | ✅ | Multi |
| MQTT | TCP | ⚙️ Pub-sub | broker | ✅ | Multi |
| CycloneDDS | UDP / SHM | ⚙️ Full DDS | – | ✅ | C |
| FastDDS ² | UDP / SHM / TCP | ⚙️ Full DDS | – | ✅ | C++ |
| ROS2 | UDP DDS | ⚙️ Full middleware | – | ✅ | Multi |
| ZMQ TCP | TCP | 🏗️ Raw | – | ✅ | C++ |
| NanoMsg TCP | TCP | 🏗️ Raw | – | ✅ | C |
| NNG TCP | TCP | 🏗️ Raw | – | ✅ | C |
| Zenoh P2P | SHM / UDP | 🏗️ Raw pub-sub | – | ✅ | Rust/C |
| Zenoh brokered | UDP | 🏗️ Raw pub-sub | Zenoh router | ✅ | Rust/C |
| Aeron UDP ¹ | UDP | 🏗️ Raw transport | – | ✅ | Java/C++ |
| Aeron IPC | SHM | 🏗️ Raw transport | – | ❌ same machine | Java/C++ |
| Chronicle Queue | SHM / mmap | 🏗️ Persisted queue | – | ❌ same cluster | Java |
| ZMQ IPC | Unix socket | 🏗️ Raw | – | ❌ same machine | C++ |
| NanoMsg IPC | Unix socket | 🏗️ Raw | – | ❌ same machine | C |

Row order: areg-sdk, then the other ⚙️ service frameworks, then 🏗️ raw transports over TCP
(the transport areg-sdk uses), then 🏗️ raw transports over other links, device-to-device first.
The order is not a ranking; the rankings are in §3 to §6.

🏗️ = socket-to-socket (raw transport, no service dispatch)
⚙️ = API-to-API (full service framework: routing, dispatch, method/callback delivery)

> **Note on scope:** ZMQ inproc (thread-to-thread within one process) has been excluded from this
> document entirely – it is not IPC. For consistency, areg-sdk's own in-process delivery mode
> (same-process component-to-component, no socket) is excluded from every comparison in this
> document for the same reason, even though it exists and is faster than the TCP path measured here.
>
> ¹ **Aeron UDP latency is not ranked with confidence.** Four sources disagree by roughly 5×: the
> official aeron.io site states "18 μs on physical hardware" with no transport, percentile, payload,
> or methodology disclosed (a marketing claim, not a benchmark). A detailed community benchmark
> (Sequeira, 2023) reports ~50 μs P50 under default/untuned configuration. A separate community
> Rust-port benchmark (rusteron, GitHub) reports ~9–10 μs average – but that page explicitly states
> "treat all results as stale, rerun before citing," and the same test shows 138–650 ms maximum
> latency outliers. A fourth source, Man Group Engineering (2020), reports ~10 μs round-trip
> for Aeron's reliable-UDP protocol – methodology and payload size not fully specified, but the
> figure is consistent with the rusteron result and corroborates the lower end of the range.
> Aeron UDP could plausibly be faster or slower than areg-sdk depending on tuning and source;
> this document does not assert a position either way.
>
> **Separately, Aeron IPC/SHM has its own wide spread**, now four sources deep: Pirogov (2017,
> ~7.978 μs mean, `EmbeddedPingPong.java`, `BusySpin` idle strategy), Sequeira (2023, ~40 μs IPC
> after an MTU fix), rusteron (GitHub, stale-flagged), and Man Group Engineering (Nov 11, 2020),
> which reports ~0.25 μs round-trip for a 100-byte message via JMH microbenchmark on shared
> memory – nearly two orders of magnitude below Pirogov's figure. The article also describes a
> real production migration to Aeron (early 2019) validated over multiple weeks of independent
> load testing, showing "at least an order of magnitude" improvement at every percentile –
> stronger validation than a standalone microbenchmark, though it still doesn't specify hardware.
>
> **This is not a case of a strong source correcting a weak one.** Pirogov's figure is precise
> and reproducible (named benchmark class, named idle strategy) but lacks production context.
> Man Group's figure has stronger real-world validation but reports Aeron and Chronicle-Queue
> together rather than isolating Aeron alone. Both are credible, well-documented sources, and
> they still disagree by ~32× – which argues for *more* caution about ranking Aeron IPC/SHM with
> confidence, not less. Aeron IPC's #2 position in Section 3 uses the Pirogov figure specifically
> because it isolates Aeron and documents payload size and methodology precisely, not because
> it's the most favorable number available – Man Group's 0.25 μs is markedly more favorable and
> is deliberately *not* used for the ranking.
>
> **Important:** 0.25 μs is an empirical result for two specific software stacks (Aeron,
> Chronicle-Queue) measured over shared memory – it is not a theoretical or physical floor for
> local IPC. No such "theoretical limit" framing appears in the Man Group source; that
> characterization should not be attributed to it or used elsewhere in this document.
>
> ² **FastDDS has no confirmed inter-process (UDP/SHM/TCP) latency figure on comparable hardware
> or payload class.** A previous version of this document cited ~10–15 μs for FastDDS UDP/SHM,
> sourced to a community observation that was actually measuring same-process delivery under an
> RT-Preempt kernel – a different, out-of-scope category, now corrected. eProsima's own official
> benchmark page publishes only chart images with no extractable numeric data for the
> inter-process case. A real, verifiable inter-process figure does exist: OSRF's TSC-RMW Report
> 2021 states FastDDS synchronous publication at 2.56477 ms inter-process – but this is a 2 MB
> payload at 30 Hz (a ROS2 camera-image workload), roughly 10,000× larger than the small
> messages compared everywhere else in this document. Citing it alongside areg-sdk's ~7.6 μs
> (204-byte) figure would be a payload-class mismatch far more severe than any other comparison
> here, so it is noted but not used for ranking. FastDDS remains included in this table for
> completeness but is not ranked numerically anywhere in this document.

---

## 3. Ranking 1 – OWT Latency (same-machine loopback, small messages)

Sorted best-to-worst P50/Avg. Mixed transports – see Notes column.
Aeron UDP and FastDDS are listed without a rank number – see Section 2 footnotes ¹² for why
their numbers aren't confirmed/comparable enough to place with confidence.

| Rank | Framework | Transport | OWT P50/Avg | Source | Scope | Notes |
|------|-----------|-----------|------------|--------|-------|-------|
| 1 | Chronicle Queue | SHM/mmap | ~1–3 μs (P99=3.7 μs) | ✅ Official | 🏗️ | Java. Persisted queue, not RPC. Same machine. |
| **2** | **areg-sdk Linux ³** | **TCP** | **~7.6 μs P50 (bare TTY, not pinned)** | **✅ Measured** | **⚙️ Full** | **2-hop broker. Full dispatch. Device-to-device.** |
| 3 | Aeron IPC | SHM | ~7.978 μs mean | ✅ Pirogov 2017 | 🏗️ | Java. IPC/SHM embedded driver. No service layer. Same machine. |
| 4 | CycloneDDS | UDP/SHM | ~8 μs | ✅ NTU 2023 | ⚙️ | Full DDS. Raw DDS layer measured (no app dispatch). |
| — | Aeron UDP ¹ | UDP | ~9–50 μs (sources disagree) | ⚠️ Disputed | 🏗️ | Not ranked – see Section 2. |
| — | FastDDS ² | UDP/SHM/TCP | Unconfirmed | ⚠️ No data | ⚙️ | Not ranked – see Section 2. |
| 5 | Zenoh P2P | SHM/UDP | ~10 μs | ✅ NTU 2023 | 🏗️ | Raw pub-sub. No dispatch. |
| 6 | NanoMsg IPC | Unix socket | 13.0 μs Min / 16.2 μs avg | ✅ Hitachi CSV | 🏗️ | Same machine only. Raw. 1 KB. |
| 7 | Zenoh brokered | UDP | ~21 μs | ✅ NTU 2023 | 🏗️ | Raw pub-sub through router. |
| 8 | NanoMsg TCP | TCP | 18.0 μs Min / 21.9 μs avg | ✅ Hitachi CSV | 🏗️ | Raw. 1 KB. |
| 9 | ZMQ IPC | Unix socket | 20.4 μs Min / 25.8 μs avg | ✅ Hitachi CSV | 🏗️ | Same machine only. Raw. 1 KB. |
| 10 | MQTT | TCP | ~27 μs single-machine / ~45 μs multi-machine | ✅ NTU 2023 (arXiv:2303.09419) | ⚙️ | QoS 0 (best-effort); OWT proxy (half of median RTT), not directly measured. |
| 11 | areg-sdk Windows | TCP | ~27.1 μs P50 | ✅ Measured | ⚙️ Full | Native SSD, stable. Not pinned, default settings. December 2026. |
| 12 | ZMQ TCP | TCP | 22.0 μs Min / 27.5 μs avg | ✅ Hitachi CSV | 🏗️ | Raw. 1 KB. |
| 13 | areg-sdk macOS M3 | TCP | ~31.4 μs P50 | ✅ Measured | ⚙️ Full | Best P99 consistency of all platforms. Not pinned. |
| 14 | NNG TCP | TCP | 24.3 μs Min / 34.9 μs avg | ✅ Hitachi CSV | 🏗️ | Raw. 1 KB. |
| 15 | Kafka | TCP | ~73 μs single-machine / ~81 μs multi-machine | ✅ NTU 2023 (arXiv:2303.09419) | ⚙️ | Durable replicated log, not latency-optimized; OWT proxy (half of median RTT). |
| 16 | gRPC C++ | UDS → TCP ≥ | ~116–167 μs | ✅ MPI-HD (Werner 2021) | ⚙️ Full | UDS, single client, sequential. This is round-trip call latency (unary RPC), not OWT – no independent OWT figure exists for this methodology. TCP would be equal or higher. |
| 17 | ROS2 | UDP DDS | ~200–500 μs | ✅ arxiv | ⚙️ Full | Full RCL/executor overhead. |

> areg-sdk Linux runs over TCP, through a broker, with full application dispatch. Its latency
> sits next to frameworks that use shared memory or UDP and measure raw transport: Aeron IPC,
> CycloneDDS and Zenoh P2P. Only Chronicle Queue, a Java persisted queue on shared memory, is
> lower. At ~1 KB, areg-sdk's Mean (8.3 μs) is below the Unix-domain-socket results of NanoMsg
> (16.2 μs), ZMQ (25.8 μs) and NNG (28.4 μs).
>
> ³ **Read the order of #2 to #5 as parity, not as a verified gap:** areg-sdk's P50 (7.6 μs) and
> Mean (7.6 μs) sit slightly below Aeron IPC's 7.978 μs mean and CycloneDDS's ~8 μs, and below
> Zenoh P2P's ~10 μs, but the numbers come from different hardware, and the CycloneDDS and
> Zenoh sources do not state which statistic (Min, Avg, P50) they report. Aeron IPC,
> CycloneDDS and Zenoh P2P use shared memory or UDP; areg-sdk uses TCP with a 2-hop broker
> and full service dispatch.

---

## 4. Ranking 2 – Message Rate (msg/s, small messages)

| Rank | Framework | Transport | Stable msg/s | Source | Scope | Conditions |
|------|-----------|-----------|-------------|--------|-------|-----------|
| 1 | Zenoh P2P | SHM/UDP | ~5M | ✅ NTU 2023 | 🏗️ | 8 B payloads, raw pub-sub |
| — | Aeron IPC ³ | SHM | Disputed: ~1M to ~38M | ⚠️ Disputed | 🏗️ | Not ranked – see note below. |
| **2** | **areg-sdk Linux** | **TCP** | **~3.8M sustained / ~5.0M peak** | **✅ Measured** | **⚙️ Full dispatch** | **~0.5 KB, DDR5-5200, `Performance` power mode, bare TTY, unpinned** |
| **3** | **areg-sdk macOS M3** | **TCP** | **~2.5M** | **✅ Measured** | **⚙️ Full dispatch** | **~0.5 KB, LPDDR5, unpinned** |
| **4** | **areg-sdk Windows** | **TCP** | **~2.4M sustained / ~3.7M peak** | **✅ Measured** | **⚙️ Full dispatch** | **~0.5 KB, DDR5-5200, unpinned, default settings** |
| 5 | CycloneDDS | UDP/SHM | ~1–3M | 🔲 Est. (derived from GB/s) | ⚙️ Full DDS | Raw DDS layer |
| 6 | ZMQ / NNG TCP | TCP | ~1–2M | 🔲 Est. (paper polling-limited) | 🏗️ Raw | Unpolled config |
| 7 | gRPC streaming | TCP | ~100–500K | ✅ Community | ⚙️ Full | HTTP/2 streaming |
| 8 | ROS2 | UDP DDS | ~1–10K | ✅ arxiv | ⚙️ Full | Full executor overhead |

> ³ **Aeron IPC throughput is not ranked with confidence – a ~38× spread between sources.**
> aeron.io's own current official site states "Over 1 million msg/sec" as its headline
> throughput claim – not the ~20M+ figure a previous version of this document cited under
> that same "aeron.io official" label. A separate community Rust-port benchmark (rusteron,
> GitHub, self-flagged as stale) reports ~38–39M msg/s on an AMD EPYC server. Given the size
> of the discrepancy and that the higher number's own source says not to cite it without
> rerunning, this document does not assert a throughput rank for Aeron IPC.
>
> areg-sdk Linux at 3.76M msg/s sustained (full dispatch) is above the upper bound of
> CycloneDDS's estimated range (raw DDS, no dispatch), and areg-sdk macOS M3 at 2.5M msg/s
> reaches it. The areg-sdk number includes complete receive-side processing.
>
> **All areg-sdk figures above are measured with cores not pinned**; on Linux the latency and
> throughput figures come from the same configuration (Section 1.2).
>
> **Note on bc mode throughput ceiling:** areg-sdk bc mode is closed-loop and reactive –
> for each broadcast received, the consumer pushes a `request_message_next()` call before
> the provider pushes the next message. areg-sdk has no pull mechanism; both steps are
> push, together forming one round trip per message (the same shape as RTT = 2 × OWT).
> The published bc msg/s numbers reflect this pacing, not areg-sdk's throughput ceiling –
> see `23_pubdatarate` for the dedicated throughput benchmark.

---

## 5. Ranking 3 – Data Rate (GB/s, large messages)

| Rank | Framework | Transport | Stable data rate | Source | Scope | Msg size |
|------|-----------|-----------|-----------------|--------|-------|---------|
| 1 | Zenoh P2P | SHM/UDP | ~8 GB/s peak (67 Gbps) | ✅ NTU/ZettaScale | 🏗️ Raw | 8 KB+, raw |
| **2** | **areg-sdk macOS M3** | **TCP** | **~7.0–7.3 GB/s** | **✅ Measured** | **⚙️ Full dispatch** | **~3 MB** |
| **3** | **areg-sdk Linux** | **TCP** | **~5.9 GB/s sustained / ~8.3 GB/s peak** | **✅ Measured** | **⚙️ Full dispatch** | **~3 MB, `Performance` power mode, bare TTY** |
| 4 | Aeron | SHM/UDP | ~5+ GB/s | 🔲 Est. | 🏗️ Raw | Large msgs |
| 5 | Zenoh brokered | UDP | ~4.6 GB/s (37 Gbps) | ✅ NTU paper | 🏗️ Raw | Large msgs |
| 6 | CycloneDDS | UDP/SHM | ~3.2 GB/s (25.8 Gbps) | ✅ NTU paper | ⚙️ Full DDS | Large msgs |
| 7 | ZMQ TCP | TCP | ~2.9 GB/s | ✅ Hitachi paper | 🏗️ Raw | 512 KB |
| **8** | **areg-sdk Windows** | **TCP** | **~2.4 GB/s stable / ~3.2 GB/s peak** | **✅ Measured** | **⚙️ Full dispatch** | **~3 MB** |
| 9 | NNG TCP | TCP | ~2.0 GB/s | ✅ Hitachi paper | 🏗️ Raw | 512 KB |
| 10 | NanoMsg TCP | TCP | ~1.2 GB/s | ✅ Hitachi paper | 🏗️ Raw | 512 KB |

> areg-sdk macOS M3 and Linux rank #2 and #3 overall in data rate –
> only Zenoh P2P (raw pub-sub, SHM/UDP) exceeds either, and only by a small margin
> on peak (areg-sdk Linux's 8.31 GB/s peak is within 1 % of Zenoh P2P's ~8.4 GB/s).
> areg-sdk with full dispatch (5.9–7.3 GB/s sustained) still beats Zenoh brokered
> (4.6 GB/s), CycloneDDS raw DDS (3.2 GB/s), and all TCP frameworks.
>
> **All areg-sdk figures above are measured with cores not pinned** (see Section 1.2).

---

## 6. Filtered Rankings

### 6.1 Networking Only (TCP + UDP, excluding in-process/SHM-only)

CycloneDDS and Zenoh P2P are excluded from this section entirely, not just re-labeled –
on same-machine loopback their measured numbers reflect SHM auto-selection, not real
network-only performance (see Section 2). Aeron UDP and FastDDS remain unranked per
Section 2's footnotes.

#### By Latency

| Rank | Framework | Transport | OWT P50 / Avg | Scope |
|------|-----------|-----------|---------|-------|
| — | Aeron UDP ¹ | UDP | ~9–50 μs (disputed) | 🏗️ Raw – not ranked |
| — | FastDDS ² | UDP | Unconfirmed | ⚙️ Full DDS – not ranked |
| **1** | **areg-sdk Linux TCP** | **TCP** | **~7.6 μs P50 (bare TTY, not pinned)** | **⚙️ Full: broker + dispatch + method call** |
| 2 | Zenoh brokered | UDP | ~21 μs | 🏗️ Raw pub-sub, through router (real network, no SHM) |
| 3 | NanoMsg TCP | TCP | 21.9 μs avg (1 KB) | 🏗️ Raw |
| 4 | MQTT | TCP | ~27–45 μs (OWT proxy) | ⚙️ Full pub-sub broker |
| 5 | ZMQ TCP | TCP | 27.5 μs avg (1 KB) | 🏗️ Raw |
| 6 | NNG TCP | TCP | 34.9 μs avg (1 KB) | 🏗️ Raw |
| 7 | Kafka | TCP | ~73–81 μs (OWT proxy) | ⚙️ Durable log, not latency-optimized |
| 8 | gRPC | TCP/HTTP2 | ~116–167 μs ⁴ | ⚙️ Full RPC |
| 9 | ROS2 | UDP DDS | ~200–500 μs | ⚙️ Full middleware |

With the same-machine shared-memory numbers (CycloneDDS, Zenoh P2P) left out, areg-sdk Linux
(full stack, TCP, 2-hop broker, not pinned) has the lowest latency on this list, below
Zenoh brokered over UDP and the direct TCP connections of NanoMsg, ZMQ and NNG.

> ⁴ gRPC measured over Unix domain socket (UDS), not TCP. Source: F. Werner, MPI-HD, 2021.
> Single client, sequential unary calls, AMD EPYC 7402P, gRPC v1.40.0. This is round-trip
> call latency (request + response), not OWT – no independent OWT figure exists for this
> methodology. TCP loopback latency would be equal or higher than UDS.
> MQTT/Kafka figures are OWT proxies (half of median RTT), not directly measured – see §6.2 ⁶.

#### Full-Stack Networking Only (frameworks with service dispatch)

| Rank | Framework | OWT P50 |
|------|-----------|---------|
| **1** | **areg-sdk Linux** | **~7.6 μs (bare TTY, not pinned)** ✅ measured |
| 2 | MQTT | ~27–45 μs (OWT proxy) |
| 3 | Kafka | ~73–81 μs (OWT proxy) |
| 4 | gRPC | ~116–167 μs ⁴ (RTT, not OWT – see footnote above) |
| 5 | ROS2 | ~200–500 μs |

> CycloneDDS and FastDDS removed from this list – CycloneDDS's number is SHM-accelerated
> on same-machine loopback (not a fair "networking" comparison here), and FastDDS has no
> confirmed inter-process figure at all (Section 2).

---

### 6.2 TCP Only

#### By Latency

areg-sdk rows: bc1024 / pp1024 (1164 B) P50. NanoMsg, ZMQ, NNG rows: 1000 B, Avg.

| Rank | Framework | OWT P50 / Avg | RTT P50 | Source | Scope |
|------|-----------|---------|---------|--------|-------|
| **1** | **areg-sdk Linux** | **8.2 μs (bare TTY, not pinned)** | **16.7 μs (bare TTY, not pinned)** | **✅ Measured** | **⚙️ Full: 2-hop broker + dispatch** |
| 2 | NanoMsg TCP | 21.9 μs avg | ~43.8 μs ⁷ | ✅ Hitachi CSV | 🏗️ Raw, T=1000 μs, Xeon |
| 3 | MQTT | ~27–45 μs ⁶ | n/a | ✅ NTU 2023 (arXiv:2303.09419) | ⚙️ Full pub-sub broker |
| 4 | ZMQ TCP | 27.5 μs avg | ~55.0 μs ⁷ | ✅ Hitachi CSV | 🏗️ Raw |
| 5 | areg-sdk Windows | 27.9 μs | 55.8 μs | ✅ Measured | ⚙️ Full, unpinned |
| 6 | areg-sdk macOS M3 | 33.4 μs | 65.5 μs | ✅ Measured | ⚙️ Full, unpinned |
| 7 | NNG TCP | 34.9 μs avg | ~69.8 μs ⁷ | ✅ Hitachi CSV | 🏗️ Raw |
| 8 | Kafka | ~73–81 μs ⁶ | n/a | ✅ NTU 2023 (arXiv:2303.09419) | ⚙️ Durable log |
| 9 | gRPC ⁵ (UDS) | n/a | ~116–167 μs | ✅ MPI-HD (Werner 2021) | ⚙️ Full |

> ⁵ gRPC measured over Unix domain socket (UDS). Source: F. Werner, MPI-HD, 2021.
> This is round-trip call latency (unary RPC: request + response) – no independent OWT
> figure exists for this methodology, so OWT is listed as n/a rather than estimated.
> TCP loopback would be equal or higher latency than UDS.
>
> ⁶ MQTT/Kafka source reports latency as half of median round-trip time (an OWT proxy),
> not a true one-way measurement – no comparable RTT number exists for these two, so RTT
> is listed as n/a rather than reversing the estimate.
>
> ⁷ NanoMsg/ZMQ/NNG RTT figures are derived as 2× the measured OWT Avg (assuming symmetric
> one-way latency) – the Hitachi paper's methodology is one-way only and does not report
> round-trip time independently. Treat these as estimates, not independently measured RTT;
> the "✅ Hitachi CSV" source marker applies to the OWT column only.

---

### 6.3 Small-Payload UDP DDS Comparison (RTT, informational – not part of the numbered rankings)

Unlike the CycloneDDS/Zenoh P2P figures excluded elsewhere in this document for being
SHM-accelerated, this section compares areg-sdk directly against three DDS implementations'
own **confirmed pure-UDP** RTT figures, at payload sizes comparable to areg-sdk's own test
range. It is deliberately kept separate from Section 3's ranked table – UDP and TCP are
different transport classes, and the goal here is a direct competitiveness check, not a
ranking position.

**Source:** eProsima benchmarking repo, `dds_vendors_comparisons/latency/localhost`
(2019-09-23). Xeon E3-1230 v6 @ 3.50GHz, Ubuntu 18.04.2, **UDPv4, RELIABLE QoS**, loopback,
inter-process (separate OS processes, confirmed via the directory's own README). Confirmed
**RTT** (not OWT) via Fast-RTPS's own `LatencyTest` tool console output in
[eProsima/Fast-DDS issue #463](https://github.com/eProsima/Fast-DDS/issues/463):
*"Printing round-trip times in us"* – exact column-header match to the raw CSVs below.
Raw data, fetched and parsed directly (validated against the constraint that percentiles
must increase monotonically – min ≤ 50% ≤ 90% ≤ 99% ≤ 99.99% ≤ max):
[CycloneDDS CSV](https://github.com/eProsima/benchmarking/blob/tsc_rmw_report_2021/performance_results/dds_vendors_comparisons/latency/localhost/cyclonedds/results_2019-09-23_07-28-16.csv),
[Fast-RTPS CSV](https://github.com/eProsima/benchmarking/blob/tsc_rmw_report_2021/performance_results/dds_vendors_comparisons/latency/localhost/fastrtps/results_2019-09-23_07-28-16.csv),
[OpenSplice CSV](https://github.com/eProsima/benchmarking/blob/tsc_rmw_report_2021/performance_results/dds_vendors_comparisons/latency/localhost/opensplice/results_2019-09-23_07-28-16.csv).

| Payload | Fast-RTPS Mean RTT | CycloneDDS Mean RTT | OpenSplice Mean RTT | areg-sdk Mean RTT ¹ |
|---------|--------------------|-----------------------|----------------------|-----------------------|
| 64 B    | 7.95 μs            | 11 μs                 | 27 μs                | ~15.2 μs (pp64) |
| 128 B   | 7.97 μs            | 11 μs                 | 27.5 μs              | ~16.4 μs (pp128) |
| 1024 B  | 8.20 μs            | 12 μs                 | 28 μs                 | ~17.2 μs (pp1024) |
| 4096 B  | 9.00 μs            | 17 μs                 | 38 μs                 | ~19.4 μs (pp4096) |
| 16384 B | 13.76 μs           | 34 μs                 | 51 μs                 | ~67.5 μs (pp65536, closest available) ² |

¹ areg-sdk figures: Linux, December 2026, bare TTY, cores not pinned, Mean as the median of 10 runs (§1.2).
² areg-sdk has no pp16384 mode; pp65536 (65536 B, not 16384 B) is the closest available
data point and is not an exact payload match – treat this row as directional only.

**Result:**
- **vs OpenSplice:** areg-sdk is lower from 64 B to 4096 B.
- **vs CycloneDDS:** areg-sdk is higher from 64 B to 4096 B (15.2–19.4 vs 11–17 μs); the gap
  narrows to 2.4 μs at 4096 B as CycloneDDS's RTT grows faster with payload size.
- **vs Fast-RTPS:** areg-sdk is about 2× higher across the whole range tested.

What each RTT includes: areg-sdk's covers a 4-hop path through a centralized broker
(`mtrouter`) over TCP, typed field-by-field serialization on both sides, and full service
dispatch. Fast-RTPS and CycloneDDS here measure a direct publisher–subscriber round trip over
UDP, with no broker and no service-layer dispatch.

> **Caveat:** this dataset is from 2019, on a 2017-era Xeon E3-1230 v6 – older hardware than
> areg-sdk's i7-13700H test platform. Despite an extensive, multi-round search (including
> checking four independent secondhand summaries, all of which incorrectly attributed a
> different, unrelated experiment's OWT methodology to this dataset), no equivalently
> rigorous, primary-source-verified small-payload DDS-over-UDP loopback benchmark on more
> modern hardware was found. If a fresher benchmark is confirmed later, this section should
> be updated to it.

---

## 7. areg-sdk Positions in the Rankings

| Ranking | areg-sdk position | Section |
|---------|-------------------|---------|
| Latency, all transports | #2 (Linux), after Chronicle Queue (shared memory) | §3 |
| Message rate, all transports | #2 (Linux), #3 (macOS) | §4 |
| Data rate, all transports | #2 (macOS), #3 (Linux) | §5 |
| Latency, networking (TCP and UDP) | #1 (Linux), also among full-stack frameworks | §6.1 |
| Latency, TCP only | #1 (Linux) | §6.2 |
| Data rate, TCP only | #1 (macOS, Linux) | §5 |

All areg-sdk figures are measured directly, with cores not pinned.

---

## 8. Key Figures

| Criterion | areg-sdk value | Nearest competitor |
|-----------|---------------|----------------------|
| TCP OWT Min, ~1 KB (Linux, bare TTY, not pinned) | 7.7 μs | NanoMsg 18.0 μs at 1 KB (raw, Xeon) |
| TCP OWT Mean, ~1 KB (Linux, bare TTY, not pinned) | 8.3 μs | NanoMsg 21.9 μs avg at 1 KB (raw, Xeon) |
| TCP RTT Min, ~1 KB (Linux, bare TTY, not pinned) | **15.9 μs** | 2× NanoMsg OWT Min at 1 KB (36 μs) |
| TCP data rate (macOS) | 7.0–7.3 GB/s | Zenoh brokered 4.6 GB/s (UDP) |
| TCP data rate (Linux, not pinned) | **5.88 GB/s** sustained / 8.31 GB/s peak | ZMQ 2.9 GB/s at 512 KB |
| Msg rate (Linux, not pinned) | 3.76M/s sustained, full dispatch | CycloneDDS raw estimate (~1–3M) |
| P99 with no pause between messages, ~1 KB (bare TTY, not pinned) | 9.7 μs, all messages received | ZMQ 30.3 μs; NNG 542.8 μs, 6.25 of 5 000 lost; NanoMsg (Nagle on) 867.1 μs |
| Payload sensitivity (bare TTY, not pinned) | +1.4 μs over 20× range | NanoMsg +1.3 μs over 4× range |
| Full service framework | Yes | On TCP also gRPC and MQTT; not ZMQ, NanoMsg, NNG |
| Device-to-device native | Yes | TCP, no rewrite across topologies |

**Summary:**

> areg-sdk runs over TCP, routes every message through a broker, and delivers it as a typed
> method call. Its measured figures fall in the range of frameworks that use shared memory or
> UDP and measure raw transport:
>
> - **Latency:** 7.6 μs P50 one way (Linux, 204 B), next to Aeron IPC (7.978 μs mean, shared
>   memory), CycloneDDS (~8 μs) and Zenoh P2P (~10 μs). At ~1 KB its 8.3 μs Mean is below the
>   Unix-domain-socket results of NanoMsg (16.2 μs), ZMQ (25.8 μs) and NNG (28.4 μs).
> - **Data rate:** 5.88 GB/s sustained and 8.31 GB/s peak (Linux), 7.0–7.3 GB/s (macOS), next
>   to Zenoh P2P's ~8 GB/s peak.
> - **Message rate:** 3.76M msg/s sustained and 4.99M peak (Linux), next to Zenoh P2P's ~5M
>   (8 B payloads).

---

## 9. Use Case Recommendations

### areg-sdk

Best for:
- **Embedded and edge C++** systems requiring structured IPC with service model
- **Industrial automation** – PLCs, robot controllers, CNC: control and coordination plane
- **Robotics service/control plane** alongside DDS for raw sensor data highways
- **Distributed C++ applications** scaling from single device to multi-device without rewrites
- **Any C++ team** with threading safety requirements – race conditions eliminated architecturally
- **Projects scaling topology** (single process → multi-process → distributed): zero code changes

Avoid when:
- Multi-language team required (areg-sdk is C++ only)
- Raw UDP multicast is mandatory (areg uses TCP)
- JVM ecosystem is the deployment target

### ZMQ / NNG

Best for:
- Custom messaging with full architectural control
- Research, prototyping, tooling
- Multi-language teams (ZMQ supports 40+ languages)
- When no service model is needed

NanoMsg: its TCP transport keeps Nagle's algorithm on unless `NN_TCP_NODELAY` is set to 1.

### Aeron

Best for:
- Finance / HFT where microsecond latency and extreme throughput are non-negotiable
- Java ecosystems with SHM IPC requirements
- Systems where UDP multicast is the primary transport

### CycloneDDS / FastDDS

Best for:
- ROS2 robotics ecosystems
- Defense and automotive DDS-standard deployments
- Systems requiring QoS profiles and RTPS interoperability

### gRPC

Best for:
- Cloud microservices requiring multi-language support
- Kubernetes-native deployments (HTTP/2, gRPC-web, service mesh)
- Standard API exposure

Not for: embedded, latency-critical edge systems

### ROS2

Best for:
- Robotics research with full ecosystem (RViz, Gazebo, Nav2)
- When 200–500 μs node-to-node latency is acceptable
- Sensor data pipelines where DDS QoS matters

---

## 10. Development Time Savings with areg-sdk

This section estimates time savings for a medium-sized embedded/distributed C++ project
(6–12 month scope). Figures are a conservative bottom-up model based on observed category
costs in real distributed C++ codebases, not a surveyed average. Two independent research
findings anchor the concurrency-specific estimates:

- Data races account for approximately **80% of all concurrency bugs** in concurrent
  programs (Upadhyay et al., arXiv:2312.14479, 2023).
- About **73% of real-world concurrency bug fixes** required more than adding or changing
  locks, and many were not correct on the first attempt (Lu et al., *Learning from Mistakes*,
  ASPLOS 2008, ACM Influential Paper Award — 105 bugs across MySQL, Apache, Mozilla,
  OpenOffice).

These two findings make the race condition debugging row the most conservative estimate
in the table, not the most speculative.

| Category | Source of saving | Est. weeks saved |
|----------|-----------------|-----------------|
| **Race condition prevention** | Thread affinity by design: raw bytes routed to owning thread before deserialization; no shared mutable state on any message path; entire class of mutex-related bugs absent from codebase ⁷ | 2–4 weeks |
| **Race condition debugging avoidance** | No incidents to investigate: 1–5 days/incident × ~5–10 incidents removed per project ⁷ | 1–4 weeks |
| **Topology rewrites** | Location transparency: zero code changes when scaling thread → process → networked device | 2–4 weeks per scaling event |
| **Service infrastructure** | No hand-written service discovery, routing, or reconnection code | 2–3 weeks |
| **IDL code generation** | `.siml` generates typed serialization and dispatch for 10–20 interfaces | 1–2 weeks |

**Total conservative estimate: 10–19 weeks** over one product lifecycle.  
Add 2–4 weeks per topology-change event.  
Add 3–6 weeks for teams with documented race condition history (Lu et al. study shows
teams with concurrency exposure spend disproportionately more remediation time on
subsequent incidents due to non-obvious fix patterns).

> ⁷ Race condition prevalence: Upadhyay et al., [arXiv:2312.14479](https://arxiv.org/html/2312.14479v1/) (2023).  
>   Fix difficulty: Lu et al., [*Learning from Mistakes*](https://www.microsoft.com/en-us/research/publication/learning-from-mistakes-a-comprehensive-study-on-real-world-concurrency-bug-characteristics/), ASPLOS 2008.

---

## 11. Platform Performance Summary

| Platform | bc OWT P50 | pp RTT P50 | Msg/s | Data rate | Best suited for |
|----------|-----------|-----------|-------|-----------|----------------|
| **Linux** (i7-13700H, DDR5-5200, `Performance` mode, bare TTY, unpinned) | **~7.6 μs** | **~15.0 μs** | **~3.8M sustained / ~5.0M peak** | \~5.9 GB/s sustained / **~8.3 GB/s peak** | Lowest latency; highest message rate and peak data rate of the three platforms |
| **macOS M3 Pro** (LPDDR5, unpinned) | ~31 μs | ~63 μs | ~2.5M | **~7.0–7.3 GB/s** | Best P99 consistency + highest *sustained* data rate |
| **Windows 11** (i7-13700H, DDR5-5200, unpinned, default settings) | ~27.1 μs | ~54.3 μs | ~2.4M sustained / ~3.7M peak | ~2.4 GB/s sustained / ~3.2 GB/s peak | Windows-native production |

Linux: **~4.1× lower** P50 latency than macOS, **~3.6× lower** than Windows on the same hardware (bc64 OWT, all unpinned).
macOS M3: **~1.2× higher sustained data rate** than Linux, **best P99 predictability** of all platforms.
Linux latency and throughput figures come from the same configuration – see Section 1.2.

---

## Sources

| Data | Source |
|------|--------|
| ZMQ/NanoMsg/NNG TCP | [arXiv:2508.07934v1](https://arxiv.org/abs/2508.07934), [results.csv](https://github.com/hitachienergy/messaging-libraries-benchmark/blob/main/results/results.csv) |
| ZMQ/NanoMsg/NNG IPC | Same CSV (ipc transport rows) |
| CycloneDDS ~8 μs / Zenoh ~10 μs / Zenoh brokered ~21 μs | NTU research (Liang, Yuan, Lin), arXiv:2303.09419, hosted at [zenoh.io/blog/2023-03-21-zenoh-vs-mqtt-kafka-dds](https://zenoh.io/blog/2023-03-21-zenoh-vs-mqtt-kafka-dds/) (March 2023) |
| MQTT (~27/45 μs), Kafka (~73/81 μs) | Same NTU source, [arXiv:2303.09419](https://arxiv.org/abs/2303.09419) |
| Zenoh throughput (5M msg/s, 67 Gbps) | Same NTU/Zenoh source |
| Aeron "Over 1 million msg/sec" / "18 μs on physical hardware" | [aeron.io](https://aeron.io/) official site – no methodology disclosed, treat as directional |
| Aeron IPC mean ~7.978 μs | [Pirogov, Medium, 2017](https://medium.com/@pirogov.alexey/aeron-low-latency-transport-protocol-9493f8d504e8) |
| Aeron UDP ~50 μs (untuned) | [E. Sequeira, 2023](https://esequeira.com/posts/aeron-latency-at-lower-throughputs/) |
| Aeron UDP ~9–10 μs avg / ~38M msg/s (stale, unverified) | [rusteron BENCHMARKS.md, GitHub](https://github.com/gsrxyz/rusteron/blob/main/BENCHMARKS.md) – source itself flags results as stale |
| Aeron SHM ~0.25 μs RTT (100 B) / Aeron UDP ~10 μs RTT | [Man Group Engineering, "Special FX", Nov 11, 2020](https://www.man.com/technology/special-fx-execution-system-on-aeron) – JMH microbenchmark; production-validated migration (2019–2020); hardware unspecified. Confirmed via full-text fetch: no "theoretical speed limit" claim exists in this source – that framing should not be attributed to it. |
| FastDDS – no confirmed small-message figure | Checked: [arXiv:2310.16630](https://arxiv.org/abs/2310.16630) (survey paper, no such data), [arXiv:2508.00947](https://arxiv.org/abs/2508.00947) (real data, wrong hardware class – Jetson Orin, ms-range), [eprosima.com official page](https://www.eprosima.com/developer-resources/performance/eprosima-fast-dds-performance) (right categories, chart images only, no extractable numbers) |
| FastDDS 2.56 ms inter-process (real, but 2 MB @ 30 Hz – not comparable to small-message figures) | [OSRF TSC-RMW Report 2021, eProsima response](https://osrf.github.io/TSC-RMW-Reports/humble/eProsima-response.html) |
| CycloneDDS ~20 μs UDP (claimed via GitHub issue #484) | **Checked and not found** – the actual issue thread discusses retransmit tuning for multi-megabyte point clouds (100 ms–100 s latencies); no "~20 μs" figure exists in it. Not used. |
| Fast-RTPS/CycloneDDS/OpenSplice small-payload RTT (64 B–16384 B) | eProsima benchmarking repo, [`dds_vendors_comparisons/latency/localhost`](https://github.com/eProsima/benchmarking/tree/tsc_rmw_report_2021/performance_results/dds_vendors_comparisons/latency/localhost) (2019-09-23), Xeon E3-1230 v6, UDPv4, RELIABLE. RTT confirmed via [eProsima/Fast-DDS issue #463](https://github.com/eProsima/Fast-DDS/issues/463) (tool's own console output). Used in §6.3. |
| CycloneDDS `ping.log` (eclipse-cyclonedds/cyclonedds, assets branch, 2019-07-30) | **Checked and not used** – confirmed cross-machine via the directory's own `config.txt` ("2 identical machines", real GbE + switch), not loopback. |
| gRPC C++ UDS ~116 μs | [F. Werner, MPI-HD, 2021](https://www.mpi-hd.mpg.de/personalhomes/fwerner/research/2021/09/grpc-for-ipc/) |
| ROS2 | arxiv:2201.00393 (ros2_tracing) |
| areg-sdk all measurements | December 2026 (Linux latency, data rate and message rate: `Performance` power mode, bare TTY, cores not pinned; Windows latency, data rate and message rate, default settings) / June 2026 (macOS latency and throughput) – i7-13700H DDR5-5200 (Win/Linux), MacBook Pro M3 Pro LPDDR5 – [raw Linux latency CSV](./areg-latency-benchmark-linux-20261207.csv) · [raw Linux data-rate CSV](./areg-datarate-benchmark-linux-20261207.csv) · [raw Linux message-rate CSV](./areg-msgrate-benchmark-linux-20261207.csv) · [raw Windows latency CSV](./areg-latency-benchmark-win-20261207.csv) · [raw Windows data-rate CSV](./areg-datarate-benchmark-win-20261207.csv) · [raw Windows message-rate CSV](./areg-msgrate-benchmark-win-20261207.csv) |

*Compiled June–July 2026. All same-machine loopback. areg-sdk: Release, AREG_LOGGING=OFF.*
