# Areg SDK Log Database Format (`.sqlog`)

A `.sqlog` file is a plain **SQLite 3 database** that holds recorded Areg SDK logs. Three components write and read this format, so a file produced by one of them can always be opened by the others.

> [!TIP]
> There is nothing special about the file. Any SQLite client opens it: the `sqlite3` command line tool, a GUI browser, Python, or your own program.

---

## Table of Contents

1. [Who Writes and Reads the File](#1-who-writes-and-reads-the-file)
2. [Quick Start](#2-quick-start)
3. [Table `version`](#3-table-version)
4. [Table `instances`](#4-table-instances)
5. [Table `scopes`](#5-table-scopes)
6. [Table `logs`](#6-table-logs)
7. [Value Reference](#7-value-reference)
8. [Timestamps](#8-timestamps)
9. [Ready Made Queries](#9-ready-made-queries)
10. [Notes and Limits](#10-notes-and-limits)

---

## 1. Who Writes and Reads the File

| Component | Role | How to switch recording on |
|---|---|---|
| `logcollector` | Writes everything it collects from all connected applications. | `log::logcollector::enable::db = true`, or `--log=db`, or the console command `--save`. See [Log Collector](./04d-logcollector.md#saving-collected-logs-in-a-database). |
| `logobserver` | Writes the logs it receives from the collector. | `log::logobserver::enable::db = true`. See [Log Observer](./04c-logobserver.md). |
| Lusan | Writes while connected live, and reads files for offline analysis. | See [Lusan Offline Logging](./06g-lusan-offline-logging.md). |

All three use the same writer, so the schema below is identical in every case.

**Which one should record?**

| Situation | Recommended writer |
|---|---|
| Logs must be kept even when nobody is watching | `logcollector` |
| High log rate, many messages per second | `logcollector`, it writes in batched transactions |
| Only one session, from a workstation | `logobserver` or Lusan |
| Analysis with a GUI right after recording | Lusan |

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 2. Quick Start

```bash
# What is in the file?
sqlite3 ./logs/logcollector_2026_08_18_11_20_35_120.sqlog ".tables"
# instances  logs  markers  scopes  sqlite_sequence  version
# (sqlite_sequence is created by SQLite itself, it is not part of the log data;
#  a file written by an older version may have no markers table)

# Which applications were recorded?
sqlite3 ./logs/logcollector_2026_08_18_11_20_35_120.sqlog \
        "SELECT cookie_id, inst_name FROM instances;"

# The last 20 messages
sqlite3 -header -column ./logs/logcollector_2026_08_18_11_20_35_120.sqlog \
        "SELECT msg_module, msg_thread, msg_log FROM logs ORDER BY id DESC LIMIT 20;"
```

**Schema overview**

```
version     one row, describes the file itself
   │
instances   one row per recorded application (identified by cookie_id)
   │
   ├── scopes   the log scopes of an application, and their priority over time
   │
   └── logs     the log messages themselves
```

`cookie_id` is the join key. It is the ID that the log collector assigns to an application when it connects.
`scope_id` joins `logs` to `scopes`, and is unique **per application**, not globally.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 3. Table `version`

Describes the file. Written once, when the file is created.

| Column | Type | Content |
|---|---|---|
| `name` | TEXT | File name of the process that created the file, including the extension, for example `logcollector.exe`. |
| `version` | TEXT | Schema version of the log data. Currently `3.0.0`. |
| `describe` | TEXT | Fixed description text. |
| `created_by` | TEXT | Fixed creator text. |
| `db_name` | TEXT | Full path of the file at the moment it was created. |
| `time_created` | NUMERIC | When the file was created. |
| `time_closed` | NUMERIC | Reserved. **Always `NULL`**, the writers do not fill it in. |

```sql
SELECT name, version, datetime(time_created / 1000000, 'unixepoch') AS created FROM version;
```

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 4. Table `instances`

One row per application that was connected while the recording ran. A new row is added every time an application connects, so an application that reconnects appears more than once, each time with a different `cookie_id`.

| Column | Type | Content |
|---|---|---|
| `cookie_id` | INTEGER | ID assigned to the application by the log collector. The join key of the file. |
| `inst_connect` | INTEGER | `1` while connected, set to `0` on disconnect. |
| `inst_type` | INTEGER | Kind of the application, see [Value Reference](#7-value-reference). |
| `inst_bits` | INTEGER | Bitness of the process: `32`, `64`, or `0` if unknown. |
| `inst_name` | TEXT | Name of the application, for example `myapp`. |
| `inst_location` | TEXT | Path of the executable. |
| `time_connected` | NUMERIC | Timestamp reported by the application itself when it connected. |
| `time_disconnected` | NUMERIC | When the disconnect was recorded. `NULL` while still connected, and for every application that was still running when the recording stopped. |
| `time_updated` | NUMERIC | When the writer recorded the row. |

> [!NOTE]
> An open `time_disconnected` is normal. It means the application outlived the recording, not that something failed.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 5. Table `scopes`

The log scopes of every application, and the priority each scope had. A scope that changes priority produces a **new row**; the previous row is marked inactive. This keeps the history of the whole session.

| Column | Type | Content |
|---|---|---|
| `scope_id` | INTEGER | ID of the scope. Unique per application, not across applications. |
| `cookie_id` | INTEGER | The application that owns the scope. |
| `scope_is_active` | INTEGER | `1` while this row is the current priority of the scope, `0` once it was replaced or the application disconnected. |
| `scope_prio` | INTEGER | Priority bit mask, see [Value Reference](#7-value-reference). |
| `scope_name` | TEXT | Full scope name, for example `myapp_Component_start`. |
| `time_received` | NUMERIC | When this priority became effective. |
| `time_inactivated` | NUMERIC | When it was replaced. `NULL` while active. |

Unique constraint: `scope_id` + `cookie_id` + `time_received`.

```sql
-- Current scope priorities of every application
SELECT cookie_id, scope_name, scope_prio FROM scopes WHERE scope_is_active = 1 ORDER BY cookie_id, scope_name;
```

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 6. Table `logs`

The log messages. This is the table that grows.

| Column | Type | Content |
|---|---|---|
| `id` | INTEGER | Primary key, unique, numbered by the recorder in the order it writes. Row order equals write order. |
| `cookie_id` | INTEGER | The application that produced the message. |
| `scope_id` | INTEGER | The scope that produced the message. `0` when the message has no scope. |
| `session_id` | INTEGER | One entry into a scope: the scope enter row, the messages logged inside and the scope exit row share it. |
| `msg_type` | INTEGER | Scope enter, message, or scope exit. See [Value Reference](#7-value-reference). |
| `msg_prio` | INTEGER | Priority of the message. See [Value Reference](#7-value-reference). |
| `msg_module_id` | INTEGER | Process ID of the application. |
| `msg_thread_id` | INTEGER | Thread ID that produced the message. |
| `msg_log` | TEXT | The message text. For a scope enter or exit row this is the scope name. |
| `msg_len` | INTEGER | Length of the message text. |
| `msg_thread` | TEXT | Name of the thread. |
| `msg_module` | TEXT | Name of the application. |
| `time_created` | NUMERIC | When the application produced the message. |
| `time_received` | NUMERIC | When the recorder received it. The difference to `time_created` is the transport delay. |
| `time_duration` | NUMERIC | Microseconds since the scope was entered: the whole scope on an exit row, the time so far on a message inside a scope, `0` on an enter row and outside a scope. |

Indexes: `idx_logs_cookie` on `(cookie_id, time_created)` for the logs of one application, `idx_logs_time` on `(time_created, id)` for the logs of all of them. Files from earlier versions carry other indexes; every query here works on them.

> [!IMPORTANT]
> `msg_module`, `msg_thread` and `cookie_id` identify the **application that produced the log**, not the recorder. A log written by `myapp` keeps the name `myapp` in a file written by `logcollector`.

**Rows the recorder writes itself.** They have no scope and join no application in `instances`:

| Row | `msg_prio` | `cookie_id` | Written by |
|---|---|---|---|
| `Starting database logging...`, the first row | `1024` | `1` | every recorder |
| A note on a connection or on registered scopes | `4080` (`0x0FF0`, every bit set) | not an application's | `logobserver` and Lusan |
| `Dropped [ N ] log messages, ...` | `64` (error) | `1` | a recorder that could not keep up |

Applications get cookies of 256 and above. To count or list application messages only, use `WHERE (msg_prio & 1024) = 0 AND cookie_id <> 1`. The value `4080` includes the error bits, so a priority filter without `(msg_prio & 1024) = 0` also returns the notes of the log observer.

### Markers: table `markers`

A marker belongs to one log row, its **master**, and is nothing alone: a viewer shows it with the master row wherever sorting or filtering puts that row, every time the file is opened. A marker is set, changed (level and note) and removed. Its master, its author and the moment it was set never change.

| Column | Type | Content |
|---|---|---|
| `id` | INTEGER | Primary key, auto increment. |
| `master_id` | INTEGER | The `logs.id` of the master row. |
| `marker_prio` | INTEGER | The level: `0x0401` marker, `0x0501` info, `0x0481` warning, `0x0441` error. |
| `author` | TEXT | Who set the marker, up to 63 bytes. |
| `note` | TEXT | The note, up to 1023 bytes. |
| `time_set` | INTEGER | When the marker was set, in microseconds. |
| `editor` | TEXT | Who changed the marker last, up to 63 bytes. `NULL` if it was never changed. |
| `time_edited` | INTEGER | When the marker was changed last, in microseconds. `NULL` if it was never changed. |

Index: `idx_markers_master` on `(master_id)`. Trigger: `trg_logs_remove_markers` deletes the markers of a log row when the row is deleted, whichever program deletes it.

A file has one writer. A viewer of a live session sets, changes and removes markers through the log observer that writes the file (`LogObserverBase::add_marker()`, `update_marker()`, `restore_marker()`, `remove_marker()`, or the `log_observer_*_marker()` C functions), never through a second connection of its own.

```sql
-- Every marked message with its markers, in the order the messages were made
SELECT l.id, datetime(l.time_created / 1000000, 'unixepoch') AS ts, l.msg_log, m.marker_prio, m.note
FROM markers m JOIN logs l ON l.id = m.master_id
ORDER BY l.time_created, l.id, m.id;
```

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 7. Value Reference

### Message priority: `logs.msg_prio` and `scopes.scope_prio`

The value is a **bit mask**. A scope priority usually combines a level with the scope boundary bit, for example `DEBUG | SCOPE` is `512 + 16 = 528`.

| Name | Hex | Decimal | Meaning |
|---|---|---|---|
| `NOTSET` | `0x0001` | 1 | Logging disabled for the scope |
| `SCOPE` | `0x0010` | 16 | Scope enter and exit boundaries |
| `FATAL` | `0x0020` | 32 | Fatal error |
| `ERROR` | `0x0040` | 64 | Error |
| `WARN` | `0x0080` | 128 | Warning |
| `INFO` | `0x0100` | 256 | Information |
| `DEBUG` | `0x0200` | 512 | Debug |
| *(ignore)* | `0x0400` | 1024 | Set on rows of the recorder, never by an application |

```sql
-- Errors and fatals only, without the recorder's notes
SELECT msg_module, msg_log FROM logs WHERE (msg_prio & 96) != 0 AND (msg_prio & 1024) = 0;   -- 96 = FATAL | ERROR
```

### Message type: `logs.msg_type`

| Value | Meaning |
|---|---|
| `0` | Undefined |
| `1` | Scope enter. `msg_log` holds the scope name. |
| `2` | Log message. `msg_log` holds the text. |
| `4` | Scope exit. `msg_log` holds the scope name, `time_duration` holds the time spent inside. |

### Application kind: `instances.inst_type`

| Value | Meaning |
|---|---|
| `0` | Undefined |
| `1` | Client application, the usual case |
| `2` | System service |
| `4` | Observer or viewer |
| `8` | Test application |
| `16` | Simulation application |

A file written by `logcollector` contains only log sources, that is values `1`, `8` and `16`.

### Bitness: `instances.inst_bits`

`32`, `64`, or `0` when unknown.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 8. Timestamps

Every `time_*` column holds **microseconds since the Unix epoch (1 January 1970, UTC)**. This is not the SQLite default of seconds, so a conversion is always needed:

```sql
-- Readable date and time, to the second
SELECT datetime(time_created / 1000000, 'unixepoch') FROM logs LIMIT 5;

-- Readable, with milliseconds, in local time
SELECT strftime('%Y-%m-%d %H:%M:%f', time_created / 1000000.0, 'unixepoch', 'localtime') FROM logs LIMIT 5;
```

```python
# Python
import datetime
readable = datetime.datetime.fromtimestamp(time_created / 1_000_000, datetime.timezone.utc)
```

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 9. Ready Made Queries

**How many messages per application**

```sql
SELECT i.inst_name, COUNT(*) AS messages
FROM logs AS l JOIN instances AS i ON l.cookie_id = i.cookie_id
GROUP BY i.inst_name
ORDER BY messages DESC;
```

**Full text of one application, in order, with a readable time**

```sql
SELECT datetime(l.time_created / 1000000, 'unixepoch') AS time, l.msg_thread, l.msg_log
FROM logs AS l JOIN instances AS i ON l.cookie_id = i.cookie_id
WHERE i.inst_name = 'myapp'
ORDER BY l.id;
```

**All errors and warnings, with the scope that produced them**

```sql
SELECT l.msg_module, s.scope_name, l.msg_log
FROM logs AS l LEFT JOIN scopes AS s
     ON l.scope_id = s.scope_id AND l.cookie_id = s.cookie_id AND s.scope_is_active = 1
WHERE (l.msg_prio & 224) != 0 AND (l.msg_prio & 1024) = 0   -- 224 = FATAL | ERROR | WARN
ORDER BY l.id;
```

**The slowest scope calls**

```sql
SELECT msg_module, msg_log AS scope, time_duration AS microseconds
FROM logs
WHERE msg_type = 4 AND time_duration > 0
ORDER BY time_duration DESC
LIMIT 20;
```

**Transport delay between the application and the recorder**

```sql
SELECT msg_module,
       MAX(time_received - time_created) AS worst_microseconds,
       AVG(time_received - time_created) AS average_microseconds
FROM logs
GROUP BY msg_module;
```

**Were messages lost?**

```sql
SELECT msg_log FROM logs WHERE msg_log LIKE 'Dropped%';
```

A row here means the recorder could not keep up with the incoming rate and says how many messages it gave up. An empty result means nothing was dropped.

**When was each application connected**

```sql
SELECT inst_name,
       datetime(time_connected / 1000000, 'unixepoch')    AS connected,
       datetime(time_disconnected / 1000000, 'unixepoch') AS disconnected
FROM instances
ORDER BY time_connected;
```

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## 10. Notes and Limits

- **The file is a normal SQLite database.** You may copy, compress, or archive it. Copy it only while the recorder is stopped, or use `sqlite3 <file> ".backup copy.sqlog"`.
- **The format only grows.** A new version may add tables, columns that can be `NULL` or have a default, indexes and triggers. It never renames, removes or changes the type of one. So files of earlier and later versions open, read and write in this version, and nothing is converted:
  - An older file gets what it lacks before its first write: a recorder adds it when it opens the file, a viewer at its first change. Opening a file only to read it never changes it.
  - A newer file keeps the tables and columns this version does not know.
  - Name every column in your own queries. `SELECT *` and `INSERT` without a column list break when a column is added.
- **File kind and revision.** `PRAGMA application_id` is `1095910727` (`0x41524547`, the text `AREG`) in every file that a writer of this version has touched. `PRAGMA user_version` is the highest format revision that wrote the file: `0` for a file of version 2.0.0 release candidates, `1` from version 2.0.0 on. Both are information only: no writer refuses a file for its revision, and the revision is never lowered.
- **`scope_id` is unique per application only.** Always join `scopes` on `scope_id` **and** `cookie_id`. Joining on `scope_id` alone mixes the scopes of different applications.
- **Viewing filters never touch the file.** Lusan and the log observer keep their filter rules (`filter_rules`) and refused time spans (`refused_spans`) in temporary tables of their own connection. They are never written to the file and are gone when the connection closes.
- **No retention or rotation is built in.** The file grows until the recorder is stopped. Because the shipped file names contain the `%time%` mask, each start creates a new file, which is the intended way to keep files small.
- **Reading while writing is allowed**, and a reader never blocks the writer. A reader sees only what the writer has already committed. The recorders commit in batches, so the newest messages may be a moment behind. The log observer saves from a queue of its own, so under heavy load the file may be further behind; everything queued is saved before the file closes.
- **WAL while open, one plain file after close.** A recorder writes in WAL mode (`journal_mode=WAL`, `synchronous=NORMAL`): while the file is open, the files `<name>-wal` and `<name>-shm` sit beside it. On a clean close the recorder moves the log into the file and switches it back to `journal_mode=DELETE`, so a closed file is one file that also opens read only. If another program still has the file open at that moment, the file stays in WAL mode until the next writer closes it. A power loss may lose the last commits; a crash of the recorder loses nothing it committed.
- **Keep reads short.** Once writing pauses, committed rows reach the main file within about one second. A reader that holds one read open for a long time keeps the `-wal` file growing, so read in windows and end each read.
- **Page by key, not by offset.** To read the logs window by window, continue from the last row of the previous window with a row value: `WHERE (time_created, id) > (?, ?) ORDER BY time_created, id LIMIT 1000`. It seeks `idx_logs_time` and costs the same anywhere in the file. `LIMIT ? OFFSET ?` gets slower the farther the offset, and the form `time_created > ? OR (time_created = ? AND id > ?)` makes SQLite scan the index from the start. For a jump far away, such as a scrollbar drag, read one window with `OFFSET` and continue by key from its last row.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Additional Resources

**Related Guides:**
- [Log Collector Guide](./04d-logcollector.md) - Recording on the collector side
- [Log Observer Guide](./04c-logobserver.md) - Recording on the observer side
- [Lusan Offline Logging](./06g-lusan-offline-logging.md) - Reading the file in a GUI
- [Logging Configuration Guide](./04a-logging-config.md) - Scopes, priorities, and targets
- [Areg Configuration Reference](./05b-areg-configuration-file.md) - The `log::*::db::*` properties

**Source Code:**
- [LogSqliteDatabase](../../framework/aregextend/db/) - The writer used by all components
- [logcollector Module](../../framework/logcollector/) - Collector side implementation

**Help:**
For questions, open a [discussion](https://github.com/aregtech/areg-sdk/discussions) or [issue](https://github.com/aregtech/areg-sdk/issues) on GitHub.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

Copyright © 2026, Aregtech (Artak Avetyan), www.areg.tech, email: info[at]areg.tech
