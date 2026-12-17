#!/usr/bin/env python3
# ===========================================================================
#  This file is part of the Areg SDK
#  Copyright (c) 2017-2026, Aregtech (Artak Avetyan)
#  Contact: info[at]areg.tech
#  Website: https://www.areg.tech
# ---------------------------------------------------------------------------
#  Areg SDK -- the published benchmarks on one machine (Windows, Linux, macOS).
# ===========================================================================
"""
Checks a machine, builds areg-sdk, runs the published benchmarks and packs the results
into one ZIP file.

  check   the tools the build needs and the measurement conditions of
          docs/wiki/08g-benchmark-measurement-rules.md. A missing or old tool is named
          with the command that installs it.
  build   two Release builds of the benchmark binaries: logging off for 23, 30 and 31,
          logging on for 35.
  run     tools/intern/run-benchmarks.py for every scenario, with the machine kept awake.
          Each scenario starts after a cool-down, once the processor is idle. A rate
          series that keeps up at its first, highest rate is measured again from a
          rate 1.5 times higher, at most twice.
  pack    the results, the build logs, the hardware description and the run log, in one
          ZIP file.

Scenarios: 30 (latency between processes), 31 (latency inside one process), 23-msgrate and
23-datarate (message rate and data rate of 23_pubdatarate), 35-nodb and 35-db (logging
without and with the database). '23' and '35' name both of their scenarios.

--full, the default, measures the series of the published figures. --short measures a
little of each scenario to prove the setup; its numbers are not for publishing.

Examples, with python3 on Linux and macOS, python on Windows:

  python3 tools/intern/release-benchmarks.py --check
  python3 tools/intern/release-benchmarks.py
  python3 tools/intern/release-benchmarks.py --short --yes
  python3 tools/intern/release-benchmarks.py --no-build --scenarios 23-datarate,35
  python3 tools/intern/release-benchmarks.py --cmake-arg=-GNinja

The results directory and its ZIP file are written into --work, by default product/bench
of the repository (product/bench.noindex on macOS, a name Spotlight does not index).

Exit code: 0 when every scenario produced its data, 1 for a failed check or bad arguments,
2 when a build failed, 3 when a scenario failed or was interrupted, 4 when the machine went
on battery.
"""

import sys

MIN_PYTHON = (3, 9)
if sys.version_info < MIN_PYTHON:
    sys.stderr.write('error: this script needs Python %d.%d or newer, this is Python %d.%d.\n'
                     % (MIN_PYTHON + tuple(sys.version_info[:2])))
    sys.exit(1)

import argparse
import ctypes
import datetime
import functools
import importlib.util
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import tempfile
import time
import zipfile

import sdk_build

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
RUNNER_PATH = os.path.join(HERE, 'run-benchmarks.py')


def _load_runner():
    spec = importlib.util.spec_from_file_location('run_benchmarks', RUNNER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = _load_runner()

EXIT_OK, EXIT_CHECK, EXIT_BUILD, EXIT_SCENARIO, EXIT_BATTERY = 0, 1, 2, 3, 4

IS_WIN = sys.platform == 'win32'
IS_MAC = sys.platform == 'darwin'
IS_LINUX = not IS_WIN and not IS_MAC

CMAKE_MIN = (3, 25)
JAVA_MIN = 17
VISUAL_STUDIO_MIN = 16

BUILD_LOGGING = {'nolog': 'OFF', 'log': 'ON'}
BUILD_TARGETS = {
    'nolog': sorted(set(runner.SCENARIO_BINARIES['rate'] + runner.SCENARIO_BINARIES['latency']
                        + runner.SCENARIO_BINARIES['local'])),
    'log': list(runner.SCENARIO_BINARIES['logging']),
}

# Name, build, arguments of run-benchmarks.py for --full, the same for --short.
SCENARIOS = [
    ('30', 'nolog', ['30'],
     ['30', '--modes', 'bc0,bc1024,pp0,pp1024', '--runs', '2', '--count', '2000', '--warmup', '500']),
    ('31', 'nolog', ['31'],
     ['31', '--modes', 'bc0,bc1024,pp0,pp1024', '--repeat', '2', '--count', '2000', '--warmup', '500']),
    ('23-msgrate', 'nolog', ['23', '--series', 'msg'],
     ['23', '--series', 'msg', '--step', '20', '--confirm', '125']),
    ('23-datarate', 'nolog', ['23', '--series', 'data'],
     ['23', '--series', 'data', '--step', '20', '--confirm', '125']),
    ('35-nodb', 'log', ['35', '--sources', '1,2,4,6', '--rounds', '3'],
     ['35', '--sources', '1', '--count', '300000']),
    ('35-db', 'log', ['35', '--sources', '1,2,3,4,5,6,8,10,12,16', '--rounds', '3', '--database'],
     ['35', '--sources', '2', '--count', '300000', '--database']),
]
SCENARIO_NAMES = [scenario[0] for scenario in SCENARIOS]
GROUPS = {'23': ['23-msgrate', '23-datarate'], '35': ['35-nodb', '35-db']}
RATE_SERIES = {'23-msgrate': 'msg', '23-datarate': 'data'}

RATE_RAISE = 1.5
RATE_RETRIES = 2

COOLDOWN_S = {'full': 60, 'short': 20}
QUIET_CPU_PCT = 10.0
QUIET_SAMPLE_S = 5
QUIET_WAIT_S = 300

DISK_FAIL_GB = 2

AREG_INIT = os.path.join(ROOT, 'framework', 'areg', 'resources', 'areg.init')
DEFAULT_QUEUE_CAPACITY = 1024
# Queues that fill when the data-rate provider outruns the transfer: the provider's and the router's.
RATE_FULL_QUEUES = 2
DISK_DATABASE_GB = 10

INSTALL = {
    'cmake': {
        'darwin': 'brew install cmake',
        'linux': 'sudo apt-get install cmake  |  sudo dnf install cmake  |  sudo pacman -S cmake\n'
                 'too old in the distribution: pip install cmake, or sudo snap install cmake --classic',
        'win32': 'Visual Studio Installer: add "C++ CMake tools for Windows", or: winget install Kitware.CMake',
    },
    'cxx': {
        'darwin': 'xcode-select --install',
        'linux': 'sudo apt-get install build-essential  |  sudo dnf install gcc-c++ make  |  '
                 'sudo pacman -S base-devel',
        'win32': 'install Visual Studio 2019 or newer with the workload "Desktop development with C++"',
    },
    'java': {
        'darwin': 'brew install openjdk@17\n'
                  'sudo ln -sfn "$(brew --prefix)/opt/openjdk@17/libexec/openjdk.jdk" '
                  '/Library/Java/JavaVirtualMachines/openjdk-17.jdk',
        'linux': 'sudo apt-get install openjdk-17-jre-headless  |  sudo dnf install java-21-openjdk-headless  |  '
                 'sudo pacman -S jre-openjdk-headless',
        'win32': 'winget install EclipseAdoptium.Temurin.17.JRE',
    },
    'ninja': {
        'darwin': 'brew install ninja',
        'linux': 'sudo apt-get install ninja-build  |  sudo dnf install ninja-build',
        'win32': 'winget install Ninja-build.Ninja',
    },
    'git': {
        'darwin': 'xcode-select --install, or: brew install git',
        'linux': 'sudo apt-get install git  |  sudo dnf install git  |  sudo pacman -S git',
        'win32': 'winget install Git.Git',
    },
}

MAC_NAMES = {13: 'Ventura', 14: 'Sonoma', 15: 'Sequoia', 26: 'Tahoe'}
WIN_OVERLAYS = {
    '961cc777-2547-4f9d-8174-7d86181b8a7a': 'Best power efficiency',
    '00000000-0000-0000-0000-000000000000': 'Balanced',
    'ded574b5-45a0-4f42-8737-46345c09c238': 'Best performance',
}
SMBIOS_MEMORY = {24: 'DDR3', 26: 'DDR4', 29: 'LPDDR3', 30: 'LPDDR4', 34: 'DDR5', 35: 'LPDDR5'}


def install_hint(tool):
    return INSTALL[tool][sys.platform if sys.platform in ('darwin', 'win32') else 'linux']


# ---------------------------------------------------------------------------
# Processes and versions.
# ---------------------------------------------------------------------------

def capture(command, timeout=60, env=None):
    """Runs a command and returns its exit code and output, or (None, '') when it cannot start."""
    try:
        done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                              timeout=timeout, universal_newlines=True, errors='replace', env=env)
        return done.returncode, done.stdout
    except (OSError, subprocess.SubprocessError):
        return None, ''


