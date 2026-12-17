#!/usr/bin/env python3
# -*- coding: ascii -*-
"""
Runs the performance examples unattended and summarizes their result files.

Scenarios, named by the example number or by a word:

  23, rate      23_pubdatarate: a data-rate or a message-rate series. It starts high and
                lowers the asked rate step by step. A short probe tells whether a setting
                keeps up; the first stable probe is confirmed by a long test, which ends it.
  30, latency   30_publatency: every mode with fresh processes, the median of the runs per mode
  31, local     31_loclatency: same thread and cross thread, the median of the repeats per mode
  35, logging   35_loglatency: 1..N log sources through logcollector into one log sink

The binaries are taken from the current directory, or from --bin. Every option has a default;
pass only the ones to change. Each scenario writes into its own result directory: the files of
the examples, the output of every process (logs/), summary.md and summary.csv. 23, 30 and 31 also
write the raw data file in the format of docs/wiki/08g-benchmark-measurement-rules.md. --plan
prints the steps and the time they take, and runs nothing.

23 and 30 follow docs/wiki/08g-benchmark-measurement-rules.md, 35 uses 1.5 million messages
per source at about 50 000 msg/s. 35 needs a build with logging enabled.

Examples, from the directory of the binaries:

  python <areg-sdk>/tools/intern/run-benchmarks.py 30
  python <areg-sdk>/tools/intern/run-benchmarks.py 23 --series msg --plan
  python <areg-sdk>/tools/intern/run-benchmarks.py 35 --sources 5 --database
  python <areg-sdk>/tools/intern/run-benchmarks.py 30 --modes bc0,pp0 --bin <other directory>

Exit code: 0 when every step produced its data, 1 for bad arguments or a failed check before
the start, 2 when a step failed, 3 when the machine went on battery.
"""

import argparse
import csv
import ctypes
import datetime
import glob
import math
import os
import platform
import socket
import statistics
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if sys.platform == 'win32':
    OS_TAG, EXE_SUFFIXES = 'win', ('.exe',)
elif sys.platform == 'darwin':
    OS_TAG, EXE_SUFFIXES = 'macos', ('',)
else:
    OS_TAG, EXE_SUFFIXES = 'linux', ('',)

ROUTER_PORT = 8181
LOGGER_PORT = 8282

LATENCY_MODES = ['bc0', 'bc8', 'bc16', 'bc32', 'bc64', 'bc128', 'bc256', 'bc512', 'bc1024', 'bc4096', 'bc65536',
                 'pp0', 'pp8', 'pp16', 'pp32', 'pp64', 'pp128', 'pp256', 'pp512', 'pp1024', 'pp4096', 'pp65536']
LATENCY_COLUMNS = ['min_us', 'p50_us', 'p90_us', 'p95_us', 'p99_us', 'p999_us', 'mean_us', 'msg_per_sec']
LOCAL_COLUMNS = ['min_us', 'p50_us', 'p90_us', 'p95_us', 'p99_us', 'p999_us', 'mean_us', 'inleg_p50_us', 'msg_per_sec']

# Fixed message size of a rate series: width, height, lines per block.
SERIES = {
    'data': {'w': 1024, 'h': 1024, 'l': 1024, 'unit': 'GB/s', 'scale': 1e9, 'column': 'bytes_s',
             'pct': 'bytes_pct', 'cv': 'bytes_cv_pct', 'tag': 'datarate'},
    'msg':  {'w': 128,  'h': 128,  'l': 1,    'unit': 'M msg/s', 'scale': 1e6, 'column': 'msg_s',
             'pct': 'msg_pct', 'cv': 'msg_cv_pct', 'tag': 'msgrate'},
}
# Asked rate of the first step, in the unit of the series.
RATE_START = {
    'win':   {'data': 5.0,  'msg': 5.0},
    'linux': {'data': 10.0, 'msg': 8.0},
    'macos': {'data': 10.0, 'msg': 8.0},
}
PIXEL_NS = 25               # Preferred pixel time of a step; others are used for finer steps.
BLOCK_HEADER_BYTES = 44     # Bytes the provider adds to the image data of every block.
BYTES_PER_PIXEL = 3
MAX_CHANNELS = 96

# Source pacing for about 50 000 msg/s per source.
LOG_PACING = {'win': (10, 500), 'linux': (16, 800), 'macos': (16, 800)}

EXIT_BAD_ARGS, EXIT_STEP_FAILED, EXIT_ON_BATTERY = 1, 2, 3


class Abort(Exception):
    """Stops the command with an exit code."""

    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


# ---------------------------------------------------------------------------
# Machine.
# ---------------------------------------------------------------------------

def power_state():
    """Returns 'ac', 'battery' or 'unknown'."""
    try:
        if sys.platform == 'win32':
            class _Status(ctypes.Structure):
                _fields_ = [('ac', ctypes.c_ubyte), ('flag', ctypes.c_ubyte), ('percent', ctypes.c_ubyte),
                            ('saver', ctypes.c_ubyte), ('life', ctypes.c_ulong), ('full', ctypes.c_ulong)]
            status = _Status()
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
                return {0: 'battery', 1: 'ac'}.get(status.ac, 'unknown')
        elif sys.platform == 'darwin':
            text = subprocess.run(['pmset', '-g', 'batt'], capture_output=True, text=True, timeout=10).stdout
            if 'AC Power' in text:
                return 'ac'
            if 'Battery Power' in text:
                return 'battery'
        else:
            mains = [d for d in glob.glob('/sys/class/power_supply/*') if _read(os.path.join(d, 'type')) == 'Mains']
            if mains:
                return 'ac' if any(_read(os.path.join(d, 'online')) == '1' for d in mains) else 'battery'
    except (OSError, subprocess.SubprocessError, AttributeError):
        pass
    return 'unknown'


def _read(path):
    try:
        with open(path) as handle:
            return handle.read().strip()
    except OSError:
        return ''


