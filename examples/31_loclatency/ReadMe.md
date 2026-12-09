# 31_loclatency - Local latency benchmark

## What this example measures

This example answers one question: **how long does one message need inside a single
process?**

The Areg SDK promises that the same service code runs unchanged whether the two sides sit
in one thread, in two threads, in two processes or on two machines. Each of those cases
costs a different amount of time. This example measures the two cheapest cases:

| Topology  | Where provider and consumer run          | What happens to a message |
|-----------|------------------------------------------|---------------------------|
| `same`    | Two components in **one** component thread | The message is put into the event queue of the thread and taken out of it by that very same thread. The thread never falls asleep during the test, so no thread wake-up happens at all. |
| `cross`   | Two components in **two** component threads | The message crosses one thread boundary: the sending thread puts it into the queue of the receiving thread and wakes that thread up. |

The difference between the two rows is the price of **one thread wake-up**.

Example [30_publatency](../30_publatency/ReadMe.md) measures the same messages between two
**processes**. The difference between example 30 and the `cross` row of example 31 is the
price of **leaving the process**: two sockets and the message router.

Together the two examples cover the whole ladder:

```
same thread   ->  cross thread   ->  two processes  ->  two machines
(example 31)      (example 31)       (example 30)       (example 30)
```

## Why it needs nothing else to run

The service interface of this example is **Private** (see `services/LocalLatency.siml`).
A private service never leaves its process, so the message router is not involved and does
not have to be started. Just run the program.

## What one sample is

The benchmark keeps **one message on the way at a time**. The next message is sent only
after the previous one has arrived. That is what makes the number a latency and not a
throughput: no queue can build up and hide the cost of a single message.

**One-way trip (`bc*` modes).** The consumer asks the provider for one message
(`message_next`). The provider takes a timestamp and sends one broadcast. The consumer
takes its own timestamp when the broadcast arrives. The sample is the difference. The
asking call happens *before* the provider's timestamp, so it is not part of the sample.

```
consumer --- message_next ---> provider     (not measured)
                               [t0]
consumer <--- message_N ------ provider     (measured: t1 - t0)
[t1]
```

**Round trip (`pp*` modes).** The consumer takes a timestamp and sends a request. The
provider takes its own timestamp and answers straight away. The consumer takes a second
timestamp when the answer arrives.

```
[t0]
consumer --- ping_pong_N ----> provider     (measured as "in-leg": t1 - t0)
                               [t1]
consumer <--- response -------- provider    (measured together: t2 - t0)
[t2]
```

The `in-leg` column of the result table is the median of `t1 - t0`, so you can see how the
round trip splits into the way there and the way back.

## Running it

The program is **not interactive**. It runs, prints the result and exits. This is on
purpose: measurements are taken by scripts, and a benchmark that waits for a key press
cannot be scripted.

```bash
# defaults: same thread, modes pp0 and bc0, 100000 measured messages, 10000 warm-up
31_loclatency

# one thread wake-up per message, five modes, results into a CSV
31_loclatency -t=cross -m=bc0,pp0,bc64,pp64,bc1024 -c=200000 -w=20000 -o=result.csv

# every mode, three times, so you can see how steady the machine is
31_loclatency -t=same -m=all -r=3 -l=before-T1
```

### Taking measurements

1. Build in `Release` with `AREG_LOGGING=OFF`, then `cd` into the `bin/` directory of the build.
   No router is needed.
2. Run it with the modes, the count and a CSV file:

   ```bash
   ./31_loclatency.elf -t=cross -m=all -c=100000 -w=10000 -r=3 -o=/home/me/loc.csv -l=baseline
   ```

