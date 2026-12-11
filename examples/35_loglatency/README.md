# 35_loglatency

**Type:** Logging / Multi-Process

## Overview

**35_loglatency** measures the cost of AREG SDK logging along the whole path:
the application thread that writes a log, the log collector, and a log observer.

- **Log call** -- `35_logsource` times each `LOG_DBG` call on the writing thread.
  This is the time logging takes away from the application.
- **Log trip** -- `35_logsink` is a log observer. For every message it receives, it
  records the time from the `LOG_DBG` call in the source until the message
  arrives. Both processes read the same machine clock.
- **Delivered and lost** -- logging never blocks the application. When a queue on
  the way is full, a message is dropped. The sink reports how many arrived.

Two load profiles:

- **As fast as possible** (default): each source thread writes its messages in
  a loop. Shows the shortest call time and the highest rate, and where messages
  start to drop.
- **Paced** (`-p=<ms>`, `-b=<n>`): each thread writes `n` messages per period,
  woken by a high resolution timer. Shows the call time and the trip time of a
  system that is not saturated, and whether a steady rate is delivered without
  loss.

With `-d=<file>` the sink also saves every message in a database file, the way
`logobserver` does, so the numbers include the database write of a log observer.

Several sources can write at the same time, each with its own process. The sink
reports the total and each source separately, so you can see how the sources
affect each other. With `-f` every program appends its results to a CSV file.

Measured results and the method: [Logging Performance](../../docs/wiki/04f-logging-performance.md).

> [!NOTE]
> This example requires the **Log Collector (`logcollector`)** running before
> starting the sink or the source.

---

## Message Format

The message text is `msg` followed by up to 5 strings and up to 5 numbers,
chosen with `-s` and `-n`. With the defaults (`-s=3 -n=3`) a message reads
`msg alpha bravo charlie 1 1024 65535`. The text is sent with its real length;
the log entry adds the fixed part with the time stamps, the thread and the
module name.

---

## Run

Three terminals are required. Start them in this order.

> [!NOTE]
> All binaries are placed in the build output `bin/` directory. `cd` into that
> directory first, or run each binary with its full path. Executable extensions
> are `.exe` on Windows, `.elf` on Linux, `.mac` on macOS.

**Terminal 1 -- Start `logcollector`:**
```bash
./logcollector.elf --console
```

**Terminal 2 -- Start the sink** with the number of messages to expect
(the measured ones plus the warm-up, for every thread):
```bash
./35_logsink.elf -c=101000
```

**Terminal 3 -- Start the source:**
```bash
./35_logsource.elf -c=100000 -w=1000
```

When the sink prints `connected`, start the source. The sink ends when the
expected number of messages arrived, or 3 seconds after the last one.

---

## Options

**35_logsource**

| Option | Default | Meaning |
|:-------|:-------:|:--------|
| `-c=<n>` | 100000 | messages each thread measures |
| `-w=<n>` | 1000 | messages each thread writes before it measures |
| `-t=<n>` | 1 | threads that write at the same time |
| `-s=<n>` | 3 | strings in a message, 0 to 5 |
| `-n=<n>` | 3 | numbers in a message, 0 to 5 |
| `-p=<ms>` | 0 | pacing period; 0 writes as fast as possible |
| `-b=<n>` | 1 | messages each thread writes per period; `-p=1 -b=50` is 50 000 messages per second |
| `-a=<ms>` | 0 | start writing at this time, in milliseconds since 1 January 1970; 0 starts at once |
| `-f[=<name>]` | off | append the results to `<name>.csv`, or to `<YYYYmmdd>-logsource.csv` without a name |
| `-l=<text>` | empty | label written into the result file; no comma or quote |

**35_logsink**

| Option | Default | Meaning |
|:-------|:-------:|:--------|
| `-c=<n>` | 0 | messages that end the run; 0 waits until the messages stop |
| `-d=<file>` | none | also save every message in this database file, as `logobserver` does; an existing file is replaced |
| `-f[=<name>]` | off | append the results to `<name>.csv`, or to `<YYYYmmdd>-logsink.csv` without a name |
| `-l=<text>` | empty | label written into the result file; no comma or quote |

---

## Output

```text
35 logsource | threads 1 | strings 3 | numbers 3 | period 0 ms | burst 1 | messages 100000 | clock 17.5 ns | cookie 257
35 log call  | P50 ... ns | P90 ... ns | P99 ... ns | P99.9 ... ns | max ... ns | mean ... ns | rate ... msg/s
```

```text
35 logsink   | received ... | lost ... | rate ... msg/s | database off | sources 1
35 log trip  | P50 ... us | P90 ... us | P99 ... us | P99.9 ... us | max ... us | mean ... us
```

With more than one source the sink adds a line per source:

```text
35 source    | cookie 257 | received ... | rate ... msg/s | P50 ... us | ... | mean ... us
```