def physical_memory():
    """Returns the bytes of physical memory, 0 if unknown."""
    try:
        if sys.platform == 'win32':
            class _Memory(ctypes.Structure):
                _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong), ('total', ctypes.c_ulonglong),
                            ('avail', ctypes.c_ulonglong), ('page_total', ctypes.c_ulonglong),
                            ('page_avail', ctypes.c_ulonglong), ('virt_total', ctypes.c_ulonglong),
                            ('virt_avail', ctypes.c_ulonglong), ('ext', ctypes.c_ulonglong)]
            memory = _Memory()
            memory.length = ctypes.sizeof(_Memory)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
                return memory.total
        elif sys.platform == 'darwin':
            return int(subprocess.run(['sysctl', '-n', 'hw.memsize'], capture_output=True, text=True).stdout)
        else:
            for line in open('/proc/meminfo'):
                if line.startswith('MemTotal:'):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        pass
    return 0


def parse_cpus(text):
    """Returns the CPU numbers of a list such as '0-11' or '0,2,4-7'."""
    cpus = set()
    for part in text.split(','):
        first, _, last = part.strip().partition('-')
        cpus.update(range(int(first), int(last or first) + 1))
    return sorted(cpus)


def pin_process(pid, cpus):
    """Restricts a process to the given CPUs. Returns False when the system does not allow it."""
    try:
        if sys.platform == 'win32':
            kernel = ctypes.windll.kernel32
            kernel.OpenProcess.restype = ctypes.c_void_p
            handle = kernel.OpenProcess(0x0200 | 0x0400, False, pid)
            if not handle:
                return False
            try:
                mask = sum(1 << cpu for cpu in cpus)
                return bool(kernel.SetProcessAffinityMask(ctypes.c_void_p(handle), ctypes.c_size_t(mask)))
            finally:
                kernel.CloseHandle(ctypes.c_void_p(handle))
        if hasattr(os, 'sched_setaffinity'):
            os.sched_setaffinity(pid, cpus)
            return True
    except (OSError, ValueError):
        pass
    return False


def process_memory(pid):
    """Returns the private memory of a process in bytes, 0 if unknown."""
    try:
        if sys.platform == 'win32':
            class _Counters(ctypes.Structure):
                _fields_ = [('cb', ctypes.c_ulong), ('faults', ctypes.c_ulong), ('peak_ws', ctypes.c_size_t),
                            ('ws', ctypes.c_size_t), ('peak_paged', ctypes.c_size_t), ('paged', ctypes.c_size_t),
                            ('peak_nonpaged', ctypes.c_size_t), ('nonpaged', ctypes.c_size_t),
                            ('pagefile', ctypes.c_size_t), ('peak_pagefile', ctypes.c_size_t),
                            ('private', ctypes.c_size_t)]
            kernel = ctypes.windll.kernel32
            kernel.OpenProcess.restype = ctypes.c_void_p
            handle = kernel.OpenProcess(0x1000 | 0x0010, False, pid)
            if not handle:
                return 0
            try:
                counters = _Counters()
                counters.cb = ctypes.sizeof(_Counters)
                if kernel.K32GetProcessMemoryInfo(ctypes.c_void_p(handle), ctypes.byref(counters), counters.cb):
                    return counters.private
            finally:
                kernel.CloseHandle(ctypes.c_void_p(handle))
        elif sys.platform == 'darwin':
            out = subprocess.run(['ps', '-o', 'rss=', '-p', str(pid)], capture_output=True, text=True).stdout
            return int(out.strip() or 0) * 1024
        else:
            for line in open('/proc/%d/status' % pid):
                if line.startswith('VmRSS:'):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        pass
    return 0


def processes_memory(pids):
    """Returns the memory of the processes together in bytes. One ps call on macOS."""
    if sys.platform == 'darwin':
        try:
            out = subprocess.run(['ps', '-o', 'rss=', '-p', ','.join(str(pid) for pid in pids)],
                                 capture_output=True, text=True).stdout
            return sum(int(value) for value in out.split()) * 1024
        except (OSError, ValueError, subprocess.SubprocessError):
            return 0
    return sum(process_memory(pid) for pid in pids)


def machine_info():
    """Returns the CPU, logical processors, memory and operating system as text."""
    cpu = platform.processor()
    try:
        if sys.platform == 'win32':
            import winreg
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DESCRIPTION\System\CentralProcessor\0')
            cpu = winreg.QueryValueEx(key, 'ProcessorNameString')[0].strip()
        elif sys.platform == 'darwin':
            cpu = subprocess.run(['sysctl', '-n', 'machdep.cpu.brand_string'], capture_output=True, text=True).stdout.strip()
        else:
            for line in open('/proc/cpuinfo'):
                if line.startswith('model name'):
                    cpu = line.split(':', 1)[1].strip()
                    break
    except (OSError, subprocess.SubprocessError, ImportError):
        pass
    memory = physical_memory()
    hardware = 'CPU: %s, %d logical processors, RAM: %.0f GB' % (cpu, os.cpu_count() or 0, memory / 1e9)
    if sys.platform == 'win32':
        system = 'Windows %s build %s' % (platform.release(), platform.version())
    elif sys.platform == 'darwin':
        system = 'macOS %s' % platform.mac_ver()[0]
    else:
        system = '%s, kernel %s' % (_os_release(), platform.release())
    return hardware, system


def _os_release():
    for line in _read('/etc/os-release').splitlines():
        if line.startswith('PRETTY_NAME='):
            return line.split('=', 1)[1].strip('"')
    return 'Linux'


