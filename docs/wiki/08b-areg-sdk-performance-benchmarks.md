# areg-sdk – Performance Benchmarks
## Latency, Message Rate, and Data Rate

> **Scope:** All measurements between processes are same-machine TCP loopback (`127.0.0.1`) only;
> §6 measures inside one process.
> No cross-machine or real-network numbers appear in this document.
> All benchmark code is open-source and reproducible.
> Linux raw data (December 2026): latency [`areg-latency-benchmark-linux-20261207.csv`](./areg-latency-benchmark-linux-20261207.csv),
> data rate [`areg-datarate-benchmark-linux-20261207.csv`](./areg-datarate-benchmark-linux-20261207.csv),
> message rate [`areg-msgrate-benchmark-linux-20261207.csv`](./areg-msgrate-benchmark-linux-20261207.csv),
> latency inside one process [`areg-local-benchmark-linux-20261210.csv`](./areg-local-benchmark-linux-20261210.csv).
> Windows raw data (December 2026): latency [`areg-latency-benchmark-win-20261207.csv`](./areg-latency-benchmark-win-20261207.csv),
> data rate [`areg-datarate-benchmark-win-20261207.csv`](./areg-datarate-benchmark-win-20261207.csv),
> message rate [`areg-msgrate-benchmark-win-20261207.csv`](./areg-msgrate-benchmark-win-20261207.csv),
> latency inside one process [`areg-local-benchmark-win-20261210.csv`](./areg-local-benchmark-win-20261210.csv).
> How every figure is measured, on all platforms: [Benchmark Measurement Rules](./08g-benchmark-measurement-rules.md).

---

## 1. Benchmark Examples

Four examples measure performance. The figures in this page come from the first two; each guide explains how to run it.

| Example            | Measures                                               | Needs `mtrouter` | Guide                                                         |
|--------------------|--------------------------------------------------------|------------------|---------------------------------------------------------------|
| **30_publatency**  | OWT and RTT latency between processes, all payload sizes | yes            | [30_publatency](./../../examples/30_publatency/ReadMe.md)     |
| **23_pubdatarate** | Message rate and data rate                             | yes              | [23_pubdatarate](./../../examples/23_pubdatarate/ReadMe.md)   |
| **31_loclatency**  | Latency inside one process: same thread, cross thread  | no               | [31_loclatency](./../../examples/31_loclatency/ReadMe.md)     |
| **35_loglatency**  | Log call time, log trip time, delivered and lost logs  | no, `logcollector` | [35_loglatency](./../../examples/35_loglatency/ReadMe.md)   |

How every published figure is measured: [Benchmark Measurement Rules](./08g-benchmark-measurement-rules.md).
Results of `35_loglatency`: [Logging Performance](./04f-logging-performance.md).

Examples 30 and 23 require **mtrouter** to be running, there is no startup order.
Build with logging disabled for clean measurements:

```bash
cmake -B ./build -DCMAKE_BUILD_TYPE=Release -DAREG_COMPILER_FAMILY=gnu -DAREG_LOGGING=OFF
cmake --build ./build -j$(nproc)
```

---

## 2. Test Hardware

| Platform    | CPU                                                     | RAM          | OS                                     |
|-------------|---------------------------------------------------------|--------------|----------------------------------------|
| **Linux**   | Intel i7-13700H (mobile, 14C/20T, ~4.8 GHz P-core boost measured, 5.0 GHz rated) | 32 GB DDR5-5200   | Ubuntu 26.04, Performance power mode, bare TTY |
| **Windows** | Same i7-13700H (same physical machine)                  | 32 GB DDR5-5200   | Windows 11 Pro, default settings       |
| **macOS**   | Apple M3 Pro                                            | 32 GB LPDDR5 | macOS 26 Tahoe                         |

> **Linux note:** all Linux figures in this document (latency, data rate and message rate) were
> measured in December 2026 on Ubuntu 26.04 with the **Performance** power profile, on AC power,
> from a bare TTY. No process is pinned to a core and no priority is changed. Runs in WSL are
> slower than native Linux and are not included.

---

### 2.1 Measurement Environment

All Linux and Windows figures follow the [Benchmark Measurement Rules](./08g-benchmark-measurement-rules.md):
the same settings, the same procedure and the same statistics on every platform.

| Condition | Linux | Windows |
|-----------|-------|---------|
| 🖥️ Session | Bare TTY (for example `Ctrl+Alt+F3`) | PowerShell |
| 🧵 Core pinning | None | None |
| 🌐 Network tuning | None, default kernel settings | None, default Windows settings |
| 🔌 Power | AC power, power profile **Performance** | AC power, power mode **Best performance** |
| 🔁 Latency runs | 10 runs per mode; all modes in one session, `mtrouter`, provider and consumer not restarted between modes | same |
| 📊 Published latency value | Median of the 10 runs, per column | same |
| 📦 Published rates | Sustained and peak, from the consumer's CSV files | same |

A bare TTY has no desktop compositor, window manager or terminal emulator running next to the
benchmark. To reproduce the Linux figures, measure from a TTY as well (see §12).

---

## 3. Measurement Methodology

### 3.1 Transport Architecture

```
[Provider process]          [mtrouter]          [Consumer process]
        │                       │                        │
        │── TCP send ──────────►│── TCP send ───────────►│
        │                       │                        │
        │◄─ TCP send ───────────│◄─ TCP send ────────────│
```

Every message travels **4 TCP hops** per round-trip:
`Consumer → mtrouter → Provider → mtrouter → Consumer`

All service discovery, automatic reconnection, and thread dispatch are active during measurement. **There is no stripped-down or bypass mode. What is measured is what production systems get.**

### 3.2 Communication Patterns

#### Ping-Pong RTT (`ppX` modes)
Closed-loop sequential request/response chain. The consumer sends one request; the provider echoes it back; the consumer records RTT and immediately sends the next. There is **exactly 1 request in flight** and **1 response in flight** at all times. The component thread is idle during transit – no artificial delay is added.

#### Broadcast OWT (`bcX` modes)
Closed-loop, reactive one-way chain. The consumer pushes a `request_message_next()` call; the provider reacts and pushes back one `broadcast_message_X()`. There is **exactly 1 request and 1 broadcast in flight** at all times – both delivered by push, never pull.

> **Throughput implication:** The request call and the broadcast that follows are each
> one-way pushes; together they form one full round trip per measured message – the same
> shape as RTT = 2 × OWT in the ping-pong test. areg-sdk has no pull mechanism: every
> operation, including this pacing call, is reactive and push-based.

**Both modes use T=0 (no artificial inter-message delay).** The next message fires immediately on receipt of the previous – continuous operation, no sleep, no pacing.

### 3.3 Payload Structures

Payload fields are serialized **field-by-field** (typed, parameter-by-parameter), not as flat byte buffers – reflecting real service call cost.

| Mode range | Extra payload structure | Allocation |
|-----------|------------------------|------------|
| `pp0` / `bc0` | None | None |
| `pp8` – `pp64` / `bc8` – `bc64` | 1–8 × `uint64_t` fields | None – stack only |
| `pp128` – `pp512` / `bc128` – `bc512` | `uint64_t` fields + `areg::String` (128 B) | Heap: `String` per message |
| `pp1024` – `pp65536` / `bc1024` – `bc65536` | `uint64_t` + `String` + `areg::SharedBuffer` | Heap: `String` + pre-allocated `SharedBuffer` |

> From `bc1024` / `pp1024` upward, the `SharedBuffer` is **pre-allocated** (static),
> eliminating large buffer malloc/free from the hot path. The `String` field remains
> dynamically allocated for modes that include it.

### 3.4 Timestamp Placement and Measured Scope

This is the critical difference between areg-sdk latency measurements and raw transport benchmarks.

**OWT (`bcX`) – one measurement cycle:**

```
t1 = now_ns()                    ← BEFORE any serialization
│
├── serialize: t1, payload → field-by-field, typed (inside framework call)
├── dispatch: route communication channel → TCP send queue
├── TCP send: consumer → mtrouter
├── mtrouter: TCP receive → identify target
├── mtrouter: route to target → TCP send (→ provider)
├── TCP receive: provider → route to component thread queue
├── dispatch: route raw bytes to component thread queue
├── dispatch: find subscribers and method
├── deserialize: t1, payload on the component thread → cache data
└── method call invoked for each subscriber
    └── t4 = now_ns()             ← AFTER dispatch + deserialization + call

OWT = t4 − t1 = serialize + TCP × 2 + route + dispatch × 3 + deserialize + call
```

**RTT (`ppX`) – full cycle, both directions:**

```
t1 = now_ns()                    ← BEFORE serialization (consumer)
│
├── serialize(t1, payload)
├── TCP × 2 → provider
├── dispatch → deserialize → request_handler()
│   └── t_mid = now_ns()         ← AFTER deserialization (provider)
│   ├── serialize(t1, t_mid, payload)
│   ├── TCP × 2 → consumer
│   ├── dispatch → deserialize → response_handler()
│       └── t4 = now_ns()        ← AFTER deserialization (consumer)

RTT = t4 − t1 = 2 × (serialize + TCP × 2 + route + dispatch × 3 + deserialize + call)
```

