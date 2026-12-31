#!/usr/bin/env python3
# ===========================================================================
# Runs an application as a scenario and reports one verdict.
#
# A scenario starts a list of processes in order, waits for the last one, and
# passes only when every process ended the way the scenario says and every
# expected line appeared in the output.
#
#   python3 run_scenarios.py                                  # reads ./scenarios.json
#   python3 run_scenarios.py --file s.json --only smoke
#   python3 run_scenarios.py --json                           # machine readable
#
# The scenario file format is SCHEMA below, and "--help" prints it.
# Exit code 0 when every scenario passed, 1 otherwise, 2 on a bad file.
# ===========================================================================
import argparse
import collections
import contextlib
import difflib
import glob
import importlib.util
import io
import json
import os
import platform
import re
import socket
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

try:
    import resource
except ImportError:                                 # Windows: count_cpu() adds it up
    resource = None

SCHEMA = """Scenario file: {"scenarios": [ { ... }, ... ]}

  name      Scenario name.
  procs     Processes, started in the listed order. The last one leads: the
            scenario ends when it ends.
  timeout   Seconds before the scenario is failed and killed. Default 60.
@ROUTER@  stop      Stop one process while the others keep running, so the peers can be
            seen reacting to it. See below.

Process: {"binary": "myapp", "args": [], "expect": ["regex"], "exit": 0}
  binary   Name without a platform suffix; looked up in the build directory.
  name     Label for this process, for reports and for "stop". Default: binary.
  args     Command line arguments.
  expect   Regular expressions that all have to match the lines the process wrote:
           @WRITTEN@.
  reject   Regular expressions that must not match those lines.
  stdin    Lines written to the process's standard input once it has started;
           the stream is closed after the last one. Without this key the process
           still gets its own standard input, which nothing writes to or closes.
  exit     Required exit code; null accepts any. Omitted, the lead has to exit 0
           and any other process may exit with any code. A process other than
           the lead that has one is given until the timeout to end on its own
           after the lead has ended. A process the runner had to stop fails its
           "exit", whatever code the stop gave it. A process that crashes fails
           the scenario.
  lead     true to make this the process whose end ends the scenario. Default:
           the last one in the list.
  delay    Seconds to wait before starting the next process. Default 0.5.

Stop: {"proc": "provider", "after": "consumer: ready", "signal": "term"}
  proc     The process to stop, by its name.
  after    A regular expression: the process is stopped once this matches a
           line of any process. A number instead waits that many seconds. Omitted, the
           process is stopped as soon as it is running.
  signal   "term" (default), "kill" or "freeze". "kill" is an abrupt loss of the
           peer. "freeze" suspends it: it stays connected and answers nothing, so a
           deadline on a silent peer is seen; it is killed when the scenario ends.
  A list of these runs them in order.

The lines of a failing process are printed with the verdict, and a passing
scenario prints the line every expectation matched and the last 150 lines of the
lead, so one run is the whole evidence. --quiet prints only the verdict.

The peer going away is the key "stop", so it needs no shell. Never start the
processes by hand with &, sleep, pkill or ps.
"""

SUFFIX = '.exe' if platform.system() == 'Windows' else ''


def fail(message, code=2):
    # Output already printed is flushed first: stdout is block-buffered into a
    # pipe, so without this the error reaches the reader before the lines it is
    # about.
    sys.stdout.flush()
    sys.stderr.write('error: {}\n'.format(message))
    sys.exit(code)


ROUTER_PORT = 8181
ROUTER_READY_SECONDS = 10.0

# A build writes its binaries a little after it reads the sources, so a difference
# under this is the build itself and not an edit.
STALE_TOLERANCE_SECONDS = 30.0
OUTPUT_TAIL_LINES = 40
PASS_TAIL_LINES = 150
# A heading of the trail a generated consumer logs after fail(); its entries are indented under it.
TRAIL_HEAD = re.compile(r'^  (?:how each step ended:|the last \d+ arrivals, oldest first:)$')
# How many unmet expectations a failed verdict names.
MISSES_NAMED = 4
# The most CPU a scenario's processes may use together, in cores, averaged over the
# scenario. Programs that block until their next message stay far below it.
CPU_LIMIT = 0.5
# The shortest span, in seconds, the CPU is averaged over. Starting the processes costs
# the same in a scenario of a fraction of a second, which polling does not explain.
CPU_WINDOW = 2.0
# How alike a printed line and a missed expectation must be for the line to be named.
NEAREST_CUTOFF = 0.6


def is_listening(port, host='127.0.0.1'):
    """Tells whether anything accepts a connection on the port right now."""
    probe = socket.socket()
    probe.settimeout(0.5)
    try:
        probe.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        probe.close()


# The router port line of a config/*.init file.
PORT_RE = re.compile(r'^[ \t]*router::\*::port::tcpip[ \t]*=[ \t]*(\d+)', re.MULTILINE)
# A key for mtrouter alone: only the file it reads itself has one.
ROUTER_KEY_RE = re.compile(r'^[ \t]*\w+::mtrouter::', re.MULTILINE)


def port_files(directory):
    """(is it the file of mtrouter, text, port match) of each config/*.init in the
    directory that names a router port, the files of the project first."""
    files = []
    for path in sorted(glob.glob(os.path.join(directory, 'config', '*.init'))):
        try:
            with open(path, encoding='utf-8', errors='replace') as handle:
                text = handle.read()
        except OSError:
            continue
        found = PORT_RE.search(text)
        if found:
            files.append((ROUTER_KEY_RE.search(text) is not None, text, found))
    return sorted(files, key=lambda item: item[0])


def router_port(directories):
    """The router port a config/*.init beside the binaries names, else ROUTER_PORT."""
    for directory in directories:
        for _, _, found in port_files(directory):
            return int(found.group(1))
    return ROUTER_PORT


# The suffixes a framework service is built with, whichever system built it.
SERVICE_SUFFIXES = ('.exe', '')


# An installation keeps mtrouter in the directory above this tool.
INSTALLED_SERVICES = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def find_service(name, directories):
    """A framework service binary of this name, with or without a suffix."""
    for directory in directories:
        for suffix in SERVICE_SUFFIXES:
            path = os.path.join(directory, name + suffix)
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return path
    return None


def router_config(binary, port):
    """A copy of the file mtrouter reads, with this port, or None when it has the port."""
    own = [entry for entry in port_files(os.path.dirname(os.path.abspath(binary))) if entry[0]]
    if not own or int(own[0][2].group(1)) == port:
        return None
    _, text, found = own[0]
    number, path = tempfile.mkstemp(prefix='mtrouter-', suffix='.init')
    with os.fdopen(number, 'w', encoding='utf-8') as handle:
        handle.write(text[:found.start(1)] + str(port) + text[found.end(1):])
    return path


def port_owner(port):
    """The executable that listens on the TCP port, or None where the system does not tell.

    Linux: the listening socket in /proc/net/tcp*, then the process holding it.
    Windows: the TCP listener tables of iphlpapi, then the image of the owning process.
    Elsewhere: lsof. A process of another user is often not readable and gives None.
    """
    if sys.platform.startswith('linux'):
        return linux_port_owner(port)
    if sys.platform == 'win32':
        return windows_port_owner(port)
    return lsof_port_owner(port)


def windows_port_owner(port):
    """port_owner() from the listener PID and QueryFullProcessImageNameW."""
    import ctypes
    from ctypes import wintypes
    pid = windows_listener_pid(port)
    if pid is None:
        return None
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    process_query_limited_information = 0x1000
    handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(32768)
        path = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
            return None
        return path.value or None
    finally:
        kernel32.CloseHandle(handle)


def windows_listener_pid(port):
    """The PID listening on the TCP port, from GetExtendedTcpTable over IPv4 and IPv6."""
    import ctypes
    from ctypes import wintypes
    import struct
    iphlpapi = ctypes.WinDLL('iphlpapi')
    iphlpapi.GetExtendedTcpTable.restype = wintypes.DWORD
    iphlpapi.GetExtendedTcpTable.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL, wintypes.ULONG,
        ctypes.c_int, wintypes.ULONG]
    tcp_table_owner_pid_listener = 3
    error_insufficient_buffer = 122
    # Address family, row size, offset of the local port, offset of the owning PID.
    layouts = ((socket.AF_INET, 24, 8, 20), (socket.AF_INET6, 56, 20, 52))
    for family, row_size, port_at, pid_at in layouts:
        size = wintypes.DWORD(0)
        table = None
        result = iphlpapi.GetExtendedTcpTable(None, ctypes.byref(size), False, family,
                                              tcp_table_owner_pid_listener, 0)
        while result == error_insufficient_buffer:
            table = ctypes.create_string_buffer(size.value)
            result = iphlpapi.GetExtendedTcpTable(table, ctypes.byref(size), False, family,
                                                  tcp_table_owner_pid_listener, 0)
        if result != 0 or table is None:
            continue
        raw = table.raw
        count = struct.unpack_from('<I', raw, 0)[0]
        for index in range(count):
            row = 4 + index * row_size
            local = struct.unpack_from('<I', raw, row + port_at)[0]
            if socket.ntohs(local & 0xFFFF) == int(port):
                return struct.unpack_from('<I', raw, row + pid_at)[0]
    return None


def lsof_port_owner(port):
    """port_owner() from lsof: the listening process, then the program its txt entry names."""
    found = command_output(['lsof', '-nP', '-a', '-iTCP:{}'.format(int(port)),
                            '-sTCP:LISTEN', '-Fp'])
    pid = next((line[1:] for line in (found or '').splitlines()
                if line.startswith('p') and line[1:].isdigit()), None)
    if pid is None:
        return None
    return lsof_executable(command_output(['lsof', '-nP', '-a', '-p', pid, '-d', 'txt',
                                           '-Fn']))


def lsof_executable(fields):
    """The first file name of lsof -Fn field output: the program a txt query lists first."""
    return next((line[1:] for line in (fields or '').splitlines()
                 if line.startswith('n') and len(line) > 1), None)


def command_output(command, timeout=10):
    """The standard output of a command that exited 0, or None."""
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                                stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def linux_port_owner(port):
    """port_owner() from /proc: the listening socket's inode, then the process holding it."""
    sockets = set()
    for table in ('/proc/net/tcp', '/proc/net/tcp6'):
        try:
            with open(table, encoding='ascii', errors='replace') as handle:
                rows = handle.read().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            fields = row.split()
            if len(fields) > 9 and fields[3] == '0A' \
                    and int(fields[1].rsplit(':', 1)[1], 16) == port:
                sockets.add('socket:[{}]'.format(fields[9]))
    if not sockets:
        return None
    for pid in os.listdir('/proc'):
        if not pid.isdigit():
            continue
        folder = os.path.join('/proc', pid, 'fd')
        try:
            for fd in os.listdir(folder):
                if os.readlink(os.path.join(folder, fd)) in sockets:
                    return os.readlink(os.path.join('/proc', pid, 'exe'))
        except OSError:
            continue
    return None


def foreign_router(port, searched):
    """Names the process serving the router port, and whether it is the router the run
    would start itself: (' by <who>', own)."""
    owner = port_owner(port)
    if owner is None:
        return ' by a process', False
    own = find_service('mtrouter', searched)
    if owner.endswith(' (deleted)'):
        return ' by {}, whose binary was replaced or deleted after it started'.format(
            owner[:-len(' (deleted)')].replace(os.sep, '/')), False
    if own is not None and os.path.normcase(os.path.realpath(own)) == \
            os.path.normcase(os.path.realpath(owner)):
        return " by this project's {}".format(owner.replace(os.sep, '/')), True
    return ' by {}'.format(owner.replace(os.sep, '/')), False


def start_service(binary, port, args=(), cwd=None, timeout=ROUTER_READY_SECONDS):
    """Starts a long-lived service and waits for the process it started to listen.

    mtrouter gets the port of the project when its own configuration has another.
    """
    is_router = os.path.splitext(os.path.basename(binary))[0] == 'mtrouter'
    config = router_config(binary, port) if is_router and not args else None
    try:
        return launch_service(binary, port, ['--load=' + config] if config else args,
                              cwd, timeout)
    finally:
        if config:
            os.remove(config)