def version_of(text):
    """Returns the first dotted version in the text as a tuple of numbers, or None."""
    match = re.search(r'(\d+)\.(\d+)(?:\.(\d+))?', text or '')
    return tuple(int(part) for part in match.groups() if part is not None) if match else None


def dotted(version):
    return '.'.join(str(part) for part in version)


def cmake_option(cmake_args, name):
    """Returns the value of -D<name>=... in the extra CMake arguments, or None."""
    for arg in cmake_args:
        match = re.match(r'-D%s(?::[A-Z]+)?=(.*)$' % re.escape(name), arg)
        if match:
            return match.group(1)
    return None


def cmake_generator(cmake_args):
    for index, arg in enumerate(cmake_args):
        if arg == '-G' and index + 1 < len(cmake_args):
            return cmake_args[index + 1]
        if arg.startswith('-G') and len(arg) > 2:
            return arg[2:]
    return None


@functools.lru_cache(maxsize=None)
def visual_studio():
    """Returns the newest Visual Studio with C++ tools as vswhere describes it, or None."""
    vswhere = os.path.join(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)'),
                           'Microsoft Visual Studio', 'Installer', 'vswhere.exe')
    if not os.path.isfile(vswhere):
        return None
    _, out = capture([vswhere, '-latest', '-products', '*', '-requiresAny', '-requires',
                      'Microsoft.VisualStudio.Component.VC.Tools.x86.x64',
                      'Microsoft.VisualStudio.Component.VC.Tools.ARM64', '-format', 'json'])
    try:
        found = json.loads(out)
    except ValueError:
        return None
    return found[0] if found else None


@functools.lru_cache(maxsize=None)
def find_cmake():
    path = shutil.which('cmake')
    if path:
        return path
    candidates = []
    if IS_WIN and visual_studio():
        candidates.append(os.path.join(visual_studio().get('installationPath', ''), 'Common7', 'IDE',
                                       'CommonExtensions', 'Microsoft', 'CMake', 'CMake', 'bin', 'cmake.exe'))
    if IS_MAC:
        candidates.append('/Applications/CMake.app/Contents/bin/cmake')
    return next((path for path in candidates if os.path.isfile(path)), None)


def find_java():
    """Returns the path and the version text of a Java runtime, or (None, None)."""
    candidates = [shutil.which('java')]
    home = os.environ.get('JAVA_HOME')
    if home:
        candidates.append(os.path.join(home, 'bin', 'java.exe' if IS_WIN else 'java'))
    for path in candidates:
        if not path or not os.path.isfile(path):
            continue
        code, out = capture([path, '-version'])
        match = re.search(r'version "([^"]+)"', out)
        if code == 0 and match:
            return path, match.group(1)
    return None, None


def java_major(text):
    numbers = [int(part) for part in re.findall(r'\d+', text)]
    if not numbers:
        return 0
    return numbers[1] if numbers[0] == 1 and len(numbers) > 1 else numbers[0]


def compile_probe(cxx):
    """Compiles one C++17 line. Returns True and '' on success, False and the compiler output otherwise."""
    folder = tempfile.mkdtemp(prefix='areg-probe-')
    try:
        source = os.path.join(folder, 'probe.cpp')
        with open(source, 'w') as handle:
            handle.write('#include <string_view>\n'
                         'int main() { std::string_view text{"ok"}; return text.size() == 2 ? 0 : 1; }\n')
        code, out = capture([cxx, '-std=c++17', source, '-o', os.path.join(folder, 'probe')], timeout=180)
        return code == 0, out
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# ---------------------------------------------------------------------------
# Machine state.
# ---------------------------------------------------------------------------

def cpu_busy(seconds):
    """Returns the percent of processor time that was not idle over the interval, or None."""
    try:
        if IS_WIN:
            def sample():
                idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
                if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel),
                                                             ctypes.byref(user)):
                    raise OSError('GetSystemTimes failed')
                return idle.value, kernel.value + user.value
            idle0, total0 = sample()
            time.sleep(seconds)
            idle1, total1 = sample()
            total = total1 - total0
            return 100.0 * (total - (idle1 - idle0)) / total if total > 0 else None
        if IS_MAC:
            _, out = capture(['top', '-l', '2', '-n', '0', '-s', str(seconds)], timeout=seconds + 30)
            lines = [line for line in out.splitlines() if line.startswith('CPU usage:')]
            match = re.search(r'([\d.]+)% idle', lines[-1]) if lines else None
            return 100.0 - float(match.group(1)) if match else None

        def sample():
            with open('/proc/stat') as handle:
                values = [int(value) for value in handle.readline().split()[1:]]
            return values[3] + (values[4] if len(values) > 4 else 0), sum(values[:8])
        idle0, total0 = sample()
        time.sleep(seconds)
        idle1, total1 = sample()
        total = total1 - total0
        return 100.0 * (total - (idle1 - idle0)) / total if total > 0 else None
    except (OSError, ValueError, IndexError, AttributeError):
        return None


def mac_power_mode():
    """Returns 'low', 'high', 'automatic' or '' from pmset."""
    _, out = capture(['pmset', '-g'])
    match = re.search(r'^\s*lowpowermode\s+(\d)', out, re.M)
    if match:
        return 'low' if match.group(1) == '1' else 'automatic'
    match = re.search(r'^\s*powermode\s+(\d)', out, re.M)
    if match:
        return {'0': 'automatic', '1': 'low', '2': 'high'}.get(match.group(1), '')
    return ''


def windows_power_mode():
    """Returns the name of the Windows power mode, or ''."""
    class _Guid(ctypes.Structure):
        _fields_ = [('d1', ctypes.c_ulong), ('d2', ctypes.c_ushort), ('d3', ctypes.c_ushort),
                    ('d4', ctypes.c_ubyte * 8)]
    try:
        guid = _Guid()
        if ctypes.windll.powrprof.PowerGetEffectiveOverlayScheme(ctypes.byref(guid)) != 0:
            return ''
        text = '%08x-%04x-%04x-%s-%s' % (guid.d1, guid.d2, guid.d3, bytes(guid.d4[:2]).hex(), bytes(guid.d4[2:]).hex())
        return WIN_OVERLAYS.get(text, text)
    except (OSError, AttributeError):
        return ''


def linux_power_profile():
    code, out = capture(['powerprofilesctl', 'get'])
    if code == 0 and out.strip():
        return out.strip()
    return runner._read('/sys/firmware/acpi/platform_profile')


def mac_firewall_on():
    _, out = capture(['/usr/libexec/ApplicationFirewall/socketfilterfw', '--getglobalstate'])
    return 'enabled' in out.lower()