def port_in_use(port):
    """Returns True if something accepts connections on the local port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(('127.0.0.1', port)) == 0


# ---------------------------------------------------------------------------
# CSV files.
# ---------------------------------------------------------------------------

def read_rows(path):
    """Returns the rows of a result file as dictionaries. Skips '# key=value' lines, accepts ',' and ';'."""
    if not os.path.isfile(path):
        return []
    with open(path, newline='') as handle:
        lines = [line for line in handle if line.strip() and not line.startswith('#') and line.strip(',; \r\n')]
    if not lines:
        return []
    delimiter = ';' if lines[0].count(';') > lines[0].count(',') else ','
    return list(csv.DictReader(lines, delimiter=delimiter))


def lines_by_mode(path):
    """Returns the header line of a result file and its row lines by mode, unchanged."""
    if not os.path.isfile(path):
        return None, {}
    with open(path, newline='') as handle:
        lines = [line for line in handle if line.strip()]
    if not lines:
        return None, {}
    column = next(csv.reader([lines[0]])).index('mode')
    rows = {}
    for line in lines[1:]:
        rows.setdefault(next(csv.reader([line]))[column], []).append(line)
    return lines[0], rows


def append_file(target, source):
    """Appends the rows of source to target, the header only once. Returns the number of rows."""
    if not os.path.isfile(source):
        return 0
    with open(source, newline='') as handle:
        lines = handle.readlines()
    if len(lines) < 2:
        return 0
    with open(target, 'a', newline='') as out:
        if os.path.getsize(target) == 0:
            out.write(lines[0])
        out.writelines(lines[1:])
    return len(lines) - 1


def number(row, column):
    try:
        return float(row.get(column, '') or 'nan')
    except ValueError:
        return float('nan')


def median(values):
    values = [value for value in values if not math.isnan(value)]
    return statistics.median(values) if values else float('nan')


def diff_pct(value, reference):
    if math.isnan(value) or math.isnan(reference) or reference == 0:
        return ''
    return '%+.1f%%' % ((value - reference) * 100.0 / reference)


def fmt(value, digits=1):
    return '' if math.isnan(value) else ('%.*f' % (digits, value))


def latest_reference(kind):
    """Returns the newest published raw data file of this platform, or None."""
    files = sorted(glob.glob(os.path.join(ROOT, 'docs', 'wiki', 'areg-%s-benchmark-%s-*.csv' % (kind, OS_TAG))))
    return files[-1] if files else None


# ---------------------------------------------------------------------------
# Processes.
# ---------------------------------------------------------------------------

def find_exe(directory, name):
    """Returns the path of a binary in the directory, or None."""
    for suffix in EXE_SUFFIXES:
        path = os.path.join(directory, name + suffix)
        if os.path.isfile(path):
            return path
    return None


class Session:
    """Starts the processes of one command, keeps their output and stops what it started."""

    def __init__(self, args, command):
        self.args = args
        self.bin = os.path.abspath(args.bin)
        if not os.path.isdir(self.bin):
            raise Abort(EXIT_BAD_ARGS, 'no such directory: %s' % self.bin)
        stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        self.out = os.path.abspath(args.out or os.path.join(self.bin, 'benchmarks', '%s-%s' % (command, stamp)))
        if ' ' in self.out:
            raise Abort(EXIT_BAD_ARGS, 'the result directory must not contain a space: %s' % self.out)
        self.raw = os.path.join(self.out, 'raw')
        self.logs = os.path.join(self.out, 'logs')
        self.children = []
        self.commands = {}
        self.journal = None

    def open(self):
        os.makedirs(self.raw, exist_ok=True)
        os.makedirs(self.logs, exist_ok=True)
        self.journal = open(os.path.join(self.out, 'run.log'), 'a')
        self.note('results in %s' % self.out)

    def note(self, text):
        line = '%s  %s' % (datetime.datetime.now().strftime('%H:%M:%S'), text)
        print(line, flush=True)
        if self.journal:
            self.journal.write(line + '\n')
            self.journal.flush()

    def exe(self, name):
        path = find_exe(self.bin, name)
        if path is None:
            raise Abort(EXIT_BAD_ARGS, '%s is not in %s' % (name, self.bin))
        return path

    def start(self, tag, name, argv=(), keep_stdin=False):
        """Starts a process. A router gets an open stdin, because it quits when its input ends."""
        command = [self.exe(name)] + list(argv)
        self.commands.setdefault(name, ' '.join([os.path.basename(command[0])] + list(argv)))
        output = open(os.path.join(self.logs, '%s-%s.out' % (tag, name)), 'w')
        process = subprocess.Popen(command, cwd=self.bin, stdout=output, stderr=subprocess.STDOUT,
                                   stdin=subprocess.PIPE if keep_stdin else subprocess.DEVNULL)
        process.output = output
        process.name = name
        self.children.append(process)
        if self.journal:
            self.journal.write('    start pid %d: %s\n' % (process.pid, ' '.join(command)))
        return process

    def wait(self, process, timeout):
        """Returns the exit code, or None after stopping a process that did not end in time."""
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.note('%s did not end in %d s, stopping it' % (process.name, timeout))
            self.kill(process)
            code = None
        process.output.close()
        return code

    def kill(self, process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    def stop_router(self, process):
        """Closes the input of a router, which makes it quit."""
        if process.stdin:
            try:
                process.stdin.close()
            except OSError:
                pass
        return self.wait(process, 15)

    def cleanup(self):
        for process in self.children:
            self.kill(process)

    def check_ports(self, ports):
        busy = [port for port in ports if port_in_use(port)]
        if busy:
            raise Abort(EXIT_BAD_ARGS, 'port %s is in use: stop the running mtrouter or logcollector first'
                        % ', '.join(str(port) for port in busy))

    def check_power(self):
        state = power_state()
        if state == 'battery':
            raise Abort(EXIT_ON_BATTERY, 'the machine runs on battery: the series is discarded')
        return state

    def metadata(self, runs):
        """Returns the '# key=value' lines of a raw data file."""
        hardware, system = machine_info()
        lines = ['benchmark_runs=%s' % runs,
                 'benchmark_hardware=%s' % hardware,
                 'benchmark_os=%s' % system,
                 'benchmark_power=%s' % power_state(),
                 'benchmark_tuning=%s' % self.args.tuning]
        lines += ['%s_run=%s' % (name, command) for name, command in sorted(self.commands.items())]
        lines.append('exported_at=%s' % datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
        return ['# ' + line for line in lines]

    def write_raw(self, kind, runs, rows_file):
        """Writes the raw data file: the metadata, then the rows as the example wrote them."""
        name = 'areg-%s-benchmark-%s-%s.csv' % (kind, OS_TAG, datetime.date.today().strftime('%Y%m%d'))
        path = os.path.join(self.out, name)
        with open(rows_file, newline='') as handle:
            rows = handle.read()
        with open(path, 'w', newline='') as out:
            out.write('\n'.join(self.metadata(runs)) + '\n')
            out.write(rows)
        return path

    def write_summary(self, title, header, rows, notes=()):
        """Writes summary.csv and summary.md, and prints the table."""
        with open(os.path.join(self.out, 'summary.csv'), 'w', newline='') as out:
            writer = csv.writer(out)
            writer.writerow(header)
            writer.writerows(rows)
        hardware, system = machine_info()
        table = ['| ' + ' | '.join(header) + ' |', '|' + '---|' * len(header)]
        table += ['| ' + ' | '.join(str(cell) for cell in row) + ' |' for row in rows]
        text = ['# %s' % title, '',
                '- Date: %s' % datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
                '- Machine: %s' % hardware, '- System: %s' % system,
                '- Power: %s, tuning: %s' % (power_state(), self.args.tuning),
                '- Binaries: `%s`' % self.bin, ''] + table + [''] + list(notes)
        with open(os.path.join(self.out, 'summary.md'), 'w') as out:
            out.write('\n'.join(text) + '\n')
        print('\n' + '\n'.join(table + [''] + list(notes)), flush=True)


def plan_time(seconds):
    minutes = seconds / 60.0
    return '%.0f s' % seconds if minutes < 2 else '%.0f min' % minutes


# ---------------------------------------------------------------------------
# latency: 30_publatency.
# ---------------------------------------------------------------------------

def cmd_latency(args, session):
    modes = args.modes.split(',') if args.modes else LATENCY_MODES
    unknown = [mode for mode in modes if mode not in LATENCY_MODES]
    if unknown:
        raise Abort(EXIT_BAD_ARGS, 'unknown modes: %s' % ' '.join(unknown))
    per_mode = 8 + args.runs * (args.count + args.warmup) * 0.0001
    print('latency: %d modes, %d runs of %d samples after %d warm-up messages each, about %s'
          % (len(modes), args.runs, args.count, args.warmup, plan_time(per_mode * len(modes))))
    if args.plan:
        print('  one session: mtrouter, 30_pubprovider -n, 30_pubconsumer -m=%s -c=%d -w=%d -s=%d -f'
              % (','.join(modes), args.count, args.warmup, args.runs))
        return 0

    session.open()
    session.check_ports([ROUTER_PORT])
    merged = os.path.join(session.out, 'latency.csv')
    done = {}
    header = None
    pending = list(modes)
    for attempt in range(1, args.retries + 2):
        if not pending:
            break
        session.check_power()
        base = os.path.join(session.raw, 'latency-a%d' % attempt)
        tag = 'a%d' % attempt
        router = session.start(tag, 'mtrouter', keep_stdin=True)
        time.sleep(1.0)
        provider = session.start(tag, '30_pubprovider', ['-n'])
        consumer = session.start(tag, '30_pubconsumer', ['-m=%s' % ','.join(pending), '-c=%d' % args.count,
                                                         '-w=%d' % args.warmup, '-s=%d' % args.runs, '-f=%s' % base]
                                 + (['-l=%s' % args.label] if args.label else [])
                                 + (['-r'] if args.samples else []))
        code = session.wait(consumer, args.timeout * len(pending))
        session.wait(provider, 15)
        session.stop_router(router)
        file_header, lines = lines_by_mode(base + '.csv')
        header = header or file_header
        for mode in pending:
            own = lines.get(mode, [])
            if len(own) == args.runs:
                done[mode] = own
                p50 = median([number(row, 'p50_us') for row in csv.DictReader([file_header] + own)])
                session.note('%-8s done, P50 median %.1f us' % (mode, p50))
            else:
                session.note('%-8s attempt %d failed: exit code %s, %d of %d runs' % (mode, attempt, code, len(own), args.runs))
        pending = [mode for mode in pending if mode not in done]
        if pending:
            time.sleep(2.0)
    failed = pending
    with open(merged, 'w', newline='') as out:
        if header and done:
            out.write(header)
            for mode in modes:
                out.writelines(done.get(mode, []))

    rows = read_rows(merged)
    reference = _reference(args, 'latency')
    ref_rows = read_rows(reference) if reference else []
    header = ['mode', 'runs'] + LATENCY_COLUMNS
    if ref_rows:
        header += ['ref_min_us', 'ref_p50_us', 'ref_p99_us', 'p50_vs_ref', 'p99_vs_ref']
    table = []
    for mode in modes:
        own = [row for row in rows if row['mode'] == mode]
        if not own:
            continue
        values = {column: median([number(row, column) for row in own]) for column in LATENCY_COLUMNS}
        line = [mode, len(own)] + [fmt(values[column], 0 if column == 'msg_per_sec' else 1) for column in LATENCY_COLUMNS]
        if ref_rows:
            ref = [row for row in ref_rows if row.get('mode') == mode]
            ref_values = {column: median([number(row, column) for row in ref]) for column in ('min_us', 'p50_us', 'p99_us')}
            line += [fmt(ref_values['min_us']), fmt(ref_values['p50_us']), fmt(ref_values['p99_us']),
                     diff_pct(values['p50_us'], ref_values['p50_us']), diff_pct(values['p99_us'], ref_values['p99_us'])]
        table.append(line)

    notes = ['Each value is the median of the runs of its mode. Max is not published and is left out.',
             'Each run: %d samples after %d warm-up messages, %d runs per mode (-c, -w and -s of the consumer).'
             % (args.count, args.warmup, args.runs),
             'All modes in one session: mtrouter, provider and consumer started once, the consumer with -m=<modes>.']
    if ref_rows:
        notes.append('Reference: `%s`, median of its runs per mode.' % os.path.relpath(reference, ROOT))
    if failed:
        notes.append('Failed after %d attempts, measure again: %s' % (args.retries + 1, ' '.join(failed)))
    if rows:
        raw = session.write_raw('latency', '%d per mode' % args.runs, merged)
        notes.append('Raw data file: `%s`' % os.path.basename(raw))
    session.write_summary('Latency, 30_publatency', header, table, notes)
    return EXIT_STEP_FAILED if failed else 0


def _reference(args, kind):
    if args.reference == 'none':
        return None
    if args.reference == 'auto':
        return latest_reference(kind)
    return os.path.abspath(args.reference)


# ---------------------------------------------------------------------------
# local: 31_loclatency.
# ---------------------------------------------------------------------------

def cmd_local(args, session):
    topologies = args.topologies.split(',')
    modes = args.modes
    count = len(LATENCY_MODES) if modes == 'all' else (11 if modes in ('bc', 'pp') else len(modes.split(',')))
    # Measured on Linux (i7-13700H), 22 modes x 10 x 6000 messages: same 2 s, cross 6 s; taken with margin.
    cost_us = {'same': 2.0, 'cross': 5.0}
    total = sum(1 + count * args.repeat * (args.count + args.warmup) * cost_us.get(topology, 5.0) / 1e6
                for topology in topologies)
    print('local: topologies %s, modes %s, %d repeats of %d samples after %d warm-up messages, about %s'
          % (args.topologies, modes, args.repeat, args.count, args.warmup, plan_time(total)))
    if args.plan:
        for topology in topologies:
            print('  31_loclatency -t=%s -m=%s -c=%d -w=%d -r=%d -o=<file>' % (topology, modes, args.count, args.warmup, args.repeat))
        return 0

    session.open()
    merged = os.path.join(session.out, 'local.csv')
    failed = []
    for topology in topologies:
        session.check_power()
        process = session.start(topology, '31_loclatency', ['-t=%s' % topology, '-m=%s' % modes, '-c=%d' % args.count,
                                                            '-w=%d' % args.warmup, '-r=%d' % args.repeat,
                                                            '-o=%s' % merged, '-l=%s' % args.label])
        session.commands['31_loclatency_%s' % topology] = session.commands.pop('31_loclatency')
        code = session.wait(process, args.timeout)
        session.note('%s: exit code %s' % (topology, code))
        if code != 0:
            failed.append(topology)

    rows = read_rows(merged)
    reference = _reference(args, 'local')
    ref_rows = read_rows(reference) if reference else []
    header = ['topology', 'mode', 'repeats'] + LOCAL_COLUMNS
    if ref_rows:
        header += ['ref_p50_us', 'ref_p99_us', 'p50_vs_ref', 'p99_vs_ref']
    table = []
    keys = []
    for row in rows:
        key = (row['topology'], row['mode'])
        if key not in keys:
            keys.append(key)
    for topology, mode in keys:
        own = [row for row in rows if (row['topology'], row['mode']) == (topology, mode)]
        values = {column: median([number(row, column) for row in own]) for column in LOCAL_COLUMNS}
        line = [topology, mode, len(own)] + [fmt(values[column], 0 if column == 'msg_per_sec' else 2) for column in LOCAL_COLUMNS]
        if ref_rows:
            ref = [row for row in ref_rows if (row.get('topology'), row.get('mode')) == (topology, mode)]
            p50, p99 = median([number(row, 'p50_us') for row in ref]), median([number(row, 'p99_us') for row in ref])
            line += [fmt(p50, 2), fmt(p99, 2), diff_pct(values['p50_us'], p50), diff_pct(values['p99_us'], p99)]
        table.append(line)
    notes = ['Each value is the median of the repeats.',
             'Each repeat: %d samples after %d warm-up messages (-c, -w and -r of the example).'
             % (args.count, args.warmup)]
    if ref_rows:
        notes.append('Reference: `%s`, median of its repeats per mode.' % os.path.relpath(reference, ROOT))
    if failed:
        notes.append('Failed: %s' % ' '.join(failed))
    if rows:
        raw = session.write_raw('local', '%d repeats per mode and topology' % args.repeat, merged)
        notes.append('Raw data file: `%s`' % os.path.basename(raw))
    session.write_summary('Latency inside one process, 31_loclatency', header, table, notes)
    return EXIT_STEP_FAILED if failed else 0


# ---------------------------------------------------------------------------
# rate: 23_pubdatarate.
# ---------------------------------------------------------------------------

def asked_msg_rate(series, pixel_ns, channels):
    return channels * 1e9 / (series['w'] * series['l'] * pixel_ns)


def block_bytes(series):
    return series['w'] * series['l'] * BYTES_PER_PIXEL + BLOCK_HEADER_BYTES


def asked_rate(series, pixel_ns, channels):
    """Returns the asked rate in bytes/s for the data series, in msg/s for the message series."""
    rate = asked_msg_rate(series, pixel_ns, channels)
    return rate * block_bytes(series) if series['column'] == 'bytes_s' else rate


def rate_steps(series, start, lowest, step_pct, pixel_range):
    """Returns the (pixel_ns, channels) settings from the start rate down to the lowest rate."""
    settings = []
    candidates = sorted(((asked_rate(series, t, c), t, c)
                         for t in range(pixel_range[0], pixel_range[1] + 1) for c in range(1, MAX_CHANNELS + 1)),
                        key=lambda item: item[0])
    target, previous = start, float('inf')
    while target >= lowest:
        below = [item for item in candidates if item[0] < previous]
        if not below:
            break
        near = [item for item in below if abs(item[0] - target) <= target * 0.01]
        if near:
            best = min(near, key=lambda item: (abs(item[1] - PIXEL_NS), abs(item[0] - target)))
        else:
            best = min(below, key=lambda item: (abs(item[0] - target) / target, abs(item[1] - PIXEL_NS)))
        if best[0] < lowest * 0.98:
            break
        settings.append((best[1], best[2]))
        previous = best[0]
        target = min(target, best[0]) * (1.0 - step_pct / 100.0)
    return settings


def judge(rows, series, min_seconds, keep_up_pct):
    """True if a step kept up: one stable test without stall, long enough, delivering keep_up_pct of the asked rate."""
    if len(rows) != 1:
        return False
    row = rows[0]
    return (row.get('stability') == 'stable' and number(row, 'stall_s') == 0
            and number(row, 'seconds') >= min_seconds and number(row, series['pct']) >= keep_up_pct)


def cmd_rate(args, session):
    series = SERIES[args.series]
    start = (args.start or RATE_START[OS_TAG][args.series]) * series['scale']
    lowest = (args.lowest * series['scale']) if args.lowest else start / 4.0
    low, high = (int(value) for value in args.pixel_range.split('-'))
    steps = rate_steps(series, start, lowest, args.step, (low, high))
    if not steps:
        raise Abort(EXIT_BAD_ARGS, 'no provider setting asks for a rate between the start and the lowest rate')
    unit, scale = series['unit'], series['scale']
    overhead = 8
    print('rate %s: %d steps from %.2f to %.2f %s, probe %d s, confirmation %d s'
          % (args.series, len(steps), asked_rate(series, *steps[0]) / scale, asked_rate(series, *steps[-1]) / scale,
             unit, args.probe, args.confirm))
    print('  at most %s with one confirmation; every further confirmation adds %s'
          % (plan_time(len(steps) * (args.probe + overhead) + args.confirm + overhead), plan_time(args.confirm + overhead)))
    if args.plan:
        for index, (t, c) in enumerate(steps, start=1):
            print('  step %2d  -t=%-3d -c=%-3d asked %.3f %s' % (index, t, c, asked_rate(series, t, c) / scale, unit))
        return 0

    session.open()
    session.check_ports([ROUTER_PORT])
    memory_limit = (args.max_memory * 1e9) if args.max_memory else physical_memory() * 0.4
    merged = os.path.join(session.out, '%s.csv' % series['tag'])
    open(merged, 'w').close()
    steps_done = []
    sustained = None
    failed = False
    for index, (t, c) in enumerate(steps, start=1):
        for kind, seconds, min_seconds in (('probe', args.probe, 30), ('confirm', args.confirm, 120)):
            session.check_power()
            rows, code, reason = _rate_test(session, series, index, kind, t, c, seconds, memory_limit)
            stable = judge(rows, series, min_seconds, args.keep_up)
            append_file(merged, os.path.join(session.raw, '%s-%02d-%s.csv' % (series['tag'], index, kind)))
            mean = median([number(row, series['column'] + '_mean') for row in rows])
            pct = median([number(row, series['pct']) for row in rows])
            verdict = ' '.join(row.get('stability', '') for row in rows) or 'no data'
            session.note('step %2d %-7s -t=%d -c=%d asked %.3f %s: mean %.3f %s (%s%%), %s, %s%s'
                         % (index, kind, t, c, asked_rate(series, t, c) / scale, unit, mean / scale, unit,
                            fmt(pct, 1), verdict, 'keeps up' if stable else 'does not keep up',
                            (', ' + reason) if reason else ''))
            steps_done.append((index, kind, t, c, rows, reason))
            if code is None or not rows:
                failed = True
            if not stable:
                break
            if kind == 'confirm':
                sustained = (index, t, c)
        if sustained:
            break

    reference = _reference(args, series['tag'])
    return _rate_summary(args, session, series, steps_done, sustained, merged, reference, failed)


def _rate_test(session, series, index, kind, t, c, seconds, memory_limit):
    """Runs one provider setting for the given seconds. Returns the rows of the client, the exit code and a note."""
    tag = '%02d-%s' % (index, kind)
    base = os.path.join(session.raw, '%s-%02d-%s' % (series['tag'], index, kind))
    router = session.start(tag, 'mtrouter', keep_stdin=True)
    time.sleep(1.0)
    client = session.start(tag, '23_pubclient', ['-n', '-f=%s' % base, '-r'])
    time.sleep(0.5)
    provider = session.start(tag, '23_pubservice', ['-n', '-w=%d' % series['w'], '-h=%d' % series['h'],
                                                    '-l=%d' % series['l'], '-t=%d' % t, '-c=%d' % c,
                                                    '-d=%d' % seconds, '-s'])
    reason = ''
    deadline = time.time() + seconds + 60
    while provider.poll() is None and time.time() < deadline:
        time.sleep(1.0)
        used = processes_memory([provider.pid, router.pid, client.pid])
        if memory_limit and used > memory_limit:
            reason = 'stopped at %.1f GB of memory' % (used / 1e9)
            session.kill(provider)
            break
    code = session.wait(provider, 5)
    session.wait(client, 30)
    session.stop_router(router)
    time.sleep(1.0)
    if reason:
        code = 0
    return read_rows(base + '.csv'), code, reason


def _rate_summary(args, session, series, steps_done, sustained, merged, reference, failed):
    unit, scale, column = series['unit'], series['scale'], series['column']
    header = ['step', 'test', 'pixel_ns', 'channels', 'asked', 'mean', 'pct', 'slowest_s', 'fastest_s', 'cv_pct',
              'msg_s', 'seconds', 'verdict']
    table = []
    for index, kind, t, c, rows, reason in steps_done:
        for row in rows or [{}]:
            table.append([index, kind, t, c, fmt(asked_rate(series, t, c) / scale, 3),
                          fmt(number(row, column + '_mean') / scale, 3), fmt(number(row, series['pct']), 1),
                          fmt(number(row, column + '_min') / scale, 3), fmt(number(row, column + '_max') / scale, 3),
                          fmt(number(row, series['cv']), 2),
                          fmt(number(row, 'msg_s_mean'), 1), row.get('seconds', ''),
                          (row.get('stability', 'no data') + ((' ' + reason) if reason else ''))])

    rows = read_rows(merged)
    own = _rate_values(rows, column)
    notes = ['Values in %s. Sustained, peak and ceiling follow docs/wiki/08g-benchmark-measurement-rules.md.' % unit,
             '',
             '| | this run | reference |',
             '|---|---|---|']
    ref = _rate_values(read_rows(reference), column) if reference else None
    for name in ('sustained', 'peak', 'ceiling'):
        mine = own[name]
        theirs = ref[name] if ref else float('nan')
        notes.append('| %s | %s | %s %s |' % (name, fmt(mine / scale, 3), fmt(theirs / scale, 3), diff_pct(mine, theirs)))
    notes.append('')
    if reference:
        notes.append('Reference: `%s`.' % os.path.relpath(reference, ROOT))
    if sustained:
        index, pixel_ns, channels = sustained
        notes.append('Step %d (-t=%d -c=%d) is the first from the top that kept up for the confirmation: stable, '
                     'no stall, at least %.0f%% of the asked rate.' % (index, pixel_ns, channels, args.keep_up))
    else:
        notes.append('No setting was confirmed stable down to the lowest step.')
    if rows:
        ordered = os.path.join(session.out, 'ordered.csv')
        with open(merged, newline='') as handle:
            lines = handle.readlines()
        body = sorted(lines[1:], key=lambda line: float(line.split(',')[12] or 0))
        with open(ordered, 'w', newline='') as out:
            out.writelines(lines[:1] + body)
        raw = session.write_raw(series['tag'], '1 test per setting, %d settings' % len(set((s[2], s[3]) for s in steps_done)),
                                ordered)
        os.remove(ordered)
        notes.append('Raw data file: `%s`' % os.path.basename(raw))
    session.write_summary('%s series, 23_pubdatarate' % ('Data rate' if args.series == 'data' else 'Message rate'),
                          header, table, notes)
    return EXIT_STEP_FAILED if failed else 0


def _rate_values(rows, column):
    """Sustained, peak and ceiling of a series by the published rules."""
    stable = [number(row, column + '_mean') for row in rows
              if row.get('stability') == 'stable' and number(row, 'stall_s') == 0 and number(row, 'seconds') >= 120]
    long = [number(row, column + '_mean') for row in rows if number(row, 'seconds') >= 30]
    peaks = [number(row, column + '_max') for row in rows]
    return {'sustained': max(stable) if stable else float('nan'),
            'peak': max(peaks) if peaks else float('nan'),
            'ceiling': max(long) if long else float('nan')}


# ---------------------------------------------------------------------------
# logging: 35_loglatency.
# ---------------------------------------------------------------------------

def cmd_logging(args, session):
    sources = [int(value) for value in args.sources.split(',')]
    period, burst = LOG_PACING[OS_TAG]
    period = args.period or period
    burst = args.burst or burst
    rate = args.threads * burst * 1000.0 / period
    run_seconds = (args.count + args.warmup) / rate
    per_case = run_seconds + 15
    print('logging: sources %s, %d rounds, %d messages per source at about %.0f msg/s (%.0f s), about %s'
          % (args.sources, args.rounds, args.count, rate, run_seconds, plan_time(per_case * len(sources) * args.rounds)))
    if args.plan:
        for n in sources:
            print('  logcollector, 35_logsink -c=%d%s, %d x 35_logsource -c=%d -w=%d -t=%d -p=%d -b=%d'
                  % (n * args.threads * (args.count + args.warmup), ' -d=<file>' if args.database else '',
                     n, args.count, args.warmup, args.threads, period, burst))
        return 0

    session.open()
    session.check_ports([LOGGER_PORT])
    cases = []
    for round_no in range(1, args.rounds + 1):
        for n in sources:
            session.check_power()
            cases.append(_log_case(args, session, n, round_no, period, burst, run_seconds))

    header = ['sources', 'round', 'offered_msg_s', 'arrived_msg_s', 'received', 'expected', 'lost', 'dropped',
              'db_dropped', 'db_queue_mb', 'trip_p50_us', 'trip_p99_us', 'call_p50_ns', 'call_p99_ns', 'database']
    table = []
    failed = False
    for n, round_no, sink, source_rows, code in cases:
        failed = failed or code != 0 or not sink
        offered = sum(number(row, 'rate_msg_s') for row in source_rows)
        table.append([n, round_no, fmt(offered, 0), fmt(number(sink, 'rate_msg_s'), 0), sink.get('received', ''),
                      sink.get('expected', ''), sink.get('lost', ''), sink.get('dropped_msgs', ''),
                      sink.get('queue_dropped', ''), sink.get('queue_peak_mb', ''),
                      sink.get('p50_us', ''), sink.get('p99_us', ''),
                      fmt(median([number(row, 'p50_ns') for row in source_rows]), 0),
                      fmt(max([number(row, 'p99_ns') for row in source_rows] or [float('nan')]), 0),
                      'on' if args.database else 'off'])
    notes = ['offered: the sum of the source rates; arrived: the rate at the sink between its first and last message.',
             'dropped: messages the log collector reported as dropped; db_dropped: rows the database writer '
             'refused; db_queue_mb: the peak of its queue.',
             'trip: from the log call to the sink; call: the time of one log call in the source thread.']
    if args.sink_cpus:
        notes.append('The sink ran on CPUs %s.' % args.sink_cpus)
    session.write_summary('Logging, 35_loglatency', header, table, notes)
    return EXIT_STEP_FAILED if failed else 0


def _log_case(args, session, n, round_no, period, burst, run_seconds):
    tag = 'n%d-r%d' % (n, round_no)
    base = os.path.join(session.raw, 'logging-%s' % tag)
    expected = n * args.threads * (args.count + args.warmup)
    collector = session.start(tag, 'logcollector', keep_stdin=True)
    time.sleep(2.0)
    database = base + '.sqlog'
    sink = session.start(tag, '35_logsink', ['-c=%d' % expected, '-f=%s-sink' % base, '-l=%s' % args.label]
                         + (['-d=%s' % database] if args.database else []))
    if args.sink_cpus and not pin_process(sink.pid, parse_cpus(args.sink_cpus)):
        session.note('the sink could not be pinned to CPUs %s' % args.sink_cpus)
    time.sleep(3.0)
    start_at = int(time.time() * 1000) + 2000
    sources = [session.start('%s-s%d' % (tag, index), '35_logsource',
                             ['-c=%d' % args.count, '-w=%d' % args.warmup, '-t=%d' % args.threads,
                              '-p=%d' % period, '-b=%d' % burst, '-a=%d' % start_at,
                              '-f=%s-source-%d' % (base, index), '-l=%s' % args.label])
               for index in range(1, n + 1)]
    codes = [session.wait(source, int(run_seconds) + 60) for source in sources]
    code = session.wait(sink, 60)
    session.stop_router(collector)
    if args.database and not args.keep_db:
        for path in glob.glob(database + '*'):
            os.remove(path)
    sink_rows = read_rows(base + '-sink.csv')
    total = next((row for row in sink_rows if row.get('source') == 'all'), {})
    source_rows = [row for index in range(1, n + 1) for row in read_rows('%s-source-%d.csv' % (base, index))]
    if any(value != 0 for value in codes):
        code = code or EXIT_STEP_FAILED
    session.note('%d sources, round %d: received %s of %s, arrived %s msg/s, trip P50 %s us, exit %s'
                 % (n, round_no, total.get('received', '?'), total.get('expected', '?'),
                    total.get('rate_msg_s', '?'), total.get('p50_us', '?'), code))
    time.sleep(2.0)
    return n, round_no, total, source_rows, code if code is not None else EXIT_STEP_FAILED


# ---------------------------------------------------------------------------
# Command line.
# ---------------------------------------------------------------------------

SCENARIO_BINARIES = {
    'rate': ('mtrouter', '23_pubservice', '23_pubclient'),
    'latency': ('mtrouter', '30_pubprovider', '30_pubconsumer'),
    'local': ('31_loclatency',),
    'logging': ('logcollector', '35_logsink', '35_logsource'),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0].strip(),
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--bin', default=os.getcwd(), help='directory of the binaries (default: the current directory)')
    common.add_argument('--out', help='result directory (default: <bin>/benchmarks/<scenario>-<date>_<time>)')
    common.add_argument('--label', default=OS_TAG, help='text of the label column, no comma or quote')
    common.add_argument('--tuning', default='none', help='operating system tuning, written into the metadata')
    common.add_argument('--reference', default='auto',
                        help="published raw data file to compare with: 'auto' (newest of this platform in docs/wiki), "
                             "'none' or a path")
    common.add_argument('--plan', action='store_true', help='print the steps and the time, run nothing')
    commands = parser.add_subparsers(dest='command', required=True, metavar='scenario',
                                     help='23 (rate), 30 (latency), 31 (local) or 35 (logging)')

    latency = commands.add_parser('30', aliases=['latency'], parents=[common], help='30_publatency, all modes')
    latency.set_defaults(scenario='latency')
    latency.add_argument('--modes', help='comma separated modes (default: all 22)')
    latency.add_argument('--count', type=int, default=5000)
    latency.add_argument('--warmup', type=int, default=1000)
    latency.add_argument('--runs', type=int, default=10)
    latency.add_argument('--retries', type=int, default=1, help='attempts more for a mode that failed')
    latency.add_argument('--timeout', type=int, default=300, help='seconds one mode may take')
    latency.add_argument('--samples', action='store_true', help='also write every sample (-r)')

    local = commands.add_parser('31', aliases=['local'], parents=[common], help='31_loclatency, both topologies')
    local.set_defaults(scenario='local')
    local.add_argument('--topologies', default='same,cross')
    local.add_argument('--modes', default='all')
    local.add_argument('--count', type=int, default=5000)
    local.add_argument('--warmup', type=int, default=1000)
    local.add_argument('--repeat', type=int, default=10)
    local.add_argument('--timeout', type=int, default=1800)

    rate = commands.add_parser('23', aliases=['rate'], parents=[common], help='23_pubdatarate, a step-down series')
    rate.set_defaults(scenario='rate')
    rate.add_argument('--series', choices=['data', 'msg'], required=True)
    rate.add_argument('--start', type=float, help='asked rate of the first step, GB/s or M msg/s (default per OS)')
    rate.add_argument('--lowest', type=float, help='lowest asked rate to try (default: a quarter of the start)')
    rate.add_argument('--step', type=float, default=5.0, help='percent the asked rate goes down per step')
    rate.add_argument('--probe', type=int, default=35, help='seconds of the probe test of a step')
    rate.add_argument('--confirm', type=int, default=180, help='seconds of the confirmation test')
    rate.add_argument('--keep-up', type=float, default=95.0,
                      help='percent of the asked rate a stable step must deliver to end the series')
    rate.add_argument('--pixel-range', default='20-60', help='pixel times in ns the steps may use')
    rate.add_argument('--max-memory', type=float, help='GB the provider, router and client may use together (default: 40%% of RAM)')

    logging_cmd = commands.add_parser('35', aliases=['logging'], parents=[common], help='35_loglatency, 1..N sources')
    logging_cmd.set_defaults(scenario='logging')
    logging_cmd.add_argument('--sources', default='1,2,4', help='comma separated source counts')
    logging_cmd.add_argument('--rounds', type=int, default=1)
    logging_cmd.add_argument('--count', type=int, default=1500000, help='measured messages per source thread')
    logging_cmd.add_argument('--warmup', type=int, default=0)
    logging_cmd.add_argument('--threads', type=int, default=1, help='logging threads per source')
    logging_cmd.add_argument('--period', type=int, help='ms between bursts (default per OS)')
    logging_cmd.add_argument('--burst', type=int, help='messages per burst (default per OS)')
    logging_cmd.add_argument('--database', action='store_true', help='the sink saves the messages in a .sqlog file')
    logging_cmd.add_argument('--keep-db', action='store_true', help='keep the .sqlog files')
    logging_cmd.add_argument('--sink-cpus', help="CPUs the sink may run on, for example '0-11' (default: any)")

    args = parser.parse_args()
    if any(ch in args.label for ch in ',"\r\n') or len(args.label) > 32:
        print('error: the label must have at most 32 characters, no comma or quote', file=sys.stderr)
        return EXIT_BAD_ARGS

    missing = [name for name in SCENARIO_BINARIES[args.scenario] if find_exe(args.bin, name) is None]
    if missing and not args.plan:
        print('error: %s not found in %s; start the script in the directory of the binaries or pass --bin'
              % (', '.join(missing), os.path.abspath(args.bin)), file=sys.stderr)
        return EXIT_BAD_ARGS

    session = Session(args, args.scenario) if not args.plan else None
    handler = {'latency': cmd_latency, 'local': cmd_local, 'rate': cmd_rate, 'logging': cmd_logging}[args.scenario]
    try:
        return handler(args, session)
    except Abort as error:
        print('error: %s' % error, file=sys.stderr)
        return error.code
    except KeyboardInterrupt:
        print('interrupted', file=sys.stderr)
        return EXIT_STEP_FAILED
    finally:
        if session:
            session.cleanup()


if __name__ == '__main__':
    sys.exit(main())