def launch_service(binary, port, args, cwd, timeout):
    """Starts the service with these arguments and waits until it listens.

    Returns (handle, '') or (None, why). On POSIX --service is the unattended mode:
    no console loop, so a standard input at /dev/null cannot end it. On Windows it
    hands the process to the Service Control Manager, which refuses one the manager
    did not start, so console mode is used there and its standard input is held
    open instead.

    The wait ends when the service this call started exits, so a port another
    process already holds is never taken for readiness.
    """
    if platform.system() == 'Windows':
        command, feed = [binary] + list(args), subprocess.PIPE
    else:
        command, feed = [binary, '--service'] + list(args), subprocess.DEVNULL
    handle = subprocess.Popen(command, cwd=cwd, stdin=feed,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    name = os.path.basename(binary)
    deadline = time.time() + timeout
    while time.time() < deadline:
        if handle.poll() is not None:
            return None, '{} exited {} before it listened on port {}'.format(
                name, handle.returncode, port)
        if is_listening(port):
            return handle, ''
        time.sleep(0.2)
    stop_services([handle])
    return None, '{} did not listen on port {} within {:.0f}s'.format(
        name, port, timeout)


def stop_services(handles, timeout=10.0):
    """Stops long-lived services and waits for each one to be gone.

    'terminate()' returns before the process has released its port, and the next
    thing to start then connects to a corpse's successor instead of to its own.
    """
    live = [handle for handle in handles if handle is not None]
    for handle in live:
        if handle.poll() is None:
            try:
                handle.terminate()
            except OSError:
                pass
    deadline = time.time() + timeout
    for handle in live:
        try:
            handle.wait(timeout=max(0.5, deadline - time.time()))
        except subprocess.TimeoutExpired:
            try:
                handle.kill()
                handle.wait(timeout=5.0)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if handle.poll() is not None:
            count_cpu(handle)


def tools_dir():
    """The directory holding this tool, spelled for a command line."""
    return os.path.dirname(os.path.abspath(__file__)).replace(chr(92), '/')


def build_advice():
    """The command that builds this project, in its framework's own words."""
    return '  ' + dialect('BUILD_COMMAND',
                          'build the project, then run this again').format(tools=tools_dir())


def nothing_built(build_dirs):
    """True when not one executable exists in any of the build directories."""
    for directory in build_dirs:
        if not os.path.isdir(directory):
            continue
        for entry in os.listdir(directory):
            path = os.path.join(directory, entry)
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return False
    return True


def find_binary(name, build_dirs):
    """Finds an executable by name, with or without the platform suffix."""
    for directory in build_dirs:
        for candidate in (name + SUFFIX, name):
            path = os.path.join(directory, candidate)
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return path
    return None


# Every remedy this tool prints names a file or a command, and those belong to the
# framework the project is built with. scenario_dialect.py beside this file carries
# them; with no such file the neutral wording below is used, so a project built with
# any framework is told what to do in its own terms and never in another's.
def _load_dialect():
    """scenario_dialect.py beside this file, or None where there is none."""
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, 'scenario_dialect.py')
    if not os.path.isfile(path):
        return None
    spec = importlib.util.spec_from_file_location('scenario_dialect', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Loaded by path, never by sys.path: a file of this name in the project being
# measured would otherwise decide what the runner says.
DIALECT = _load_dialect()


def dialect(name, neutral):
    """The framework's wording for one remedy, or the neutral one."""
    return getattr(DIALECT, name, neutral) if DIALECT is not None else neutral


# The "router" key of the scenario file in --help, and what "expect" matches.
HELP_ROUTER = '  router    true to start mtrouter first. Default false.\n'
HELP_WRITTEN = ('the messages of its log file under logs/ beside the executable, without\n'
                '           their time, thread and priority, and its standard output')


# A router port served by a process that is not the project's own router.
FOREIGN_ROUTER_HINT = dialect('FOREIGN_ROUTER',
                              'a router from another build is not supported and the '
                              'mismatch is not detected: stop it, or give this project '
                              'another router port')


# A binary older than the sources it was built from is the previous program. Its
# failures read as logic or environment faults and cost a diagnosis every time, so
# the run is refused before anything starts.
SOURCE_SUFFIXES = (('.cpp', '.hpp', '.h', '.cc', '.cxx')
                   + tuple(dialect('SOURCE_SUFFIXES', ())))
SOURCE_SKIP = {'build', '.git', '.vs', '.idea', '__pycache__'}


def newest_source(root):
    """The newest source of the project, as (path, mtime), or (None, 0)."""
    newest, when = None, 0.0
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SOURCE_SKIP and not d.startswith('.')]
        for name in files:
            if not name.endswith(SOURCE_SUFFIXES) and name != 'CMakeLists.txt':
                continue
            path = os.path.join(folder, name)
            try:
                stamp = os.path.getmtime(path)
            except OSError:
                continue
            if stamp > when:
                newest, when = path, stamp
    return newest, when


# An open section: a generator wrote it and nothing has replaced it yet. Every tool
# that writes one or fills one spells it this way.
TODO_MARKER_RE = re.compile(r'//\s*TODO\(you\)\s+([A-Za-z_][\w]*)\s*:')


def open_markers(root):
    """Every TODO(you) marker still in the project, as (path, line, slot)."""
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SOURCE_SKIP and not d.startswith('.')]
        for name in sorted(files):
            if not name.endswith(SOURCE_SUFFIXES):
                continue
            path = os.path.join(folder, name)
            try:
                with open(path, encoding='utf-8') as handle:
                    lines = handle.read().splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            for number, line in enumerate(lines, 1):
                hit = TODO_MARKER_RE.search(line)
                if hit:
                    found.append((path, number, hit.group(1)))
    return found


def stale_binaries(scenarios, build_dirs, root):
    """Whether the sources were edited and no build has run since.

    The reference is the **newest** of the executables, not each one of them: an
    incremental build relinks only the targets whose own sources changed, so a
    binary older than the newest source is normal once a build has run. What is
    never normal is every binary being older than the newest source, which means
    no build ran between the edit and this call.

    Returns a list of (binary path, source path, minutes between them), empty when
    the build is current.
    """
    source, when = newest_source(root)
    if source is None:
        return []
    seen, found = set(), []
    for scenario in scenarios:
        for spec in scenario.get('procs') or []:
            name = spec.get('binary')
            if not name or name in seen:
                continue
            seen.add(name)
            path = find_binary(name, build_dirs)
            if path is None:
                continue
            try:
                found.append((path, os.path.getmtime(path)))
            except OSError:
                continue
    if not found:
        return []
    built = max(stamp for _, stamp in found)
    if built >= when - STALE_TOLERANCE_SECONDS:
        return []
    return [(path, source, (when - built) / 60.0) for path, _ in found]


def proc_name(spec):
    return spec.get('name') or spec['binary']


def send_stdin(handle, lines):
    """Write the lines to the process and close the stream."""
    try:
        for line in lines:
            handle.stdin.write(line if line.endswith('\n') else line + '\n')
        handle.stdin.flush()
        handle.stdin.close()
    except (OSError, ValueError):
        pass


STOP_SIGNALS = ('term', 'kill', 'freeze')


def freeze(handle):
    """Suspend one running process: it keeps its connections and runs nothing."""
    if SUFFIX:
        import ctypes
        suspend = ctypes.WinDLL('ntdll').NtSuspendProcess
        suspend.argtypes = [ctypes.c_void_p]
        if suspend(int(handle._handle)) < 0:
            raise OSError('the process could not be suspended')
    else:
        handle.send_signal(signal.SIGSTOP)


def stop_handle(handle, signal_name):
    """Stop one running process, abruptly for "kill"; "freeze" suspends it."""
    if handle.poll() is not None:
        return
    if signal_name == 'freeze':
        handle.frozen = True
        freeze(handle)
    elif signal_name == 'kill' or getattr(handle, 'frozen', False):
        handle.kill()
    else:
        handle.terminate()


# What one process may keep in memory. A pipe holds about 64 KB, and a process that
# fills it blocks in write() until someone reads, so every process is drained from
# the moment it starts. The whole output goes to its spool file; this is the tail
# kept for matching and for the report.
TAIL_LIMIT = 4 * 1024 * 1024


# The layout prefix of a log line the generated project.init writes, up to the message.
LOG_PREFIX = re.compile(r'^[^\n]*? >>> \] ')
# Seconds a log file is read on after its process ended, for lines still being written.
LOG_SETTLE_SECONDS = 0.5
# The line the generated consumer logs as a step begins.
STEP_LINE = re.compile(r'^step \w+$')
# Lines of one stream still waiting for their copy in the other stream.
PAIR_WINDOW = 1000
# Characters of a line of output shown beside the process it came from.
SHOWN_WIDTH = 200
# The two streams of one process.
STREAM_OUT, STREAM_LOG = 0, 1


class StepLine(str):
    """A logged line that says which step began."""


class LinePairs(object):
    """Pairs a line a process prints with the same line in its log file."""

    def __init__(self):
        self._waiting = (collections.deque(), collections.deque())
        self._counts = (collections.Counter(), collections.Counter())

    def keep(self, line, stream):
        """False when line is the copy of a line the other stream already gave."""
        text = line.rstrip('\r\n')
        other = 1 - stream
        if text in self._counts[other]:
            self._waiting[other].remove(text)
            self._forget(other, text)
            return False
        waiting = self._waiting[stream]
        waiting.append(text)
        self._counts[stream][text] += 1
        if len(waiting) > PAIR_WINDOW:
            self._forget(stream, waiting.popleft())
        return True

    def _forget(self, stream, text):
        counts = self._counts[stream]
        counts[text] -= 1
        if counts[text] <= 0:
            del counts[text]


# A line a generated failure path writes: fail(), a deadline, a stall.
FAIL_LINE = re.compile(r'^FAIL\b')


class Provenance(object):
    """Which stream the kept lines of one process came from: lines kept from its log
    file, FAIL lines it logged and never printed, FAIL lines it printed."""

    def __init__(self):
        self.logged = 0
        self._log_fail = collections.Counter()
        self.out_fail = 0

    def note(self, text, stream, kept):
        """Counts one line; kept is false for the copy of a line the other stream gave."""
        failing = FAIL_LINE.match(text) is not None
        if kept:
            if stream == STREAM_LOG:
                self.logged += 1
                if failing:
                    self._log_fail[text] += 1
            elif failing:
                self.out_fail += 1
        elif failing and stream == STREAM_OUT and self._log_fail[text] > 0:
            self._log_fail[text] -= 1
            self.out_fail += 1

    def counts(self):
        """(lines kept from the log, FAIL lines from the log only, FAIL lines printed)."""
        return self.logged, sum(n for n in self._log_fail.values() if n > 0), self.out_fail


# The provenance of every process of this run, summed as each one ends.
_PROVENANCE = [0, 0, 0]


def provenance_line(counts):
    """The line that says where the shown lines came from, or None when none was logged."""
    logged, log_fail, out_fail = counts
    if not logged:
        return None
    line = ('Each process\'s lines are what it printed and what it logged, merged as they '
            'reached the runner, not in the order written')
    if log_fail and not out_fail:
        line += '; its FAIL lines came from its log file only, not its standard output'
    elif log_fail:
        line += ('; {} FAIL line(s) came from a log file only, {} from standard output'
                 .format(log_fail, out_fail))
    return line + '.'


def log_file_of(log_dir, mark, since):
    """The log file under log_dir started after since whose first line holds mark."""
    try:
        names = os.listdir(log_dir)
    except OSError:
        return None
    for name in names:
        path = os.path.join(log_dir, name)
        try:
            if not name.endswith('.log') or os.path.getmtime(path) < since - 2:
                continue
            with open(path, encoding='utf-8', errors='replace') as handle:
                if mark in handle.readline():
                    return path
        except OSError:
            continue
    return None


class OutputReader(object):
    """Drains one process line by line, spools it to a file and keeps the tail.

    Every process gets one from the moment it is launched. A process that is only
    drained at cleanup blocks in write() once the pipe is full and never reaches
    its own work, and the scenario then reports a timeout with no cause in it.
    """

    def __init__(self, handle, path, log_dir=None):
        self._handle = handle
        self._path = path
        self._lines = []
        self._size = 0
        self._dropped = 0
        self._lock = threading.Lock()
        self._pairs = LinePairs()
        self._provenance = Provenance()
        self._spool = open(path, 'w', encoding='utf-8', errors='replace')
        self._thread = threading.Thread(target=self._pump)
        self._thread.daemon = True
        self._thread.start()
        self._follower = None
        if log_dir:
            self._follower = threading.Thread(target=self._follow, args=(log_dir, time.time()))
            self._follower.daemon = True
            self._follower.start()

    def _pump(self):
        for line in iter(self._handle.stdout.readline, ''):
            self._take(line, STREAM_OUT)
        try:
            self._handle.stdout.close()
        except (OSError, ValueError):
            pass

    def _follow(self, log_dir, since):
        """Takes the lines of the log file this process writes, without their layout prefix.

        The file is the one under log_dir whose first line names this process's ID. It
        is read until the process has ended and the file has nothing more.
        """
        mark = 'with ID [ {} ]'.format(self._handle.pid)
        found = None
        while found is None:
            found = log_file_of(log_dir, mark, since)
            if found is None:
                if self._handle.poll() is not None:
                    found = log_file_of(log_dir, mark, since)
                    if found is None:
                        return
                else:
                    time.sleep(0.05)
        idle = 0.0
        pending = ''
        with open(found, encoding='utf-8', errors='replace') as log:
            while True:
                chunk = log.readline()
                if chunk:
                    idle = 0.0
                    pending += chunk
                    if pending.endswith('\n'):
                        if mark not in pending:
                            self._take(LOG_PREFIX.sub('', pending, count=1), STREAM_LOG)
                        pending = ''
                    continue
                if self._handle.poll() is not None:
                    idle += 0.05
                    if idle > LOG_SETTLE_SECONDS:
                        break
                time.sleep(0.05)
        if pending and mark not in pending:
            self._take(LOG_PREFIX.sub('', pending, count=1) + '\n', STREAM_LOG)

    def _take(self, line, stream):
        """Spools one line and keeps it in the tail, once when both streams carry it."""
        with self._lock:
            kept = self._pairs.keep(line, stream)
            self._provenance.note(line.rstrip('\r\n'), stream, kept)
            if not kept:
                return
            if not self._spool.closed:
                self._spool.write(line)
            if stream == STREAM_LOG and STEP_LINE.match(line.rstrip('\r\n')):
                line = StepLine(line)
            self._lines.append(line)
            self._size += len(line)
            while self._size > TAIL_LIMIT and len(self._lines) > 1:
                self._size -= len(self._lines.pop(0))
                self._dropped += 1

    def text(self, steps=True):
        """The lines kept; without the logged step lines when steps is false."""
        with self._lock:
            return ''.join(line for line in self._lines
                           if steps or not isinstance(line, StepLine))

    def provenance(self):
        """Provenance.counts() of this process."""
        with self._lock:
            return self._provenance.counts()

    def dropped(self):
        """Lines written past the tail limit; they are in the spool file only."""
        with self._lock:
            return self._dropped

    def path(self):
        return self._path

    def join(self, timeout):
        self._thread.join(timeout)
        if self._follower is not None:
            self._follower.join(timeout)
        with self._lock:
            try:
                self._spool.close()
            except (OSError, ValueError):
                pass