> By design, dispatch precedes deserialization: raw bytes are routed to the owning
> component's thread first (preserving thread affinity), and only deserialized there.
> This is how areg-sdk eliminates data races by architecture, not by locking.

**Scope comparison with raw-transport benchmarks:**

| Component | areg-sdk (measured) | Raw-transport benchmark (e.g. ZMQ, NanoMsg) |
|-----------|---------------------|---------------------------------------------|
| Serialize payload at sender | ✅ Inside OWT | ❌ Not measured |
| TCP kernel send | ✅ Inside OWT | ✅ Inside OWT |
| Broker routing (2 hops) | ✅ Inside OWT | ❌ Direct 1-hop only |
| TCP kernel receive | ✅ Inside OWT | ✅ Inside OWT |
| Dispatch to component thread | ✅ Inside OWT | ❌ Not measured |
| Deserialize payload at receiver | ✅ Inside OWT | ❌ Not measured |
| Method / callback invocation | ✅ Inside OWT | ❌ Not measured |

areg-sdk numbers include every component of a production service call: typed,
field-by-field serialization, not a flat `memcpy`.

---

## 4. One-Way Latency Results (OWT, `bcX` modes)

Configuration: `count=5000`, `warmup=1000`, T=0. Linux and Windows: 10 runs per mode,
all modes in one session, without restarting `mtrouter`, provider and consumer; each value is the median
of the 10 runs (§2.1).
All values in **μs**.

### 4.1 Linux – Ubuntu 26.04 LTS (Performance mode, i7-13700H, 32 GB DDR5-5200, bare TTY)

| Mode    | Payload struct                | Total msg size | Min  | P50  | P95  | P99  | Mean |
|---------|-------------------------------|----------------|------|------|------|------|------|
| bc0     | None                          | 140 B          | 7.2  | 7.7  | 8.1  | 9.6  | 7.8  |
| bc8     | Latency8 (1×u64)              | 148 B          | 7.3  | 7.8  | 8.6  | 9.4  | 7.9  |
| bc16    | Latency16 (2×u64)             | 156 B          | 7.3  | 7.7  | 8.3  | 9.4  | 7.9  |
| bc32    | Latency32 (4×u64)             | 172 B          | 7.3  | 7.6  | 7.8  | 9.6  | 7.7  |
| bc64    | Latency64 (8×u64)             | 204 B          | 7.3  | 7.6  | 7.8  | 9.0  | 7.6  |
| bc128   | Latency128 (8×u64 + String)   | 268 B          | 7.4  | 7.7  | 8.0  | 8.9  | 7.7  |
| bc512   | Latency512 (4×Lat128)         | 652 B          | 7.7  | 8.0  | 8.9  | 11.1 | 8.3  |
| bc1024  | Lat64 + Lat128 + SharedBuffer | 1164 B         | 7.7  | 8.2  | 9.1  | 9.7  | 8.3  |
| bc4096  | Lat64 + Lat128 + SharedBuffer | 4236 B         | 8.7  | 9.4  | 10.6 | 13.2 | 9.7  |
| bc65536 | u64 + Lat128 + SharedBuffer   | 65676 B        | 32.1 | 32.9 | 34.5 | 36.7 | 33.4 |

> Measured in December 2026 on Ubuntu 26.04 from a bare TTY, **Performance** power profile:
> cores not pinned, no network tuning. Values are the median of 10 runs per mode, taken
> in one session for all modes, without restarting `mtrouter`, provider and consumer (§2.1). `bc256` was not measured.
> A few single runs read up to twice the median (for example one `bc16` run with P50 15.6 μs);
> the median of ten keeps such a run from moving the published value.
> Raw data: [`areg-latency-benchmark-linux-20261207.csv`](./areg-latency-benchmark-linux-20261207.csv).

### 4.2 macOS – Apple M3 Pro, 32 GB LPDDR5

| Mode    | Payload struct                | Total msg size | Min  | P50  | P95  | P99  | Mean |
|---------|-------------------------------|----------------|------|------|------|------|------|
| bc0     | None                          | 140 B          | 21.7 | 31.7 | 38.3 | 41.3 | 31.8 |
| bc32    | Latency32 (4×u64)             | 172 B          | 22.1 | 32.1 | 38.3 | 41.2 | 32.0 |
| bc64    | Latency64 (8×u64)             | 204 B          | 21.6 | 31.4 | 37.8 | 40.6 | 31.6 |
| bc128   | Latency128                    | 268 B          | 22.4 | 32.9 | 38.3 | 41.2 | 32.5 |
| bc512   | Latency512                    | 652 B          | 22.8 | 34.3 | 39.5 | 42.9 | 33.7 |
| bc1024  | Lat64 + Lat128 + SharedBuffer | 1164 B         | 23.0 | 33.4 | 39.3 | 42.6 | 33.2 |
| bc4096  | Lat64 + Lat128 + SharedBuffer | 4236 B         | 23.2 | 34.5 | 40.1 | 43.2 | 34.0 |
| bc65536 | u64 + Lat128 + SharedBuffer   | 65676 B        | 41.8 | 49.5 | 53.8 | 56.6 | 49.7 |

> bc65536 P99 spread across 8 runs = 0.8 μs on macOS; on Linux the bc65536 P99 of the 10 runs
> spans 9.5 μs (§4.1). Higher P50 than Linux reflects macOS TCP stack overhead.

### 4.3 Windows 11 – same i7-13700H, 32 GB DDR5-5200

| Mode    | Payload struct                | Total msg size | Min  | P50  | P95  | P99   | Mean |
|---------|-------------------------------|----------------|------|------|------|-------|------|
| bc0     | None                          | 140 B          | 25.7 | 27.3 | 29.2 | 36.4  | 27.6 |
| bc8     | Latency8 (1×u64)              | 148 B          | 25.6 | 27.1 | 28.8 | 36.0  | 27.4 |
| bc16    | Latency16 (2×u64)             | 156 B          | 24.7 | 26.9 | 28.6 | 34.8  | 27.6 |
| bc32    | Latency32 (4×u64)             | 172 B          | 25.1 | 27.2 | 28.5 | 34.0  | 27.6 |
| bc64    | Latency64 (8×u64)             | 204 B          | 25.2 | 27.1 | 29.9 | 35.6  | 27.7 |
| bc128   | Latency128                    | 268 B          | 26.1 | 27.7 | 29.2 | 35.6  | 27.9 |
| bc512   | Latency512                    | 652 B          | 26.6 | 28.0 | 29.7 | 36.3  | 28.3 |
| bc1024  | Lat64 + Lat128 + SharedBuffer | 1164 B         | 25.8 | 27.9 | 29.4 | 35.5  | 28.3 |
| bc4096  | Lat64 + Lat128 + SharedBuffer | 4236 B         | 28.2 | 30.8 | 33.4 | 43.2  | 31.1 |
| bc65536 | u64 + Lat128 + SharedBuffer   | 65676 B        | 56.9 | 59.2 | 66.9 | 89.9  | 60.9 |

> Measured in December 2026 on Windows 11 Pro with default settings: cores not pinned, no
> network tuning. Values are the median of 10 consecutive runs per mode.
> Windows OWT is approximately 3.6× higher than Linux at the same hardware (bc64 P50: 27.1 vs 7.6 μs).
> The Windows TCP loopback stack has higher per-message overhead than Linux.
> No bimodal distribution – the P50 of every run stays within ±1.4 μs of the mode median.
> Raw data: [`areg-latency-benchmark-win-20261207.csv`](./areg-latency-benchmark-win-20261207.csv).

---

## 5. Round-Trip Latency Results (RTT, `ppX` modes)

Configuration: `count=5000`, `warmup=1000`, T=0. Linux and Windows: 10 runs per mode,
all modes in one session, without restarting `mtrouter`, provider and consumer; each value is the median
of the 10 runs (§2.1).
All values in **μs**.

### 5.1 Linux – Ubuntu 26.04 LTS (Performance mode, i7-13700H, 32 GB DDR5-5200, bare TTY)

| Mode    | Payload struct                | Request / Response total | Min  | P50  | P95  | P99  | Mean |
|---------|-------------------------------|--------------------------|------|------|------|------|------|
| pp0     | None                          | 140 / 148 B              | 14.4 | 15.0 | 15.7 | 17.8 | 15.2 |
| pp8     | Latency8                      | 148 / 156 B              | 14.4 | 14.8 | 15.6 | 17.4 | 15.3 |
| pp16    | Latency16                     | 156 / 164 B              | 14.4 | 15.3 | 16.2 | 18.2 | 15.5 |
| pp32    | Latency32                     | 172 / 180 B              | 14.5 | 15.1 | 16.0 | 18.1 | 15.2 |
| pp64    | Latency64                     | 204 / 212 B              | 14.4 | 15.0 | 15.9 | 18.3 | 15.2 |
| pp128   | Latency128                    | 268 / 276 B              | 15.4 | 16.0 | 17.3 | 18.4 | 16.4 |
| pp512   | Latency512                    | 652 / 660 B              | 15.7 | 17.2 | 20.8 | 25.9 | 17.5 |
| pp1024  | Lat64 + Lat128 + SharedBuffer | 1164 / 1172 B            | 15.9 | 16.7 | 18.2 | 21.5 | 17.2 |
| pp4096  | Lat64 + Lat128 + SharedBuffer | 4236 / 4244 B            | 17.8 | 18.9 | 20.9 | 22.7 | 19.4 |
| pp65536 | u64 + Lat128 + SharedBuffer   | 65676 / 65684 B          | 64.6 | 67.1 | 69.0 | 73.2 | 67.5 |