def free_gb(path):
    while path and not os.path.exists(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    try:
        return shutil.disk_usage(path).free / 1e9
    except OSError:
        return None


def available_memory():
    """Returns the bytes of memory the system can give to new allocations now, or 0 if unknown."""
    try:
        if IS_WIN:
            class _Memory(ctypes.Structure):
                _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong), ('total', ctypes.c_ulonglong),
                            ('avail', ctypes.c_ulonglong), ('page_total', ctypes.c_ulonglong),
                            ('page_avail', ctypes.c_ulonglong), ('virt_total', ctypes.c_ulonglong),
                            ('virt_avail', ctypes.c_ulonglong), ('ext', ctypes.c_ulonglong)]
            memory = _Memory()
            memory.length = ctypes.sizeof(_Memory)
            return memory.avail if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)) else 0
        if IS_MAC:
            _, out = capture(['vm_stat'])
            page = re.search(r'page size of (\d+) bytes', out)
            pages = sum(int(value) for value in
                        re.findall(r'^Pages (?:free|inactive|speculative):\s+(\d+)', out, re.M))
            return pages * int(page.group(1)) if page else 0
        with open('/proc/meminfo') as handle:
            for line in handle:
                if line.startswith('MemAvailable:'):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, AttributeError):
        pass
    return 0


def queue_capacity():
    """Returns the largest event queue capacity areg.init sets for any process."""
    largest = 0
    try:
        with open(AREG_INIT) as handle:
            for line in handle:
                match = re.match(r'\s*config::[^:\s]+::queue::capacity\s*=\s*(\d+)', line)
                if match:
                    largest = max(largest, int(match.group(1)) or DEFAULT_QUEUE_CAPACITY)
    except OSError:
        pass
    return largest or DEFAULT_QUEUE_CAPACITY


def data_rate_memory():
    """Returns the bytes the data-rate series holds when its queues are full."""
    return RATE_FULL_QUEUES * queue_capacity() * runner.block_bytes(runner.SERIES['data'])


# ---------------------------------------------------------------------------
# Check.
# ---------------------------------------------------------------------------

class Checks:
    """The results of the check. A measurement rule that does not hold fails a full run unless forced."""

    def __init__(self, strict):
        self.strict = strict
        self.items = []

    def add(self, state, name, detail, hint=''):
        self.items.append((state, name, detail, hint))

    def rule(self, name, detail, hint):
        if self.strict:
            self.add('fail', name, detail, hint + '\n--force measures anyway, the report keeps the note')
        else:
            self.add('warn', name, detail, hint)

    def failed(self):
        return any(state == 'fail' for state, _, _, _ in self.items)

    def show(self):
        print('\nareg-sdk benchmark check')
        print('------------------------')
        for state, name, detail, hint in self.items:
            print('  %-7s %-14s %s' % ({'ok': '[ok]', 'warn': '[warn]', 'fail': '[FAIL]'}[state], name, detail))
            for line in hint.splitlines():
                print('                         %s' % line)
        print('')

    def markdown(self):
        lines = ['| State | Item | Detail |', '|---|---|---|']
        lines += ['| %s | %s | %s |' % (state, name, detail.replace('|', '/')) for state, name, detail, _ in self.items]
        return '\n'.join(lines)


def check_tools(checks, args):
    checks.add('ok', 'python', '%s, %s' % (platform.python_version(), sys.executable))

    if not os.path.isfile(os.path.join(ROOT, 'CMakeLists.txt')) or \
            not os.path.isfile(os.path.join(ROOT, 'tools', 'codegen.jar')):
        checks.add('fail', 'repository', '%s is not an areg-sdk checkout' % ROOT,
                   'run the script from the tools/intern directory of an areg-sdk clone')

    cmake = find_cmake()
    if not cmake:
        checks.add('fail', 'cmake', 'missing, %s or newer is required' % dotted(CMAKE_MIN), install_hint('cmake'))
    else:
        version = version_of(capture([cmake, '--version'])[1])
        if not version or version[:2] < CMAKE_MIN:
            checks.add('fail', 'cmake', '%s is too old, %s or newer is required'
                       % (dotted(version) if version else 'unknown version', dotted(CMAKE_MIN)), install_hint('cmake'))
        else:
            checks.add('ok', 'cmake', '%s, %s' % (dotted(version), cmake))

    generator = cmake_generator(args.cmake_arg)
    user_cxx = cmake_option(args.cmake_arg, 'CMAKE_CXX_COMPILER')
    if IS_WIN and (generator is None or generator.startswith('Visual Studio')) and not user_cxx:
        studio = visual_studio()
        major = (version_of(studio.get('installationVersion', '')) or (0,))[0] if studio else 0
        if not studio:
            checks.add('fail', 'c++ compiler', 'no Visual Studio with the C++ tools', install_hint('cxx'))
        elif major < VISUAL_STUDIO_MIN:
            checks.add('fail', 'c++ compiler', '%s is too old' % studio.get('displayName', 'Visual Studio'),
                       install_hint('cxx'))
        else:
            checks.add('ok', 'c++ compiler', '%s %s' % (studio.get('displayName', 'Visual Studio'),
                                                        studio.get('installationVersion', '')))
    elif IS_WIN:
        cxx = user_cxx or 'cl'
        if shutil.which(cxx):
            checks.add('ok', 'c++ compiler', '%s, generator %s' % (shutil.which(cxx), generator))
        else:
            checks.add('fail', 'c++ compiler', '%s is not on the PATH' % cxx,
                       'start the script from a "Developer PowerShell for VS", or drop the -G argument')
    else:
        if IS_MAC and capture(['xcode-select', '-p'])[0] != 0:
            checks.add('fail', 'c++ compiler', 'the Xcode Command Line Tools are not installed', install_hint('cxx'))
        else:
            names = [user_cxx] if user_cxx else (['g++', 'clang++', 'c++'] if IS_LINUX else ['c++', 'clang++'])
            cxx = next((shutil.which(name) for name in names if shutil.which(name)), None)
            if not cxx:
                checks.add('fail', 'c++ compiler', 'no C++ compiler found (%s)' % ', '.join(names), install_hint('cxx'))
            else:
                text = capture([cxx, '--version'])[1].splitlines()
                works, out = compile_probe(cxx)
                if works:
                    checks.add('ok', 'c++ compiler', '%s, %s' % (text[0] if text else '?', cxx))
                else:
                    last = out.strip().splitlines()[-1:] or ['no output']
                    checks.add('fail', 'c++ compiler', '%s does not compile C++17: %s' % (cxx, last[0]),
                               install_hint('cxx'))
        build_tool = 'ninja' if generator and generator.startswith('Ninja') else 'make'
        if not shutil.which(build_tool):
            checks.add('fail', build_tool, 'missing, the CMake generator needs it',
                       install_hint('ninja' if build_tool == 'ninja' else 'cxx'))
        else:
            checks.add('ok', build_tool, shutil.which(build_tool))

    if IS_WIN and generator and generator.startswith('Ninja') and not shutil.which('ninja'):
        checks.add('fail', 'ninja', 'missing, the CMake generator needs it', install_hint('ninja'))

    java, text = find_java()
    if not java:
        checks.add('fail', 'java', 'missing, %d or newer runs the code generator at build time' % JAVA_MIN,
                   install_hint('java'))
    elif java_major(text) < JAVA_MIN:
        checks.add('fail', 'java', '%s is too old, %d or newer is required' % (text, JAVA_MIN), install_hint('java'))
    else:
        checks.add('ok', 'java', '%s, %s' % (text, java))

    git = shutil.which('git')
    if git:
        checks.add('ok', 'git', git)
    else:
        checks.add('warn', 'git', 'missing, the report will not name the source revision', install_hint('git'))