class LaggingReader(OutputReader):
    """An OutputReader that hands every line over late. The self-test uses it."""

    def _take(self, line, stream):
        time.sleep(0.2)
        OutputReader._take(self, line, stream)


def resolve_stops(scenario, handles, index_of):
    """Turn the scenario's stop entries into (spec, handle, trigger) triples."""
    stops = scenario.get('stop')
    if stops is None:
        return []
    if isinstance(stops, dict):
        stops = [stops]
    pending = []
    for entry in stops:
        target = entry.get('proc')
        if target not in index_of:
            return 'stop names {!r}, which is not a process in this scenario'.format(target)
        if entry.get('signal', 'term') not in STOP_SIGNALS:
            return 'stop gives signal {!r}: it is one of {}'.format(
                entry['signal'], ', '.join(STOP_SIGNALS))
        if entry.get('signal') == 'freeze' and index_of[target] == next(
                (i for i, spec in enumerate(scenario['procs']) if spec.get('lead')),
                len(scenario['procs']) - 1):
            return ('stop freezes {!r}, the lead, whose end ends the scenario: freeze a peer '
                    'and let the program that has the deadline lead'.format(target))
        pending.append({'handle': handles[index_of[target]][1],
                        'proc': target,
                        'after': entry.get('after'),
                        'signal': entry.get('signal', 'term')})
    return pending


def fire_stops(pending, started, texts):
    """Stop every process whose trigger has come true in any of texts. Returns what is left."""
    left = []
    for entry in pending:
        after = entry['after']
        ready = (after is None
                 or (isinstance(after, (int, float)) and time.time() - started >= after)
                 or (isinstance(after, str)
                     and any(re.search(after, text, re.MULTILINE) for text in texts)))
        if ready:
            entry['handle'].stopped_by_scenario = True
            entry['fired_at'] = time.time() - started
            entry['fired_clock'] = time.time()
            stop_handle(entry['handle'], entry['signal'])
        else:
            left.append(entry)
    return left


def open_expectations(handles):
    """Names the expectations still open, for a failure judged before any of them."""
    slots = []
    for spec, _ in handles:
        for pattern in spec.get('expect', []):
            hole = re.match(r'TODO\(you\)\s+(\w+)', pattern) \
                if isinstance(pattern, str) else None
            if hole and hole.group(1) not in slots:
                slots.append(hole.group(1))
    if not slots:
        return ''
    return ('; still open, and failing next once this is fixed: {}. Fill {} in the same '
            'call'.format(', '.join(slots), 'it' if len(slots) == 1 else 'them'))


def stops_missed(pending, lead=None, code=None, output='', seen=''):
    """Why the scenario proves nothing, when a stop it declared never fired.

    A stop is the experiment the scenario exists to run. Cleanup terminates every
    process whether it fired or not, so without this the scenario passes having
    never injected the fault it names. A lead that exited non-zero failed on its own.
    """
    entry = pending[0]
    after = entry['after']
    hole = re.match(r'TODO\(you\)\s+(\w+)', after) if isinstance(after, str) else None
    if hole:
        return ('the stop on {} never fired: its trigger is still the open section '
                '"{}". {}'.format(
                    entry['proc'], hole.group(1),
                    dialect('FILL_HOLE',
                            'Print one line from the code that serves it, while {proc} '
                            'is serving').format(proc=entry['proc'])))
    if isinstance(after, (int, float)):
        why = 'the run ended before {}s'.format(after)
    else:
        why = 'nothing matched {!r} in the lines of any process{}'.format(after, seen)
    if code:
        last = [line.strip() for line in output.splitlines() if line.strip()]
        return ('the stop on {} never fired: {}, and {} exited {} before it with nothing '
                'taken away, so it failed on its own (last line: {!r}). Fix that '
                'failure first; it is the same one the normal run reports. A hold '
                'step does not help a lead that fails'
                .format(entry['proc'], why, lead, code, last[-1] if last else ''))
    skipped = re.match(r'\^step (\w+)\$$', after) if isinstance(after, str) else None
    if skipped and re.search(r'^step \w+$', output, re.MULTILINE):
        return ('the stop on {} never fired: {}; {} printed its other steps and never began '
                'step {}, so a wait does not help: {}'.format(
                    entry['proc'], why, lead, skipped.group(1),
                    dialect('STEP_SKIPPED',
                            'every path the lead takes must reach that step')))
    # The lead outrunning the match is the common cause and the remedy is a step,
    # not a sleep: a run that reaches for pkill or a shell sleep here has lost the
    # scenario file as the one place the experiment is written down.
    return ('the stop on {} never fired: {}, so the scenario did not test what it '
            'declares. A lead that finishes before the match is reached outruns the '
            'stop: {}'.format(
                entry['proc'], why,
                dialect('HOLD_THE_LEAD',
                        'hold the lead there, so it is still running when the line '
                        'the stop matches has been printed')))


def elsewhere(entry, lead_index, handles, readers):
    """The lead's line nearest to a stop's trigger that no process printed."""
    after = entry['after']
    if not isinstance(after, str):
        return ''
    texts = dict((index, reader.text()) for index, reader in readers.items())
    return printed_by(after, lead_index, handles, texts)


def stop_unmatched(entry, lead_index, handles, readers):
    """Why a stop had not fired when the scenario timed out."""
    after = entry['after']
    if not isinstance(after, str):
        return 'the stop on {} never fired'.format(entry['proc'])
    return ('the stop on {} never fired: nothing matched {!r} in the lines of any '
            'process{}'.format(entry['proc'], after,
                               elsewhere(entry, lead_index, handles, readers)))


# A stop that fires less than this before the lead exits came too late to be the cause.
LATE_STOP_SECONDS = 1.0


def stop_too_late(entry, lead, gap):
    """Why a stop that matched still tested nothing: the lead was done by then."""
    when = 'only after {} had exited'.format(lead) if entry.get('late') or gap < 0 \
        else '{:.0f} ms before {} exited'.format(gap * 1000, lead)
    return ('. The stop on {} matched {!r} {}, so {} was lost when the lead needed '
            'nothing more from it. Work that only sends and awaits finishes in a '
            'fraction of a second: name a line printed before something that takes '
            'time, or {}'
            .format(entry['proc'], entry['after'], when, entry['proc'],
                    dialect('HOLD_THE_LEAD_LATE',
                            'make the lead wait there, right after the output the '
                            'stop matches')))


def printed_by(pattern, index, handles, outputs):
    """Names another process of the scenario that printed a line, and where."""
    for other, (spec, _) in enumerate(handles):
        output = outputs.get(other) or ''
        found = re.search(pattern, output, re.MULTILINE) if other != index else None
        if found is not None:
            return ' ({} printed it, line {})'.format(
                proc_name(spec), output.count('\n', 0, found.start()) + 1)
    return nearest_line(pattern, outputs.get(index) or '')


def shortened(line):
    """One line of output, cut with a mark when it is long."""
    line = line.strip()
    return line if len(line) <= SHOWN_WIDTH else line[:SHOWN_WIDTH - 3] + '...'


def nearest_line(pattern, output):
    """The line of the output most like an expectation it did not match, and where."""
    lines = output.splitlines()
    text = re.sub(r'\\(.)', r'\1', pattern).strip('^$')
    close = difflib.get_close_matches(text, lines, n=1, cutoff=NEAREST_CUTOFF)
    if not close:
        return ''
    return ' (nearest: {!r}, line {})'.format(close[0].strip(), lines.index(close[0]) + 1)


def kept_spool(keep, name):
    """The folder under `keep` holding one scenario's process logs, emptied of the last run's."""
    folder = os.path.join(keep, re.sub(r'[^\w.-]', '_', name))
    os.makedirs(folder, exist_ok=True)
    for entry in os.listdir(folder):
        if entry.endswith('.log'):
            os.remove(os.path.join(folder, entry))
    return folder


# CPU seconds of the processes count_cpu() was given, on Windows.
_COUNTED_CPU = [0.0]
# On Windows the load is also sampled while a scenario runs: a program that polls keeps
# every sample high, one that moves much data at once only the samples of that moment.
SAMPLE_SECONDS = 0.25
# The fewest samples a steady load is read from.
SAMPLES_LEAST = 4


def process_cpu(handle):
    """CPU seconds one process used so far, running or finished. Windows only."""
    import ctypes
    from ctypes import wintypes
    query = ctypes.WinDLL('kernel32').GetProcessTimes
    query.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    times = [wintypes.FILETIME() for _ in range(4)]
    if not query(int(handle._handle), *[ctypes.byref(entry) for entry in times]):
        return 0.0
    return sum((entry.dwHighDateTime << 32) + entry.dwLowDateTime for entry in times[2:]) / 1e7


def count_cpu(handle):
    """Add the CPU time of one finished process to child_cpu(), on Windows only."""
    if SUFFIX and not getattr(handle, 'cpu_counted', False):
        handle.cpu_counted = True
        _COUNTED_CPU[0] += process_cpu(handle)