> Measured in December 2026 on Ubuntu 26.04 from a bare TTY, **Performance** power profile:
> cores not pinned, no network tuning. Values are the median of 10 runs per mode, taken
> in one session for all modes, without restarting `mtrouter`, provider and consumer (§2.1). `pp256` was not measured.
> A few single runs read up to twice the median, four of them in `pp512`, which lifts its P95
> and P99 above those of `pp1024`; the median of ten keeps them from moving P50.
> Raw data: [`areg-latency-benchmark-linux-20261207.csv`](./areg-latency-benchmark-linux-20261207.csv).

### 5.2 macOS – Apple M3 Pro, 32 GB LPDDR5

| Mode    | Payload struct                | Request / Response total | Min  | P50  | P95   | P99   |
|---------|-------------------------------|--------------------------|------|------|-------|-------|
| pp0     | None                          | 140 / 148 B              | 46.4 | 63.3 | 74.8  | 78.1  |
| pp64    | Latency64                     | 204 / 212 B              | 46.0 | 62.5 | 74.6  | 78.3  |
| pp128   | Latency128                    | 268 / 276 B              | 48.1 | 65.4 | 75.7  | 79.0  |
| pp256   | Latency256                    | 396 / 404 B              | 47.8 | 66.2 | 76.6  | 80.0  |
| pp512   | Latency512                    | 652 / 660 B              | 48.8 | 69.5 | 78.0  | 81.0  |
| pp1024  | Lat64 + Lat128 + SharedBuffer | 1164 / 1172 B            | 47.9 | 65.5 | 75.7  | 79.0  |
| pp4096  | Lat64 + Lat128 + SharedBuffer | 4236 / 4244 B            | 49.5 | 70.3 | 78.6  | 81.8  |
| pp65536 | u64 + Lat128 + SharedBuffer   | 65676 / 65684 B          | 82.1 | 95.9 | 102.2 | 106.0 |

> macOS P99 is extremely stable: pp65536 P99 spread = 0.8 μs across 8 runs.
> Consistent with native SSD, well-behaved macOS scheduler.
> On Linux the pp65536 P99 of the 10 runs spans 19.2 μs (§5.1).

### 5.3 Windows 11 – i7-13700H, 32 GB DDR5-5200

| Mode    | Payload struct                | Request / Response total | Min   | P50   | P95   | P99   | Mean  |
|---------|-------------------------------|--------------------------|-------|-------|-------|-------|-------|
| pp0     | None                          | 140 / 148 B              | 52.6  | 54.0  | 57.9  | 72.8  | 54.9  |
| pp8     | Latency8                      | 148 / 156 B              | 52.9  | 54.1  | 56.8  | 69.9  | 54.8  |
| pp16    | Latency16                     | 156 / 164 B              | 52.6  | 53.9  | 57.2  | 73.7  | 54.7  |
| pp32    | Latency32                     | 172 / 180 B              | 52.7  | 54.0  | 56.4  | 68.3  | 54.7  |
| pp64    | Latency64                     | 204 / 212 B              | 52.4  | 54.3  | 56.7  | 69.1  | 55.0  |
| pp128   | Latency128                    | 268 / 276 B              | 53.5  | 54.9  | 59.5  | 80.1  | 56.1  |
| pp512   | Latency512                    | 652 / 660 B              | 55.0  | 56.7  | 62.6  | 80.8  | 58.0  |
| pp1024  | Lat64 + Lat128 + SharedBuffer | 1164 / 1172 B            | 54.5  | 55.8  | 60.3  | 78.4  | 56.8  |
| pp4096  | Lat64 + Lat128 + SharedBuffer | 4236 / 4244 B            | 57.5  | 60.6  | 64.9  | 85.6  | 61.4  |
| pp65536 | u64 + Lat128 + SharedBuffer   | 65676 / 65684 B          | 120.5 | 142.4 | 206.0 | 241.5 | 154.7 |

> Measured in December 2026 on Windows 11 Pro with default settings: cores not pinned, no
> network tuning. Values are the median of 10 consecutive runs per mode (20 for `pp8`).
> Windows RTT is approximately 3.6× higher than Linux at the same hardware (pp64 P50: 54.3 vs 15.0 μs).
> No bimodal distribution – up to 4 KB the P50 of every run stays within ±1.8 μs of the mode median.
> pp65536 shows higher tail (P99 242 μs) and a wider run-to-run P50 spread (128–149 μs) due to
> TCP segmentation overhead on the Windows loopback stack.
> Raw data: [`areg-latency-benchmark-win-20261207.csv`](./areg-latency-benchmark-win-20261207.csv).

---

## 6. Latency Inside One Process (31_loclatency)

Configuration: `count=5000`, `warmup=1000`, 10 repeats per mode and topology; each value is the
median of the 10 repeats. `same`: provider and consumer in **one** component thread, no thread
wake-up. `cross`: provider and consumer in **two** component threads, one wake-up per message
(two per round trip). No router, no socket. All values in **μs**. Each sample contains two
clock readings, ~18 ns each on Linux and ~13 ns on Windows; on the `same` topology that is a
visible share.

### 6.1 Linux – Ubuntu 26.04 LTS (Performance mode, i7-13700H, 32 GB DDR5-5200)

| Mode    | Payload  | Same Min | Same P50 | Same P99 | Cross Min | Cross P50 | Cross P99 |
|---------|----------|----------|----------|----------|-----------|-----------|-----------|
| bc0     | 0 B      | 0.15     | 0.16     | 0.18     | 1.31      | 1.53      | 1.78      |
| bc8     | 8 B      | 0.16     | 0.17     | 0.18     | 1.29      | 1.53      | 1.77      |
| bc16    | 16 B     | 0.16     | 0.17     | 0.19     | 1.32      | 1.53      | 1.79      |
| bc32    | 32 B     | 0.17     | 0.18     | 0.20     | 1.34      | 1.54      | 2.00      |
| bc64    | 64 B     | 0.19     | 0.20     | 0.22     | 1.37      | 1.56      | 1.83      |
| bc128   | 128 B    | 0.21     | 0.22     | 0.24     | 1.40      | 1.61      | 2.11      |
| bc256   | 256 B    | 0.26     | 0.27     | 0.29     | 1.48      | 1.73      | 2.10      |
| bc512   | 512 B    | 0.36     | 0.38     | 0.41     | 1.56      | 1.82      | 2.30      |
| bc1024  | 1 024 B  | 0.29     | 0.31     | 0.33     | 1.53      | 1.76      | 2.24      |
| bc4096  | 4 096 B  | 0.33     | 0.35     | 0.38     | 1.92      | 2.19      | 2.77      |
| bc65536 | 65 536 B | 2.17     | 2.22     | 2.31     | 5.62      | 6.75      | 8.88      |
| pp0     | 0 B      | 0.33     | 0.34     | 0.36     | 2.76      | 3.05      | 3.88      |
| pp8     | 8 B      | 0.33     | 0.34     | 0.37     | 2.77      | 3.02      | 4.12      |
| pp16    | 16 B     | 0.34     | 0.35     | 0.38     | 2.77      | 3.03      | 4.26      |
| pp32    | 32 B     | 0.37     | 0.38     | 0.41     | 2.73      | 3.05      | 3.90      |
| pp64    | 64 B     | 0.41     | 0.42     | 0.45     | 2.79      | 3.10      | 3.95      |
| pp128   | 128 B    | 0.45     | 0.47     | 0.49     | 2.83      | 3.20      | 4.04      |
| pp256   | 256 B    | 0.56     | 0.59     | 0.63     | 2.91      | 3.32      | 4.35      |
| pp512   | 512 B    | 0.80     | 0.83     | 0.89     | 3.11      | 3.50      | 4.41      |
| pp1024  | 1 024 B  | 0.64     | 0.67     | 0.72     | 3.04      | 3.42      | 4.67      |
| pp4096  | 4 096 B  | 0.77     | 0.80     | 0.87     | 3.85      | 4.18      | 5.39      |
| pp65536 | 65 536 B | 5.35     | 5.47     | 6.48     | 11.56     | 13.88     | 17.09     |