def check_machine(checks, args, names):
    if ' ' in args.work:
        checks.add('fail', 'work dir', 'contains a space: %s' % args.work,
                   'pass --work with a directory whose path has no space')

    free = free_gb(args.work)
    if free is not None:
        need = DISK_DATABASE_GB if '35-db' in names and not args.short else DISK_FAIL_GB
        if free < DISK_FAIL_GB:
            checks.add('fail', 'disk', '%.1f GB free for %s' % (free, args.work), 'free at least %d GB' % DISK_FAIL_GB)
        elif free < need:
            checks.add('warn', 'disk', '%.1f GB free; the database run of 35 writes several GB' % free,
                       'free at least %d GB' % need)
        else:
            checks.add('ok', 'disk', '%.0f GB free' % free)

    available = available_memory()
    if '23-datarate' in names and available:
        need = data_rate_memory()
        if available < need:
            checks.rule('memory', '%.1f GB available, the data-rate series needs up to %.1f GB'
                        % (available / 1e9, need / 1e9),
                        'its provider and router queues hold %d frames of %.1f MB each when full; close programs'
                        % (queue_capacity(), runner.block_bytes(runner.SERIES['data']) / 1e6))
        else:
            checks.add('ok', 'memory', '%.1f GB available, the data-rate series needs up to %.1f GB'
                       % (available / 1e9, need / 1e9))
    elif available:
        checks.add('ok', 'memory', '%.1f GB available' % (available / 1e9))

    ports = []
    if any(name in names for name in ['30'] + list(RATE_SERIES)):
        ports.append((runner.ROUTER_PORT, 'mtrouter'))
    if any(name.startswith('35') for name in names):
        ports.append((runner.LOGGER_PORT, 'logcollector'))
    for port, owner in ports:
        if runner.port_in_use(port):
            checks.add('fail', 'port %d' % port, 'in use', 'stop the running %s or what else listens there' % owner)
        else:
            checks.add('ok', 'port %d' % port, 'free')

    power = runner.power_state()
    if power == 'battery':
        checks.add('fail', 'power', 'on battery', 'connect the charger; a series measured on battery is discarded')
    else:
        checks.add('ok', 'power', 'AC' if power == 'ac' else 'no battery found')

    if IS_MAC:
        mode = mac_power_mode()
        if mode == 'low':
            checks.rule('power mode', 'Low Power Mode is on',
                        'System Settings > Battery (or Energy): Low Power Mode Never')
        else:
            checks.add('ok', 'power mode', mode or 'unknown')
        if mac_firewall_on():
            checks.add('warn', 'firewall', 'on: macOS may ask whether mtrouter or logcollector may accept '
                       'incoming connections', 'click Allow at the first start, or the run stalls on the question')
    elif IS_WIN:
        mode = windows_power_mode()
        if mode and mode != 'Best performance':
            checks.rule('power mode', mode, 'Settings > System > Power & battery > Power mode: Best performance')
        else:
            checks.add('ok', 'power mode', mode or 'unknown')
    else:
        profile = linux_power_profile()
        if profile and profile != 'performance':
            checks.rule('power profile', profile, 'powerprofilesctl set performance')
        else:
            checks.add('ok', 'power profile', profile or 'unknown')
        if os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY') or \
                os.environ.get('XDG_SESSION_TYPE') in ('x11', 'wayland'):
            checks.rule('session', 'a desktop session', 'measure from a bare TTY (Ctrl+Alt+F3) with no desktop running')
        else:
            checks.add('ok', 'session', 'no desktop')

    busy = cpu_busy(3)
    if busy is None:
        checks.add('warn', 'cpu load', 'unknown')
    elif busy > QUIET_CPU_PCT:
        checks.add('warn', 'cpu load', '%.0f%% busy' % busy,
                   'close browsers, IDEs, virtual machines, video calls; each scenario waits for an idle processor')
    else:
        checks.add('ok', 'cpu load', '%.0f%% busy' % busy)


# ---------------------------------------------------------------------------
# Hardware.
# ---------------------------------------------------------------------------

def _sysctl(name):
    code, out = capture(['sysctl', '-n', name])
    return out.strip() if code == 0 else ''


def _profiler(kind):
    """Returns the 'Key: Value' lines of a system_profiler report as a dictionary."""
    _, out = capture(['system_profiler', kind], timeout=120)
    values = {}
    for line in out.splitlines():
        key, sep, value = line.strip().partition(': ')
        if sep and value.strip() and key not in values:
            values[key] = value.strip()
    return values


def clean_cpu_name(text):
    """Returns the processor name without trademark marks and the word CPU."""
    return re.sub(r'\s+', ' ', re.sub(r'\((R|TM)\)|\bCPU\b', '', text)).strip()


def _gib(size):
    return '%.0f GB' % (size / float(1 << 30)) if size else ''


def _hardware_mac(info):
    chip = _sysctl('machdep.cpu.brand_string')
    system = _profiler('SPHardwareDataType')
    memory = _profiler('SPMemoryDataType')
    levels = []
    for index in range(int(_sysctl('hw.nperflevels') or 0)):
        cores = _sysctl('hw.perflevel%d.physicalcpu' % index)
        name = _sysctl('hw.perflevel%d.name' % index) or 'level %d' % index
        if cores:
            levels.append('%s %s' % (cores, name.lower()))
    cores = _sysctl('hw.physicalcpu')
    info['cpu'] = '%s (%s cores%s)' % (chip or system.get('Chip', '?'), cores or '?',
                                        (': ' + ', '.join(levels)) if levels else '')
    size = system.get('Memory') or _gib(runner.physical_memory())
    info['ram'] = ' '.join(part for part in (size, memory.get('Type', '')) if part)
    version, build = capture(['sw_vers', '-productVersion'])[1].strip(), capture(['sw_vers', '-buildVersion'])[1].strip()
    major = (version_of(version + '.0') or (0,))[0]
    info['os'] = ' '.join(part for part in ('macOS', version, MAC_NAMES.get(major, '')) if part)
    info['details'] += [
        ('Model', '%s (%s, %s)' % (system.get('Model Name', '?'), system.get('Model Identifier', '?'),
                                   system.get('Model Number', '?'))),
        ('Chip', chip or system.get('Chip', '')),
        ('Cores', system.get('Total Number of Cores', '') or cores),
        ('Core levels', ', '.join(levels)),
        ('Logical processors', _sysctl('hw.logicalcpu')),
        ('Architecture', platform.machine()),
        ('Memory', size),
        ('Memory type', memory.get('Type', '')),
        ('Memory manufacturer', memory.get('Manufacturer', '')),
        ('macOS', '%s (build %s)' % (version, build)),
        ('Power mode', mac_power_mode()),
    ]
    info['missing'].append('Clock speed: macOS reports it only to `sudo powermetrics`; take the maximum from '
                           'the chip specification.')


def _efficiency_classes():
    """Returns {efficiency class: (cores, cores with two threads)} of the Windows processor, or {}."""
    kernel = ctypes.windll.kernel32
    length = ctypes.c_ulong(0)
    kernel.GetLogicalProcessorInformationEx(0, None, ctypes.byref(length))
    if not length.value:
        return {}
    buffer = ctypes.create_string_buffer(length.value)
    if not kernel.GetLogicalProcessorInformationEx(0, buffer, ctypes.byref(length)):
        return {}
    raw, offset, classes = buffer.raw, 0, {}
    while offset + 10 <= length.value:
        size = int.from_bytes(raw[offset + 4:offset + 8], 'little')
        if size <= 0:
            break
        flags, efficiency = raw[offset + 8], raw[offset + 9]
        cores, smt = classes.get(efficiency, (0, 0))
        classes[efficiency] = (cores + 1, smt + (1 if flags & 1 else 0))
        offset += size
    return classes