class LoadSampler:
    """The cores a scenario's processes use, one sample every SAMPLE_SECONDS."""

    def __init__(self, handles):
        self._handles = handles
        self._loads = []
        self._time = time.time()
        self._cpu = self._total()

    def _total(self):
        return sum(process_cpu(handle) for _, handle in self._handles) if SUFFIX else 0.0

    def sample(self):
        """Take the next sample when it is due."""
        now = time.time()
        if SUFFIX and now - self._time >= SAMPLE_SECONDS:
            total = self._total()
            self._loads.append((total - self._cpu) / (now - self._time))
            self._time, self._cpu = now, total

    def steady(self):
        """The median sample, or None with too few of them or off Windows."""
        if len(self._loads) < SAMPLES_LEAST:
            return None
        return sorted(self._loads)[len(self._loads) // 2]


def child_cpu():
    """CPU seconds of every finished child process, or None where not measurable."""
    if SUFFIX:
        return _COUNTED_CPU[0]
    if resource is None:
        return None
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def busy_verdict(cpu, wall, outputs, steady=None):
    """Why a passing scenario kept the CPU busy, or None when it did not. A steady load
    below the limit clears it: its CPU time went into moments of work."""
    span = max(wall, CPU_WINDOW)
    if cpu is None or wall <= 0 or cpu / span < CPU_LIMIT or \
            (steady is not None and steady < CPU_LIMIT):
        return None
    verdict = ('its processes used {:.2f} cores on average over {:.1f} s, the limit is '
               '{}: a program that waits for its next message uses almost none, one that '
               'sends again at once or polls keeps a core busy'
               .format(cpu / span, span, CPU_LIMIT))
    counted = []
    for name, text in (outputs or {}).items():
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if lines:
            line = max(set(lines), key=lines.count)
            counted.append((lines.count(line), name, line))
    if counted:
        times, name, line = max(counted)
        if times > 1:
            verdict += '. {} printed "{}" {} times'.format(name, line[:80], times)
    return verdict


def run_scenario(scenario, build_dirs, verbose, quiet, observed=None, reader_class=None,
                 keep=None, wait_all=False):
    reader_class = reader_class or OutputReader
    name = scenario.get('name', 'unnamed')
    timeout = float(scenario.get('timeout', 60))
    procs = scenario.get('procs') or []
    if not procs:
        return False, name, 'no processes listed'

    router_handle = None
    port = router_port(build_dirs)
    # A router port another process already serves is used as it is; no second
    # router is started.
    foreign = bool(scenario.get('router')) and is_listening(port)
    searched = list(build_dirs) + [INSTALLED_SERVICES]
    who, own = foreign_router(port, searched) if foreign else ('', True)
    if foreign and not quiet:
        sys.stdout.write('      port {} is already served{}, which this run did not '
                         'start; the scenario uses it{}\n'.format(
                             port, who, '' if own else '. ' + FOREIGN_ROUTER_HINT))
    if scenario.get('router') and not foreign:
        router = find_service('mtrouter', searched)
        if router is None:
            return False, name, 'mtrouter not found in ' + ', '.join(searched)
        router_handle, why = start_service(router, port)
        if router_handle is None:
            return False, name, why

    lead_index = next((i for i, p in enumerate(procs) if p.get('lead')), len(procs) - 1)
    index_of = dict((proc_name(spec), i) for i, spec in enumerate(procs))
    handles = []
    outputs = {}
    # The same without the logged step lines, which land between a process's own lines.
    stepless = {}
    launched = {}
    ended = {}
    verdict = None
    readers = {}
    # What every other process had printed when the lead ended, before teardown.
    at_lead_end = {}
    spool = kept_spool(keep, name) if keep else tempfile.mkdtemp(prefix='scenario-')
    actions = []
    own_exit = set()
    started = None
    load = None
    try:
        for index, spec in enumerate(procs):
            binary = find_binary(spec['binary'], build_dirs)
            if binary is None:
                verdict = 'binary not found: {}'.format(spec['binary'])
                break
            feed = spec.get('stdin')
            # Every process gets its own pipe, written and closed only when the
            # scenario says so. Inheriting this runner's standard input hands the
            # process whatever the shell had -- usually end of input at once, which
            # ends a process that reads its input before it has served anything.
            handle = subprocess.Popen([binary] + list(spec.get('args', [])),
                                      stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT,
                                      text=True)
            launched[index] = time.time()
            handles.append((spec, handle))
            readers[index] = reader_class(
                handle, os.path.join(spool, '{}-{}.log'.format(index, proc_name(spec))),
                os.path.join(os.path.dirname(binary), 'logs'))
            if feed:
                send_stdin(handle, feed)
            if index != lead_index or (index < len(procs) - 1 and 'delay' in spec):
                time.sleep(float(spec.get('delay', 0.5)))

        if verdict is None:
            _, lead = handles[lead_index]
            actions = resolve_stops(scenario, handles, index_of)
            if isinstance(actions, str):
                verdict, actions = actions, []
            else:
                pending = list(actions)
                # A process that declares an exit code ends on its own, after the lead too.
                own_exit = set(index for index, (spec, _) in enumerate(handles)
                               if index != lead_index and spec.get('exit') is not None)
                reader = readers[lead_index]

                def texts():
                    return [other.text() for other in readers.values()]

                started = time.time()
                deadline = started + timeout
                lead_done = False
                load = LoadSampler(handles)
                while True:
                    if not lead_done:
                        load.sample()
                    if not lead_done:
                        pending = fire_stops(pending, started, texts())
                    for index, (_, handle) in enumerate(handles):
                        if index not in ended and handle.poll() is not None:
                            ended[index] = time.time() - launched[index]
                    if not lead_done and lead.poll() is not None:
                        lead_done = True
                        ended.setdefault(lead_index, time.time() - launched[lead_index])
                        # The lead's last lines can still be in its reader: drain it to
                        # the end, then judge the stops on everything it printed.
                        reader.join(5)
                        at_lead_end = dict((index, other.text())
                                           for index, other in readers.items())
                        waiting = pending
                        pending = fire_stops(pending, started, texts())
                        for entry in waiting:
                            if entry not in pending:
                                entry['late'] = True
                    # With every stop fired, the processes still running after the lead
                    # are given until the deadline to end on their own: all of them with
                    # wait_all, else those that declare an exit code. Running is read
                    # from ended, so no exit goes unrecorded.
                    if lead_done and (pending or not any(
                            index not in ended and (wait_all or index in own_exit)
                            for index in range(len(handles)))):
                        break
                    if time.time() >= deadline:
                        if not lead_done:
                            lead.kill()
                            verdict = 'timed out after {:.0f}s'.format(timeout)
                            if pending:
                                verdict += '; ' + stop_unmatched(
                                    pending[0], lead_index, handles, readers)
                        break
                    time.sleep(0.05)
                if verdict is None and pending:
                    verdict = stops_missed(pending, proc_name(handles[lead_index][0]),
                                           lead.returncode, reader.text(),
                                           elsewhere(pending[0], lead_index, handles,
                                                     readers))
    finally:
        # Every process that is still running is stopped, then reaped. Its output
        # was drained by its own reader from the moment it started, so nothing here
        # waits on a pipe.
        for index, (_, handle) in enumerate(handles):
            if handle.poll() is None:
                handle.stopped_by_runner = True
                stop_handle(handle, 'term')
            try:
                handle.wait(timeout=5)
            except subprocess.TimeoutExpired:
                handle.kill()
                handle.wait()
            count_cpu(handle)
            reader = readers.get(index)
            if reader is not None:
                reader.join(5)
                outputs[index] = reader.text()
                stepless[index] = reader.text(steps=False)
                for slot, count in enumerate(reader.provenance()):
                    _PROVENANCE[slot] += count
                if reader.dropped():
                    sys.stderr.write(
                        '      {} printed more than the {} MB kept in memory; '
                        '{} line(s) are in {} only\n'.format(
                            proc_name(handles[index][0]), TAIL_LIMIT // (1024 * 1024),
                            reader.dropped(), reader.path()))
        stop_services([router_handle])

    # Exit codes, outputs and the lead's run time, for a caller that asks.
    if observed is not None:
        observed['exits'] = dict((proc_name(spec), handle.returncode)
                                 for spec, handle in handles)
        observed['outputs'] = dict((proc_name(spec), outputs.get(index) or '')
                                   for index, (spec, _) in enumerate(handles))
        observed['elapsed'] = ended.get(lead_index)
        observed['steady_load'] = load.steady() if load else None
        # When each process ended on its own, in seconds on the clock of the stops.
        observed['ended_at'] = dict(
            (proc_name(spec), launched[index] + ended[index] - started
             if index in ended and started is not None else None)
            for index, (spec, _) in enumerate(handles))
        observed['stopped'] = [proc_name(spec) for spec, handle in handles
                               if getattr(handle, 'stopped_by_scenario', False)]
        observed['verdict'] = verdict
        observed['actions'] = [{'proc': entry['proc'], 'after': entry['after'],
                                'signal': entry['signal'],
                                'fired_at': entry.get('fired_at')}
                               for entry in actions]

    def failed(detail):
        report_output(handles, outputs, quiet, full=verbose,
                      scenario=None if verbose else name)
        report_status(handles, outputs, ended, lead_index, quiet)
        if not quiet:
            logs = [reader.path() for _, reader in sorted(readers.items())]
            sys.stdout.write('      full output of every process: {}\n'.format(
                ', '.join(path.replace(os.sep, '/') for path in logs) or spool))
        if foreign:
            detail += ('; the router on port {} was not started by this run but{}{}{}'.format(
                port, who, '' if is_listening(port)
                else ', and it stopped during the scenario',
                '' if own else '; ' + FOREIGN_ROUTER_HINT))
        return False, name, detail

    if verdict is not None:
        return failed(verdict)

    # Exit codes are judged before any expectation; a mismatch quotes the last FAIL
    # line of that process.
    for index, (spec, handle) in enumerate(handles):
        wanted = spec.get('exit')
        label = proc_name(spec)
        crash = crash_name(handle.returncode) if handle.returncode != wanted else None
        if crash:
            return failed('{} crashed: {}'.format(label, crash))
        # A lead that names no code has to succeed, unless the scenario stopped it.
        if 'exit' not in spec and index == lead_index \
                and not getattr(handle, 'stopped_by_scenario', False):
            wanted = 0
        if wanted is None:
            continue
        # The code of a process the runner stopped is the runner's, never its own.
        if index in own_exit and getattr(handle, 'stopped_by_runner', False):
            return failed('{} was still running when the scenario ended {:.0f}s in, so the '
                          'runner stopped it: it never exited on its own, expected {}. A '
                          'process with "exit" is waited for until the timeout, after the '
                          'lead has ended; its own code has to end it{}'
                          .format(label, timeout, wanted,
                                  ', after the loss' if actions else ''))
        if getattr(handle, 'stopped_by_runner', False):
            return failed('{} was still running when the scenario ended, so the runner '
                          'stopped it: it never exited on its own, expected {}'
                          .format(label, wanted))
        if handle.returncode == wanted:
            continue
        late = []
        if index == lead_index and lead_index in ended:
            exited = launched[lead_index] + ended[lead_index]
            late = [(entry, exited - entry['fired_clock']) for entry in actions
                    if 'fired_clock' in entry
                    and (entry.get('late') or exited - entry['fired_clock'] < LATE_STOP_SECONDS)]
        said = re.findall(r'^FAIL\b.*$', outputs.get(index) or '', re.MULTILINE)
        return failed('{} exited {}, expected {}{}{}{}'.format(
            label, handle.returncode, wanted,
            ': "{}"'.format(said[-1].strip()) if said else '',
            stop_too_late(late[0][0], label, late[0][1]) if late else '',
            open_expectations(handles)))

    evidence = []
    misses = []
    for index, (spec, _) in enumerate(handles):
        label = proc_name(spec)
        output = outputs.get(index) or ''
        for pattern in spec.get('expect', []):
            found = (re.search(pattern, output, re.MULTILINE)
                     or re.search(pattern, stepless.get(index) or '', re.MULTILINE))
            if found is None:
                misses.append('no match for {!r} in the output of {}{}'.format(
                    pattern, label, printed_by(pattern, index, handles, outputs)))
                continue
            evidence.append((label, found.group(0)))
        for pattern in spec.get('reject', []):
            found = re.search(pattern, output, re.MULTILINE)
            if found is not None:
                misses.append('{!r} was rejected but matched {!r} in {}'.format(
                    pattern, found.group(0), label))
    if misses:
        more = len(misses) - MISSES_NAMED
        return failed('; '.join(misses[:MISSES_NAMED])
                      + ('; and {} more'.format(more) if more > 0 else ''))

    if verbose:
        report_output(handles, outputs, quiet, full=True)
    elif not quiet:
        for label, line in evidence:
            sys.stdout.write('      {:<20} {}\n'.format(label, shortened(line)))
        # The lead's own lines are the steps it took and what each check saw.
        report_output([handles[lead_index]], {0: outputs.get(lead_index)}, quiet,
                      tail=PASS_TAIL_LINES, scenario=name, trail=False)
        if actions:
            report_survivors(handles, at_lead_end, ended, lead_index)
        else:
            report_undeclared(handles, ended, lead_index)
    if not keep:
        shutil.rmtree(spool, ignore_errors=True)
    return True, name, 'ok'


# The output already printed in this run: (process, its lines sorted) -> (scenario, its lines).
_PRINTED_FAILURES = {}


def report_output(handles, outputs, quiet, full=False, tail=OUTPUT_TAIL_LINES,
                  scenario=None, trail=True):
    """Print what every process said, so a failure needs no second run.

    Every process is printed, not only the one an expectation failed on: the output
    that explains a failure is usually the peer's. full prints it untruncated. With
    scenario, output holding the lines an earlier scenario printed is named, not repeated.
    Without trail, the trail a generated consumer logs after fail() is left out.
    """
    if quiet:
        return
    for index, (spec, _) in enumerate(handles):
        output = (outputs.get(index) or '').rstrip()
        if not output:
            continue
        lines = output.splitlines() if trail else without_trail(output.splitlines())
        block = {'name': proc_name(spec), 'lines': lines, 'tail': None if full else tail,
                 'same': None}
        head = '--- {} ---'.format(proc_name(spec))
        if not full and len(lines) > tail:
            head += ' (last {} of {} lines)'.format(tail, len(lines))
            lines = lines[-tail:]
        block['head'] = head
        if scenario is not None:
            key = (proc_name(spec), '\n'.join(sorted(lines)))
            if key in _PRINTED_FAILURES:
                earlier, order = _PRINTED_FAILURES[key]
                block['same'] = (earlier, order == lines)
            else:
                _PRINTED_FAILURES[key] = (scenario, lines)
        if _DEFERRED is not None:
            _DEFERRED.append(block)
            sys.stdout.write(DEFERRED_MARK.format(len(_DEFERRED) - 1))
            continue
        sys.stdout.write(render_block(block))


# Under --budget, the output blocks report_output() leaves for the end of the run, and
# the line that holds the place of each in the text a scenario printed.
_DEFERRED = None
DEFERRED_MARK = '\x00block {}\x00\n'
DEFERRED_LINE = re.compile('\x00block (\\d+)\x00\n')
# The lines above a shortened process output that are kept: a failure and its cause.
FAILURE_LINE = re.compile(r'FAIL|Nothing arrived for it')
# The tails a failing run tries, longest first, until it fits its budget.
SHORTER_TAILS = (20, 10, 5)
# The verdict line of one scenario, and the line that sums up a run.
VERDICT_FORMAT = '{:5} {:24} {}\n'
VERDICT_LINE = re.compile(r'^(PASS|FAIL)  \S')
SUMMARY_LINE = re.compile(r'^\d+ passed, \d+ failed$')
PASSES_SHORTENED = ('A passing scenario shows only its verdict while another fails; its '
                    'lines are printed when every one passes.\n')


def render_block(block, shorter=None, shown=None):
    """The text of one process's output block.

    shorter caps its lines, keeping above them every line that names a failure. shown
    is the scenarios printed whole, which a block holding the same lines as an earlier
    one names instead of repeating; None is every scenario.
    """
    same = block['same']
    if same is not None and (shown is None or same[0] in shown):
        return '{} the same lines as in "{}"{}\n'.format(
            block['head'], same[0], '' if same[1] else ', in another order')
    lines, tail = block['lines'], block['tail']
    if shorter is not None:
        tail = shorter if tail is None else min(tail, shorter)
    if tail is None or len(lines) <= tail:
        return '--- {} ---\n{}\n'.format(block['name'], '\n'.join(lines))
    if shorter is None:
        return '{}\n{}\n'.format(block['head'], '\n'.join(lines[-tail:]))
    above = [line for line in lines[:-tail] if FAILURE_LINE.search(line)]
    head = '--- {} --- (last {} of {} lines{})'.format(
        block['name'], tail, len(lines),
        ', and {} above naming a failure'.format(len(above)) if above else '')
    return '{}\n{}\n'.format(head, '\n'.join(above + (['...'] if above else []) + lines[-tail:]))


def budget_self_test():
    """What is wrong with --budget, or ''.

    Eight scenarios of three processes, 44 lines each, the lead of two failing with its
    FAIL line 12 lines from the end: held and printed when all pass, they read as
    printed at once; with two failing, the run fits its budget and keeps every FAIL line.
    """
    global _DEFERRED
    body = ['p{} line {:02d} of a long run'.format(n, n) for n in range(44)]
    failing = body[:31] + ['FAIL [step_x]: the value was 3'] + body[31:43]
    names = ['s{}'.format(n) for n in range(8)]

    def scenarios(fails, deferred):
        global _DEFERRED
        _PRINTED_FAILURES.clear()
        _DEFERRED = [] if deferred else None
        results, texts = [], []
        for name in names:
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                bad = name in fails
                outputs = {0: '\n'.join(failing if bad else body), 1: '\n'.join(body),
                           2: '\n'.join('short {}'.format(n) for n in range(5))}
                handles = [({'name': proc}, None) for proc in ('lead', 'peer', 'short')]
                if bad:
                    report_output(handles, outputs, False, scenario=name)
                else:
                    report_output(handles[:1], outputs, False, tail=PASS_TAIL_LINES,
                                  scenario=name, trail=False)
                sys.stdout.write(VERDICT_FORMAT.format('FAIL' if bad else 'PASS', name,
                                                       'x' if bad else 'ok'))
            results.append({'name': name, 'passed': name not in fails,
                            'detail': 'x' if name in fails else 'ok'})
            texts.append(said.getvalue())
        return results, texts

    try:
        for fails in ((), ('s3', 's6')):
            _, plain = scenarios(fails, False)
            results, texts = scenarios(fails, True)
            if not fails and budgeted(results, texts, 10) != ''.join(plain):
                return 'a passing run held to the end does not read as one printed at once'
            if fails and budgeted(results, texts, 10 ** 6) != ''.join(
                    text if not result['passed'] else
                    VERDICT_FORMAT.format('PASS', result['name'], 'ok')
                    for result, text in zip(results, plain)) + PASSES_SHORTENED:
                return 'a failing run within its budget does not print its failures whole'
        text = budgeted(results, texts, 1300)
        if len(text) > 1300:
            return 'a failing run prints {} characters, more than 1300'.format(len(text))
        if 'FAIL [step_x]' not in text or 'above naming a failure' not in text or \
                'p0 line 00' in text or 'PASS  s0' not in text or \
                'the same lines as in "s3"' not in text:
            return 'a shortened failing run loses a failure, keeps a passing body, or ' \
                   'repeats one: {!r}'.format(text[:400])
        return ''
    finally:
        _DEFERRED = None
        _PRINTED_FAILURES.clear()


def budgeted(results, texts, budget):
    """The text of a run held under --budget, printed once its verdict is known.

    Every scenario passed: each is printed whole, as without --budget. One failed: a
    passing scenario prints its verdict line only, a failing one whole, and the
    output of its processes is shortened until the text fits budget characters.
    """
    def expand(text, shorter, shown):
        return DEFERRED_LINE.sub(
            lambda found: render_block(_DEFERRED[int(found.group(1))], shorter, shown), text)

    if all(result['passed'] for result in results):
        return ''.join(expand(text, None, None) for text in texts)
    shown = set(result['name'] for result in results if not result['passed'])
    whole = ''
    for shorter in (None,) + SHORTER_TAILS:
        parts = [expand(text, shorter, shown) if not result['passed'] else
                 VERDICT_FORMAT.format('PASS', result['name'], result['detail'])
                 for result, text in zip(results, texts)]
        if len(shown) < len(results):
            parts.append(PASSES_SHORTENED)
        whole = ''.join(parts)
        if len(whole) <= budget:
            break
    return whole


def without_trail(lines):
    """The lines without the headings TRAIL_HEAD matches and the entries indented under them."""
    kept, inside = [], False
    for line in lines:
        if TRAIL_HEAD.match(line):
            inside = True
            continue
        if inside and line.startswith('    '):
            continue
        inside = False
        kept.append(line)
    return kept


def report_survivors(handles, outputs, ended, lead_index):
    """After a stop, how each process the stop left running fared by the time the lead
    ended, and its last line then: a peer's report of the loss is evidence too."""
    lead = proc_name(handles[lead_index][0])
    for index, (spec, handle) in enumerate(handles):
        if index == lead_index or getattr(handle, 'stopped_by_scenario', False):
            continue
        lines = (outputs.get(index) or '').strip().splitlines()
        state = 'exited {} by {:.1f}s'.format(handle.returncode, ended[index]) \
            if index in ended else 'running when {} ended'.format(lead)
        sys.stdout.write('      {:<20} {}; last line: {}\n'.format(
            proc_name(spec), state, shortened(lines[-1]) if lines else 'none'))


def report_undeclared(handles, ended, lead_index):
    """One line per process that ended on its own with a failure code no "exit" names."""
    for index, (spec, handle) in enumerate(handles):
        if index != lead_index and index in ended and handle.returncode \
                and spec.get('exit') is None:
            sys.stdout.write('      {:<20} exited {} on its own, and the scenario has no '
                             '"exit" for it\n'.format(proc_name(spec), handle.returncode))


def report_status(handles, outputs, ended, lead_index, quiet):
    """One line per process on a failure, the silent ones included.

    A process that ended on its own while the lead was still running is named, since
    its peers then wait for it until the timeout and print nothing that says why.
    """
    if quiet:
        return
    for index, (spec, handle) in enumerate(handles):
        text = (outputs.get(index) or '').strip()
        said = '{} line(s) of output'.format(len(text.splitlines())) if text else 'no output'
        if getattr(handle, 'frozen', False):
            state = 'frozen by "stop", killed when the scenario ended'
        elif index not in ended:
            state = 'still running when the scenario ended, stopped by the runner'
        elif getattr(handle, 'stopped_by_scenario', False):
            state = 'stopped by "stop" after {:.1f}s'.format(ended[index])
        else:
            state = 'had exited {} by {:.1f}s'.format(handle.returncode, ended[index])
            if index != lead_index:
                state += ', on its own while the lead was running'
                if spec.get('stdin'):
                    state += ' -- its "stdin" was written at start'
        sys.stdout.write('      status  {:<20} {}, {}\n'.format(proc_name(spec), state, said))


def asserts_nothing(scenario):
    """True when no process of the scenario declares anything to check.

    A scenario is the evidence that a requirement holds. One that declares no
    "expect", no "reject" and no "exit" passes whatever the program prints, so a
    suite of them exits 0 on a program that does nothing. An empty "expect" list
    is the same thing written a second way.
    """
    for spec in scenario.get('procs') or []:
        if spec.get('expect') or spec.get('reject'):
            return False
        if spec.get('exit') is not None:
            return False
    return True


def unnamed_programs(scenarios):
    """One refusal per process that names no "binary", with where it went wrong."""
    found = []
    for scenario in scenarios:
        for index, spec in enumerate(scenario.get('procs') or []):
            if isinstance(spec, dict) and spec.get('binary'):
                continue
            where = 'scenario "{}", process {}'.format(scenario.get('name', 'unnamed'), index + 1)
            if isinstance(spec, dict) and 'procs' in spec:
                found.append('{} is a scenario of its own ("{}"), written inside "procs": '
                             'move it to the top-level "scenarios" list'
                             .format(where, spec.get('name', 'unnamed')))
            else:
                keys = ', '.join('"{}"'.format(k) for k in spec) if isinstance(spec, dict) else 'none'
                found.append('{} names no "binary" (its keys: {}): every process is '
                             '{{"binary": "<program>", ...}}'.format(where, keys))
    return found


# The signals that end a crashed process on Linux and macOS.
CRASH_SIGNALS = ('SIGSEGV', 'SIGABRT', 'SIGBUS', 'SIGFPE', 'SIGILL', 'SIGTRAP', 'SIGSYS')

# Windows: exit codes from here up are exceptions, but for the one of Ctrl+C.
WINDOWS_EXCEPTION = 0xC0000000
WINDOWS_CTRL_C = 0xC000013A


def crash_name(code, windows=None):
    """What crashed a process that ended with this code, or None when nothing did."""
    if code is None:
        return None
    if platform.system() == 'Windows' if windows is None else windows:
        code &= 0xFFFFFFFF
        return 'exception 0x{:08X}'.format(code) \
            if code >= WINDOWS_EXCEPTION and code != WINDOWS_CTRL_C else None
    return next((name for name in CRASH_SIGNALS
                 if hasattr(signal, name) and code == -getattr(signal, name)), None)


def lint_scenario(scenario):
    """Mistakes in a scenario that show up only as a hang, said before it runs."""
    procs = scenario.get('procs') or []
    lead_index = next((i for i, p in enumerate(procs) if p.get('lead')), len(procs) - 1)
    notes = []
    for index, spec in enumerate(procs):
        if index != lead_index and spec.get('stdin'):
            notes.append('"stdin" on {} is written the moment it starts, and it is not the '
                         'lead: a quit there ends it before its peers are served. Give the '
                         'quit path a scenario of its own, where that process leads.'
                         .format(proc_name(spec)))
    return notes


SELF_TEST_PROVIDER = """#!/usr/bin/env bash
echo "provider: serving"
while IFS= read -r line; do
    [ "$line" = "-q" ] && break
done
echo "provider: stopped"
"""

SELF_TEST_CONSUMER = """#!/usr/bin/env bash
sleep 2
echo "consumer: the provider was still there"
"""

# Windows cannot execute a shell script, whatever it is named, so the same two
# fixtures are written again as batch files. "set /p" blocks while the pipe is
# open and leaves the variable unset at end of input, which is the condition the
# self-test looks for. "ping" stands in for "sleep": "timeout" refuses to run at
# all once standard input is a pipe.
SELF_TEST_PROVIDER_BATCH = """@echo off
echo provider: serving
:read
set "line="
set /p line=
if not defined line goto stop
if "%line%"=="-q" goto stop
goto read
:stop
echo provider: stopped
"""

SELF_TEST_CONSUMER_BATCH = """@echo off
ping -n 3 127.0.0.1 >nul
echo consumer: the provider was still there
"""

# A process that is not the lead, printing far more than a pipe holds. The pipe is
# about 64 KB, so 2100 lines of 128 characters is four times over it.
SELF_TEST_NOISY = """#!/bin/sh
echo "provider: serving"
i=0
while [ $i -lt 2100 ]; do
    echo "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
    i=$((i + 1))
done
echo "provider: drained"
"""

SELF_TEST_QUITTER = """#!/usr/bin/env bash
sleep 1
echo "consumer: one"
echo "consumer: two"
echo "FAIL [step_two]: planted" >&2
exit 1
"""

SELF_TEST_QUITTER_BATCH = """@echo off
ping -n 2 127.0.0.1 >nul
echo consumer: one
echo consumer: two
>&2 echo FAIL [step_two]: planted
exit 1
"""

# A process that is not the lead and reports the loss after the lead has ended.
SELF_TEST_LATE = """#!/usr/bin/env bash
sleep 4
echo "watcher: lost the provider"
exit 1
"""

SELF_TEST_LATE_BATCH = """@echo off
ping -n 5 127.0.0.1 >nul
echo watcher: lost the provider
exit 1
"""

SELF_TEST_NOISY_BATCH = """@echo off
echo provider: serving
set LINE=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
for /l %%i in (1,1,2100) do echo %LINE%
echo provider: drained
"""

# A process that prints lines and writes them to a log file of its own as well.
SELF_TEST_PRINT_AND_LOG = """#!/bin/sh
log="$(dirname "$0")/logs/selftestprint.log"
mkdir -p "$(dirname "$log")"
echo "selftestprint with ID [ $$ ]" > "$log"
echo "printer: ready"
echo "0 >>> ] printer: ready" >> "$log"
echo "0 >>> ] printer: logged only" >> "$log"
echo "printer: printed twice"
echo "printer: printed twice"
echo "0 >>> ] printer: printed twice" >> "$log"
sleep 1
"""

# A process that ends the way a crash ends one.
SELF_TEST_CRASH = """#!/usr/bin/env bash
echo "peer: up"
kill -SEGV $$
"""

# A peer that answers a second after it came up, unless it is suspended meanwhile.
SELF_TEST_ANSWERS = """#!/usr/bin/env bash
echo "peer: up"
sleep 1
echo "peer: answered"
sleep 5
"""

SELF_TEST_ANSWERS_BATCH = """@echo off
echo peer: up
ping -n 2 127.0.0.1 >nul
echo peer: answered
ping -n 6 127.0.0.1 >nul
"""

# What a self-test fixture is named and what it holds. The name carries the
# extension the platform can start, and find_binary falls back to the bare name,
# so the fixture is named in full and no suffix is appended to it a second time.
if platform.system() == 'Windows':
    SELF_TEST_SUFFIX  = '.bat'
    SELF_TEST_NEWLINE = '\r\n'
    SELF_TEST_BODIES  = (SELF_TEST_PROVIDER_BATCH, SELF_TEST_CONSUMER_BATCH)
    SELF_TEST_NOISY_BODY = SELF_TEST_NOISY_BATCH
    SELF_TEST_QUITTER_BODY = SELF_TEST_QUITTER_BATCH
    SELF_TEST_LATE_BODY = SELF_TEST_LATE_BATCH
else:
    SELF_TEST_SUFFIX  = ''
    SELF_TEST_NEWLINE = '\n'
    SELF_TEST_BODIES  = (SELF_TEST_PROVIDER, SELF_TEST_CONSUMER)
    SELF_TEST_NOISY_BODY = SELF_TEST_NOISY
    SELF_TEST_QUITTER_BODY = SELF_TEST_QUITTER
    SELF_TEST_LATE_BODY = SELF_TEST_LATE


# A child that uses this many seconds of CPU.
SELF_TEST_BURN = 'import time\nwhile time.process_time() < {}: pass'


def self_test():
    """Check that a process is not handed end of input it did not ask for.

    A console loop reading standard input is the shape of every long-running
    service here. Inheriting this runner's own standard input gives that loop end
    of input at once, the service stops before it has served anything, and the
    peers time out against a process that exited normally and printed nothing.
    """
    import tempfile
    root = tempfile.mkdtemp(prefix='scenario-selftest-')
    try:
        provider, consumer = (name + SELF_TEST_SUFFIX
                              for name in ('selftestprov', 'selftestcons'))
        for name, body in zip((provider, consumer), SELF_TEST_BODIES):
            path = os.path.join(root, name)
            with open(path, 'w', encoding='utf-8',
                      newline=SELF_TEST_NEWLINE) as handle:
                handle.write(body)
            os.chmod(path, 0o755)
        scenario = {
            'name': 'no-console-attached', 'timeout': 15,
            'procs': [{'binary': provider, 'name': 'provider',
                       'expect': ['provider: serving'],
                       'reject': ['provider: stopped']},
                      {'binary': consumer, 'name': 'consumer',
                       'expect': ['consumer: the provider was still there'],
                       'exit': 0}]}
        passed, name, detail = run_scenario(scenario, [root], False, True)
        if not passed:
            print('self-test FAILED: stdin: {}'.format(detail))
            print('a process with no "stdin" key was handed end of input, so a console '
                  'loop stops the service before it serves anything')
            return 1

        # A stop is the experiment a scenario runs. One that never fires must not
        # leave a passing verdict behind: cleanup stops every process anyway.
        unfired = dict(scenario, name='stop-that-never-fires',
                       stop={'proc': 'provider', 'after': 'NEVER_PRINTED',
                             'signal': 'kill'})
        passed, _, detail = run_scenario(unfired, [root], False, True)
        if passed:
            print('self-test FAILED: a stop whose trigger never matched still passed')
            print('the scenario declared a fault it never injected, and cleanup '
                  'terminating the process was taken for the experiment')
            return 1

        fired = dict(scenario, name='stop-that-fires',
                     stop={'proc': 'provider',
                           'after': 'consumer: the provider was still there',
                           'signal': 'kill'})
        passed, _, detail = run_scenario(fired, [root], False, True)
        if not passed:
            print('self-test FAILED: a stop whose trigger matched did not pass: {}'
                  .format(detail))
            return 1

        # A frozen peer stays up and silent, and is gone once the scenario ended.
        answers = 'selftestanswers' + SELF_TEST_SUFFIX
        path = os.path.join(root, answers)
        with open(path, 'w', encoding='utf-8', newline=SELF_TEST_NEWLINE) as handle:
            handle.write(SELF_TEST_ANSWERS_BATCH if SUFFIX else SELF_TEST_ANSWERS)
        os.chmod(path, 0o755)
        frozen = {'name': 'freeze', 'timeout': 15,
                  'stop': {'proc': 'peer', 'after': 'peer: up', 'signal': 'freeze'},
                  'procs': [{'binary': answers, 'name': 'peer', 'expect': ['peer: up'],
                             'reject': ['peer: answered']},
                            {'binary': consumer, 'name': 'consumer', 'exit': 0}]}
        thawed = dict(frozen, name='no-freeze')
        del thawed['stop']
        passed, _, detail = run_scenario(frozen, [root], False, True)
        control, _, _ = run_scenario(thawed, [root], False, True)
        if not passed or control:
            print('self-test FAILED: "freeze" does not silence a peer: {}'.format(
                detail if not passed else 'the peer is silent without it too'))
            return 1
        for stop, said in (({'proc': 'consumer', 'signal': 'freeze'}, 'the lead'),
                           ({'proc': 'peer', 'signal': 'pause'}, 'it is one of')):
            passed, _, detail = run_scenario(dict(frozen, stop=stop), [root], False, True)
            if passed or said not in detail:
                print('self-test FAILED: the stop {} is not refused: {}'.format(stop, detail))
                return 1

        # After a stop, a peer the stop left running is named with its last line.
        watched = dict(fired, name='stop-and-a-watcher')
        watched['procs'] = [scenario['procs'][0],
                            {'binary': provider, 'name': 'watcher'}, scenario['procs'][1]]
        caught = io.StringIO()
        with contextlib.redirect_stdout(caught):
            passed, _, detail = run_scenario(watched, [root], False, False)
        if not passed or 'watcher              running when consumer ended; last line: ' \
                         'provider: serving' not in caught.getvalue():
            print('self-test FAILED: a peer the stop left running is not reported with '
                  'its last line: {}'.format(detail if not passed else caught.getvalue()))
            return 1

        # A trigger printed by a process other than the lead fires the stop too.
        by_peer = dict(watched, name='stop-on-a-peer-line',
                       stop={'proc': 'watcher', 'after': 'provider: serving',
                             'signal': 'kill'})
        passed, _, detail = run_scenario(by_peer, [root], False, True)
        if not passed:
            print('self-test FAILED: a stop whose trigger a peer printed did not fire: {}'
                  .format(detail))
            return 1

        # An exit-code failure also names the expectations still open.
        unfilled = dict(scenario, name='exit-and-open-expectation')
        unfilled['procs'] = [dict(scenario['procs'][0],
                                  expect=['TODO(you) expect_selftest_provider: a line']),
                             dict(scenario['procs'][1], exit=3)]
        passed, _, detail = run_scenario(unfilled, [root], False, True)
        if passed or 'expect_selftest_provider' not in detail:
            print('self-test FAILED: an exit-code failure did not name the open '
                  'expectation: {}'.format(detail))
            return 1

        # The lead prints the trigger and exits before its reader hands the line over.
        passed, _, detail = run_scenario(fired, [root], False, True,
                                         reader_class=LaggingReader)
        if not passed:
            print('self-test FAILED: a stop triggered by the last line of a lead that '
                  'has exited did not pass: {}'.format(detail))
            return 1

        # A process that is not the lead has its own reader from the moment it
        # starts. Drained only at cleanup, it blocks in write() once the pipe is
        # full and never reaches the line below its own output.
        noisy = 'selftestnoisy' + SELF_TEST_SUFFIX
        path = os.path.join(root, noisy)
        with open(path, 'w', encoding='utf-8', newline=SELF_TEST_NEWLINE) as handle:
            handle.write(SELF_TEST_NOISY_BODY)
        os.chmod(path, 0o755)
        pressure = {
            'name': 'output-pressure', 'timeout': 30,
            'procs': [{'binary': noisy, 'name': 'noisy',
                       'expect': ['provider: drained']},
                      {'binary': consumer, 'name': 'consumer',
                       'expect': ['consumer: the provider was still there'],
                       'exit': 0}]}
        passed, _, detail = run_scenario(pressure, [root], False, True)
        if not passed:
            print('self-test FAILED: output pressure: {}'.format(detail))
            print('a process that is not the lead filled its pipe and blocked in '
                  'write(), so it never reached its own work')
            return 1

        # A scenario that declares nothing to check passes whatever the program
        # prints, so a suite of them reports success about an untested program.
        vacuous = [{'name': 'no-keys', 'procs': [{'binary': consumer}]},
                   {'name': 'empty-expect',
                    'procs': [{'binary': consumer, 'expect': []}]},
                   {'name': 'exit-null',
                    'procs': [{'binary': consumer, 'exit': None}]}]
        for scenario in vacuous:
            if not asserts_nothing(scenario):
                print('self-test FAILED: vacuity: {} was taken for an assertion'
                      .format(scenario['name']))
                return 1
        if asserts_nothing({'name': 'real',
                            'procs': [{'binary': consumer, 'exit': 0}]}):
            print('self-test FAILED: vacuity: a declared exit code is an assertion')
            return 1

        # A process with no program, or a scenario nested in "procs", is named by place.
        nested = [{'name': 'outer', 'procs': [{'binary': consumer},
                                             {'name': 'quit', 'procs': [{'binary': provider}]}]}]
        said = unnamed_programs(nested)
        if len(said) != 1 or 'a scenario of its own ("quit")' not in said[0] \
                or 'process 2' not in said[0] or unnamed_programs(vacuous):
            print('self-test FAILED: a process without "binary" is not named: {}'.format(said))
            return 1

        # A stop that fires only after the lead exited injected its fault too late,
        # and the exit the lead was held to has to say so.
        too_late = dict(fired, name='stop-after-the-lead', procs=[
            fired['procs'][0], dict(fired['procs'][1], exit=1)])
        passed, _, detail = run_scenario(too_late, [root], False, True,
                                         reader_class=LaggingReader)
        if passed or 'the lead needed nothing more' not in detail:
            print('self-test FAILED: a stop that fired after the lead exited was not '
                  'named in the exit mismatch: {}'.format(detail))
            return 1

        # A lead that exits on its own failure is reported by its exit code and its
        # FAIL line, not by a line it never reached.
        quitter = 'selftestquit' + SELF_TEST_SUFFIX
        path = os.path.join(root, quitter)
        with open(path, 'w', encoding='utf-8', newline=SELF_TEST_NEWLINE) as handle:
            handle.write(SELF_TEST_QUITTER_BODY)
        os.chmod(path, 0o755)
        stopped = {
            'name': 'lead-stopped', 'timeout': 15,
            'procs': [{'binary': provider, 'name': 'provider',
                       'expect': ['provider: serving', 'provider: never printed']},
                      {'binary': quitter, 'name': 'consumer', 'exit': 0}]}
        passed, _, detail = run_scenario(stopped, [root], False, True)
        if passed or not detail.startswith('consumer exited 1, expected 0') \
                or 'FAIL [step_two]: planted' not in detail:
            print('self-test FAILED: a lead that exited on its own failure was reported '
                  'by a line it never reached: {}'.format(detail))
            return 1

        # A stop that never fired because the lead failed first names that failure.
        failing = {
            'name': 'stop-after-a-failure', 'timeout': 15,
            'stop': {'proc': 'provider', 'after': 'NEVER_PRINTED', 'signal': 'kill'},
            'procs': [{'binary': provider, 'name': 'provider'},
                      {'binary': quitter, 'name': 'consumer', 'exit': 1}]}
        passed, _, detail = run_scenario(failing, [root], False, True)
        if passed or 'failed on its own' not in detail or 'outruns' in detail:
            print('self-test FAILED: a stop missed because the lead failed first asked '
                  'for a hold: {}'.format(detail))
            return 1

        # Two lines expected of the wrong process are both named, with where they are.
        misplaced = {
            'name': 'misplaced', 'timeout': 15,
            'procs': [{'binary': provider, 'name': 'provider',
                       'expect': ['consumer: one', 'consumer: two']},
                      {'binary': quitter, 'name': 'consumer', 'exit': 1}]}
        passed, _, detail = run_scenario(misplaced, [root], False, True)
        if passed or 'consumer printed it, line 1' not in detail \
                or 'consumer printed it, line 2' not in detail:
            print('self-test FAILED: lines expected of the wrong process were not all '
                  'named with the process that printed them: {}'.format(detail))
            return 1

        # A line no process printed names the nearest one printed, and the failure
        # names each process's log file.
        nearly = {
            'name': 'nearly', 'timeout': 15,
            'procs': [{'binary': provider, 'name': 'provider',
                       'expect': [r'provider serving\b']},
                      {'binary': quitter, 'name': 'consumer', 'exit': 1}]}
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            passed, _, detail = run_scenario(nearly, [root], False, False)
        if passed or "nearest: 'provider: serving', line 1" not in detail \
                or not re.search(r'full output of every process: \S+/0-provider\.log, '
                                 r'\S+/1-consumer\.log', said.getvalue()):
            print('self-test FAILED: a missed line did not name the nearest printed one '
                  'and the log files: {}'.format(detail))
            return 1

        # The port of the project counts, and mtrouter gets it with its own settings.
        ported = os.path.join(root, 'ported')
        os.makedirs(os.path.join(ported, 'config'))
        settings = 'router::*::port::tcpip = {} # kept\nnet::mtrouter::tcpip::sndbuf = 1\n'
        for name, text in (('default.init', settings.format(8181)),
                           ('project.init', 'router::*::port::tcpip = 8300\n')):
            with open(os.path.join(ported, 'config', name), 'w', encoding='utf-8') as handle:
                handle.write(text)
        router = os.path.join(ported, 'mtrouter')
        copy = router_config(router, 8300)
        given = ''
        if copy:
            with open(copy, encoding='utf-8') as handle:
                given = handle.read()
            os.remove(copy)
        if router_port([ported]) != 8300 or router_config(router, 8181) is not None \
                or given != settings.format(8300):
            print('self-test FAILED: a router port set in the file of the project does '
                  'not reach mtrouter: {}'.format(given))
            return 1

        # A router port another process serves is used, no router is started, and a
        # failure names it, whether it stopped, and that another build is not detected.
        global ROUTER_PORT
        saved_port = ROUTER_PORT
        foreign = {
            'name': 'foreign-router', 'timeout': 15, 'router': True,
            'procs': [{'binary': provider, 'name': 'provider',
                       'expect': ['provider: never printed']},
                      {'binary': quitter, 'name': 'consumer', 'exit': 1}]}
        try:
            for stops in (False, True):
                listener = socket.socket()
                listener.bind(('127.0.0.1', 0))
                listener.listen(4)
                ROUTER_PORT = listener.getsockname()[1]
                if stops:
                    threading.Thread(target=lambda: (listener.accept()[0].close(),
                                                     listener.close()),
                                     daemon=True).start()
                passed, _, detail = run_scenario(foreign, [root], False, True)
                by_lsof = lsof_port_owner(ROUTER_PORT) if not stops and \
                    sys.platform.startswith('linux') and shutil.which('lsof') else None
                if not stops:
                    listener.close()
                stopped = ', and it stopped during the scenario' in detail
                interpreters = {os.path.realpath(path).replace(os.sep, '/') for path in
                                (sys.executable, getattr(sys, '_base_executable', ''))
                                if path}
                identified = sys.platform == 'win32' or sys.platform.startswith('linux')
                named = stops or not identified or \
                    any(path in detail for path in interpreters)
                if by_lsof is not None and by_lsof != os.path.realpath(sys.executable):
                    named = False
                    detail += ' / lsof named {}'.format(by_lsof)
                if passed or 'was not started by this run' not in detail \
                        or FOREIGN_ROUTER_HINT not in detail \
                        or stopped != stops or not named:
                    print('self-test FAILED: a router this run did not start was not '
                          'used and named: {}'.format(detail))
                    return 1
        finally:
            ROUTER_PORT = saved_port

        # After a stop, a process with "exit" that ends after the lead is waited for.
        late = 'selftestlate' + SELF_TEST_SUFFIX
        path = os.path.join(root, late)
        with open(path, 'w', encoding='utf-8', newline=SELF_TEST_NEWLINE) as handle:
            handle.write(SELF_TEST_LATE_BODY)
        os.chmod(path, 0o755)
        trailing = dict(fired, name='stop-and-a-late-exit', procs=[
            fired['procs'][0], {'binary': late, 'name': 'watcher', 'exit': 1,
                                'expect': ['watcher: lost the provider']},
            fired['procs'][1]])
        passed, _, detail = run_scenario(trailing, [root], False, True)
        if not passed:
            print('self-test FAILED: a process with "exit" that ended after the lead was '
                  'stopped instead of waited for: {}'.format(detail))
            return 1

        # One that never ends on its own is named, not judged by the runner's stop.
        stuck = dict(fired, name='stop-and-no-exit', timeout=5, procs=[
            fired['procs'][0], {'binary': provider, 'name': 'watcher', 'exit': 1},
            fired['procs'][1]])
        passed, _, detail = run_scenario(stuck, [root], False, True)
        if passed or 'never exited on its own' not in detail:
            print('self-test FAILED: a process with "exit" the runner had to stop was '
                  'judged by that stop: {}'.format(detail))
            return 1

        # Without a stop, a process with "exit" that ends after the lead is waited for.
        waited = dict(fired, name='no-stop-and-a-late-exit', procs=[
            {'binary': late, 'name': 'watcher', 'exit': 1,
             'expect': ['watcher: lost the provider']}, fired['procs'][1]])
        del waited['stop']
        passed, _, detail = run_scenario(waited, [root], False, True)
        if not passed:
            print('self-test FAILED: without a stop, a process with "exit" that ended '
                  'after the lead was stopped instead of waited for: {}'.format(detail))
            return 1

        # A lead with no "exit" has to exit 0; null accepts any code.
        quitter = 'selftestfails' + SELF_TEST_SUFFIX
        path = os.path.join(root, quitter)
        with open(path, 'w', encoding='utf-8', newline=SELF_TEST_NEWLINE) as handle:
            handle.write(SELF_TEST_QUITTER_BODY)
        os.chmod(path, 0o755)
        failing = {'name': 'lead-without-exit', 'timeout': 15,
                   'procs': [{'binary': quitter, 'name': 'lead', 'expect': ['consumer: two']}]}
        passed, _, detail = run_scenario(failing, [root], False, True)
        failing['procs'][0]['exit'] = None
        any_code, _, _ = run_scenario(failing, [root], False, True)
        if passed or 'exited 1, expected 0' not in detail or not any_code:
            print('self-test FAILED: a lead with no "exit" that exited 1 passed, or one with '
                  '"exit": null did not: {}'.format(detail))
            return 1

        # A process other than the lead that exits 1 with no "exit" is named on a pass.
        caught = io.StringIO()
        with contextlib.redirect_stdout(caught):
            passed, _, detail = run_scenario(
                {'name': 'peer-exits-1', 'timeout': 15,
                 'procs': [{'binary': quitter, 'name': 'peer'}, fired['procs'][1]]},
                [root], False, False)
        if not passed or 'peer                 exited 1 on its own' not in caught.getvalue():
            print('self-test FAILED: a peer that exited 1 is not named: {} {}'
                  .format(detail, caught.getvalue()))
            return 1

        # A process that crashed fails the scenario, whichever it is.
        if crash_name(0xC0000005, True) is None or crash_name(-1073741819, True) is None \
                or crash_name(1, True) or crash_name(WINDOWS_CTRL_C, True):
            print('self-test FAILED: a Windows exception code is not told from an exit code')
            return 1
        if platform.system() != 'Windows':
            crasher = os.path.join(root, 'selftestcrash')
            with open(crasher, 'w', encoding='utf-8', newline='\n') as handle:
                handle.write(SELF_TEST_CRASH)
            os.chmod(crasher, 0o755)
            passed, _, detail = run_scenario(
                {'name': 'peer-crashes', 'timeout': 15,
                 'procs': [{'binary': 'selftestcrash', 'name': 'peer'}, fired['procs'][1]]},
                [root], False, True)
            if passed or 'peer crashed: SIGSEGV' not in detail:
                print('self-test FAILED: a scenario passed over a peer that crashed: {}'
                      .format(detail))
                return 1

        # Without a stop, one that never ends on its own is named, not judged by the
        # code the runner's stop gave it.
        unwaited = dict(fired, name='no-stop-and-no-exit', timeout=5, procs=[
            {'binary': provider, 'name': 'watcher', 'exit': 1}, fired['procs'][1]])
        del unwaited['stop']
        passed, _, detail = run_scenario(unwaited, [root], False, True)
        if passed or 'never exited on its own' not in detail:
            print('self-test FAILED: a process with "exit" still running when the lead '
                  'ended was judged by the runner\'s stop: {}'.format(detail))
            return 1

        # A timeout with a stop still pending says no process printed its trigger.
        unmatched = {'name': 'stop-never-printed', 'timeout': 5,
                     'stop': dict(fired['stop'], after='NEVER_PRINTED'),
                     'procs': [fired['procs'][0], fired['procs'][1],
                               {'binary': provider, 'name': 'server', 'lead': True}]}
        passed, _, detail = run_scenario(unmatched, [root], False, True)
        if passed or 'any process' not in detail or 'timed out' not in detail:
            print('self-test FAILED: a timeout with a stop pending did not say that no '
                  'process printed its trigger: {}'.format(detail))
            return 1

        # A line both printed and logged is kept once; a repeat on one stream stays.
        pairs = LinePairs()
        fed = (('a\n', STREAM_OUT), ('b\n', STREAM_LOG), ('a\n', STREAM_LOG),
               ('a\n', STREAM_OUT), ('a\r\n', STREAM_OUT), ('a\n', STREAM_LOG))
        kept = [line for line, stream in fed if pairs.keep(line, stream)]
        if kept != ['a\n', 'b\n', 'a\n', 'a\r\n']:
            print('self-test FAILED: a line both printed and logged is not kept once: {}'
                  .format(kept))
            return 1
        # A logged step line between two printed ones; the same text printed stays.
        reader = OutputReader.__new__(OutputReader)
        reader._lock, reader._pairs = threading.Lock(), LinePairs()
        reader._provenance, reader._spool = Provenance(), io.StringIO()
        reader._lines, reader._size, reader._dropped = [], 0, 0
        for line, stream in (('floor 1\n', STREAM_OUT), ('step go_up\n', STREAM_LOG),
                             ('floor 2\n', STREAM_OUT), ('step 7: done\n', STREAM_LOG),
                             ('step shown\n', STREAM_OUT)):
            reader._take(line, stream)
        if reader.text(steps=False) != 'floor 1\nfloor 2\nstep 7: done\nstep shown\n' or \
                'floor 1\nstep go_up\nfloor 2\n' not in reader.text():
            print('self-test FAILED: the logged step lines are not told from the lines of '
                  'the program: {!r}'.format(reader.text(steps=False)))
            return 1
        # FAIL lines: one logged only, one logged then printed, one printed then logged.
        pairs, origin = LinePairs(), Provenance()
        for line, stream in (('step x\n', STREAM_LOG), ('FAIL: gone\n', STREAM_LOG),
                             ('FAIL [step_a]: bad\n', STREAM_LOG),
                             ('FAIL [step_a]: bad\n', STREAM_OUT),
                             ('FAIL: late\n', STREAM_OUT), ('FAIL: late\n', STREAM_LOG)):
            origin.note(line.rstrip('\n'), stream, pairs.keep(line, stream))
        said = provenance_line(origin.counts())
        if origin.counts() != (3, 1, 2) or '1 FAIL line(s) came from a log file only, 2 ' \
                'from standard output' not in (said or '') or \
                provenance_line((0, 0, 0)) is not None or 'log file only, not its ' \
                'standard output' not in provenance_line((2, 1, 0)):
            print('self-test FAILED: where a FAIL line came from is miscounted: {} {}'
                  .format(origin.counts(), said))
            return 1
        shown = io.StringIO()
        with contextlib.redirect_stdout(shown):
            for scenario_name, text in (('first', 'a\nb\n'), ('second', 'b\na\n')):
                report_output([({'name': 'p'}, None)], {0: text}, False,
                              scenario=scenario_name, trail=False)
        _PRINTED_FAILURES.clear()
        if 'the same lines as in "first", in another order' not in shown.getvalue():
            print('self-test FAILED: the lines an earlier scenario printed, in another '
                  'order, are repeated: {}'.format(shown.getvalue()))
            return 1
        wrong = budget_self_test()
        if wrong:
            print('self-test FAILED: --budget: {}'.format(wrong))
            return 1
        if platform.system() != 'Windows':
            printer = os.path.join(root, 'selftestprint' + SELF_TEST_SUFFIX)
            with open(printer, 'w', encoding='utf-8', newline='\n') as handle:
                handle.write(SELF_TEST_PRINT_AND_LOG)
            os.chmod(printer, 0o755)
            observed = {}
            both = {'name': 'print-and-log', 'timeout': 10,
                    'procs': [{'binary': printer, 'name': 'printer', 'lead': True,
                               'exit': 0, 'expect': ['printer: logged only']}]}
            passed, _, detail = run_scenario(both, [root], False, True, observed=observed)
            text = (observed.get('outputs') or {}).get('printer', '')
            counts = [text.splitlines().count('printer: ' + word)
                      for word in ('ready', 'logged only', 'printed twice')]
            if not passed or counts != [1, 1, 2]:
                print('self-test FAILED: a process that prints and logs a line shows it '
                      'other than once: {} {}'.format(counts, detail))
                return 1

        quiet = busy_verdict(0.3, 10.0, {'a': 'step one\n'}) or \
            busy_verdict(0.25, 0.3, {'a': 'step one\n'})
        quiet = quiet or busy_verdict(8.0, 10.0, {'a': 'step one\n'}, 0.1)
        busy = busy_verdict(8.0, 10.0, {'a': 'x\nstep two\nstep two\n', 'b': 'y\n'}, 0.9)
        if quiet is not None or busy is None or '"step two" 2 times' not in busy:
            print('self-test FAILED: a busy scenario is not told from a quiet one: {} / {}'
                  .format(quiet, busy))
            return 1

        python = getattr(sys, '_base_executable', None) or sys.executable
        loads = []
        for burn in (0.0, 0.6):
            before = child_cpu()
            handle = subprocess.Popen([python, '-c', SELF_TEST_BURN.format(burn)])
            handle.wait()
            count_cpu(handle)
            count_cpu(handle)
            loads.append(None if before is None else child_cpu() - before)
        if None not in loads and not 0.4 <= loads[1] - loads[0] <= 0.9:
            print('self-test FAILED: 0.6 s of CPU in a child are measured as {:.2f} s'
                  .format(loads[1] - loads[0]))
            return 1
        # Of two programs of 1.5 s, the one that works at one moment is not busy, the one
        # that polls is.
        steady = []
        for body in (SELF_TEST_BURN.format(0.3) + '\ntime.sleep(1.2)',
                     'import time\nend = time.time() + 1.5\nwhile time.time() < end: pass'):
            observed = {}
            passed, _, detail = run_scenario(
                {'name': 'load', 'timeout': 20, 'procs': [
                    {'binary': os.path.basename(python)[:len(os.path.basename(python))
                                                        - len(SUFFIX)],
                     'args': ['-c', body], 'exit': 0}]},
                [os.path.dirname(python)], False, True, observed=observed)
            steady.append(observed.get('steady_load') if passed else detail)
        if steady != [None, None] if not SUFFIX else not (
                all(isinstance(entry, float) for entry in steady)
                and steady[0] < CPU_LIMIT <= steady[1]):
            print('self-test FAILED: a moment of work is not told from polling: {}'
                  .format(steady))
            return 1

        print('self-test ok: 31 case(s): end of input, an unfired stop, a fired stop, a frozen peer, '
              'a peer left running by a stop, a stop on a peer\'s line, '
              'an exit failure naming an open expectation, a stop on the last line of an '
              'exited lead, a stop too late for the lead, '
              'output pressure, a scenario that asserts nothing, a lead that stopped '
              'on its own failure, a stop missed by a failed lead, lines expected of '
              'the wrong process, the nearest '
              'line to a miss, a router this run did not start, a late exit after a '
              'stop and without one, an exit never reached after a stop and without one, a stop no process '
              'triggered, a line both printed and logged, where a FAIL line came from, '
              'output repeated in another order, '
              'a failing run held to its budget, a busy scenario, the CPU time of a child, a moment of work and polling, a failed lead with no "exit", '
              'a peer that exited 1, a peer that crashed')
        return 0
    finally:
        shutil.rmtree(root, ignore_errors=True)


def newer_than_binaries(scenarios, build_dirs, root):
    """The source files changed since the binaries the scenarios just ran were built.

    A pass proves the binaries, not the tree. Without this the reader has to run the
    build again to find out whether the two still agree, which is a second verdict
    for the same question. The reference is the newest binary, as in stale_binaries().
    """
    built = []
    for scenario in scenarios:
        for spec in scenario.get('procs') or []:
            found = find_binary(spec.get('binary') or '', build_dirs)
            if found:
                try:
                    built.append(os.path.getmtime(found))
                except OSError:
                    pass
    if not built:
        return []
    newest = max(built)
    changed = []
    for base, _dirs, names in os.walk(os.path.join(root, 'src')):
        for name in names:
            path = os.path.join(base, name)
            try:
                if os.path.getmtime(path) > newest:
                    changed.append(os.path.relpath(path, root).replace(os.sep, '/'))
            except OSError:
                pass
    for name in dialect('SPEC_FILES', ()):
        path = os.path.join(root, name)
        try:
            if os.path.exists(path) and os.path.getmtime(path) > newest:
                changed.append(name)
        except OSError:
            pass
    return sorted(changed)


def main():
    parser = argparse.ArgumentParser(
        description='Run application scenarios.',
        epilog=SCHEMA.replace('@ROUTER@', dialect('HELP_ROUTER', HELP_ROUTER))
                     .replace('@WRITTEN@', dialect('HELP_WRITTEN', HELP_WRITTEN)),
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--file', default='scenarios.json', help='the scenario file')
    parser.add_argument('--build', action='append', default=None,
                        help='directory holding the executables; repeatable')
    parser.add_argument('--only', default=None, help='run only the named scenario')
    parser.add_argument('--keep', default=None,
                        help='keep each process log under this folder, a pass included')
    parser.add_argument('--list', action='store_true', help='print the scenarios and exit')
    parser.add_argument('--json', action='store_true', help='print the verdict as JSON')
    parser.add_argument('--verbose', action='store_true',
                        help='print every line each process wrote')
    parser.add_argument('--quiet', action='store_true',
                        help='print only the verdict, no output and no evidence')
    parser.add_argument('--budget', type=int, default=None,
                        help='the most characters a failing run prints: a passing scenario '
                             'shows its verdict only, the output of a failing one is shortened')
    parser.add_argument('--stale-ok', action='store_true',
                        help='run even when a binary is older than the sources')
    parser.add_argument('--self-test', action='store_true',
                        help='check this runner itself; needs no project')
    args = parser.parse_args()

    if args.self_test:
        return self_test()

    if not os.path.isfile(args.file):
        fail('no scenario file at {}'.format(args.file))
    try:
        with open(args.file, encoding='utf-8') as handle:
            document = json.load(handle)
    except (OSError, ValueError) as error:
        fail('cannot read {}: {}'.format(args.file, error))

    scenarios = document.get('scenarios') or []
    # An empty suite is not a passing suite: it is a project with nothing proven
    # about it, and it used to exit 0 under the same words a full suite exits 0 with.
    if not scenarios:
        fail('no scenarios in {}: an empty suite proves nothing. Write one scenario '
             'per requirement the task states.'.format(args.file))
    if args.only:
        scenarios = [s for s in scenarios if s.get('name') == args.only]
        if not scenarios:
            fail('no scenario named {}'.format(args.only))

    if args.list:
        for scenario in scenarios:
            print(scenario.get('name', 'unnamed'))
        return 0

    # The empty-suite refusal above, one level deeper: a suite of scenarios that
    # assert nothing proves no more than no suite at all.
    vacuous = [s.get('name', 'unnamed') for s in scenarios if asserts_nothing(s)]
    if vacuous:
        named = ', '.join('"{}"'.format(name) for name in vacuous)
        fail('{} {} nothing: no "expect", "reject" or "exit" on any process, so {} '
             'whatever the program prints. Give one process an "expect" naming a line '
             'the requirement demands, or the "exit" it must end with.'
             .format(named,
                     'asserts' if len(vacuous) == 1 else 'assert',
                     'it passes' if len(vacuous) == 1 else 'they pass'))

    misplaced = unnamed_programs(scenarios)
    if misplaced:
        fail('{}: {}'.format(args.file, '; '.join(misplaced)))

    build_dirs = args.build or [os.path.join('build', 'bin'), 'build']

    # Nothing was built at all. Left to the runner this is reported one missing
    # binary at a time, and no one of those lines names the build, so the reader
    # is told what is absent and never what to do about it.
    if nothing_built(build_dirs):
        fail('nothing is built: no executable in {}. No scenario can run until the '
             'project is built:\n{}'
             .format(', '.join(build_dirs), build_advice()))

    if not args.stale_ok:
        stale = stale_binaries(scenarios, build_dirs,
                               os.path.dirname(os.path.abspath(args.file)) or '.')
        if stale:
            for path, source, minutes in stale:
                sys.stderr.write(
                    'error: {} is older than {} (edited {:.0f} min after the build)\n'
                    .format(os.path.basename(path), os.path.relpath(source), minutes))
            sys.stderr.write('build first, then run:\n')
            sys.stderr.write('{}\n'.format(build_advice()))
            sys.stderr.write('running the old program is what makes a fixed defect '
                             'look unfixed. --stale-ok runs it anyway.\n')
            return 2

    global _DEFERRED
    held = args.budget is not None and not (args.json or args.quiet)
    if held:
        _DEFERRED = []
    results, texts = [], []
    for scenario in scenarios:
        said = io.StringIO()
        with contextlib.redirect_stdout(said) if held else contextlib.nullcontext():
            if not args.json:
                for note in lint_scenario(scenario):
                    print('note  {:24} {}'.format(scenario.get('name', 'unnamed'), note))
            observed, before, started = {}, child_cpu(), time.time()
            passed, name, detail = run_scenario(scenario, build_dirs,
                                                args.verbose, args.quiet or args.json,
                                                observed, keep=args.keep)
            busy = busy_verdict(None if before is None else child_cpu() - before,
                                time.time() - started, observed.get('outputs'),
                                observed.get('steady_load')) \
                if passed else None
            if busy:
                passed, detail = False, busy
            results.append({'name': name, 'passed': passed, 'detail': detail})
            if not args.json:
                sys.stdout.write(VERDICT_FORMAT.format('PASS' if passed else 'FAIL', name,
                                                       detail))
        texts.append(said.getvalue())
    if held:
        sys.stdout.write(budgeted(results, texts, args.budget))
        _DEFERRED = None

    failed = [r for r in results if not r['passed']]
    # A passing suite is what a report is written from, so the markers still open are
    # reported here rather than only where they were filled.
    still_open = open_markers(os.path.dirname(os.path.abspath(args.file)) or '.')
    if args.json:
        print(json.dumps({'passed': len(results) - len(failed),
                          'failed': len(failed),
                          'open_markers': [{'file': path.replace(os.sep, '/'),
                                            'line': line, 'marker': slot}
                                           for path, line, slot in still_open],
                          'results': results}, indent=2))
    else:
        print('{} passed, {} failed'.format(len(results) - len(failed), len(failed)))
        origin = provenance_line(_PROVENANCE)
        if origin:
            print(origin)
        # A failure that later scenarios printed past is repeated, so the last lines name it.
        for result in failed:
            if result is not results[-1]:
                print('      {:24} failed above: {}'.format(
                    result['name'], str(result['detail']).split('\n')[0]))
        if not failed and not still_open:
            root = os.path.dirname(os.path.abspath(args.file)) or '.'
            changed = newer_than_binaries(scenarios, build_dirs, root)
            if changed:
                print('{} file(s) changed since these binaries were built, so this run '
                      'proves the last build and not the tree: {}{}. {}'
                      .format(len(changed), ', '.join(changed[:3]),
                              ', ...' if len(changed) > 3 else '',
                              dialect('BUILD_AND_RUN',
                                      'Build and run again in one call.')
                              .format(tools=tools_dir())))
            else:
                print('Nothing has changed since these binaries were built, so this is '
                      'the verdict: {}'
                      .format(dialect('NOTHING_TO_REBUILD',
                                      'another build would rebuild nothing and run '
                                      'the same scenarios.')
                              .format(tools=tools_dir())))
        if still_open:
            print('{} marker(s) still open, so this project is not finished:'
                  .format(len(still_open)))
            for path, line, slot in still_open[:8]:
                print('  {}:{}  {}'.format(os.path.relpath(path).replace(os.sep, '/'),
                                           line, slot))
            if len(still_open) > 8:
                print('  and {} more'.format(len(still_open) - 8))
            print('A scenario passing says nothing about the requirement behind an open')
            print('marker: no body was written for it.')
            print(dialect('FILL_MARKERS',
                          'Write the code in place of the marker and delete its line.')
                  .format(tools=tools_dir()))
        # A run without --only reports every scenario by name, so isolating one that
        # already passes tells the caller nothing it is not about to be told anyway.
        if args.only and not failed:
            print('--only is for iterating on a failure. Run without it to check the '
                  'whole suite; it reports each scenario on its own line.')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