> Measured on 10 December 2026 on Ubuntu 26.04 from a bare TTY, **Performance** power
> profile, cores not pinned. Started with `tools/intern/run-benchmarks.py 31`.
> Raw data: [`areg-local-benchmark-linux-20261210.csv`](./areg-local-benchmark-linux-20261210.csv).
> - **One thread wake-up costs ~1.4 μs:** `cross` minus `same`, for example bc0 P50 1.53 − 0.16 μs.
> - **Leaving the process costs ~6 μs one way and ~12 μs per round trip:** bc0 P50 7.7 μs between
>   two processes (§4.1) against 1.53 μs between two threads; pp0 15.0 μs (§5.1) against 3.05 μs.
> - `bc512` and `pp512` are slower than `bc1024` and `pp1024`: up to 512 bytes the payload is
>   nested structures with text, from 1024 bytes one block of memory
>   ([example ReadMe](./../../examples/31_loclatency/ReadMe.md#things-to-keep-in-mind-when-you-compare-numbers)).

### 6.2 Windows 11 – same i7-13700H, 32 GB DDR5-5200

| Mode    | Payload  | Same Min | Same P50 | Same P99 | Cross Min | Cross P50 | Cross P99 |
|---------|----------|----------|----------|----------|-----------|-----------|-----------|
| bc0     | 0 B      | 0.10     | 0.20     | 0.20     | 0.30      | 0.40      | 0.50      |
| bc8     | 8 B      | 0.10     | 0.20     | 0.20     | 0.30      | 0.40      | 0.50      |
| bc16    | 16 B     | 0.10     | 0.20     | 0.20     | 0.30      | 0.40      | 0.50      |
| bc32    | 32 B     | 0.10     | 0.20     | 0.20     | 0.30      | 0.40      | 0.50      |
| bc64    | 64 B     | 0.20     | 0.20     | 0.30     | 0.30      | 0.40      | 0.60      |
| bc128   | 128 B    | 0.20     | 0.20     | 0.30     | 0.30      | 0.50      | 0.60      |
| bc256   | 256 B    | 0.20     | 0.30     | 0.30     | 0.40      | 0.50      | 0.70      |
| bc512   | 512 B    | 0.30     | 0.40     | 0.50     | 0.55      | 0.70      | 0.85      |
| bc1024  | 1 024 B  | 0.20     | 0.30     | 0.40     | 0.50      | 0.60      | 0.80      |
| bc4096  | 4 096 B  | 0.30     | 0.40     | 0.50     | 0.90      | 1.00      | 1.20      |
| bc65536 | 65 536 B | 2.20     | 2.30     | 2.80     | 5.30      | 6.10      | 7.30      |
| pp0     | 0 B      | 0.30     | 0.40     | 0.40     | 0.60      | 0.70      | 0.80      |
| pp8     | 8 B      | 0.30     | 0.40     | 0.40     | 0.60      | 0.70      | 0.80      |
| pp16    | 16 B     | 0.30     | 0.40     | 0.40     | 0.60      | 0.70      | 0.80      |
| pp32    | 32 B     | 0.30     | 0.40     | 0.50     | 0.70      | 0.80      | 0.80      |
| pp64    | 64 B     | 0.40     | 0.40     | 0.50     | 0.70      | 0.80      | 0.90      |
| pp128   | 128 B    | 0.50     | 0.50     | 0.60     | 0.75      | 0.90      | 0.95      |
| pp256   | 256 B    | 0.60     | 0.70     | 0.80     | 0.90      | 1.05      | 1.20      |
| pp512   | 512 B    | 1.00     | 1.10     | 1.10     | 1.20      | 1.40      | 1.50      |
| pp1024  | 1 024 B  | 0.70     | 0.70     | 0.80     | 1.05      | 1.10      | 1.20      |
| pp4096  | 4 096 B  | 0.80     | 1.00     | 1.10     | 1.90      | 2.10      | 2.40      |
| pp65536 | 65 536 B | 5.70     | 5.90     | 42.30    | 9.50      | 20.55     | 80.35     |

> Measured on 10 December 2026 on Windows 11 Pro from PowerShell, AC power, power mode
> **Best performance**, cores not pinned. Started with `tools/intern/run-benchmarks.py 31`.
> Raw data: [`areg-local-benchmark-win-20261210.csv`](./areg-local-benchmark-win-20261210.csv).
> - **The Windows clock counts in steps of 100 ns:** every single sample is a multiple of
>   0.1 μs, so values below ~0.5 μs show how many steps a message took, not more. A median of
>   ten repeats can fall between two steps (0.55). The `mean_us` column of the raw data is finer:
>   bc0 `same` 0.17 μs, `cross` 0.40 μs.
> - **Crossing to another thread costs ~0.2 μs one way and ~0.3 μs per round trip:** `cross`
>   minus `same`, bc0 P50 0.40 − 0.20 μs, pp0 P50 0.70 − 0.40 μs. On Linux the same machine
>   needs ~1.4 μs one way (§6.1).
> - **Leaving the process costs ~27 μs one way and ~53 μs per round trip:** bc0 P50 27.3 μs
>   between two processes (§4.3) against 0.40 μs between two threads; pp0 54.0 μs (§5.3)
>   against 0.70 μs.
> - **The 64 KB modes have a wide tail:** in four sessions of the same day, `pp65536` `cross`
>   read P99 27–80 μs while its P50 stayed at 20.1–20.6 μs. Every other P50 moved by at most
>   two clock steps (0.2 μs).

### 6.3 macOS

Not measured yet.

---

## 7. Payload Sensitivity

areg-sdk latency is nearly flat from 140 B to 4 KB. Framework overhead (routing,
dispatch, thread wakeup) dominates – payload serialization adds minimal overhead
for messages below the TCP segment boundary (~1460 B).

### Linux OWT (bc modes, Min values)

| Total msg size    | Min (μs) | Delta from bc0   |
|-------------------|----------|-------------------|
| 140 B (bc0)       | 7.2      | baseline          |
| 148 B (bc8)       | 7.3      | +0.1 μs           |
| 156 B (bc16)      | 7.3      | +0.1 μs           |
| 172 B (bc32)      | 7.3      | +0.1 μs           |
| 204 B (bc64)      | 7.3      | +0.1 μs           |
| 268 B (bc128)     | 7.4      | +0.2 μs           |
| 652 B (bc512)     | 7.7      | +0.5 μs (+7%)     |
| 1164 B (bc1024)   | 7.7      | +0.5 μs (+7%)     |
| 4236 B (bc4096)   | 8.7      | +1.5 μs (+21%)    |
| 65676 B (bc65536) | 32.1     | +24.9 μs (+346%)  |

From 204 B (bc64) to 4236 B (bc4096) (~21× size increase): Min increases 1.4 μs.
Up to 1 KB the payload adds at most 0.5 μs to Min.
The jump at 65 KB is due to TCP segmentation: a 65 KB message requires approximately
45 TCP segments (at 1460 B MTU), each requiring a separate kernel write.

### macOS OWT (bc modes, Min values)

macOS shows similarly flat sensitivity from 140 B to 4 KB (+1.5 μs over 30×),
with the same TCP-segmentation jump at 65 KB (+20.2 μs from bc4096 to bc65536).

---

## 8. Throughput Results (23_pubdatarate)

> Data rates are in decimal units: 1 GB/s = 10⁹ bytes per second, the unit `mtrouter`, `23_pubservice` and `23_pubclient` print. Figures measured before December 2026 were read from consoles that printed 2²⁰-byte megabytes and are converted here (× 1.048576).

### 8.1 Linux – Ubuntu 26.04 LTS (Performance mode, i7-13700H, 32 GB DDR5-5200, bare TTY)

| Metric        | Payload | Peak            | Sustained       |
|---------------|---------|-----------------|-----------------|
| Message rate  | ~0.5 KB | **~5.0M msg/s** | **~3.8M msg/s** |
| Data rate     | ~3 MB   | **~8.3 GB/s**   | **~5.9 GB/s**   |

Measured in December 2026 at the consumer, on Ubuntu 26.04 from a bare TTY with the
**Performance** power profile: no network tuning, cores not pinned. Peak is the best one-second
reading; sustained is the highest rate that held stable: 5.88 GB/s for 240 s and 3.76M msg/s
for 180 s. See the two tables below and the
[measurement rules](./08g-benchmark-measurement-rules.md#33-published-values).

#### Data rate by channel count (December 2026)

Provider settings `-w=1024 -h=1024 -l=1024 -t=25 -c=<N>`: one 1024×1024 frame per message,
3,145,772 bytes per block. Each extra channel asks for 0.12 GB/s more. One test per setting,
two for `-c=57` and `-c=58`. Rates are the bytes delivered to `23_pubclient` per second, recorded
with `23_pubclient -f=auto`. 1 GB = 10⁹ bytes. Test lengths are rounded to the minute; the raw
CSV holds the exact lengths and bytes per second.

| `-c` | Target GB/s | Mean GB/s | % of target | Slowest 1 s | Fastest 1 s | CV %  | Msg/s mean | Run   | Verdict  |
|------|-------------|-----------|-------------|-------------|-------------|-------|------------|-------|----------|
| 49   | 5.88        | **5.88**  | **100.0**   | 5.84        | 5.92        | 0.14  | 1869       | 240 s | stable   |
| 50   | 6.00        | 5.56      | 92.6        | 4.96        | 6.06        | 7.07  | 1767       | 120 s | variable |
| 51   | 6.12        | 5.67      | 92.6        | 5.00        | 6.19        | 7.52  | 1801       | 120 s | variable |
| 52   | 6.24        | 5.83      | 93.4        | 5.21        | 6.36        | 7.46  | 1853       | 60 s  | variable |
| 53   | 6.36        | 5.74      | 90.3        | 5.25        | 6.46        | 8.61  | 1825       | 60 s  | variable |
| 54   | 6.48        | 5.80      | 89.5        | 5.31        | 6.51        | 8.80  | 1844       | 60 s  | variable |
| 55   | 6.60        | 5.66      | 85.7        | 5.12        | 6.72        | 8.92  | 1798       | 60 s  | variable |
| 56   | 6.72        | 5.74      | 85.4        | 5.17        | 6.73        | 9.36  | 1824       | 60 s  | variable |
| 57   | 6.84        | 5.89      | 86.1        | 5.32        | 6.94        | 8.71  | 1873       | 60 s  | variable |
| 57   | 6.84        | 5.95      | 87.0        | 5.30        | 6.91        | 9.66  | 1891       | 60 s  | variable |
| 58   | 6.96        | 5.86      | 84.2        | 5.45        | 7.01        | 9.21  | 1863       | 60 s  | variable |
| 58   | 6.96        | 5.74      | 82.4        | 5.24        | 6.99        | 8.20  | 1823       | 60 s  | variable |
| 59   | 7.08        | 5.97      | 84.4        | 5.35        | 7.12        | 9.88  | 1899       | 60 s  | variable |
| 60   | 7.20        | 6.10      | 84.7        | 5.47        | 7.26        | 9.33  | 1939       | 60 s  | variable |
| 61   | 7.32        | 5.90      | 80.6        | 5.47        | 7.35        | 8.79  | 1874       | 60 s  | variable |
| 62   | 7.44        | 6.16      | 82.8        | 5.52        | 7.45        | 10.22 | 1959       | 60 s  | variable |
| 63   | 7.56        | 6.13      | 81.1        | 5.58        | 7.33        | 7.59  | 1948       | 60 s  | variable |
| 64   | 7.68        | 6.18      | 80.4        | 5.37        | 7.71        | 10.13 | 1964       | 60 s  | variable |
| 65   | 7.80        | 6.48      | 83.1        | 5.93        | 7.73        | 6.67  | 2059       | 60 s  | variable |
| 66   | 7.92        | 6.04      | 76.3        | 5.32        | 7.13        | 8.86  | 1921       | 60 s  | variable |
| 67   | 8.04        | 6.10      | 75.9        | 5.35        | 7.21        | 8.82  | 1940       | 60 s  | variable |
| 68   | 8.16        | 6.48      | 79.4        | 5.28        | **8.31**    | 14.80 | 2059       | 60 s  | variable |
| 69   | 8.28        | 6.12      | 73.9        | 5.29        | 7.12        | 8.80  | 1945       | 60 s  | variable |
| 70   | 8.40        | 6.33      | 75.3        | 5.55        | 7.35        | 9.02  | 2011       | 60 s  | variable |

> **CV** is the coefficient of variation of the per-second rate: up to 5 % is `stable`,
> up to 15 % `variable`, above that `unstable`.
>
> - ✅ **Up to 5.88 GB/s the consumer keeps up with the provider**: 100.0 % of the target for
>   240 s with a CV of 0.14 %.
> - 📈 **Above that the mean stops following the target**: the next step, `-c=50`, already
>   delivers 92.6 %, and the mean stays at 5.56–6.48 GB/s while the target rises to 8.40 GB/s.
> - ⚡ **Single seconds reach 8.31 GB/s** at `-c=68`; the slowest second of the tests above
>   5.88 GB/s is 4.96–5.93 GB/s.
> - 🟢 **No test had a second without data** (`stall_s` = 0 in all 24).
> - The tests above 5.88 GB/s were stopped once the rate was clearly not going to recover
>   (2 minutes at most); their figures describe that span only.
> - The consumer does not count the message headers; at this block size they are under 0.01 % of
>   the bytes.
>
> Raw data: [`areg-datarate-benchmark-linux-20261207.csv`](./areg-datarate-benchmark-linux-20261207.csv).

#### Message rate by setting (December 2026)

Provider settings `-w=128 -h=128 -l=1 -t=<T> -c=<N>`: one 128-pixel line per message,
428 bytes per block. Each channel asks for 10⁹ / (128 × T) messages per second: 312.5K at
`-t=25`. One test per setting, sorted by the asked rate. Rates are the messages delivered to
`23_pubclient` per second, recorded with `23_pubclient -f=auto`. Test lengths are rounded to the
minute; the raw CSV holds the exact lengths.

| `-t` | `-c` | Target msg/s | Mean msg/s | % of target | Slowest 1 s | Fastest 1 s | CV %  | GB/s mean | Run   | Verdict  |
|------|------|--------------|------------|-------------|-------------|-------------|-------|-----------|-------|----------|
| 25   | 11   | 3.44M        | 3.49M      | 101.5       | 3.42M       | 3.74M       | 1.50  | 1.49      | 240 s | stable   |
| 24   | 11   | 3.58M        | 3.41M      | 95.2        | 3.02M       | 4.07M       | 6.92  | 1.46      | 180 s | variable |
| 26   | 12   | 3.61M        | 3.36M      | 93.2        | 2.85M       | 3.90M       | 6.00  | 1.44      | 180 s | variable |
| 25   | 12   | 3.75M        | **3.76M**  | **100.3**   | 3.64M       | 3.95M       | 1.34  | 1.61      | 180 s | stable   |
| 25   | 13   | 4.06M        | 3.38M      | 83.2        | 2.97M       | 4.22M       | 7.04  | 1.45      | 120 s | variable |
| 25   | 14   | 4.38M        | 3.75M      | 85.8        | 3.26M       | 4.48M       | 10.90 | 1.61      | 120 s | variable |
| 25   | 15   | 4.69M        | 3.49M      | 74.5        | 2.87M       | 4.85M       | 16.99 | 1.50      | 60 s  | unstable |
| 25   | 16   | 5.00M        | 4.01M      | 80.3        | 3.41M       | **4.99M**   | 11.25 | 1.72      | 60 s  | variable |
| 25   | 18   | 5.63M        | 3.74M      | 66.6        | 2.88M       | 4.86M       | 13.91 | 1.60      | < 60 s | variable |

> - ✅ **Up to 3.75M msg/s the consumer keeps up with the provider**: two stable tests of 3 and
>   4 minutes at 100.3 % and 101.5 % of the target, the highest at **3.76M msg/s** (1.61 GB/s).
> - 〰️ **Two settings that ask slightly less**, `-t=24 -c=11` and `-t=26 -c=12`, were `variable`
>   over 3 minutes, at 93–95 % of the target.
> - 📈 **Above 3.75M msg/s the mean stops following the target**: it stays at 3.38–4.01M msg/s
>   while the target rises to 5.63M msg/s, and no such test is `stable`.
> - ⚡ **Single seconds reach 4.99M msg/s** at `-c=16`; the slowest second of the tests above
>   3.75M msg/s is 2.87–3.41M msg/s.
> - 🟢 **No test had a second without data** (`stall_s` = 0 in all nine).
> - The tests above 3.75M msg/s were stopped once the rate was clearly not going to recover
>   (2 minutes at most); their figures describe that span only.
>
> Raw data: [`areg-msgrate-benchmark-linux-20261207.csv`](./areg-msgrate-benchmark-linux-20261207.csv).

### 8.2 macOS – Apple M3 Pro, 32 GB LPDDR5

| Metric | Payload | Sustained rate |
|--------|---------|---------------|
| Message rate | ~0.5 KB | **~2.5M msg/s** |
| Data rate | ~3 MB | **~7.0–7.3 GB/s** |

Higher sustained data rate than Linux (7.0–7.3 vs 5.88 GB/s); lower message rate (2.5M vs
3.76M msg/s sustained).

### 8.3 Windows 11 – i7-13700H, 32 GB DDR5-5200

| Metric        | Payload | Peak            | Sustained       |
|---------------|---------|-----------------|-----------------|
| Message rate  | ~0.5 KB | **~3.7M msg/s** | **~2.4M msg/s** |
| Data rate     | ~3 MB   | **~3.2 GB/s**   | **~2.4 GB/s**   |

Measured in December 2026 at the consumer, with default Windows settings: no network tuning,
cores not pinned. Peak is the best one-second reading; sustained is the highest rate that held
stable: 2.39 GB/s for 180 s and 2.44M msg/s for 240 s. See the two tables below and the
[measurement rules](./08g-benchmark-measurement-rules.md#33-published-values).

Windows sustained data rate is approximately 2.5× lower than Linux sustained (2.39 vs 5.88 GB/s).

#### Data rate by channel count (December 2026)

Provider settings `-w=1024 -h=1024 -l=1024 -t=25 -c=<N>`: one 1024×1024 frame per message,
3,145,772 bytes per block. Each extra channel asks for 0.12 GB/s more. One test per setting.
Rates are the bytes delivered to `23_pubclient` per second, recorded with
`23_pubclient -f=auto`. 1 GB = 10⁹ bytes. Test lengths are rounded to the minute; the raw CSV
holds the exact lengths and bytes per second.

| `-c` | Target GB/s | Mean GB/s | % of target | Slowest 1 s | Fastest 1 s | CV %  | Msg/s mean | Run   | Verdict  |
|------|-------------|-----------|-------------|-------------|-------------|-------|------------|-------|----------|
| 19   | 2.28        | 2.28      | 100.0       | 2.26        | 2.30        | 0.19  | 725        | 180 s | stable   |
| 20   | 2.40        | **2.39**  | **99.8**    | 2.27        | 2.45        | 1.04  | 761        | 180 s | stable   |
| 21   | 2.52        | 2.28      | 90.4        | 1.79        | 2.55        | 11.53 | 724        | 120 s | variable |
| 22   | 2.64        | 2.36      | 89.2        | 1.87        | 2.65        | 12.64 | 749        | 120 s | variable |
| 23   | 2.76        | 2.26      | 81.8        | 1.88        | 2.77        | 14.85 | 718        | 120 s | variable |
| 24   | 2.88        | 2.35      | 81.6        | 1.94        | 2.88        | 15.60 | 747        | 120 s | unstable |
| 25   | 3.00        | 2.23      | 74.4        | 1.81        | 3.00        | 16.15 | 710        | 120 s | unstable |
| 26   | 3.12        | 2.07      | 66.2        | 1.82        | 2.65        | 7.86  | 657        | 60 s  | variable |
| 27   | 3.24        | 2.32      | 71.5        | 1.94        | 3.17        | 16.85 | 736        | 60 s  | unstable |
| 28   | 3.36        | 2.36      | 70.3        | 2.01        | **3.18**    | 14.21 | 751        | 60 s  | variable |

> **CV** is the coefficient of variation of the per-second rate: up to 5 % is `stable`,
> up to 15 % `variable`, above that `unstable`.
>
> - ✅ **Up to 2.40 GB/s the consumer keeps up with the provider**: 2.28 GB/s at 100.0 % of the
>   target and 2.39 GB/s at 99.8 %, each for 180 s with a CV of 1 % or less.
> - 📈 **Above that the mean stops following the target**: it stays at 2.07–2.36 GB/s while the
>   target rises to 3.36 GB/s, and the per-second rate swings more.
> - ⚡ **Single seconds reach 3.00–3.18 GB/s** at `-c=25`, `-c=27` and `-c=28`; the slowest
>   second of the same tests is 1.81–2.01 GB/s.
> - 🟢 **No test had a second without data** (`stall_s` = 0 in all ten).
> - The tests above 2.40 GB/s were stopped once the rate was clearly not going to recover
>   (60–120 s); their figures describe that span only.
> - The consumer does not count the message headers; at this block size they are under 0.01 % of
>   the bytes, so the figures are comparable with the `mtrouter` figures of the other platforms.
>
> Raw data: [`areg-datarate-benchmark-win-20261207.csv`](./areg-datarate-benchmark-win-20261207.csv).

#### Message rate by setting (December 2026)

Provider settings `-w=128 -h=128 -l=1 -t=<T> -c=<N>`: one 128-pixel line per message,
428 bytes per block. Each channel asks for 10⁹ / (128 × T) messages per second: 312.5K at
`-t=25`. One test per setting, sorted by the asked rate. Rates are the messages delivered to
`23_pubclient` per second, recorded with `23_pubclient -f=auto`. Test lengths are rounded to the
minute; the raw CSV holds the exact lengths.

| `-t` | `-c` | Target msg/s | Mean msg/s | % of target | Slowest 1 s | Fastest 1 s | CV %  | GB/s mean | Run   | Verdict  |
|------|------|--------------|------------|-------------|-------------|-------------|-------|-----------|-------|----------|
| 25   | 7    | 2.19M        | 2.18M      | 99.7        | 2.12M       | 2.18M       | 0.22  | 0.93      | 300 s | stable   |
| 27   | 8    | 2.31M        | 2.30M      | 99.2        | 1.93M       | 2.32M       | 1.82  | 0.98      | 360 s | stable   |
| 26   | 8    | 2.40M        | 2.40M      | 99.7        | 2.39M       | 2.41M       | 0.11  | 1.03      | 240 s | stable   |
| 25   | 8    | 2.50M        | **2.44M**  | **97.8**    | 2.13M       | 2.51M       | 3.94  | 1.05      | 240 s | stable   |
| 31   | 10   | 2.52M        | 2.47M      | 98.0        | 2.22M       | 2.72M       | 7.04  | 1.06      | 240 s | variable |
| 25   | 9    | 2.81M        | 2.41M      | 85.6        | 2.17M       | 2.82M       | 7.86  | 1.03      | 180 s | variable |
| 25   | 10   | 3.13M        | 2.53M      | 81.1        | 2.22M       | 3.12M       | 11.47 | 1.08      | 120 s | variable |
| 25   | 11   | 3.44M        | 2.48M      | 72.2        | 2.06M       | 3.43M       | 14.20 | 1.06      | 60 s  | variable |
| 25   | 12   | 3.75M        | 2.40M      | 63.9        | 2.11M       | **3.74M**   | 14.15 | 1.03      | 60 s  | variable |
| 25   | 14   | 4.38M        | 2.48M      | 56.6        | 2.16M       | 3.44M       | 12.56 | 1.06      | 60 s  | variable |
| 25   | 16   | 5.00M        | 2.70M      | 53.9        | 2.33M       | 3.53M       | 12.74 | 1.15      | 60 s  | variable |

> - ✅ **Up to 2.5M msg/s the consumer keeps up with the provider**: four stable tests of 4 to
>   6 minutes, 97.8–99.7 % of the target, the highest at **2.44M msg/s** (1.05 GB/s).
> - 📈 **Above that the mean stops following the target**: it stays at 2.40–2.70M msg/s while
>   the target rises to 5.0M msg/s, and every such test is `variable`.
> - ⚡ **Single seconds reach 3.74M msg/s** at `-c=12`; the slowest second of the tests
>   above 2.5M msg/s is 2.06–2.33M msg/s.
> - 🟢 **No test had a second without data** (`stall_s` = 0 in all eleven).
>
> Raw data: [`areg-msgrate-benchmark-win-20261207.csv`](./areg-msgrate-benchmark-win-20261207.csv).

---

## 9. Cross-Platform Summary

### OWT Latency (bc64, 204 B)

| Platform         | Min         | P50         | P95         | P99         | Mean        |
|------------------|-------------|-------------|-------------|-------------|-------------|
| **Linux Ubuntu** ¹ | **7.3 μs** | **7.6 μs** | **7.8 μs** | **9.0 μs** | **7.6 μs** |
| **macOS M3 Pro** | 21.6 μs     | 31.4 μs     | 37.8 μs     | 40.6 μs     | 31.6 μs     |
| **Windows 11** ² | 25.2 μs     | 27.1 μs     | 29.9 μs     | 35.6 μs     | 27.7 μs     |

¹ Measured in December 2026 from a bare TTY, cores not pinned; see §4.1. Raw data: [`areg-latency-benchmark-linux-20261207.csv`](./areg-latency-benchmark-linux-20261207.csv).
² Measured in December 2026; see §4.3. Raw data: [`areg-latency-benchmark-win-20261207.csv`](./areg-latency-benchmark-win-20261207.csv).

### RTT Latency (pp64, 204+212 B)

| Platform         | Min         | P50         | P95         | P99         |
|------------------|-------------|-------------|-------------|-------------|
| **Linux Ubuntu** ¹ | **14.4 μs** | **15.0 μs** | **15.9 μs** | **18.3 μs** |
| **macOS M3 Pro** | 46.0 μs     | 62.5 μs     | 74.6 μs     | 78.3 μs     |
| **Windows 11** ² | 52.4 μs     | 54.3 μs     | 56.7 μs     | 69.1 μs     |

¹ Measured in December 2026 from a bare TTY, cores not pinned; see §5.1. Raw data: [`areg-latency-benchmark-linux-20261207.csv`](./areg-latency-benchmark-linux-20261207.csv).
² Measured in December 2026; see §5.3. Raw data: [`areg-latency-benchmark-win-20261207.csv`](./areg-latency-benchmark-win-20261207.csv).

### Throughput

| Platform         | Msg/s peak | Msg/s sustained | Data rate peak | Data rate sustained |
|------------------|------------|-----------------|----------------|---------------------|
| **Linux Ubuntu** ¹ | **~5.0M** | **~3.8M**     | **~8.3 GB/s**  | ~5.9 GB/s           |
| **macOS M3 Pro** | ~3.0M      | ~2.5M           | ~7.3 GB/s      | **~6.8 GB/s**       |
| **Windows 11** ² | ~3.7M      | ~2.4M           | ~3.2 GB/s      | ~2.4 GB/s           |

Decimal units, 1 GB = 10⁹ bytes; earlier figures converted, see §8.
¹ Measured in December 2026 at the consumer, from a bare TTY, cores not pinned; see §8.1. Raw data:
[data rate](./areg-datarate-benchmark-linux-20261207.csv), [message rate](./areg-msgrate-benchmark-linux-20261207.csv).
² Measured in December 2026 at the consumer, default settings; see §8.3. Raw data:
[data rate](./areg-datarate-benchmark-win-20261207.csv), [message rate](./areg-msgrate-benchmark-win-20261207.csv).

### Platform Profiles

**Linux** (bare TTY, cores not pinned) offers the lowest OWT Min and RTT Min latency (7.3 μs / 14.4 μs),
the lowest P99 of all three platforms (9.0 μs bc64 OWT), the highest message rate (3.76M msg/s
sustained, 4.99M msg/s peak) and the highest peak data rate (8.31 GB/s). Its sustained data rate
is 5.88 GB/s.

**macOS M3 Pro** offers the highest *sustained* data rate of the three platforms. The higher P50
latency vs Linux reflects macOS TCP stack per-packet overhead.

**Windows 11** has the highest OWT Min and RTT Min latency (25.2 μs / 52.4 μs) and the lowest *sustained* data rate,
measured with default settings and no network tuning.
The data rate holds 2.39 GB/s stable; asking for more does not lift the mean (2.07–2.36 GB/s),
with single seconds up to 3.18 GB/s. The message rate holds 2.44M msg/s stable for 4 minutes,
with single seconds up to 3.74M msg/s. Suitable for Windows-native production deployments.

---

## 10. Brief Competitive Context

The following comparisons use **only publicly available, measured benchmark data**.
All areg-sdk numbers above include full service dispatch, routing, serialization, and deserialization.
Comparisons that use only figures measured on one operating system, with each figure converted to the test machine, are in
[areg-sdk on Linux](./08i-areg-linux-comparison.md) and [areg-sdk on Windows](./08h-areg-windows-comparison.md).

### 10.1 ZeroMQ, NanoMsg, NNG – TCP Loopback

**Source:** Hitachi Energy Research, *"Performance Evaluation of Brokerless Messaging Libraries"*,
arXiv:2508.07934v1 (August 2025).
Raw CSV data: [github.com/hitachienergy/messaging-libraries-benchmark/blob/main/results/results.csv](https://github.com/hitachienergy/messaging-libraries-benchmark/blob/main/results/results.csv)

**Test conditions (competitors):** Intel Xeon w3-2435, 8 cores, 3.1 GHz base / 4.5 GHz max turbo,
64 GB RAM, Linux native, publisher and subscriber pinned to isolated cores.
T=1000 μs publishing interval (1 message per millisecond, one message in flight).
PUB/SUB pattern, 1 subscriber, 5000 messages. Raw transport only – no service dispatch.

**TCP OWT comparison – 1 KB payload:**

| Framework          | Min         | Avg         | P90/P95     | P99         | Transport        | Scope      |
|--------------------|-------------|-------------|-------------|-------------|------------------|------------|
| **areg-sdk Linux** | **7.7 μs** | **8.3 μs** | **9.1 μs** | **9.7 μs** | TCP 2-hop broker | Full stack |
| NanoMsg            | 18.0 μs     | 21.9 μs     | 22.3 μs     | 24.8 μs     | TCP direct       | Raw        |
| ZMQ                | 22.0 μs     | 27.5 μs     | 28.5 μs     | 31.6 μs     | TCP direct       | Raw        |
| NNG                | 24.3 μs     | 34.9 μs     | 39.7 μs     | 48.4 μs     | TCP direct       | Raw        |

**TCP OWT comparison – 4 KB payload:**

| Framework | Min | Avg | P90/P95 | P99 |
|-----------|-----|-----|-----|-----|
| **areg-sdk Linux** | **8.7 μs** | **9.7 μs** | **10.6 μs** | **13.2 μs** |
| NanoMsg | 19.3 μs | 24.5 μs | 26.3 μs | 28.0 μs |
| ZMQ | 23.9 μs | 29.3 μs | 31.0 μs | 34.1 μs |
| NNG | 27.0 μs | 35.6 μs | 39.8 μs | 50.2 μs |

**TCP OWT comparison – 64 KB payload:**

| Framework | Min | Avg | P90/P95 | P99 |
|-----------|-----|-----|-----|-----|
| **areg-sdk Linux** | **32.1 μs** | **33.4 μs** | **34.5 μs** | **36.7 μs** |
| NNG | 39.9 μs | 49.4 μs | 55.6 μs | 65.2 μs |
| ZMQ | 43.6 μs | 52.6 μs | 53.4 μs | 59.5 μs |
| NanoMsg (Nagle on) | **32.1 μs** | 171.1 μs | 303.9 μs | 307.3 μs |

> areg-sdk figures: Linux, December 2026, median of 10 runs (§4.1). Avg is the areg-sdk Mean,
> P90/P95 is the areg-sdk P95 against the competitors' P90.
>
> **NanoMsg and `TCP_NODELAY`:** the benchmark leaves NanoMsg's `NN_TCP_NODELAY` option at
> its default, 0, so Nagle's algorithm is on for NanoMsg's TCP connections; ZeroMQ and NNG
> switch it off by default. At 64 KB NanoMsg's Min is 32.1 μs and its Avg 171 μs.
>
> **areg-sdk wins Avg, P90/P95 and P99 at all three payload sizes, and Min at 1 KB and 4 KB.**
> At 64 KB its Min equals NanoMsg's (32.1 μs) and is below ZMQ's and NNG's. Conditions:
> areg-sdk sends the next message when the previous one arrives, the competitors every
> 1000 μs, one message in flight on both sides; 2 hops through a broker against a direct
> connection; full dispatch against raw bytes; i7-13700H laptop with cores not pinned against
> a Xeon w3-2435 with isolated cores.
>
> **RTT floor vs 2× NanoMsg OWT, ~1 KB:**
> areg-sdk pp1024 RTT Min (15.9 μs) < 2 × NanoMsg TCP OWT Min at 1 KB (18.0 × 2 = 36.0 μs).
> The complete areg-sdk service framework – 4-hop brokered RTT, both-sides serialization,
> dispatch, and method call – adds less overhead than a second raw NanoMsg TCP one-way hop.

**No pause between messages (T=0) – from the same Hitachi CSV.** The competitors' publisher
sends without waiting 1 ms; the CSV records 16 500–18 000 messages per second at 1 KB.

| Framework            | 1 KB T=0 Avg | 1 KB T=0 P99  | Received                       |
|----------------------|--------------|---------------|--------------------------------|
| **areg-sdk Linux**   | **8.3 μs**   | **9.7 μs**    | all, 10 runs of 5 000 samples  |
| ZMQ                  | 25.3 μs      | 30.3 μs       | 5 000 of 5 000                 |
| NNG                  | 42.8 μs      | 542.8 μs      | 4 993.75 of 5 000, mean of 4 runs |
| NanoMsg (Nagle on)   | 452.8 μs     | 867.1 μs      | 5 000 of 5 000                 |

areg-sdk is below ZMQ on both Mean (8.3 vs 25.3 μs) and P99 (9.7 vs 30.3 μs).

### 10.2 Zenoh – UDP / SHM, same machine

**Source:** ZettaScale, *"Zenoh vs MQTT, Kafka, and DDS"* blog post, March 2023.
[zenoh.io/blog/2023-03-21-zenoh-vs-mqtt-kafka-dds](https://zenoh.io/blog/2023-03-21-zenoh-vs-mqtt-kafka-dds/)

Single-machine latency (same hardware, NTU test environment):
- Zenoh P2P (direct, SHM/UDP): **~10 μs OWT**
- Zenoh brokered (through zenoh router, UDP): **~21 μs OWT**

The same post reports CycloneDDS single-machine OWT at **~8 μs** (auto-selects SHM).

These are raw pub-sub transport numbers (no service dispatch, no method call).
Zenoh P2P uses shared memory when publisher and subscriber are on the same machine.
areg-sdk uses TCP through a centralized broker regardless of topology.

**Context:** areg-sdk Linux bc64 OWT Mean (7.6 μs, §4.1) is about a third of Zenoh brokered
(21 μs raw) and below Zenoh P2P's own **~10 μs** figure, despite running on TCP with full
service dispatch against Zenoh P2P's raw SHM/UDP pub-sub path. CycloneDDS (~8 μs) and
Aeron IPC (7.978 μs mean), both shared memory, are in the same range: areg-sdk's figure is
slightly below both, on different hardware. The sources do not state which statistic the
"~10 μs" and "~8 μs" are, so read this as parity with the shared-memory transports, not as a
verified rank.


### 10.3 Aeron – UDP loopback

**Source:** E. Sequeira, *"Aeron Latency at Lower Throughputs"*, May 2023.
[esequeira.com/posts/aeron-latency-at-lower-throughputs](https://esequeira.com/posts/aeron-latency-at-lower-throughputs/)

Personal blog observation (hardware not specified). Aeron configured in `DEDICATED`
threading mode (recommended for low latency), default stock configuration.
Test rate: up to 10K msg/s. Raw transport, no service dispatch.

| Transport | P50 baseline | P90 (default config) | P90 (spin idle strategy) |
|-----------|-------------|---------------------|--------------------------|
| Aeron UDP | **~50 μs** | **> 6 ms** | **< 120 μs** |
| Aeron IPC | **~40 μs** | – | ~120 μs (after MTU fix) |

> The large P90 gap with default config is caused by the `backoff` idle strategy, which
> uses OS yields and sleeps between sends. Switching to `spin` eliminates this jitter.
> Aeron IPC default also showed max latencies >100 ms (fixed by increasing `IPC_MTU_LENGTH`).
>
> **Context:** areg-sdk Linux bc64 P50 (~7.6 μs, full TCP dispatch) is
> approximately 6.6× lower than Aeron UDP P50 (~50 μs, raw transport) at comparable message
> rates. Hardware is different and tuning matters significantly for Aeron.
> Comparison is indicative, not conclusive.

### 10.4 gRPC C++ – Unix domain socket, sequential single-client

**Source:** Felix Werner, Max Planck Institute for Nuclear Physics, September 2021.
[mpi-hd.mpg.de/personalhomes/fwerner/research/2021/09/grpc-for-ipc](https://www.mpi-hd.mpg.de/personalhomes/fwerner/research/2021/09/grpc-for-ipc/)

**Hardware:** AMD EPYC 7402P server, CentOS 8, "latency-performance" profile, gRPC v1.40.0.
**Methodology:** Pure synchronous unary call, 1 million iterations per configuration,
single client thread, no concurrency. Sequential – one call completes before the next starts.
**Transport:** Unix domain socket (`unix://` address). Not TCP.

| Configuration | Median | P95 | P99 |
|--------------|--------|-----|-----|
| gRPC, same CPU core | 167 μs | 178 μs | 200 μs |
| gRPC, different CPU cores | **116 μs** | 129 μs | 142 μs |
| Plain UDS blocking I/O, same core | 4 μs | 5 μs | 6 μs |
| Plain UDS blocking I/O, other core | 11 μs | 12 μs | 13 μs |

> Transport note: Unix domain sockets are faster than TCP for local IPC (UDS bypasses
> TCP header processing). gRPC over TCP loopback would be equal or higher than these values.
>
> **areg-sdk RTT comparison (pp64, TCP, 4-hop broker, full dispatch):**
> areg-sdk Linux P50 ~15.0 μs vs gRPC UDS median ~116 μs (other core) –
> areg-sdk full-stack RTT is approximately 7.7× lower despite more hops,
> full typed serialization both sides, and TCP vs Unix domain socket.

### 10.5 Notes on Other Frameworks

The following frameworks have public performance claims but specific loopback latency
numbers could not be extracted from their published pages for inclusion here:

- **Aeron IPC/SHM (~7.978 μs mean):** [Pirogov, Medium, Sept 2017](https://medium.com/@pirogov.alexey/aeron-low-latency-transport-protocol-9493f8d504e8)
  reports `EmbeddedPingPong.java` Mean=7.978 μs with BusySpin. This is Aeron **IPC
  (shared memory)**, not UDP loopback; for Aeron UDP see the ~50 μs baseline in section 9.3.

- **FastDDS (eProsima):** Performance data at
  [eprosima.com/developer-resources/performance/eprosima-fast-dds-performance](https://www.eprosima.com/developer-resources/performance/eprosima-fast-dds-performance)
  is rendered as charts. One community observation in the
  [OpenRobotics discourse](https://discourse.openrobotics.org/t/dds-implementation-performance-benchmark/19343)
  notes FastDDS at ~11 μs for **intraprocess** (same process) communication
  with an RT-Preempt kernel – not inter-process UDP. Inter-process latency
  from the eProsima benchmark exists but is in chart images only.

- **Chronicle Queue (OpenHFT):** Uses memory-mapped OS page cache for IPC –
  a fundamentally different transport from TCP. Not directly comparable to areg-sdk.
  Source: [github.com/OpenHFT/Chronicle-Queue-Demo](https://github.com/OpenHFT/Chronicle-Queue-Demo).

- **gRPC (grpc_bench):** Community benchmark at
  [github.com/LesnyRumcajs/grpc_bench](https://github.com/LesnyRumcajs/grpc_bench)
  runs with 1000 concurrent in-flight requests. These are concurrency/throughput
  numbers, not sequential latency. Not comparable to single-message-in-flight methodology.

---

## 11. Interpreting Results

| Metric | What it means | Design guidance |
|--------|--------------|-----------------|
| **Min** | Best-case – OS scheduler and TCP cooperated perfectly | Hardware/stack floor; use for theoretical planning |
| **P50** | Median – the typical delivery time | Primary latency metric for most workloads |
| **P95** | 5% of messages took longer than this | Soft real-time deadline planning |
| **P99** | Tail latency – 1% worst case | Hard real-time deadline planning |
| **Mean** | Arithmetic average; skewed by outliers | Use P50 instead for typical behaviour |

**For real-time systems:** design to P99, not P50. The gap between P50 and P99 reveals OS
scheduler and TCP stack jitter on your specific hardware. Linux shows the tightest
P50–P99 gap (bc64: 7.6 to 9.0 μs).

**For throughput-sensitive systems:** use the `23_pubdatarate` example to measure your
specific payload size and channel count on your target hardware, as throughput scales
with both message size and available memory bandwidth.

---

## 12. Reproducing the Results

Measure with the [Benchmark Measurement Rules](./08g-benchmark-measurement-rules.md): the same settings, the same
procedure and the same statistics on Linux, Windows and macOS. The commands below are a short start.

### 30_publatency – Latency

Raw datasets (December 2026, same machine):
→ **[areg-latency-benchmark-linux-20261207.csv](./areg-latency-benchmark-linux-20261207.csv)** (Ubuntu 26.04, bare TTY)
→ **[areg-latency-benchmark-win-20261207.csv](./areg-latency-benchmark-win-20261207.csv)** (Windows 11)

Start the three processes once; the consumer measures every mode in that session. Do not pin
them to cores. To compare with the published Linux numbers, run from a bare TTY (`Ctrl+Alt+F3`
to `F6` on most distros, no desktop session active) rather than a desktop terminal emulator. The
full procedure is in the [rules](./08g-benchmark-measurement-rules.md#22-procedure):

```bash
# Terminal 1
./mtrouter.elf                   # Linux; mtrouter.mac on macOS, .\mtrouter.exe on Windows

# Terminal 2
./30_pubprovider.elf -n

# Terminal 3: every mode, ten runs of 5000 messages each, one CSV line per run, then both programs exit
./30_pubconsumer.elf -m=all -c=5000 -w=1000 -s=10 -f    # or a list, -m=bc64,pp64
```

Each published value is the median of the ten runs of its mode.

### 31_loclatency – Latency Inside One Process

Raw datasets (December 2026, same machine):
→ **[areg-local-benchmark-linux-20261210.csv](./areg-local-benchmark-linux-20261210.csv)** (Ubuntu 26.04)
→ **[areg-local-benchmark-win-20261210.csv](./areg-local-benchmark-win-20261210.csv)** (Windows 11)

No router is needed. Both topologies, every mode, ten repeats, appended to one CSV file:

```bash
./31_loclatency.elf -t=same  -m=all -c=5000 -w=1000 -r=10 -o=/tmp/local.csv
./31_loclatency.elf -t=cross -m=all -c=5000 -w=1000 -r=10 -o=/tmp/local.csv
```

```powershell
.\31_loclatency.exe -t=same  -m=all -c=5000 -w=1000 -r=10 -o=C:\temp\local.csv
.\31_loclatency.exe -t=cross -m=all -c=5000 -w=1000 -r=10 -o=C:\temp\local.csv
```

Each published value is the median of the ten repeats of its mode.

### 23_pubdatarate – Throughput

Raw datasets (December 2026, same machine):
→ **[areg-datarate-benchmark-linux-20261207.csv](./areg-datarate-benchmark-linux-20261207.csv)** (Linux data rate, `-w=1024 -h=1024 -l=1024 -t=25`, `-c=49` to `-c=70`)
→ **[areg-msgrate-benchmark-linux-20261207.csv](./areg-msgrate-benchmark-linux-20261207.csv)** (Linux message rate, `-w=128 -h=128 -l=1`, `-t=24` to `-t=26`, `-c=11` to `-c=18`)
→ **[areg-datarate-benchmark-win-20261207.csv](./areg-datarate-benchmark-win-20261207.csv)** (Windows data rate, `-w=1024 -h=1024 -l=1024 -t=25`, `-c=19` to `-c=28`)
→ **[areg-msgrate-benchmark-win-20261207.csv](./areg-msgrate-benchmark-win-20261207.csv)** (Windows message rate, `-w=128 -h=128 -l=1`, `-t=25` to `-t=31`, `-c=7` to `-c=16`)

```bash
# Terminal 1: mtrouter
# Terminal 2: 23_pubclient.elf
# Terminal 3: 23_pubservice.elf
```

To record the rates the consumer receives into CSV files, as in the published datasets, start
the consumer with `-f=auto`: every provider setting gets a file of its own,
`<YYYYmmdd>-datarate-<W>x<H>-l<L>-t<T>-c<C>.csv`. The columns are described in
[Recording the Rates to a File](./../../examples/23_pubdatarate/ReadMe.md#recording-the-rates-to-a-file).

```bash
.\23_pubclient.exe -f=auto
.\23_pubservice.exe -w=1024 -h=1024 -l=1024 -t=25 -c=20 -s
```

In the provider console, configure then start:

```
# ~3 MB messages, data rate
-w=1024 -h=1024 -l=1024 -t=25 -c=55
-s
# Run each setting for at least 125 s; the consumer's CSV files hold the result
-p
# 428-byte messages, message rate: keep -w -h -l, tune -t and -c
-w=128 -h=128 -l=1 -t=25 -c=8
-s
```

The published sustained and peak rates are computed from the consumer's CSV files, as the
[rules](./08g-benchmark-measurement-rules.md#33-published-values) describe; the consoles are for watching the run.

---

*Linux latency, data rate and message rate measured December 2026 on Ubuntu 26.04 from a bare TTY, cores not pinned.*
*Linux latency inside one process measured December 2026 on Ubuntu 26.04 from a bare TTY, cores not pinned.*
*Windows latency, data rate and message rate measured December 2026, default settings.*
*Windows latency inside one process measured December 2026 on Windows 11 from PowerShell, cores not pinned.*
*areg-sdk build: Release, `AREG_LOGGING=OFF`.*
*All latency values: TCP loopback (127.0.0.1) only. No cross-machine data.*