def _hardware_windows(info):
    script = ("$p = Get-CimInstance Win32_Processor | Select-Object -First 1 Name, NumberOfCores, "
              "NumberOfLogicalProcessors, MaxClockSpeed; "
              "$m = @(Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity, SMBIOSMemoryType, Speed, "
              "ConfiguredClockSpeed, Manufacturer, PartNumber); "
              "$o = Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber; "
              "$s = Get-CimInstance Win32_ComputerSystem | Select-Object Manufacturer, Model; "
              "@{ cpu = $p; memory = $m; os = $o; system = $s } | ConvertTo-Json -Depth 3 -Compress")
    _, out = capture(['powershell', '-NoProfile', '-NonInteractive', '-Command', script], timeout=120)
    try:
        data = json.loads(out[out.find('{'):]) if '{' in out else {}
    except ValueError:
        data = {}
    cpu = data.get('cpu') or {}
    memory = data.get('memory') or []
    if isinstance(memory, dict):
        memory = [memory]
    system = data.get('os') or {}
    machine = data.get('system') or {}
    name = clean_cpu_name(cpu.get('Name') or platform.processor())
    cores, threads = cpu.get('NumberOfCores') or 0, cpu.get('NumberOfLogicalProcessors') or os.cpu_count()
    classes = {}
    try:
        classes = _efficiency_classes()
    except (OSError, AttributeError):
        pass
    split = ''
    if len(classes) > 1:
        order = sorted(classes, reverse=True)
        split = ', '.join('%d %s' % (classes[level][0], 'P' if level == order[0] else 'E') for level in order)
    total = sum(int(module.get('Capacity') or 0) for module in memory)
    kinds = sorted(set(SMBIOS_MEMORY.get(module.get('SMBIOSMemoryType'), 'type %s' % module.get('SMBIOSMemoryType'))
                       for module in memory))
    speed = max([int(module.get('ConfiguredClockSpeed') or module.get('Speed') or 0) for module in memory] or [0])
    kind = '/'.join(kinds) + ('-%d' % speed if speed and len(kinds) == 1 else '')
    info['cpu'] = '%s (%sC/%sT%s)' % (name, cores or '?', threads or '?', (', ' + split) if split else '')
    info['ram'] = ' '.join(part for part in (_gib(total or runner.physical_memory()), kind) if part)
    caption = (system.get('Caption') or 'Windows').replace('Microsoft ', '')
    info['os'] = '%s, build %s' % (caption, system.get('BuildNumber') or platform.version())
    info['details'] += [
        ('Model', ('%s %s' % (machine.get('Manufacturer', ''), machine.get('Model', ''))).strip()),
        ('Processor', cpu.get('Name', '')),
        ('Cores / threads', '%s / %s' % (cores, threads)),
        ('Core classes', split or 'one class'),
        ('Base clock', '%s MHz' % cpu.get('MaxClockSpeed', '?')),
        ('Memory', '%s in %d modules' % (_gib(total), len(memory))),
        ('Memory type', kind),
        ('Memory modules', '; '.join(('%s %s' % (module.get('Manufacturer') or '', module.get('PartNumber') or '')).strip()
                                     for module in memory)),
        ('Windows', '%s %s' % (caption, system.get('Version', ''))),
        ('Power mode', windows_power_mode()),
    ]
    info['missing'].append('Boost clock: Windows reports the base clock only; take the boost from the processor '
                           'specification or measure it.')


def _hardware_linux(info):
    environment = dict(os.environ, LC_ALL='C')
    _, out = capture(['lscpu'], env=environment)
    lscpu = {}
    for line in out.splitlines():
        key, sep, value = line.partition(':')
        if sep:
            lscpu.setdefault(key.strip(), value.strip())
    name = clean_cpu_name(lscpu.get('Model name') or platform.processor() or '?')
    try:
        cores = int(lscpu.get('Core(s) per socket', 0)) * int(lscpu.get('Socket(s)', 1))
    except ValueError:
        cores = 0
    threads = os.cpu_count() or 0
    split = []
    for path, label in (('/sys/devices/cpu_core/cpus', 'P'), ('/sys/devices/cpu_atom/cpus', 'E')):
        text = runner._read(path)
        if text:
            split.append('%d %s threads' % (len(runner.parse_cpus(text)), label))
    info['cpu'] = '%s (%sC/%dT%s)' % (name, cores or '?', threads, (', ' + ', '.join(split)) if split else '')
    kind = ''
    if hasattr(os, 'geteuid') and os.geteuid() == 0:
        _, out = capture(['dmidecode', '-t', '17'])
        types = sorted(set(re.findall(r'^\s*Type:\s*(\S+)', out, re.M)) - {'Unknown', 'Other'})
        speeds = [int(value) for value in re.findall(r'^\s*Configured Memory Speed:\s*(\d+)', out, re.M)]
        kind = '/'.join(types) + ('-%d' % max(speeds) if speeds and len(types) == 1 else '')
    else:
        info['missing'].append('Memory type and speed: need root, `sudo dmidecode -t memory`.')
    info['ram'] = ' '.join(part for part in (_gib(runner.physical_memory()), kind) if part)
    info['os'] = '%s, kernel %s' % (runner._os_release(), platform.release())
    info['details'] += [
        ('Model', ('%s %s' % (runner._read('/sys/class/dmi/id/sys_vendor'),
                              runner._read('/sys/class/dmi/id/product_name'))).strip()),
        ('Processor', name),
        ('Cores / threads', '%s / %d' % (cores or '?', threads)),
        ('Hybrid split', ', '.join(split) or 'none'),
        ('Max clock', '%s MHz' % lscpu['CPU max MHz'] if 'CPU max MHz' in lscpu else ''),
        ('Memory type', kind),
        ('Distribution', runner._os_release()),
        ('Kernel', platform.release()),
        ('Power profile', linux_power_profile()),
    ]


def hardware():
    """Returns the description of the machine: the table row, the metadata lines and the details."""
    info = {'platform': 'Windows' if IS_WIN else ('macOS' if IS_MAC else 'Linux'),
            'cpu': '', 'ram': '', 'os': '', 'details': [], 'missing': []}
    try:
        (_hardware_windows if IS_WIN else (_hardware_mac if IS_MAC else _hardware_linux))(info)
    except (OSError, ValueError, KeyError, TypeError) as error:
        info['missing'].append('Reading the hardware failed: %s' % error)
    info['benchmark_hardware'], info['benchmark_os'] = runner.machine_info()
    info['details'].append(('Power source', runner.power_state()))
    name = info['cpu'].split('(')[0]
    info['slug'] = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:40] or 'machine'
    return info


def write_hardware(info, directory):
    lines = ['# Benchmark machine', '',
             '- Generated: %s' % datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
             '- By: `tools/intern/release-benchmarks.py`', '',
             '## Row of the "Test Hardware" table', '',
             '| Platform | CPU | RAM | OS |', '|---|---|---|---|',
             '| **%s** | %s | %s | %s |' % (info['platform'], info['cpu'], info['ram'], info['os']), '',
             '## Metadata lines of the raw data files', '',
             '```', 'benchmark_hardware=%s' % info['benchmark_hardware'],
             'benchmark_os=%s' % info['benchmark_os'], '```', '',
             '## Details', '', '| Property | Value |', '|---|---|']
    lines += ['| %s | %s |' % (key, value) for key, value in info['details'] if value]
    if info['missing']:
        lines += ['', '## Not read by the script', '']
        lines += ['- %s' % text for text in info['missing']]
    with open(os.path.join(directory, 'hardware.md'), 'w') as out:
        out.write('\n'.join(lines) + '\n')
    with open(os.path.join(directory, 'hardware.json'), 'w') as out:
        json.dump(dict(info, details=dict(info['details'])), out, indent=2)


# ---------------------------------------------------------------------------
# Run log, keeping the machine awake.
# ---------------------------------------------------------------------------

class Journal:
    def __init__(self, path):
        self.handle = open(path, 'a')

    def note(self, text):
        line = '%s  %s' % (datetime.datetime.now().strftime('%H:%M:%S'), text)
        print(line, flush=True)
        self.handle.write(line + '\n')
        self.handle.flush()

    def close(self):
        self.handle.close()