3. Read the table it prints (see [Reading the result table](#reading-the-result-table)). The exit
   code is `0` when the benchmark finished.
4. The CSV gets **one line per mode and repeat**. The file is **appended**: the header is written
   only when the file does not exist yet, so several calls (for example `-t=same`, then `-t=cross`)
   collect into one file. The columns are:

   ```
   timestamp,label,platform,compiler,build,topology,mode,payload_bytes,repeat,samples,warmup,
   min_us,p50_us,p90_us,p95_us,p99_us,p999_us,max_us,mean_us,stddev_us,inleg_p50_us,duration_ms,msg_per_sec,clock_cost_ns
   ```

   `timestamp` is the local time the line was written, `YYYY-MM-DD HH:MM:SS.mmm`.
   `-l` puts its text in the `label` column, so the runs of a comparison can be told apart.
   `platform`, `compiler` and `build` are filled in by the program.

**A relative `-o` path is relative to the directory of the executable**, not the directory of the
shell, because the application changes its working directory at start. Pass an absolute path to put
the file somewhere else.

**With the script**, from the `bin/` directory, both topologies and every mode, with the median of
the repeats per mode:

```bash
python3 <areg-sdk>/tools/intern/run-benchmarks.py 31
python3 <areg-sdk>/tools/intern/run-benchmarks.py 31 --topologies same --modes pp0,bc0
```

All options and the result files:
[Running the Benchmarks with a Script](../README.md#running-the-benchmarks-with-a-script).

### Options

| Option | Meaning | Default |
|--------|---------|---------|
| `-t`, `--topology=same\|cross` | Where provider and consumer run | `same` |
| `-m`, `--mode=<list>` | Comma separated mode names, or the group names `all`, `bc`, `pp` | `pp0,bc0` |
| `-c`, `--count=<number>` | Measured messages per run | `100000` |
| `-w`, `--warmup=<number>` | Messages sent before measuring starts | `10000` |
| `-r`, `--repeat=<number>` | How often the whole mode list is measured | `1` |
| `-o`, `--csv=<path>` | Append the results to this CSV file | none |
| `-l`, `--label=<text>` | Free text written into every CSV line, no comma or quote | empty |
| `--list` | Print the accepted mode names and exit | |
| `-q`, `--quiet` | Print only the result table | off |
| `-h`, `--help` | Print the usage text and exit | |

### Modes

The number in a mode name is the size of the **extra payload** in bytes, on top of the
identifier and the timestamps.

- One-way trip: `bc0 bc8 bc16 bc32 bc64 bc128 bc256 bc512 bc1024 bc4096 bc65536`
- Round trip: `pp0 pp8 pp16 pp32 pp64 pp128 pp256 pp512 pp1024 pp4096 pp65536`

The payload types are exactly the ones of example 30 (they are re-used from
`examples/30_publatency/common/common.hpp`), so the two examples can be compared directly.

### Exit codes

| Code | Meaning |
|------|---------|
| `0` | The benchmark finished. |
| `1` | The command line was wrong. Nothing was measured. |
| `2` | The benchmark got stuck: no message arrived for 20 seconds. |

Code `2` exists so that an unattended script always ends instead of waiting for ever.

## Reading the result table

```
 topo  | mode     | bytes | rep |  samples |     min |     p50 |     p90 |     p99 |     p99.9 |       max |    mean |  stddev |   in-leg |      msg/s
 ------+----------+-------+-----+----------+---------+---------+---------+---------+-----------+-----------+---------+---------+----------+-----------
 same  | bc0      |     0 |   2 |     5000 |   0.153 |   0.159 |   0.163 |   0.178 |     0.193 |     0.219 |   0.160 |   0.004 |    0.000 |    3514879
```

The row above is repeat 2 of `-t=same -m=all -c=5000 -w=1000 -r=10`, from the run behind the
[Benchmark Results](#benchmark-results) (Linux, December 2026).

All times are **microseconds**.

| Column | Meaning |
|--------|---------|
| `min` | The fastest sample. This is the floor the machine can reach. Use it to compare code changes: it is the least disturbed number. |
| `p50` | The median. Half of the samples were faster. This is the number to quote as "the" latency. |
| `p90`, `p99`, `p99.9` | The tail. `p99.9` shows what a rare slow message costs. |
| `max` | The slowest single sample. Usually an interruption by the operating system, not by the framework. |
| `mean`, `stddev` | Average and spread. A large `stddev` next to a small `p50` means the machine was busy with something else. |
| `in-leg` | Round trip only: the median of the way from the consumer to the provider. |
| `msg/s` | Measured samples divided by the measured wall clock time. With one message at a time this is `1 / latency`, not the maximum throughput of the framework. |

Before the table the program prints the cost of one clock reading, for example
`Clock cost : 21.6 ns per reading`. Every sample contains two such readings. On the
`same` topology, where a sample can be below half a microsecond, this is no longer a
small share, so subtract it when you compare very small numbers.

## Things to keep in mind when you compare numbers

1. **Never compare numbers from different machines, and never from a virtual machine.**
   In a virtual machine a thread wake-up costs many times what it costs on the same machine
   booted natively. The `same` topology, which has no wake-up at all, is barely affected; the
   `cross` topology is affected a lot. Comparing the two across environments is
   meaningless.

2. **Payload size is not the only thing that changes with the mode.** The larger payloads
   are built from different building blocks: up to `512` bytes they are nested structures
   that contain text, from `1024` bytes upwards they are one block of memory. That is why
   `bc512` can be slower than `bc1024`. The cost being measured is the cost of packing the
   payload, not only its size.

3. **Compare `min` and `p50`, not `max`.** A single `max` value tells you what the
   operating system did to the process, not what the framework costs.

4. **Use the same `--count` on both sides of a comparison.** The memory allocator of the
   process is asked to give memory back to the system after every 100000 dispatched
   events. A run that crosses this border and a run that does not are not comparable.

5. **On Windows the clock counts in steps of 100 ns.** Every sample is a multiple of
   0.1 μs, so on the `same` topology `min` and `p50` show only a few steps. Look at `mean`
   there, which averages over the steps.

## Benchmark Results

> Source: [areg-sdk Performance Benchmarks §6](../../docs/wiki/08b-areg-sdk-performance-benchmarks.md#6-latency-inside-one-process-31_loclatency).
> How every figure is measured: [Benchmark Measurement Rules](../../docs/wiki/08g-benchmark-measurement-rules.md).
> Raw data: [areg-local-benchmark-linux-20261210.csv](../../docs/wiki/areg-local-benchmark-linux-20261210.csv),
> [areg-local-benchmark-win-20261210.csv](../../docs/wiki/areg-local-benchmark-win-20261210.csv).

### Linux – Ubuntu 26.04, Intel i7-13700H (mobile), 32 GB DDR5-5200

> Measured on 10 December 2026, **Performance** power mode, from a bare TTY, cores not
> pinned. `-c=5000 -w=1000 -r=10`; each value is the median of the 10 repeats, in **μs**.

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

- **One thread wake-up costs ~1.4 μs:** `cross` minus `same`, for example bc0 P50 1.53 − 0.16 μs.
- **Leaving the process costs ~6 μs one way:** the same `bc0` message takes 7.7 μs between two
  processes ([example 30](../30_publatency/ReadMe.md)) against 1.53 μs between two threads.

### Windows 11 – Intel i7-13700H (mobile), 32 GB DDR5-5200

> Measured on 10 December 2026 on the same machine, AC power, **Best performance** power mode,
> from PowerShell, cores not pinned. `-c=5000 -w=1000 -r=10`; each value is the median of the
> 10 repeats, in **μs**.
> Every sample is a multiple of 0.1 μs, the step of the Windows clock.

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

- **Crossing to another thread costs ~0.2 μs one way:** `cross` minus `same`, bc0 P50
  0.40 − 0.20 μs, much less than the ~1.4 μs on Linux.
- **Leaving the process costs ~27 μs one way:** the same `bc0` message takes 27.3 μs between two
  processes ([example 30](../30_publatency/ReadMe.md)) against 0.40 μs between two threads.

macOS: not measured yet.

## Running it as part of the test suite

Both examples are benchmark scenarios of the shared example driver, so one command measures
the whole ladder from one thread to two processes:

```bash
python3 tools/intern/run-all-examples.py --tier perf --only 31_locsame,31_loccross,30_owt,30_rtt --perf
```

The driver prints every run and then works out the two steps of the ladder, per mode:

```
ladder price of one thread wake-up, bc64      13.861 us (two threads minus one thread)
ladder price of leaving the process, bc64     65.514 us (two processes minus two threads: ...)
```

Only the same mode is ever compared: a round trip carries two messages and a one-way trip
carries one, so mixing them would invent a number that was never measured. Example 31 needs
no message router, and the driver is told so, which keeps a router from competing for the
processor while the latencies are being taken.

## Files

| File | Content |
|------|---------|
| `services/LocalLatency.siml` | The service interface: one pull request, eleven broadcasts, eleven request and response pairs. |
| `common/common.hpp` | Re-uses the payload types of example 30, so both examples send identical messages. |
| `src/LatencyOptions.hpp/.cpp` | Command line, mode names, clock helpers. |
| `src/LatencyReport.hpp/.cpp` | Sample collection, statistics, printing, CSV export. |
| `src/LocalLatencyProvider.hpp/.cpp` | The service side. Does as little as possible on purpose. |
| `src/LocalLatencyConsumer.hpp/.cpp` | Drives the session, measures, reports, and watches for a stall. |
| `src/main.cpp` | Builds the model that matches the requested topology and runs it. |