- `clock` is the cost of one clock reading; every call sample contains it.
- `cookie` is the number the log collector gave the source. The sink names each
  source by it.
- `rate` of the source is how fast the threads wrote; `rate` of the sink is how
  fast the messages arrived.
- `lost` is the expected count minus the received count.
- At full speed the trip time is mostly time spent waiting in queues. Use `-p`
  for the trip time of a single message.
- On each timer tick a paced thread writes every message due by then, so a
  late tick makes one larger burst, not a lower rate. The source prints the
  rate it reached.
- On Windows the clock steps by 100 ns.
- A burst larger than about 1000 messages can overflow the queue of the logging
  thread, which drops messages instead of blocking the application. Keep `-b`
  below that, and use a shorter period or several sources for a higher rate.

The scope `examples_35_logsource_*` must be enabled for `DEBUG` in `areg.init`,
which is the default configuration.

---

## Taking Measurements

Both programs print their results when they end. With `-f` they also append them to a CSV
file, one line per run for the source, and for the sink one line for all sources together
(`source` = `all`) plus one line per source. A new or empty file gets a header line first;
an existing file is never overwritten. `-d` of the sink saves the log messages, not the
measurement.

1. Build in `Release`, with logging **on** (the default, logging is what is measured), and
   `cd` into the `bin/` directory of the build.
2. Start the collector, then the sink with the total number of messages: (`-c` + `-w`) times
   `-t` of the source. For the source below that is `(100000 + 1000) x 2 = 202000`:

   ```bash
   ./logcollector.elf --console
   ./35_logsink.elf -c=202000 -f=sink -l=run1
   ```

3. When the sink prints `35_logsink: connected`, start the source within 60 seconds:

   ```bash
   ./35_logsource.elf -c=100000 -w=1000 -t=2 -f=source -l=run1
   ```

4. Both end by themselves and append their lines to `sink.csv` and `source.csv`.

For the trip time of a single message rather than the time spent in queues, pace the source,
for example `-p=1 -b=10`. A `lost` value above 0 means the logging queue was full; see the
notes in [Output](#output).

### Several sources at once

Start each source as its own process, with the same `-a` time a few seconds ahead, so that
they write at the same time and not one after the other. Give each source its own result
file: two processes appending to one file can overwrite each other's line. The sink expects
the messages of all sources together:

```bash
./35_logsink.elf -c=404000 -f=sink -l=two
./35_logsource.elf -c=100000 -w=1000 -t=2 -a=<now + 3000 ms> -f=source1 -l=two
./35_logsource.elf -c=100000 -w=1000 -t=2 -a=<now + 3000 ms> -f=source2 -l=two
```

The `cookie` column of a source line and the `source` column of a sink line name the same
source, and `label` names the run. A source wrote `written` messages, so its loss is
`written` minus `received` of its sink line. `begin_us` and `end_us` show how far the
sources overlapped; `first_us` and `last_us` of the sink are the arrivals, on the same clock.

### Running Several Sources with the Script

`run-benchmarks.py` starts the collector, the sink and N sources with the same start time, works
out the sink's total, and summarizes the lines of all of them. Start it in the `bin/` directory:

```bash
python3 <areg-sdk>/tools/intern/run-benchmarks.py 35                         # 1, 2 and 4 sources
python3 <areg-sdk>/tools/intern/run-benchmarks.py 35 --sources 5 --database  # 5 sources, messages saved
```

Each source writes 1.5 million messages at about 50 000 per second. All options and the result
files: [Running the Benchmarks with a Script](../README.md#running-the-benchmarks-with-a-script).

### Result columns

| File | Column | Meaning |
|:-----|:-------|:--------|
| both | `timestamp`, `label` | local time the run ended, `YYYY-MM-DD HH:MM:SS.mmm`, and the text of `-l` |
| source | `cookie` | number the log collector gave the source |
| source | `threads` ... `warmup` | the options of the run |
| source | `written`, `measured` | messages written, warm-up included; messages timed |
| source | `begin_us`, `end_us` | wall clock of the timed part, microseconds since 1970 |
| source | `clock_ns` | cost of one clock reading, contained in every sample |
| source | `p50_ns` ... `mean_ns` | time of one `LOG_DBG` call |
| source | `rate_msg_s` | messages per second the threads wrote |
| sink | `source` | `all`, or the cookie of one source |
| sink | `received`, `expected`, `lost` | messages that arrived, `-c`, and the difference (`all` line only) |
| sink | `rate_msg_s`, `first_us`, `last_us` | arrival rate between the first and the last arrival |
| sink | `p50_us` ... `mean_us` | trip time from the call to the arrival |
| sink | `sources` ... `disconnect_ms` | `all` line only: sources seen, drop notices, dropped messages, lost scope rows, database, and the queue of the database writer when `-d` is on |