class KeepAwake:
    """Keeps the system and the display from sleeping while it is entered."""

    def __init__(self, journal):
        self.journal = journal
        self.process = None

    def __enter__(self):
        if IS_WIN:
            kernel = ctypes.windll.kernel32
            kernel.SetThreadExecutionState.restype = ctypes.c_uint
            if not kernel.SetThreadExecutionState(0x80000000 | 0x00000001 | 0x00000002):
                self.journal.note('could not keep the machine awake: disable sleep for the run by hand')
            return self
        if IS_MAC:
            command = ['caffeinate', '-d', '-i', '-m', '-s', '-w', str(os.getpid())]
        else:
            command = ['systemd-inhibit', '--what=sleep:idle', '--who=areg-sdk benchmarks', '--why=measuring',
                       '--mode=block', 'sleep', 'infinity']
        if not shutil.which(command[0]):
            self.journal.note('%s not found: disable sleep for the run by hand' % command[0])
            return self
        self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, start_new_session=True)
        time.sleep(0.5)
        if self.process.poll() is not None:
            self.journal.note('%s ended at once: disable sleep for the run by hand' % command[0])
            self.process = None
        return self

    def __exit__(self, *exc):
        if IS_WIN:
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        if self.process and self.process.poll() is None:
            try:
                os.killpg(self.process.pid, signal.SIGTERM)
                self.process.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                self.process.kill()
        return False


# ---------------------------------------------------------------------------
# Build.
# ---------------------------------------------------------------------------

def run_logged(command, log_path, cwd=None):
    with open(log_path, 'w') as out:
        out.write('$ %s\n\n' % ' '.join(command))
        out.flush()
        env = dict(os.environ, MSBUILDDISABLENODEREUSE='1') if IS_WIN else None
        try:
            return subprocess.run(command, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                  cwd=cwd, env=env).returncode
        except OSError as error:
            out.write('cannot start: %s\n' % error)
            return None


def tail(path, count=30):
    try:
        with open(path, errors='replace') as handle:
            return handle.read().splitlines()[-count:]
    except OSError:
        return []


def find_bin(directory, names):
    """Returns the directory under the build that holds every named binary, or None."""
    for sub in ('bin', os.path.join('release', 'bin'), os.path.join('Release', 'bin')):
        path = os.path.join(directory, sub)
        if all(runner.find_exe(path, name) for name in names):
            return path
    for folder, _, _ in os.walk(directory):
        if all(runner.find_exe(folder, name) for name in names):
            return folder
    return None


def configure_command(args, kind, directory):
    command = [find_cmake(), '-S', ROOT, '-B', directory, '-DCMAKE_BUILD_TYPE=Release',
               '-DAREG_LOGGING=%s' % BUILD_LOGGING[kind], '-DAREG_EXAMPLES=ON', '-DAREG_TESTS=OFF']
    generator = cmake_generator(args.cmake_arg)
    if IS_WIN and (generator is None or generator.startswith('Visual Studio')):
        command.append('-DCMAKE_CONFIGURATION_TYPES=Release')
    if IS_LINUX and not cmake_option(args.cmake_arg, 'CMAKE_CXX_COMPILER') and shutil.which('g++') \
            and shutil.which('gcc'):
        command += ['-DCMAKE_CXX_COMPILER=g++', '-DCMAKE_C_COMPILER=gcc']
    return command + list(args.cmake_arg)


def build(args, kind, log_dir, journal):
    """Configures and builds one build. Returns the directory of its binaries, or None."""
    directory = os.path.join(args.work, 'build-' + kind)
    targets = BUILD_TARGETS[kind]
    steps = [('configure', configure_command(args, kind, directory)),
             ('build', [find_cmake(), '--build', directory, '--config', 'Release', '--parallel', str(args.jobs),
                        '--target'] + targets)]
    for step, command in steps:
        log = os.path.join(log_dir, '%s-%s.log' % (kind, step))
        journal.note('%s %s, AREG_LOGGING=%s: log in %s' % (step, kind, BUILD_LOGGING[kind], log))
        started = time.time()
        code = run_logged(command, log, cwd=ROOT)
        if code != 0:
            journal.note('%s %s failed with exit code %s after %.0f s, the end of its log:'
                         % (step, kind, code, time.time() - started))
            for line in tail(log):
                print('    ' + line)
            return None
        journal.note('%s %s done in %.0f s' % (step, kind, time.time() - started))
    found = find_bin(directory, targets)
    if not found:
        journal.note('build %s: the binaries %s are not under %s' % (kind, ', '.join(targets), directory))
    return found


def build_info(args, kinds, directory):
    lines = ['# Build', '']
    git = shutil.which('git')
    if git:
        sha = capture([git, '-C', ROOT, 'rev-parse', 'HEAD'])[1].strip()
        branch = capture([git, '-C', ROOT, 'rev-parse', '--abbrev-ref', 'HEAD'])[1].strip()
        changes = [line for line in capture([git, '-C', ROOT, 'status', '--porcelain'])[1].splitlines() if line]
        lines += ['- Source: `%s`, branch `%s`' % (sha, branch),
                  '- Local changes: %s' % ('none' if not changes else '%d files' % len(changes))]
        lines += ['  - `%s`' % line.strip() for line in changes[:50]]
    else:
        lines.append('- Source: unknown, git is not installed')
    lines.append('- Extra CMake arguments: %s' % (' '.join(args.cmake_arg) or 'none'))
    for kind in kinds:
        folder = os.path.join(args.work, 'build-' + kind)
        compiler = ''
        for path in sorted(glob_cmake_compiler(folder)):
            with open(path, errors='replace') as handle:
                text = handle.read()
            ident = re.search(r'set\(CMAKE_CXX_COMPILER_ID "([^"]*)"\)', text)
            version = re.search(r'set\(CMAKE_CXX_COMPILER_VERSION "([^"]*)"\)', text)
            compiler = '%s %s' % (ident.group(1) if ident else '?', version.group(1) if version else '?')
        lines += ['', '## build-%s' % kind, '', '| Setting | Value |', '|---|---|']
        for name in ('CMAKE_GENERATOR', 'CMAKE_BUILD_TYPE', 'CMAKE_CONFIGURATION_TYPES', 'CMAKE_CXX_COMPILER',
                     'AREG_LOGGING', 'AREG_LIB_TYPE'):
            value = sdk_build.cache_value(folder, name)
            if value:
                lines.append('| %s | `%s` |' % (name, value))
        lines.append('| Compiler | %s |' % (compiler or '?'))
    cmake = find_cmake()
    if cmake:
        lines += ['', '- CMake: %s' % capture([cmake, '--version'])[1].splitlines()[0]]
    with open(os.path.join(directory, 'build-info.md'), 'w') as out:
        out.write('\n'.join(lines) + '\n')


def glob_cmake_compiler(folder):
    base = os.path.join(folder, 'CMakeFiles')
    if not os.path.isdir(base):
        return []
    return [os.path.join(base, name, 'CMakeCXXCompiler.cmake') for name in os.listdir(base)
            if os.path.isfile(os.path.join(base, name, 'CMakeCXXCompiler.cmake'))]


# ---------------------------------------------------------------------------
# Scenarios.
# ---------------------------------------------------------------------------

def scenario(name):
    return next(entry for entry in SCENARIOS if entry[0] == name)


def runner_args(name, mode):
    entry = scenario(name)
    return list(entry[2] if mode == 'full' else entry[3])


def show_plan(names, mode, cooldown):
    """Prints the plan of every scenario and returns the minutes they take."""
    total = 0.0
    print('Plan, %s run:' % mode)
    for name in names:
        _, out = capture([sys.executable, RUNNER_PATH] + runner_args(name, mode) + ['--plan', '--bin', ROOT])
        first = out.strip().splitlines()[:2]
        print('  %-8s %s' % (name, first[0] if first else '?'))
        for line in first[1:]:
            if not line.startswith('    '):
                print('           %s' % line.strip())
        match = re.search(r'(?:about|at most) (\d+) (s|min)\b', out)
        if match:
            total += float(match.group(1)) / (60.0 if match.group(2) == 's' else 1.0)
    total += len(names) * cooldown / 60.0
    print('  Measuring takes about %.0f min with the cool-downs, the builds come on top.' % total)
    print('  A rate series ends at its first confirmed step, so it is often shorter.\n')
    return total


def settle(seconds, journal):
    """Waits the cool-down, then until the processor is idle. Returns the last busy percent, or None."""
    if seconds:
        journal.note('cool-down %d s' % seconds)
        time.sleep(seconds)
    deadline = time.time() + QUIET_WAIT_S
    while True:
        busy = cpu_busy(QUIET_SAMPLE_S)
        if busy is None or busy <= QUIET_CPU_PCT:
            return busy
        if time.time() >= deadline:
            journal.note('the processor is still %.0f%% busy after %d s, measuring anyway' % (busy, QUIET_WAIT_S))
            return busy
        journal.note('the processor is %.0f%% busy, waiting for it to settle' % busy)
        time.sleep(20)


def first_step_confirmed(out_dir):
    """True when a rate series kept up at its first, highest asked rate."""
    rows = runner.read_rows(os.path.join(out_dir, 'summary.csv'))
    return any(row.get('step') == '1' and row.get('test') == 'confirm' for row in rows)


def run_scenario(args, name, mode, bin_dir, out_dir, extra=()):
    command = [sys.executable, RUNNER_PATH] + runner_args(name, mode) + list(extra) + \
              ['--bin', bin_dir, '--out', out_dir, '--tuning', args.tuning]
    process = subprocess.Popen(command, cwd=bin_dir)
    try:
        return process.wait()
    except KeyboardInterrupt:
        try:
            process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        raise


RESULT_TEXT = {
    0: 'done',
    runner.EXIT_BAD_ARGS: 'refused, see the run log',
    runner.EXIT_STEP_FAILED: 'a step failed, see its summary',
    runner.EXIT_ON_BATTERY: 'on battery: discard and measure again',
}


MICRO = '\u00b5s'
LATENCY_KEY_MODES = ('bc0', 'pp0', 'bc1024', 'pp1024', 'bc65536', 'pp65536')
FIGURES_NOTE = ('30 and 31: median of the runs; 23: sustained, peak and ceiling by '
                'docs/wiki/08g-benchmark-measurement-rules.md; 35: mean of the rounds.')


def _value(value, digits):
    return runner.fmt(value, digits) or '-'


def _mean(rows, column):
    values = [runner.number(row, column) for row in rows]
    values = [value for value in values if value == value]
    return sum(values) / len(values) if values else float('nan')


def key_figures(directory, outcomes):
    """Returns the headline numbers of every scenario that wrote results, as (scenario, figure, value)."""
    figures = []
    for label, _, _, _ in outcomes:
        folder = os.path.join(directory, label)
        name = label.split('-start')[0]
        rows = runner.read_rows(os.path.join(folder, 'summary.csv'))
        if name == '30':
            for row in rows:
                if row.get('mode') in LATENCY_KEY_MODES:
                    figures.append((label, '%s %s' % ('OWT' if row['mode'].startswith('bc') else 'RTT', row['mode']),
                                    'P50 %s %s, P99 %s %s' % (row.get('p50_us') or '-', MICRO,
                                                              row.get('p99_us') or '-', MICRO)))
        elif name == '31':
            for row in rows:
                if row.get('mode') in ('bc0', 'pp0'):
                    figures.append((label, '%s thread %s' % (row.get('topology', '?'), row['mode']),
                                    'P50 %s %s, P99 %s %s' % (row.get('p50_us') or '-', MICRO,
                                                              row.get('p99_us') or '-', MICRO)))
        elif name in RATE_SERIES:
            series = runner.SERIES[RATE_SERIES[name]]
            values = runner._rate_values(runner.read_rows(os.path.join(folder, series['tag'] + '.csv')),
                                         series['column'])
            if any(value == value for value in values.values()):
                figures.append((label, 'sustained / peak / ceiling', '%s / %s / %s %s' % (
                    _value(values['sustained'] / series['scale'], 3), _value(values['peak'] / series['scale'], 3),
                    _value(values['ceiling'] / series['scale'], 3), series['unit'])))
        elif name.startswith('35'):
            groups = {}
            for row in rows:
                groups.setdefault(row.get('sources', '?'), []).append(row)
            for sources, group in groups.items():
                expected = sum(runner.number(row, 'expected') for row in group)
                received = sum(runner.number(row, 'received') for row in group)
                figures.append((label, '%s source%s, %s msg/s' % (sources, '' if sources == '1' else 's',
                                                                   _value(_mean(group, 'arrived_msg_s'), 0)),
                                'trip P50 %s %s, P99 %s %s, call P50 %s ns, received %s%%' % (
                                    _value(_mean(group, 'trip_p50_us'), 0), MICRO,
                                    _value(_mean(group, 'trip_p99_us'), 0), MICRO,
                                    _value(_mean(group, 'call_p50_ns'), 0),
                                    _value(100.0 * received / expected if expected else float('nan'), 1))))
    return figures


def say(text):
    """Prints text, replacing what the console cannot show."""
    encoding = getattr(sys.stdout, 'encoding', None) or 'ascii'
    print(text.encode(encoding, 'replace').decode(encoding), flush=True)


def show_end(figures, index, archive):
    if figures:
        say('\nKey figures (%s)' % FIGURES_NOTE)
        width = max(len(figure) for _, figure, _ in figures)
        for scenario_name, figure, value in figures:
            say('  %-12s %-*s  %s' % (scenario_name, width, figure, value))
    line = '=' * 78
    say('\n%s\n  Report: %s\n  ZIP:    %s\n%s' % (line, index, archive, line))


def write_index(directory, args, mode, info, checks, outcomes, notes, figures, started, interrupted):
    ended = datetime.datetime.now()
    lines = ['# areg-sdk benchmarks on %s' % info['platform'], '',
             '- Started: %s, ended: %s, took %.0f min' % (started.strftime('%Y-%m-%d %H:%M'),
                                                          ended.strftime('%H:%M'),
                                                          (ended - started).total_seconds() / 60.0),
             '- Run: %s%s' % (mode, ', not for publishing' if mode == 'short' else ''),
             '- Machine: %s, %s, %s' % (info['cpu'], info['ram'], info['os']),
             '- Hardware: [hardware.md](hardware.md), build: [build/build-info.md](build/build-info.md), '
             'run log: [run.log](run.log)']
    if args.force:
        lines.append('- Measured with --force: a measurement rule did not hold, see the check below')
    if interrupted:
        lines.append('- Interrupted before the end')
    lines += ['', '| Scenario | Result | Took | CPU busy at start | Summary |', '|---|---|---|---|---|']
    for name, code, seconds, busy in outcomes:
        summary = name + '/summary.md'
        lines.append('| %s | %s | %s | %s | %s |'
                     % (name, RESULT_TEXT.get(code, 'interrupted' if code is None else 'exit code %s' % code),
                        runner.plan_time(seconds), '?' if busy is None else '%.0f%%' % busy,
                        '[%s](%s)' % (summary, summary)
                        if os.path.isfile(os.path.join(directory, name, 'summary.md')) else 'none'))
    if notes:
        lines += [''] + ['- %s' % text for text in notes]
    if figures:
        lines += ['', '## Key figures', '', FIGURES_NOTE, '', '| Scenario | Figure | Value |', '|---|---|---|']
        lines += ['| %s | %s | %s |' % figure for figure in figures]
    lines += ['', '## Check', '', checks.markdown()]
    with open(os.path.join(directory, 'index.md'), 'w', encoding='utf-8') as out:
        out.write('\n'.join(lines) + '\n')


def pack(directory):
    """Writes <directory>.zip with every file of the directory except databases. Returns its path."""
    path = directory + '.zip'
    parent = os.path.dirname(directory)
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for folder, _, files in os.walk(directory):
            for name in sorted(files):
                if '.sqlog' in name:
                    continue
                full = os.path.join(folder, name)
                archive.write(full, os.path.relpath(full, parent))
    return path


# ---------------------------------------------------------------------------
# Command line.
# ---------------------------------------------------------------------------

def parse_args():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0].strip(),
                                     epilog='\n\n'.join(__doc__.split('\n\n')[1:]),
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    length = parser.add_mutually_exclusive_group()
    length.add_argument('--full', action='store_true', help='the series of the published figures (default)')
    length.add_argument('--short', action='store_true', help='a little of each scenario, to prove the setup')
    parser.add_argument('--check', action='store_true', help='check the machine and print the hardware, run nothing')
    parser.add_argument('--scenarios', default=','.join(SCENARIO_NAMES),
                        help='comma separated: %s, or 23 and 35 for both of theirs (default: all)'
                             % ', '.join(SCENARIO_NAMES))
    parser.add_argument('--work', help='directory of the builds and the results (default: product/bench, '
                                       'product/bench.noindex on macOS)')
    parser.add_argument('--no-build', action='store_true', help='use the builds already in the work directory')
    parser.add_argument('--jobs', type=int, default=os.cpu_count() or 4, help='parallel build jobs')
    parser.add_argument('--cmake-arg', action='append', default=[],
                        help='one more argument for both configure steps, written with =, for example '
                             '--cmake-arg=-GNinja; repeatable')
    parser.add_argument('--tuning', default='none', help='operating system tuning, written into the raw data files')
    parser.add_argument('--force', action='store_true', help='measure even when a measurement rule does not hold')
    parser.add_argument('--yes', action='store_true', help='start without asking')
    args = parser.parse_args()
    args.work = os.path.abspath(args.work or os.path.join(ROOT, 'product', 'bench.noindex' if IS_MAC else 'bench'))
    return args


def resolve(text):
    names = []
    for part in [part.strip() for part in text.split(',') if part.strip()]:
        for name in GROUPS.get(part, [part]):
            if name not in SCENARIO_NAMES:
                raise ValueError('unknown scenario %s; known: %s, 23, 35' % (name, ', '.join(SCENARIO_NAMES)))
            if name not in names:
                names.append(name)
    return [name for name in SCENARIO_NAMES if name in names]


def main():
    args = parse_args()
    try:
        names = resolve(args.scenarios)
    except ValueError as error:
        print('error: %s' % error, file=sys.stderr)
        return EXIT_CHECK
    if not names:
        print('error: no scenario selected', file=sys.stderr)
        return EXIT_CHECK
    mode = 'short' if args.short else 'full'

    checks = Checks(strict=(mode == 'full' and not args.force))
    if not args.no_build:
        check_tools(checks, args)
    check_machine(checks, args, names)
    checks.show()
    info = hardware()
    print('Machine: | **%s** | %s | %s | %s |\n' % (info['platform'], info['cpu'], info['ram'], info['os']))
    if args.check:
        return EXIT_CHECK if checks.failed() else EXIT_OK
    if checks.failed():
        print('Fix the [FAIL] items above, then start again.')
        return EXIT_CHECK

    cooldown = COOLDOWN_S[mode]
    show_plan(names, mode, cooldown)
    print('Before the start:')
    print('  - Keep the machine on AC power until the end; a series measured on battery is discarded.')
    print('  - Close browsers, IDEs, virtual machines, video calls and other benchmarks; do not use the machine.')
    print('  - Keep this terminal window visible; do not minimize it.')
    if IS_MAC:
        print('  - If macOS asks whether mtrouter or logcollector may accept incoming connections, click Allow.')
    if IS_LINUX:
        print('  - Measure from a bare TTY, not from a terminal of a desktop session.')
    print('')
    if not args.yes:
        if not sys.stdin.isatty():
            print('error: no terminal to ask; pass --yes to start', file=sys.stderr)
            return EXIT_CHECK
        try:
            answer = input('Start? [y/N] ')
        except EOFError:
            answer = ''
        if answer.strip().lower() not in ('y', 'yes'):
            print('not started')
            return EXIT_CHECK

    started = datetime.datetime.now()
    results = os.path.join(args.work, 'areg-bench-%s-%s-%s' % (runner.OS_TAG, info['slug'],
                                                               started.strftime('%Y%m%d_%H%M%S')))
    build_dir = os.path.join(results, 'build')
    os.makedirs(build_dir, exist_ok=True)
    journal = Journal(os.path.join(results, 'run.log'))
    journal.note('%s run of %s into %s' % (mode, ', '.join(names), results))
    write_hardware(info, results)

    kinds = [kind for kind in BUILD_LOGGING if any(scenario(name)[1] == kind for name in names)]
    outcomes, notes, code, interrupted = [], [], EXIT_OK, False
    try:
        with KeepAwake(journal):
            bins = {}
            for kind in kinds:
                if args.no_build:
                    bins[kind] = find_bin(os.path.join(args.work, 'build-' + kind), BUILD_TARGETS[kind])
                    if not bins[kind]:
                        journal.note('no build-%s with %s under %s; start without --no-build'
                                     % (kind, ', '.join(BUILD_TARGETS[kind]), args.work))
                else:
                    bins[kind] = build(args, kind, build_dir, journal)
                if not bins[kind]:
                    code = EXIT_BUILD
                    break
            for index, name in enumerate(names if code == EXIT_OK else []):
                attempts, start, raised = [(name, [])], None, 0
                while attempts and code != EXIT_BATTERY:
                    label, extra = attempts.pop(0)
                    busy = settle(cooldown, journal)
                    journal.note('scenario %s (%d of %d)%s' % (label, index + 1, len(names), '' if busy is None
                                                                else ', processor %.0f%% busy' % busy))
                    begin = time.time()
                    out_dir = os.path.join(results, label)
                    result = run_scenario(args, name, mode, bins[scenario(name)[1]], out_dir, extra)
                    outcomes.append((label, result, time.time() - begin, busy))
                    journal.note('scenario %s: %s' % (label, RESULT_TEXT.get(result, 'exit code %s' % result)))
                    if result == runner.EXIT_ON_BATTERY:
                        code = EXIT_BATTERY
                        journal.note('the machine went on battery, the remaining scenarios are not run')
                    elif result != 0:
                        code = EXIT_SCENARIO
                    elif mode == 'full' and name in RATE_SERIES and first_step_confirmed(out_dir):
                        if raised < RATE_RETRIES:
                            raised += 1
                            start = (start or runner.RATE_START[runner.OS_TAG][RATE_SERIES[name]]) * RATE_RAISE
                            attempts.append(('%s-start%g' % (name, start), ['--start', '%g' % start]))
                            journal.note('%s kept up at its first, highest rate: measuring again from %g'
                                         % (label, start))
                        else:
                            notes.append('%s kept up at its first, highest rate: the machine may do more.' % label)
                if code == EXIT_BATTERY:
                    break
    except KeyboardInterrupt:
        interrupted = True
        code = EXIT_SCENARIO if code == EXIT_OK else code
        journal.note('interrupted, packing what was measured')

    build_info(args, kinds, build_dir)
    figures = key_figures(results, outcomes)
    write_index(results, args, mode, info, checks, outcomes, notes, figures, started, interrupted)
    archive = pack(results)
    journal.note('results: %s' % os.path.join(results, 'index.md'))
    journal.note('archive: %s' % archive)
    journal.close()
    show_end(figures, os.path.join(results, 'index.md'), archive)
    return code


if __name__ == '__main__':
    sys.exit(main())
