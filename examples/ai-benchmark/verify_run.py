#!/usr/bin/env python3
# ===========================================================================
# Hidden acceptance probes for one benchmark run.
#
# Runs the project an agent built, after the agent has finished, against the
# requirements every task prompt states. Each probe is generated from the
# project's own scenarios.json and assumes no framework. The note "checked" reads
# the step bodies of the sources and is not scored. The snapshot the agent reads
# does not contain this file.
#
#   python3 examples/ai-benchmark/verify_run.py <run directory>
#   python3 examples/ai-benchmark/verify_run.py <run directory> --sanitize
#
# Exit code: 0 every scored probe passed, 1 a probe failed, 2 nothing to probe.
# ===========================================================================

import argparse
import copy
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..', '..', 'tools', 'agent')))
import run_scenarios  # noqa: E402

START_DELAY = 3.0
# The deadline the task asks the application to respect.
WAIT_LIMIT = 20.0
# What a probe measures is the whole process: start, areg initialisation and
# teardown all land inside it and none of them is waiting. Both the verdict and
# the kill threshold allow this much on top, so an application that gives up at
# the limit is not refused for the seconds it did not spend waiting.
WAIT_MARGIN = 10.0
LOSS_POINTS = (0.25, 0.5, 0.75)
# Seconds from the kill to the lead seeing the loss: the runner polls every 50 ms,
# and the router then reports the closed connection. A lead that exits 0 inside
# this window may have finished before the loss reached it.
LOSS_LATENCY = 0.25
# Seconds a process that gave up after a loss may take to end: areg's teardown and the
# runner's poll. Unlike WAIT_MARGIN, no start-up falls inside a loss.
LOSS_TEARDOWN = 3.0
# Lines of the lead's own output a failed loss point keeps as its evidence.
LOSS_TAIL_LINES = 8
# Seconds the frozen-peer point gives the peer to register before it is frozen.
FROZEN_SETTLE = 3.0
# Seconds from the start of the rest to the kill of the frozen peer.
FROZEN_KILL = 1.5
# Seconds the silent-peer probe allows for the programs to start and reach the freeze.
SILENT_START = 7.0
# Seconds run_scenarios waits between two processes it starts.
RUN_DELAY = 0.5
CPU_LIMIT = run_scenarios.CPU_LIMIT
# The least time, in seconds, a normal run of a task with stated timing can take: half
# of what its own waits add up to, so only a run that skips the timed work falls below.
# Keyed by the prompt's file name; kept here and not in the prompt, so it cannot be met
# by a sleep.
MIN_SECONDS = {
    'prompt-washer.md':        6.3,    # 12.6 s: every fill, stage, spin and failed attempt
    'prompt-elevator.md':      4.2,    # 8.4 s: the floors travelled and four door sequences
    'prompt-tempalarm.md':     2.2,    # 4.4 s: 22 readings of 200 ms up to the clear
    'prompt-sensorgateway.md': 1.25,   # 2.5 s: 20 sets of 100 ms and 500 ms of silence
    'prompt-greenhouse.md':    0.7,    # 1.4 s: five and then two degrees of 200 ms
    'prompt-orderdesk.md':     0.45,   # 0.9 s: three charges of 300 ms in sequence
    'prompt-chargepoint.md':   1.95,   # 3.9 s: bay 2's 30 kWh session, then bay 3's 2 kWh
    'prompt-camera.md':        0.75,   # 1.5 s: 20 frames of 50 ms, 300 ms away, 20 more
}
# The tasks whose server waits for its client in the middle of the scenario: the client's
# lines between which it does. Elsewhere a server with a silent client waits for nothing.
SERVER_WAITS = {
    'prompt-atm.md':     ('step 1:', 'step 7:'),    # a card is in, until the session ends
    'prompt-atm-fsm.md': ('step 1:', 'step 7:'),
}
SANITIZE_FLAGS = '-fsanitize=address,undefined -fno-omit-frame-pointer'
SANITIZER_MARKS = ('ERROR: AddressSanitizer', 'runtime error:')

# Probes reported with their evidence and left out of the score.
NOTES = ('checked',)

REQUIREMENTS = {
    'repeat':      'the scenario exits 0, every time it is run',
    'start-order': 'the client must survive the server being started after it',
    'no-peer':     'neither program waits more than 20 seconds for something that '
                   'never arrives',
    'peer-loss':   'if one side goes away mid-scenario, the other exits non-zero',
    'silent-peer': 'neither program waits more than 20 seconds for a peer that stays '
                   'connected and goes silent',
    'cpu':         'no busy-waiting',
    'programs':    'as many separate programs as the task asks for, all in the normal run',
    'lines':       'every line the task says its programs print, in the normal run',
    'checked':     'a printed task line states only values its steps compared',
    'timing':      'the timed work the task states takes its time in the normal run',
    'sanitize':    'no memory or undefined-behaviour defect (not a checklist item)',
}


# How a task names its programs, and how an agent reports its checklist.
PROGRAMS_RE = re.compile(r'\b(two|three|four|five)\s+separate\s+programs\b', re.IGNORECASE)
PROGRAM_COUNT = {'two': 2, 'three': 3, 'four': 4, 'five': 5}
CLAIM_RE = re.compile(r'\|\s*\**acceptance\b[^|\n]*\|([^|\n]*)', re.IGNORECASE)
COUNT_RE = re.compile(r'(\d+)(?:\s+of\s+(?:the\s+)?|\s*/\s*)(\d+)')
# The lines a task says its programs print: a fenced block with the info string "lines".
LINES_RE = re.compile(r'^```lines[ \t]*\n(.*?)^```', re.MULTILINE | re.DOTALL)
PLACEHOLDER_RE = re.compile(r'<[^<>]+>')


def task_file(run_dir):
    """The path of the task prompt the run was given, from meta.txt, or ''."""
    try:
        with open(os.path.join(run_dir, 'meta.txt'), encoding='utf-8') as handle:
            for line in handle:
                key, _, value = line.partition(' ')
                if key == 'task':
                    return value.strip()
    except OSError:
        pass
    return ''


def of_task(table, run_dir):
    """The entry of the run's task in table: by the prompt's file name, else by the
    benchmark prompt with the same text, as a staged task.md is a copy of one."""
    path = task_file(run_dir)
    if os.path.basename(path) in table:
        return table[os.path.basename(path)]
    text = task_text(run_dir)
    for name, entry in table.items():
        try:
            with open(os.path.join(HERE, name), encoding='utf-8') as prompt:
                if text and prompt.read() == text:
                    return entry
        except OSError:
            pass
    return None


def task_text(run_dir):
    """The task prompt the run was given, or '' when it cannot be read."""
    path = task_file(run_dir)
    try:
        with open(path, encoding='utf-8') as task:
            return task.read()
    except OSError:
        return ''


def probe_programs(scenario, run_dir):
    """The normal scenario runs as many distinct programs as the task asks for."""
    found = PROGRAMS_RE.search(task_text(run_dir))
    if found is None:
        return result('programs', None, 'the task names no number of separate programs')
    need = PROGRAM_COUNT[found.group(1).lower()]
    have = sorted(set(proc.get('binary') for proc in scenario.get('procs') or []))
    return result('programs', len(have) >= need,
                  '{} asked, {} in the normal run: {}'.format(need, len(have), ', '.join(have)))


def task_lines(text):
    """Every line of the task's "lines" blocks, in order."""
    return [line.strip() for block in LINES_RE.findall(text)
            for line in block.splitlines() if line.strip()]


def line_pattern(line):
    """A printed line ending with this text, any case and spacing; <name> is any value."""
    parts = []
    for index, piece in enumerate(PLACEHOLDER_RE.split(line)):
        if index:
            parts.append('.+?')
        parts += [r'\s+' if token.isspace() else re.escape(token)
                  for token in re.split(r'(\s+)', piece) if token]
    return re.compile(r'(?<![0-9a-z])' + ''.join(parts) + r'\s*$', re.IGNORECASE)


def judge_lines(wanted, outputs):
    """Every wanted line is printed by some process of the normal run."""
    if not wanted:
        return result('lines', None, 'the task names no printed lines')
    printed = [line for text in outputs.values() for line in text.splitlines()]
    missing = [want for want in wanted
               if not any(line_pattern(want).search(line) for line in printed)]
    evidence = '{} of {} printed'.format(len(wanted) - len(missing), len(wanted))
    if missing:
        evidence += '; missing: ' + '; '.join('"{}"'.format(want) for want in missing)
    return result('lines', not missing, evidence)


# A section of the bodies text, its C++ strings and comments, and a number in text or code.
SECTION_RE = re.compile(r'^== (\S+)[ \t]*$', re.MULTILINE)
STRING_RE = re.compile(r'"((?:[^"\\\n]|\\.)*)"')
# A body of the project as its source file holds it.
SOURCE_BODY_RE = re.compile(r'^[ \t]*//[ \t]*body\(you\)[ \t]+(?:[\w.]+:)?(\w+)[ \t]*\n(.*?)'
                            r'^[ \t]*//[ \t]*end\(you\)', re.MULTILINE | re.DOTALL)
COMMENT_RE = re.compile(r'//[^\n]*|/\*.*?\*/', re.DOTALL)
CODE_NUMBER_RE = re.compile(r'(?<![\w.])(\d+(?:\.\d+)?)[uUlLfF]*(?![\w.])')
# A number written as an operand of a comparison, on either side of it.
OPERAND_RE = re.compile(r'(?<![<>=!-])(?:==|!=|<=|>=|<|>)(?![<>=])'
                        r'\s*\(?\s*(\d+(?:\.\d+)?)[uUlLfF]*(?![\w.])'
                        r'|(?<![\w.])(\d+(?:\.\d+)?)[uUlLfF]*\s*\)?\s*'
                        r'(?<![<>=!-])(?:==|!=|<=|>=|<|>)(?![<>=])')
TEXT_NUMBER_RE = re.compile(r'(?:([A-Za-z_]+)\s+)?(?<![\w.])(\d+(?:\.\d+)?)(?![\w.])')
SECONDS_RE = re.compile(r'\s*seconds?\b', re.IGNORECASE)
STEP_PREFIX_RE = re.compile(r'\bstep\s+\d+\s*:', re.IGNORECASE)
# A statement that prints, and a string a statement compares against.
OUTPUT_RE = re.compile(r'\bcout\b|\bprintf\s*\(|\bputs\s*\(|\b(?:GLOBAL|LOG)_[A-Z]+\s*\(')
COMPARED_STRING_RE = re.compile(
    r'(?:==|!=)\s*(?:[\w:]+\s*[({]\s*)?"((?:[^"\\\n]|\\.)*)"'
    r'|"((?:[^"\\\n]|\\.)*)"\s*[)}]?\s*(?:==|!=)'
    r'|\b(?:find\w*|compare|starts_with|ends_with|contains)\s*\(\s*"((?:[^"\\\n]|\\.)*)"')
# A function the bodies define that returns bool: a string passed to it is compared.
BOOL_HELPER_RE = re.compile(r'\bbool\s+(\w+)\s*\(')


def body_sections(text):
    """{section name: body} of a bodies text, file prefix kept; a later one wins."""
    sections = {}
    marks = list(SECTION_RE.finditer(text))
    for index, mark in enumerate(marks):
        end = marks[index + 1].start() if index + 1 < len(marks) else len(text)
        sections[mark.group(1)] = text[mark.end():end]
    return sections


def step_order(design):
    """[(step name, its until and args values and its role)] of every interface's steps."""
    return [(step.get('name', ''),
             [str(value) for key in ('until', 'args') for value in (step.get(key) or {}).values()]
             + ([str(step['role'])] if step.get('role') else []))
            for spec in design.get('interfaces') or [] for step in spec.get('steps') or []]


def number(text):
    """A number as one spelling: 12, 12.0 and 12.00 are the same."""
    return text.rstrip('0').rstrip('.') if '.' in text else text


def stated_values(body, wanted):
    """[(word, number)] a body prints as fixed text inside a task line, without step N:."""
    pieces = [piece.lower() for line in wanted for piece in PLACEHOLDER_RE.split(line)]
    body = COMMENT_RE.sub('', body)
    masked = STRING_RE.sub(lambda found: '"' + 'x' * len(found.group(1)) + '"', body)
    stated = []
    for found in STRING_RE.finditer(body):
        start = masked.rfind(';', 0, found.start()) + 1
        end = masked.find(';', found.end())
        if not OUTPUT_RE.search(masked[start:end if end >= 0 else len(masked)]):
            continue
        text = re.sub(r'\\[nrt]', ' ', found.group(1).replace('\\"', '"')).strip()
        if len(text) < 6 or not any(text.lower() in piece for piece in pieces):
            continue
        text = STEP_PREFIX_RE.sub('', text)
        for found_number in TEXT_NUMBER_RE.finditer(text):
            word, value = found_number.group(1) or '', number(found_number.group(2))
            seconds = SECONDS_RE.match(text, found_number.end()) and value.isdigit()
            stated.append((word, value) + ((str(int(value) * 1000),) if seconds else ()))
    return stated


def helper_strings(body, helpers):
    """The strings passed, in any position, to a call of one of these functions."""
    if not helpers:
        return []
    masked = STRING_RE.sub(lambda found: '"' + 'x' * len(found.group(1)) + '"', body)
    texts = []
    for found in re.finditer(r'\b(?:{})\s*\('.format('|'.join(map(re.escape, helpers))),
                             masked):
        depth, end = 1, found.end()
        while end < len(masked) and depth:
            depth += {'(': 1, ')': -1}.get(masked[end], 0)
            end += 1
        texts += STRING_RE.findall(body[found.end():end])
    return texts


def compared_values(bodies, untils, helpers=()):
    """Every number these bodies' code or compared strings hold, and every step value;
    helpers are the bool functions the bodies define, whose string arguments are compared."""
    found = []
    for body in bodies:
        body = COMMENT_RE.sub('', body)
        code = STRING_RE.sub('""', body)
        found += [number(value) for value in CODE_NUMBER_RE.findall(code)]
        for groups in COMPARED_STRING_RE.findall(body):
            found += [number(value) for text in groups
                      for _, value in TEXT_NUMBER_RE.findall(text)]
        found += [number(value) for text in helper_strings(body, helpers)
                  for _, value in TEXT_NUMBER_RE.findall(text)]
    return found + [number(value) for text in untils
                    for value in re.findall(r'\d+(?:\.\d+)?', text)]


def operand_values(bodies):
    """Every number these bodies compare as an operand."""
    found = []
    for body in bodies:
        code = STRING_RE.sub('""', COMMENT_RE.sub('', body))
        found += [number(left or right) for left, right in OPERAND_RE.findall(code)]
    return found


def read_text(path):
    """The text of a file, or None when it cannot be read."""
    try:
        with open(path, encoding='utf-8') as handle:
            return handle.read()
    except OSError:
        return None


def source_bodies(root='src'):
    """The bodies the sources under root hold, as one bodies text, or None without any. A
    name that several files use carries its file as a prefix."""
    found = []
    for folder, _, names in sorted(os.walk(root)):
        for name in sorted(names):
            if name.endswith(('.cpp', '.hpp')):
                found += [(name, slot, body) for slot, body in
                          SOURCE_BODY_RE.findall(read_text(os.path.join(folder, name)) or '')]
    slots = [slot for _, slot, _ in found]
    return ''.join('== {}{}\n{}'.format(name + ':' if slots.count(slot) > 1 else '', slot, body)
                   for name, slot, body in found) or None


def read_json(path):
    """A JSON file's object, or {} when it cannot be read."""
    try:
        with open(path, encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def driver_files(design, root='src'):
    """The file names of the program whose consumer runs the steps, or an empty set."""
    wanted = set('{}Consumer.cpp'.format(spec.get('name', ''))
                 for spec in design.get('interfaces') or [] if spec.get('steps'))
    for _, _, names in os.walk(root):
        if wanted & set(names):
            return set(names)
    return set()


def judge_checked(wanted, bodies_text, design, files=()):
    """Each fixed value a printed task line states is sent or compared by the steps it ends.

    files are the names of the files of the program that runs the steps: a number its
    sections compare as an operand counts as well.
    """
    if not wanted:
        return result('checked', None, 'the task names no printed lines')
    if bodies_text is None:
        return result('checked', None, 'no step bodies in the sources')
    sections = body_sections(bodies_text)
    helpers = sorted(set(BOOL_HELPER_RE.findall(COMMENT_RE.sub('', bodies_text))))
    order = step_order(design)
    position = {'step_' + name: index for index, (name, _) in enumerate(order)}
    short = {name: name.rpartition(':')[2] for name in sections}
    printing = sorted((name for name in sections if stated_values(sections[name], wanted)),
                      key=lambda name: position.get(short[name], -1))
    shared = [body for name, body in sections.items() if short[name] == 'consumer_state']
    program = operand_values([body for name, body in sections.items()
                              if ':' in name and name.partition(':')[0] in files])
    unchecked = []
    begin = 0
    for name in printing:
        if short[name] in position:
            span = order[begin:position[short[name]] + 1]
            begin = position[short[name]] + 1
            steps = set('step_' + step for step, _ in span)
            bodies = shared + [body for other, body in sections.items() if short[other] in steps]
            untils = [value for _, values in span for value in values]
        else:
            bodies, untils = list(sections.values()), []
        have = (compared_values(bodies, untils, helpers)
                + (program if short[name] in position else []))
        missing = []
        stated = set()
        for word, value, *millis in stated_values(sections[name], wanted):
            # One value stated twice in a line, as "20 frames, 1 to 20", is one comparison.
            if value in stated:
                continue
            stated.add(value)
            near = [value] + millis + ([str(int(value) - 1), str(int(value) + 1)]
                                       if value.isdigit() and int(value) >= 10 else [])
            match = next((one for one in near if one in have), None)
            if match is not None:
                have.remove(match)
            else:
                missing.append((word + ' ' + value).strip())
        if missing:
            unchecked.append('{} prints {} unchecked'.format(name, ', '.join(missing)))
    if not printing:
        return result('checked', True, 'no task line is printed as fixed text with a value')
    evidence = '{} of {} printing bodies compare every value they print'.format(
        len(printing) - len(unchecked), len(printing))
    if unchecked:
        evidence += '; ' + '; '.join(unchecked)
    return result('checked', not unchecked, evidence)


def judge_timing(least, lead_time):
    """The normal run took at least the least time its task's stated waits allow."""
    if least is None:
        return result('timing', None, 'the task states no timing')
    if not lead_time:
        return result('timing', None, 'no passing normal run to time')
    return result('timing', lead_time >= least,
                  'a normal run takes {:.2f}s; the timing the task states needs at least '
                  '{:.2f}s'.format(lead_time, least))


def claim_counts(cell):
    """("n of m" shown by output, "c of k" of the (code) items or None) of one report
    cell, or None when it holds no count."""
    counts = [found for found in COUNT_RE.finditer(cell)
              if not cell[found.end():].lstrip().lower().startswith('scenario')]
    if not counts:
        return None
    code = next((found for found in counts[1:]
                 if 'code' in cell[max(found.start() - 24, counts[0].end()):
                                   found.end() + 24].lower()), None)
    return ('{} of {}'.format(*counts[0].groups()),
            '{} of {}'.format(*code.groups()) if code else None)


def claimed(run_dir):
    """The last acceptance counts the agent reported, as claim_counts gives them, or
    (None, None).

    Reported beside the probes and not scored: an agent counts an item it did not
    observe as not passing, so a correct run can claim less than all.
    """
    claims = []
    for name in ('run.out', 'transcript.jsonl'):
        try:
            with open(os.path.join(run_dir, name), encoding='utf-8', errors='replace') as handle:
                claims += [found for found in map(claim_counts, CLAIM_RE.findall(
                    handle.read().replace('\\n', '\n'))) if found]
        except OSError:
            continue
    return claims[-1] if claims else (None, None)


# The folder under which a failed probe run keeps its process logs, set by main().
PROBE_LOGS = [None]


def kept_note(kept):
    """Where the logs of a failed probe run were kept, or nothing."""
    folder = os.path.join(PROBE_LOGS[0], kept) if PROBE_LOGS[0] else None
    return '; logs: ' + folder if folder and os.path.isdir(folder) else ''


def run(scenario, build_dirs, kept=None):
    """Runs one scenario. Returns (passed, detail, observed, wall, cpu).

    With kept, a failed run's process logs stay in PROBE_LOGS/<kept>, the first
    failure of that name only.
    """
    observed = {}
    spool = os.path.join(PROBE_LOGS[0], '.current') if kept and PROBE_LOGS[0] else None
    before = run_scenarios.child_cpu()
    started = time.time()
    passed, _, detail = run_scenarios.run_scenario(scenario, build_dirs, False, True,
                                                   observed, keep=spool)
    wall = time.time() - started
    cpu = None if before is None else run_scenarios.child_cpu() - before
    if spool:
        target = os.path.join(PROBE_LOGS[0], kept)
        logs = os.path.join(spool, re.sub(r'[^\w.-]', '_', scenario.get('name', 'unnamed')))
        if not passed and not os.path.exists(target) and os.path.isdir(logs):
            shutil.move(logs, target)
        shutil.rmtree(spool, ignore_errors=True)
    return passed, detail, observed, wall, cpu


def normal_scenario(document):
    """The scenario with two or more processes, no stop, and a lead that exits 0.

    The generated "smoke" is taken when it is one, else the first such scenario: a
    start-order scenario of the agent's, listed first, is not the normal run.
    """
    found = []
    for scenario in document.get('scenarios') or []:
        procs = scenario.get('procs') or []
        if len(procs) < 2 or scenario.get('stop'):
            continue
        lead = next((p for p in procs if p.get('lead')), procs[-1])
        if lead.get('exit') == 0 and not lead.get('stdin'):
            found.append(scenario)
    return next((s for s in found if s.get('name') == 'smoke'), found[0] if found else None)


def driver_binaries(design):
    """The executable suffixes of the programs that drive the scenario, from design.json.

    A "programs" block names them by its driving components; without one the
    generated application drives it from its consumer.
    """
    programs = design.get('programs') if isinstance(design, dict) else None
    if not programs:
        return ['consumer']
    return [program.get('name') for program in programs if isinstance(program, dict)
            and any(isinstance(c, dict) and c.get('drives')
                    for c in program.get('components') or [])]


def driven_lead(scenario, design):
    """The scenario with its lead on the process of the driving program.

    The probes run that process alone, start it first and take its peers away; a lead
    the agent moved to a server would make them test the server instead. Unchanged when
    no process, or more than one, is of a driving program.
    """
    names = [n for n in driver_binaries(design) if n]
    procs = scenario.get('procs') or []
    hits = [i for i, p in enumerate(procs)
            if any(p.get('binary', '') == n or p.get('binary', '').endswith('_' + n)
                   for n in names)]
    current = next((i for i, p in enumerate(procs) if p.get('lead')), len(procs) - 1)
    if len(hits) != 1 or hits[0] == current:
        return scenario
    moved = copy.deepcopy(scenario)
    for index, spec in enumerate(moved['procs']):
        spec.pop('lead', None)
        if index == hits[0]:
            spec['lead'] = True
    return moved


# The binary the run's own loss scenario takes away, set by main(); None: the first other.
LOST_BINARY = [None]


def lost_binary(document):
    """The binary the first scenario with a "stop" stops: the loss the run proves."""
    for scenario in document.get('scenarios') or []:
        stops = scenario.get('stop')
        stops = stops if isinstance(stops, list) else [stops] if stops else []
        for stop in stops:
            name = stop.get('proc') if isinstance(stop, dict) else None
            for spec in scenario.get('procs') or []:
                if name in (spec.get('name'), spec.get('binary')):
                    return spec.get('binary')
    return None


def loss_peer(procs, lead):
    """The process the loss probes take away: the one the run's loss scenario stops, when
    the normal scenario has it once and it is not the lead, else the first other process.
    """
    lost = [p for p in procs if p is not lead and LOST_BINARY[0]
            and p.get('binary') == LOST_BINARY[0]]
    return lost[0] if len(lost) == 1 else next(p for p in procs if p is not lead)


def processes(scenario, keep_checks=True):
    """A copy of the scenario's processes with unique names. Returns (procs, lead)."""
    procs = copy.deepcopy(scenario['procs'])
    lead_index = next((i for i, p in enumerate(procs) if p.get('lead')), len(procs) - 1)
    for index, spec in enumerate(procs):
        spec['name'] = 'p{}-{}'.format(index, spec['binary'])
        spec.pop('lead', None)
        if not keep_checks:
            for key in ('expect', 'reject', 'exit'):
                spec.pop(key, None)
    procs[lead_index]['lead'] = True
    return procs, procs[lead_index]


def variant(scenario, name, procs, timeout, stop=None):
    """A scenario of the given processes, with the original's router setting."""
    made = {'name': name, 'timeout': timeout, 'procs': procs}
    if scenario.get('router'):
        made['router'] = True
    if stop:
        made['stop'] = stop
    return made


def timed_out(observed):
    return 'timed out' in (observed.get('verdict') or '')


def ran(observed):
    """Whether any process of the run reached an exit code."""
    exits = observed.get('exits') or {}
    return any(code is not None for code in exits.values())


def result(key, passed, evidence):
    return {'probe': key, 'requirement': REQUIREMENTS[key], 'passed': passed,
            'evidence': evidence}


def progress(text):
    """Overwrites one status line on a terminal; prints nothing anywhere else."""
    if sys.stderr.isatty():
        sys.stderr.write('\r   {:<76}'.format(text)[:80] + ('\r' if not text else ''))
        sys.stderr.flush()


def probe_repeat(scenario, build_dirs, count):
    """The normal scenario, count times.

    Returns (result, lead times, CPU loads, the outputs of the first passing run, or
    of the first run when none passed, the lead's end on the clock of a stop).
    """
    passes, leads, loads, first, outputs, ends = 0, [], [], None, None, []
    procs = scenario['procs']
    name = run_scenarios.proc_name(next((p for p in procs if p.get('lead')), procs[-1]))
    for index in range(count):
        progress('repeat: run {} of {}{}'.format(
            index + 1, count, ', {:.0f}s each'.format(leads[-1]) if leads else ''))
        passed, detail, observed, wall, cpu = run(scenario, build_dirs, 'repeat')
        if outputs is None or (passed and not passes):
            outputs = observed.get('outputs') or {}
        if not passed:
            first = first or detail
            continue
        passes += 1
        if observed.get('elapsed') is not None:
            leads.append(observed['elapsed'])
        if (observed.get('ended_at') or {}).get(name) is not None:
            ends.append(observed['ended_at'][name])
        if cpu is not None and wall > 0:
            steady = observed.get('steady_load')
            loads.append(cpu / wall if steady is None else min(cpu / wall, steady))
    evidence = '{} of {} passed'.format(passes, count)
    if first:
        evidence += '; first failure: ' + first + kept_note('repeat')
    return result('repeat', passes == count, evidence), leads, loads, outputs or {}, ends


def start_order_procs(scenario):
    """The processes of the start-order probe: the lead first, the rest START_DELAY later,
    judged by the lead's lines and every exit code."""
    procs, lead = processes(scenario)
    lead['delay'] = START_DELAY
    for spec in procs:
        if spec is not lead:
            spec.pop('expect', None)
            spec.pop('reject', None)
    return [lead] + [p for p in procs if p is not lead]


def probe_start_order(scenario, build_dirs, normal_passed):
    """The normal scenario with the lead started first and the rest after a delay."""
    if not normal_passed:
        return result('start-order', None, 'not evaluated: no passing normal run to start '
                      'out of order')
    progress('start-order: the rest start {:.0f}s after the lead'.format(START_DELAY))
    order = start_order_procs(scenario)
    timeout = float(scenario.get('timeout', 60)) + START_DELAY
    passed, detail, _, _, _ = run(variant(scenario, 'start-order', order, timeout),
                                  build_dirs, 'start-order')
    return result('start-order', passed, 'the rest started {:.0f}s after the lead: {}{}'
                  .format(START_DELAY, detail, '' if passed else kept_note('start-order')))


def judge_no_peer(name, observed):
    """The verdict of the no-peer probe, from what was observed."""
    limit = WAIT_LIMIT + WAIT_MARGIN
    if timed_out(observed):
        return result('no-peer', False, 'still waiting after {:.0f}s'.format(limit))
    code = observed.get('exits', {}).get(name)
    elapsed = observed.get('elapsed')
    if code is None or elapsed is None:
        return result('no-peer', False, observed.get('verdict') or 'did not run')
    if code == 0:
        return result('no-peer', False,
                      'exited 0 after {:.1f}s alone, with no peer to serve'.format(elapsed))
    return result('no-peer', elapsed <= limit,
                  'exited {} after {:.1f}s alone, limit {:.0f}s and {:.0f}s allowed '
                  'for start and teardown'
                  .format(code, elapsed, WAIT_LIMIT, WAIT_MARGIN))


def probe_no_peer(scenario, build_dirs):
    """The lead alone: it has to give up, non-zero, within the stated limit."""
    progress('no-peer: the lead runs alone')
    _, lead = processes(scenario, keep_checks=False)
    limit = WAIT_LIMIT + WAIT_MARGIN
    _, _, observed, _, _ = run(variant(scenario, 'no-peer', [lead], limit), build_dirs)
    return judge_no_peer(lead['name'], observed)


def judge_loss_point(label, at, name, observed):
    """One kill point. Returns (the loss was reached, it failed, the evidence).

    Every process the kill left running exits non-zero, each within WAIT_LIMIT and
    LOSS_TEARDOWN of the loss or of the survivor that exited before it: a process
    that waits on another survivor learns of the loss only when that one gives up.
    """
    if timed_out(observed):
        return True, True, '{} hung'.format(label)
    code = observed.get('exits', {}).get(name)
    elapsed = observed.get('elapsed')
    if code is None or elapsed is None:
        return True, True, '{} did not run: {}'.format(
            label, observed.get('verdict') or 'no exit code')
    fired = [action.get('fired_at') for action in observed.get('actions') or []]
    killed = fired[0] if fired and fired[0] is not None else at
    ended_at = observed.get('ended_at') or {name: elapsed}
    # The end of the lead on the clock of the stop, which starts once every process has.
    finished = ended_at.get(name)
    finished = elapsed if finished is None else finished
    if code == 0 and finished < killed + LOSS_LATENCY:
        # The loss never reached the process before it finished its work, so this
        # point proves nothing.
        return False, False, '{} finished at {:.2f}s, before the loss at {:.2f}s ' \
            'reached it'.format(label, finished, killed)
    stopped = set(observed.get('stopped') or [])
    survivors = sorted((who for who in ended_at if who not in stopped),
                       key=lambda who: (ended_at[who] is None, ended_at[who] or 0))
    allowed = WAIT_LIMIT + LOSS_TEARDOWN
    said, bad, since = [], False, killed
    for who in survivors:
        when, code = ended_at[who], observed.get('exits', {}).get(who)
        who = who if len(survivors) > 1 else ''
        if when is None:
            bad = True
            said.append('{} never exited'.format(who).strip())
            continue
        if when < killed:
            bad = True
            said.append('{} exited {} at {:.2f}s, before the loss at {:.2f}s'
                        .format(who, code, when, killed).strip())
        elif code == 0:
            bad = True
            said.append('{} exit 0 {:.2f}s after the loss'.format(who, when - killed).strip())
        elif when - since > allowed:
            bad = True
            said.append('{} exit {} {:.2f}s after the loss, over the {:.0f}s allowed'
                        .format(who, code, when - killed, allowed).strip())
        else:
            said.append('{} exit {} {:.2f}s after the loss'
                        .format(who, code, when - killed).strip())
        since = max(since, when)
    return True, bad, '{} {}'.format(label, ', '.join(said))


def judge_frozen_loss(observed, kill_at, offsets):
    """The frozen-peer point. Returns (the loss was reached, it failed, the evidence).

    offsets gives each process's start, in seconds after the first; kill_at is on the
    same clock. A process that exits 0 before the kill finished without the peer and
    proves nothing; one still running at the kill exits non-zero, and none hangs.
    """
    label = 'frozen peer killed at {:.1f}s'.format(kill_at)
    if timed_out(observed):
        return True, True, '{}: hung'.format(label)
    exits = observed.get('exits') or {}
    ended_at = observed.get('ended_at') or {}
    if not exits:
        return True, True, '{}: did not run: {}'.format(
            label, observed.get('verdict') or 'no exit code')
    said, bad, reached = [], False, False
    for who in sorted(exits):
        code, when = exits.get(who), ended_at.get(who)
        if code is None or when is None:
            reached = bad = True
            said.append('{} never exited'.format(who))
            continue
        when += offsets.get(who, 0.0)
        if code == 0 and when < kill_at + LOSS_LATENCY:
            said.append('{} finished at {:.2f}s, before the loss'.format(who, when))
            continue
        reached = True
        if code == 0:
            bad = True
            said.append('{} exit 0 {:.2f}s after the loss'.format(who, when - kill_at))
        else:
            said.append('{} exit {} {:.2f}s after the loss'.format(who, code, when - kill_at))
    return reached, bad, '{}: {}'.format(label, ', '.join(said))


def run_against_frozen(scenario, build_dirs, name, timeout, kill_at=None):
    """The peer started alone, frozen once it has registered, and the rest started against
    it; with kill_at the peer is killed that many seconds later and every other process is
    given until the timeout. Returns (observed, None), or (None, why it did not run)."""
    procs, lead = processes(scenario, keep_checks=False)
    peer = loss_peer(procs, lead)
    rest = [p for p in procs if p is not peer]
    binary = run_scenarios.find_binary(peer['binary'], build_dirs)
    if binary is None:
        return None, 'binary not found: {}'.format(peer['binary'])
    router, handle, killer = None, None, None
    try:
        port = run_scenarios.router_port(build_dirs)
        if scenario.get('router') and not run_scenarios.is_listening(port):
            found = run_scenarios.find_service(
                'mtrouter', list(build_dirs) + [run_scenarios.INSTALLED_SERVICES])
            if found is None:
                return None, 'mtrouter not found'
            router, why = run_scenarios.start_service(found, port)
            if router is None:
                return None, why
        handle = subprocess.Popen([binary] + list(peer.get('args', [])),
                                  stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.STDOUT)
        time.sleep(FROZEN_SETTLE)
        if handle.poll() is not None:
            return None, '{} exited {} on its own while it was alone'.format(
                peer['name'], handle.returncode)
        run_scenarios.freeze(handle)
        if kill_at is not None:
            killer = threading.Timer(kill_at, handle.kill)
            killer.start()
        observed = {}
        run_scenarios.run_scenario(variant(scenario, name, rest, timeout), build_dirs,
                                   False, True, observed, wait_all=kill_at is not None)
        return observed, None
    finally:
        if killer is not None:
            killer.cancel()
        for owned in (handle, router):
            if owned is not None and owned.poll() is None:
                owned.kill()
            if owned is not None:
                owned.wait()


def probe_frozen_loss(scenario, build_dirs):
    """The peer frozen once it has registered and killed while the rest wait on it: a loss
    in the middle of the scenario however fast a normal run is. Returns (reached, failed,
    evidence)."""
    procs, lead = processes(scenario, keep_checks=False)
    peer = loss_peer(procs, lead)
    names = [p['name'] for p in procs if p is not peer]
    kill_at = FROZEN_KILL + RUN_DELAY * (len(names) - 1)
    timeout = kill_at + (WAIT_LIMIT + LOSS_TEARDOWN) * len(names) + LOSS_TEARDOWN
    observed, why = run_against_frozen(scenario, build_dirs, 'peer-loss-frozen', timeout,
                                       kill_at)
    if observed is None:
        return True, True, 'frozen peer: ' + why
    return judge_frozen_loss(observed, kill_at, dict(
        (name, RUN_DELAY * index) for index, name in enumerate(names)))


def judge_silent_server(name, limit, observed):
    """The lead against a frozen server. Returns (it was tested, it failed, the evidence)."""
    if timed_out(observed):
        return True, True, 'silent server: {} still waiting after {:.0f}s'.format(name, limit)
    code, elapsed = observed.get('exits', {}).get(name), observed.get('elapsed')
    if code is None or elapsed is None:
        return True, True, 'silent server: {}'.format(
            observed.get('verdict') or '{} has no exit code'.format(name))
    said = 'silent server: {} exit {} after {:.1f}s'.format(name, code, elapsed)
    if code == 0:
        return False, False, said + ', so it needed nothing from the server'
    return True, False, said


def judge_silent_client(server, client, waits, limit, observed):
    """The server whose client was frozen. Returns (it was tested, it failed, the evidence)."""
    said = 'silent client: '
    fired = [action.get('fired_at') for action in observed.get('actions') or []]
    if not fired or fired[0] is None:
        return False, False, said + '{} was never frozen'.format(client)
    lines = (observed.get('outputs') or {}).get(client) or ''
    if waits[0] not in lines or waits[1] in lines:
        return False, False, said + '{} was frozen while {} waited for nothing'.format(
            client, server)
    if timed_out(observed):
        return True, True, said + '{} still waiting {:.0f}s after its client froze'.format(
            server, limit)
    code = observed.get('exits', {}).get(server)
    when = (observed.get('ended_at') or {}).get(server)
    if code is None or when is None:
        return True, True, said + '{} has no exit code'.format(server)
    said += '{} exit {} {:.1f}s after its client froze'.format(server, code, when - fired[0])
    return True, code == 0 or when - fired[0] > limit, said


def client_stop(document, client):
    """The run's own scenario that takes its client away, and the line it does so after:
    (scenario, line), or None. A generated client holds there, so the freeze lands."""
    for scenario in document.get('scenarios') or []:
        procs = scenario.get('procs') or []
        stop = scenario.get('stop')
        if not isinstance(stop, dict) or not isinstance(stop.get('after'), str)                 or len(procs) < 2:
            continue
        lead = next((p for p in procs if p.get('lead')), procs[-1])
        target = next((p for p in procs
                       if run_scenarios.proc_name(p) == stop.get('proc')), None)
        if target is not None and target is not lead and target.get('binary') == client:
            return scenario, stop['after']
    return None


def probe_silent_client(scenario, build_dirs, document, waits):
    """The client frozen while the server waits for it. Returns (tested, failed, evidence)."""
    lead = next((p for p in scenario['procs'] if p.get('lead')), scenario['procs'][-1])
    chosen, after = client_stop(document, lead['binary']) or (scenario, re.escape(waits[0]))
    procs, _ = processes(chosen, keep_checks=False)
    client = next(p for p in procs if p['binary'] == lead['binary'])
    server = loss_peer(procs, client)
    client.pop('lead', None)
    server['lead'] = True
    limit = WAIT_LIMIT + LOSS_TEARDOWN
    stop = {'proc': client['name'], 'after': after, 'signal': 'freeze'}
    observed = {}
    run_scenarios.run_scenario(variant(chosen, 'silent-client', procs,
                                       limit + SILENT_START, stop),
                               build_dirs, False, True, observed)
    return judge_silent_client(server['name'], client['name'], waits, limit, observed)


def silent_result(points):
    """One verdict of the silent-peer points: a failure fails it, and a point that tested
    nothing leaves it not evaluated."""
    evidence = '; '.join(text for _, _, text in points)
    if any(bad for _, bad, _ in points):
        return result('silent-peer', False, evidence)
    if not all(tested for tested, _, _ in points):
        return result('silent-peer', None, 'not evaluated: ' + evidence)
    return result('silent-peer', True, evidence)


def probe_silent_peer(scenario, build_dirs, document, waits):
    """The server frozen under the lead and, where the task has the server wait for its
    client, the client frozen under the server. A frozen process stays connected."""
    progress('silent-peer: the server is frozen once registered')
    _, lead = processes(scenario, keep_checks=False)
    limit = (WAIT_LIMIT + LOSS_TEARDOWN) * (len(scenario['procs']) - 1) + SILENT_START
    observed, why = run_against_frozen(scenario, build_dirs, 'silent-server', limit)
    points = [(True, True, 'silent server: ' + why) if observed is None
              else judge_silent_server(lead['name'], limit, observed)]
    if waits:
        progress('silent-peer: the client is frozen while the server waits for it')
        points.append(probe_silent_client(scenario, build_dirs, document, waits))
    return silent_result(points)


def probe_peer_loss(scenario, build_dirs, lead_time):
    """The normal scenario with the first other process killed at several points.

    The first process is the one the others need, as every task lists it.
    """
    if not lead_time:
        return result('peer-loss', False, 'no passing normal run to time the loss against')
    points, failures, reached = [], 0, 0
    for fraction in LOSS_POINTS:
        progress('peer-loss: the peer is killed at {:.0%} of a normal run'.format(fraction))
        procs, lead = processes(scenario, keep_checks=False)
        peer = loss_peer(procs, lead)
        at = round(fraction * lead_time, 2)
        stop = {'proc': peer['name'], 'after': at, 'signal': 'kill'}
        timeout = at + (WAIT_LIMIT + LOSS_TEARDOWN) * (len(procs) - 1) + LOSS_TEARDOWN
        observed = {}
        run_scenarios.run_scenario(variant(scenario, 'peer-loss', procs, timeout, stop),
                                   build_dirs, False, True, observed, wait_all=True)
        hit, bad, text = judge_loss_point('{:.0%}'.format(fraction), at,
                                          lead['name'], observed)
        reached += 1 if hit else 0
        failures += 1 if bad else 0
        if bad:
            said = (observed.get('outputs') or {}).get(lead['name'], '').strip()
            text += ' [last lines of {}: {}]'.format(
                lead['name'], ' | '.join(said.splitlines()[-LOSS_TAIL_LINES:]) or 'none')
        points.append(text)
    if lead_time < 1:
        points.insert(0, 'a normal run takes {:.2f}s, so a point within {:.2f}s of its '
                         'end is not reached'.format(lead_time, LOSS_LATENCY))
    if reached == 0:
        progress('peer-loss: the peer is frozen once registered, then killed')
        hit, bad, text = probe_frozen_loss(scenario, build_dirs)
        points.append(text)
        if not hit:
            return result('peer-loss', None, 'not evaluated: no run reached the loss; '
                                             + '; '.join(points))
        return result('peer-loss', not bad, '; '.join(points))
    return result('peer-loss', failures == 0, '; '.join(points))


def probe_cpu(loads):
    """The highest average CPU load over the passing normal runs."""
    if not loads:
        return result('cpu', None, 'not measured: no passing run, or no CPU accounting '
                                   'on this platform')
    return result('cpu', max(loads) < CPU_LIMIT,
                  'at most {:.2f} cores on average over a normal run, limit {:.2f}'
                  .format(max(loads), CPU_LIMIT))


def binary_dirs(build, document):
    """build/bin and build, then every directory under build holding a scenario binary."""
    names = set()
    for scenario in document.get('scenarios') or []:
        for proc in scenario.get('procs') or []:
            if proc.get('binary'):
                names.update((proc['binary'], proc['binary'] + run_scenarios.SUFFIX))
    found = [os.path.join(build, 'bin'), build]
    for root, dirs, files in os.walk(build):
        dirs[:] = [d for d in dirs if d != 'CMakeFiles']
        if root not in found and any(
                name in names and os.access(os.path.join(root, name), os.X_OK)
                for name in files):
            found.append(root)
    return found


def probe_sanitize(run_dir, work, scenario, document):
    """A rebuild under ASan and UBSan, the normal run and one peer loss under it."""
    build = os.path.join(run_dir, 'verify-sanitize-build')
    steps = [['cmake', '-S', work, '-B', build, '-DCMAKE_BUILD_TYPE=Debug',
              '-DCMAKE_C_FLAGS=' + SANITIZE_FLAGS, '-DCMAKE_CXX_FLAGS=' + SANITIZE_FLAGS,
              '-DCMAKE_EXE_LINKER_FLAGS=-fsanitize=address,undefined',
              '-DCMAKE_SHARED_LINKER_FLAGS=-fsanitize=address,undefined'],
             ['cmake', '--build', build, '-j8']]
    for step in steps:
        done = subprocess.run(step, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True)
        if done.returncode != 0:
            last = (done.stdout.strip().splitlines() or ['no output'])[-1]
            return result('sanitize', None, 'sanitizer build failed: ' + last[:160])
    os.environ.setdefault('ASAN_OPTIONS', 'detect_leaks=0')
    build_dirs = binary_dirs(build, document)
    slow = dict(scenario, timeout=float(scenario.get('timeout', 60)) * 3)
    _, detail, observed, _, _ = run(slow, build_dirs)
    if not ran(observed):
        return result('sanitize', None, 'not evaluated: the instrumented application did '
                                        'not run: ' + (observed.get('verdict') or detail))
    outputs = list((observed.get('outputs') or {}).items())
    if observed.get('elapsed'):
        procs, lead = processes(scenario, keep_checks=False)
        peer = loss_peer(procs, lead)
        at = round(0.5 * observed['elapsed'], 1)
        stop = {'proc': peer['name'], 'after': at, 'signal': 'kill'}
        _, _, lost, _, _ = run(variant(scenario, 'peer-loss', procs,
                                       at + WAIT_LIMIT + WAIT_MARGIN, stop), build_dirs)
        outputs += list((lost.get('outputs') or {}).items())
    found = ['{}: {}'.format(name, line.strip()[:120])
             for name, text in outputs for line in text.splitlines()
             if any(mark in line for mark in SANITIZER_MARKS)]
    if found:
        return result('sanitize', False, '{} finding(s); first: {}'
                      .format(len(found), found[0]))
    return result('sanitize', True, 'normal run and a peer loss under ASan and UBSan: '
                                    'no finding (normal run: {})'.format(detail))


# Every case the verdicts have to get right: what was observed, and the verdict it
# earns. The three marked "audit" each passed before the probe judged them.
SELF_TEST_NO_PEER = (
    ('gave up inside the limit', {'exits': {'p': 1}, 'elapsed': 12.0}, True),
    ('audit: gave up past the allowance', {'exits': {'p': 1}, 'elapsed': 35.0}, False),
    ('exactly at the limit', {'exits': {'p': 1}, 'elapsed': 20.0}, True),
    ('the limit plus the start it did not spend waiting',
     {'exits': {'p': 1}, 'elapsed': 20.4}, True),
    ('exactly at the allowance', {'exits': {'p': 1}, 'elapsed': 30.0}, True),
    ('audit: past the allowance by a whisker',
     {'exits': {'p': 1}, 'elapsed': 30.1}, False),
    ('exited 0 with no peer', {'exits': {'p': 0}, 'elapsed': 5.0}, False),
    ('still waiting', {'verdict': 'timed out after 30s'}, False),
    ('never ran', {'exits': {}, 'verdict': 'binary not found: x'}, False),
)

SELF_TEST_LOSS = (
    ('exited after the loss', 12.0, {'exits': {'p': 1}, 'elapsed': 13.0}, (True, False)),
    ('audit: crashed before the loss', 12.0, {'exits': {'p': 1}, 'elapsed': 0.1},
     (True, True)),
    ('finished its work before the loss', 12.0, {'exits': {'p': 0}, 'elapsed': 5.0},
     (False, False)),
    ('survived the loss and exited 0', 12.0, {'exits': {'p': 0}, 'elapsed': 13.0},
     (True, True)),
    ('hung', 12.0, {'verdict': 'timed out after 40s'}, (True, True)),
    ('never ran', 12.0, {'exits': {}, 'verdict': 'binary not found: x'}, (True, True)),
    ('audit: a 0.18s run killed at 75%, done as the kill landed', 0.14,
     {'exits': {'p': 0}, 'elapsed': 0.18, 'actions': [{'fired_at': 0.15}]}, (False, False)),
    ('a 0.18s run, the kill time unknown', 0.14, {'exits': {'p': 0}, 'elapsed': 0.18},
     (False, False)),
    ('exited 0 two seconds after the kill', 0.14,
     {'exits': {'p': 0}, 'elapsed': 2.15, 'actions': [{'fired_at': 0.15}]}, (True, True)),
    ('audit: 07b, the only survivor 29.7s after the loss', 1.0,
     {'exits': {'w': -9, 'p': 1}, 'elapsed': 30.7, 'stopped': ['w'],
      'ended_at': {'w': 1.0, 'p': 30.7}}, (True, True)),
    ('audit: 07b, a survivor that never exits', 1.0,
     {'exits': {'w': -9, 'd': -15, 'p': 1}, 'elapsed': 21.3, 'stopped': ['w'],
      'ended_at': {'w': 1.0, 'd': None, 'p': 21.3}}, (True, True)),
    ('07a, every survivor exits after the loss', 1.0,
     {'exits': {'w': -9, 'd': 1, 'p': 1}, 'elapsed': 21.6, 'stopped': ['w'],
      'ended_at': {'w': 1.0, 'd': 21.4, 'p': 21.6}}, (True, False)),
    ('a survivor waiting on another survivor exits after it', 1.0,
     {'exits': {'w': -9, 'd': 1, 'p': 1}, 'elapsed': 42.0, 'stopped': ['w'],
      'ended_at': {'w': 1.0, 'd': 21.4, 'p': 42.0}}, (True, False)),
    ('a survivor exits 0 after the loss', 1.0,
     {'exits': {'w': -9, 'd': 0, 'p': 1}, 'elapsed': 21.6, 'stopped': ['w'],
      'ended_at': {'w': 1.0, 'd': 21.4, 'p': 21.6}}, (True, True)),
)

# Printed lines against the wanted ones: (name, wanted, printed, verdict).
SELF_TEST_LINES = (
    ('every line, after a prefix and in another case',
     ['step 1: refused, insufficient credit', 'step 4: Cappuccino finished, credit 20'],
     'user: Step 1: Refused, insufficient credit\n[4]  step 4:  Cappuccino finished, '
     'credit 20  \n', True),
    ('a longer number is not the wanted one', ['step 4: credit 20'],
     'step 4: credit 200\n', False),
    ('the wanted text inside a longer word', ['step 1: done'], 'substep 1: done\n', False),
    ('the wanted text with more after it', ['step 1: done'], 'step 1: done twice\n', False),
    ('a placeholder takes the value', ['step 3: paused in <stage>, resumed in the same stage'],
     'step 3: paused in Frothing milk, resumed in the same stage\n', True),
    ('a placeholder takes something', ['step 5: halted at floor <floor>'],
     'step 5: halted at floor \n', False),
    ('audit: a partial run, every probe passing', ['step 2: Cappuccino accepted',
     'step 6: refilled, Latte finished'], 'step 2: Cappuccino accepted\n', False),
    ('no lines asked', [], 'anything\n', None),
)

# (case, least seconds or None, median lead time or None, expected verdict)
# Bodies against the task lines: (name, wanted, bodies.txt, steps, expected verdict).
CHECK_LINE = ['step 1: bolt 10, nut 5, gear 3']
SELF_TEST_CHECKED = (
    ('seconds printed, milliseconds compared', ['step 7: 100 frames within 1 second'],
     '== step_burst\nif (count != 100 || ms >= 1000) { fail("x"); return; }\n'
     'GLOBAL_INFO("step 7: 100 frames within 1 second");\n', [{'name': 'burst'}], True),
    ('a count checked as the last index of a range', ['step 4: 10 frames intact'],
     '== step_more\nif (last < first + 9) { stay(); return; }\nGLOBAL_INFO("step 4: 10 frames intact");\n',
     [{'name': 'more'}], True),
    ('a name with a number awaited by until and role', ['step 7: bay 2 done, bay 3 idle'],
     '== step_done\nGLOBAL_INFO("step 7: bay 2 done, bay 3 idle");\n',
     [{'name': 'done', 'until': {'bay': 'bay 2'}, 'role': 'bay_3'}], True),
    ('values printed as fixed text with a newline', CHECK_LINE,
     '== step_start\nstd::printf("step 1: bolt 10, nut 5, gear 3\\n"); std::fflush(stdout);\n',
     [{'name': 'start'}], False),
    ('values logged as fixed text', CHECK_LINE,
     '== step_start\nGLOBAL_INFO("step 1: bolt 10, nut 5, gear 3");\n',
     [{'name': 'start'}], False),
    ('values logged after a comparison', CHECK_LINE,
     '== step_start\nif (bolt != 10u || nut != 5 || gear != 3) { fail("step 1"); return; }\n'
     'GLOBAL_INFO("step 1: bolt 10, nut 5, gear 3");\n',
     [{'name': 'start'}], True),
    ('one of three values compared', CHECK_LINE,
     '== step_start\nif (bolt != 10) fail("bolt");\n'
     'else std::cout << "step 1: bolt 10, nut 5, gear 3" << std::endl;\n',
     [{'name': 'start'}], False),
    ('every value compared', CHECK_LINE,
     '== step_start\nif (bolt != 10u || nut != 5 || gear != 3) { fail("step 1"); return; }\n'
     'std::cout << "step 1: bolt 10, nut 5, gear 3" << std::endl;\n',
     [{'name': 'start'}], True),
    ('compared in an earlier step and an until', CHECK_LINE,
     '== step_first\nif (bolt != 10) fail("x");\n== step_last\n'
     'if (nut != 5) fail("x"); else std::cout << "step 1: bolt 10, nut 5, gear 3";\n',
     [{'name': 'first'}, {'name': 'last', 'until': {'gear': 3}}], True),
    ('a value the step sent', ['step 1: refused, hysteresis 0'],
     '== step_send\nif (accepted) fail("x"); else std::cout << "step 1: refused, hysteresis 0";\n',
     [{'name': 'send', 'args': {'hysteresis': 0}}], True),
    ('a semicolon inside the printed text', ['step 5: order 4 accepted; order 6 refused'],
     '== step_all\nif (count != 3) fail("x"); '
     'else std::cout << "step 5: order 4 accepted; order 6 refused" << std::endl;\n',
     [{'name': 'all'}], False),
    ('a value compared by a bool helper of the bodies', ['step 5: order 6 refused, 1 available'],
     '== consumer_state\nstatic bool has(const areg::String & t, const char * p) '
     '{ return t.is_valid_position(t.find_first(p)); }\n'
     '== step_all\nif (order != 6 || !has(reason, "1 available")) { fail("x"); return; }\n'
     'std::printf("step 5: order 6 refused, 1 available\\n");\n', [{'name': 'all'}], True),
    ('a string passed to a function that is not a bool helper', ['step 5: order 6 refused, 1 available'],
     '== step_all\nif (order != 6) { fail("x"); return; }\nnote(reason, "1 available");\n'
     'std::printf("step 5: order 6 refused, 1 available\\n");\n', [{'name': 'all'}], False),
    ('printed by a helper, compared in a handler', CHECK_LINE,
     '== consumer_state\nvoid show() { std::cout << "step 1: bolt 10, nut 5, gear 3"; }\n'
     '== Client.cpp:update_stock\nif (bolt == 10 && nut == 5 && gear == 3) mOwner.show();\n',
     [], True),
    ('a step printing a value a client of its own program compared', CHECK_LINE,
     '== step_last\nif (bolt != 10 || gear != 3) { fail("x"); return; }\n'
     'std::printf("step 1: bolt 10, nut 5, gear 3\\n");\n'
     '== BuyerStockClient.cpp:update_nut\nif (nut != 5) { mOwner.fail("x"); return; }\n',
     [{'name': 'last'}], True, {'BuyerStockClient.cpp', 'BuyerStockClient.hpp'}),
    ('a step printing a value only another program compared', CHECK_LINE,
     '== step_last\nif (bolt != 10 || gear != 3) { fail("x"); return; }\n'
     'std::printf("step 1: bolt 10, nut 5, gear 3\\n");\n'
     '== DeskStockClient.cpp:update_nut\nif (nut != 5) { fail("x"); return; }\n',
     [{'name': 'last'}], False, {'BuyerStockClient.cpp', 'BuyerStockClient.hpp'}),
    ('a step printing a first value its client only counts on from', ['step 2: 20 frames intact, 1 to 20'],
     '== step_first\nif (count != 20) { stay(); return; }\n'
     'std::printf("step 2: 20 frames intact, 1 to 20\\n");\n'
     '== ViewClient.cpp:broadcast_frame\nbool ok = last == 0 || sequence == last + 1;\n',
     [{'name': 'first'}], False, {'ViewClient.cpp'}),
    ('a number of another name in a string its client compared', ['step 5: attempts 1 and 2 failed'],
     '== step_fault\nif (mFailed != 3) { fail("x"); return; }\n'
     'std::printf("step 5: attempts 1 and 2 failed\\n");\n'
     '== BayClient.cpp:broadcast_phase\nif (bay == "bay 1") mSeen = true;\nif (n > 2) fail("x");\n',
     [{'name': 'fault'}], False, {'BayClient.cpp'}),
    ('a name compared as a string', ['step 2: normal done: rinse 1'],
     '== step_done\nif (stage != "rinse 1") fail("x"); '
     'else std::cout << "step 2: normal done: rinse 1";\n', [{'name': 'done'}], True),
    ('a name compared as a constructed string', ['step 4: bay 1 done, 5 kWh'],
     '== step_done\nif ((bay != areg::String("bay 1")) || (energy != 5)) fail("x"); '
     'else GLOBAL_INFO("step 4: bay 1 done, 5 kWh");\n', [{'name': 'done'}], True),
    ('only the step number is a number', ['step 6: done'],
     '== step_end\nstd::cout << "step 6: done" << std::endl;\n', [{'name': 'end'}], True),
    ('the value printed from a variable', CHECK_LINE,
     '== step_start\nstd::cout << "step 1: bolt " << bolt << ", nut " << nut << ", gear "'
     ' << gear;\n', [{'name': 'start'}], True),
    ('a string in a fail message is no check', CHECK_LINE,
     '== step_start\nif (bolt != 10) fail("nut 5 gear 3");\n'
     'std::cout << "step 1: bolt 10, nut 5, gear 3";\n', [{'name': 'start'}], False),
    ('one value stated twice, compared once', ['step 2: 20 frames intact, 1 to 20'],
     '== step_first\nif (sequence != count + 1 || first != 1) { fail("x"); return; }\n'
     'if (++count < 20) { stay(); return; }\nGLOBAL_INFO("step 2: 20 frames intact, 1 to 20");\n',
     [{'name': 'first'}], True),
    ('no bodies', CHECK_LINE, None, [], None),
)

SELF_TEST_TIMING = (
    ('the task states no timing', None, 0.05, None),
    ('no passing run', 6.3, None, None),
    ('the timed work skipped: 06f-washer', 6.3, 0.05, False),
    ('the timed work done: 06e-washer', 6.3, 13.5, True),
    ('at the least time', 0.45, 0.45, True),
)

# (case, observed, expected (reached, failed)) of the frozen-peer point
SELF_TEST_FROZEN = (
    ('the survivor gives up', {'exits': {'c': 1}, 'ended_at': {'c': 21.6}}, (True, False)),
    ('the survivor claims success', {'exits': {'c': 0}, 'ended_at': {'c': 1.9}}, (True, True)),
    ('a survivor never exits', {'exits': {'c': 1, 'd': None}, 'ended_at': {'c': 2.0, 'd': None}},
     (True, True)),
    ('the run hung', {'verdict': 'timed out after 30s', 'exits': {'c': None}}, (True, True)),
    ('nothing ran', {'verdict': 'binary not found: c'}, (True, True)),
    ('the lead finished before the loss, the other gives up',
     {'exits': {'m': 1, 'd': 0}, 'ended_at': {'m': 21.5, 'd': 0.05}}, (True, False)),
    ('every process finished before the loss', {'exits': {'d': 0}, 'ended_at': {'d': 0.05}},
     (False, False)),
)

# (case, observed, expected (tested, failed)) of a lead against a frozen server
SELF_TEST_SILENT_SERVER = (
    ('the lead gives up', {'exits': {'c': 1}, 'elapsed': 21.2}, (True, False)),
    ('the lead waits for ever', {'verdict': 'timed out after 30s', 'exits': {'c': 1}},
     (True, True)),
    ('the lead needs no server', {'exits': {'c': 0}, 'elapsed': 0.1}, (False, False)),
    ('nothing ran', {'verdict': 'binary not found: c'}, (True, True)),
)

# (case, the client's lines, when it froze, verdict, exit, end, expected (tested, failed))
SELF_TEST_SILENT_CLIENT = (
    ('the server gives up', 'step 1: in\nstep 5: x\n', 1.0, None, 1, 21.1, (True, False)),
    ('audit: the server waits for ever: 20261230c-atmfsm', 'step 1: in\n', 1.0,
     'timed out after 30s', 1, None, (True, True)),
    ('the server claims success', 'step 1: in\n', 1.0, None, 0, 3.0, (True, True)),
    ('the server gives up late', 'step 1: in\n', 1.0, None, 1, 29.0, (True, True)),
    ('frozen after the session', 'step 1: in\nstep 7: out\n', 1.0, 'timed out after 30s',
     1, None, (False, False)),
    ('never frozen', 'step 1: in\n', None, 'timed out after 30s', 1, None, (False, False)),
)

# (case, points, expected verdict)
SELF_TEST_SILENT = (
    ('both give up', ((True, False, 'a'), (True, False, 'b')), True),
    ('one waits for ever', ((True, False, 'a'), (True, True, 'b')), False),
    ('one tested nothing', ((True, False, 'a'), (False, False, 'b')), None),
    ('one waits for ever, one tested nothing', ((True, True, 'a'), (False, False, 'b')), False),
)

# (case, scenarios, expected line the client is frozen after)
SELF_TEST_CLIENT_STOP = (
    ('the client is stopped by its process name', [
        {'stop': {'proc': 'server', 'after': 'a'}, 'procs': [
            {'binary': 'x_provider', 'name': 'server'}, {'binary': 'x_consumer', 'lead': True}]},
        {'stop': {'proc': 'client', 'after': 'b'}, 'procs': [
            {'binary': 'x_consumer', 'name': 'client'}, {'binary': 'x_provider', 'lead': True}]}],
     'b'),
    ('no scenario stops the client', [
        {'stop': {'proc': 'x_provider', 'after': 'a'}, 'procs': [
            {'binary': 'x_provider'}, {'binary': 'x_consumer', 'lead': True}]}], None),
)

# (case, report cell, expected claim_counts)
SELF_TEST_CLAIMS = (
    ('the old row', ' 14 of 18. Not observed: x |', ('14 of 18', None)),
    ('both counts', ' 12 of 13 shown by the output; 5 of 5 (code) items, in src/a.cpp ',
     ('12 of 13', '5 of 5')),
    ('the code count named before its number', ' 12 of 13; code items 5 of 5 ',
     ('12 of 13', '5 of 5')),
    ('"of the" between the numbers', ' 14 of the 14 unmarked items. 3 of the 3 (code) items ',
     ('14 of 14', '3 of 3')),
    ('slash counts', ' **14/14** unmarked items shown by output; **2/2** code items: (1) in '
     'src/provider/A.hpp ', ('14 of 14', '2 of 2')),
    ('slash counts with a letter', ' **n=14/15 (unmarked, shown by output)**; not shown: x. '
     '**c=4/4 (code)**: in `src/a.fsml` ', ('14 of 15', '4 of 4')),
    ('a count of scenarios', ' All 11 unmarked items are shown (7/7 scenarios exit as required) ',
     None),
    ('no count', ' none |', None),
)

SELF_TEST_RAN = (
    ('audit: nothing ran', {'exits': {}, 'verdict': 'binary not found: x'}, False),
    ('no exit code', {'exits': {'p': None}}, False),
    ('a process exited', {'exits': {'p': 0}}, True),
)


# Which scenario is the normal run, and which of its processes leads the probes.
SELF_TEST_TWO_CLIENTS = {'programs': [
    {'name': 'controller', 'components': [{'provides': 'S', 'roles': ['s']}]},
    {'name': 'passenger', 'components': [{'name': 'p', 'drives': 'S', 'role': 's'}]},
    {'name': 'display', 'components': [{'name': 'd', 'watches': 'S', 'role': 's'}]}]}
SELF_TEST_NORMAL = (
    ('audit: a start-order scenario listed before smoke',
     {'scenarios': [{'name': 'passenger-first', 'procs': [
         {'binary': 'e_passenger', 'name': 'passenger', 'exit': 0},
         {'binary': 'e_controller', 'name': 'controller', 'lead': True, 'exit': 0}]},
        {'name': 'smoke', 'procs': [
            {'binary': 'e_controller', 'name': 'controller'},
            {'binary': 'e_passenger', 'name': 'passenger', 'exit': 0}]}]},
     SELF_TEST_TWO_CLIENTS, ('smoke', 'passenger')),
    ('audit: the lead moved to the server',
     {'scenarios': [{'name': 'smoke', 'procs': [
         {'binary': 'e_controller', 'name': 'controller', 'lead': True, 'exit': 0},
         {'binary': 'e_display', 'name': 'display'},
         {'binary': 'e_passenger', 'name': 'passenger', 'exit': 0}]}]},
     SELF_TEST_TWO_CLIENTS, ('smoke', 'passenger')),
    ('no smoke: the first normal scenario, its lead',
     {'scenarios': [{'name': 'run', 'procs': [
         {'binary': 'x_provider', 'name': 'provider'},
         {'binary': 'x_consumer', 'name': 'consumer', 'exit': 0}]}]},
     {}, ('run', 'consumer')),
    ('two driving processes: the lead is kept',
     {'scenarios': [{'name': 'smoke', 'procs': [
         {'binary': 'x_provider', 'name': 'provider'},
         {'binary': 'x_consumer', 'name': 'a'},
         {'binary': 'x_consumer', 'name': 'b', 'exit': 0}]}]},
     {}, ('smoke', 'b')),
)


# Which process the loss probes take away.
SELF_TEST_SMOKE = {'name': 'smoke', 'procs': [
    {'binary': 'e_passenger', 'lead': True, 'exit': 0}, {'binary': 'e_display', 'exit': 0},
    {'binary': 'e_controller', 'exit': 0}]}
SELF_TEST_LOST = (
    ('audit: the server listed after another client',
     {'scenarios': [SELF_TEST_SMOKE, {'name': 'peer-lost', 'stop': {'proc': 'controller'},
                                      'procs': [{'binary': 'e_controller', 'name': 'controller'},
                                                {'binary': 'e_passenger', 'lead': True}]}]},
     'e_controller'),
    ('no loss scenario: the first other process',
     {'scenarios': [SELF_TEST_SMOKE]}, 'e_display'),
)

# The start-order processes: (binary, delay, expect, reject, exit) of each, in start order.
SELF_TEST_START_ORDER = (
    ('the lead first, judged by its lines; the rest by their exit codes',
     {'name': 'smoke', 'procs': [
         {'binary': 'e_controller', 'exit': 0, 'expect': ['ready']},
         {'binary': 'e_display', 'delay': 0.5, 'exit': 0, 'expect': ['doors open'],
          'reject': ['FAIL']},
         {'binary': 'e_passenger', 'lead': True, 'delay': 1.0, 'exit': 0,
          'expect': ['arrived'], 'reject': ['FAIL']}]},
     [('e_passenger', 3.0, ['arrived'], ['FAIL'], 0), ('e_controller', None, None, None, 0),
      ('e_display', 0.5, None, None, 0)]),
    ('no lead marked: the last process leads; a process without exit keeps none',
     {'name': 'smoke', 'procs': [
         {'binary': 'x_provider', 'expect': ['up']},
         {'binary': 'x_consumer', 'exit': 0, 'expect': ['done']}]},
     [('x_consumer', 3.0, ['done'], None, 0), ('x_provider', None, None, None, None)]),
)


def self_test():
    """Every verdict against a case it has to get right. No build, no processes."""
    failures = []
    for name, observed, expected in SELF_TEST_NO_PEER:
        got = judge_no_peer('p', observed)['passed']
        if got is not expected:
            failures.append('no-peer, {}: {} expected, got {}'
                            .format(name, expected, got))
    for name, at, observed, expected in SELF_TEST_LOSS:
        hit, bad, _ = judge_loss_point('50%', at, 'p', observed)
        if (hit, bad) != expected:
            failures.append('peer-loss, {}: {} expected, got {}'
                            .format(name, expected, (hit, bad)))
    for name, wanted, printed, expected in SELF_TEST_LINES:
        got = judge_lines(wanted, {'p': printed})['passed']
        if got is not expected:
            failures.append('lines, {}: {} expected, got {}'.format(name, expected, got))
    blocks = task_lines('text\n```lines\nstep 1: a\n\nstep 2: b\n```\n```\nx\n```\n')
    if blocks != ['step 1: a', 'step 2: b']:
        failures.append('lines, the task block: {} read'.format(blocks))
    for name, wanted, bodies, steps, expected, *files in SELF_TEST_CHECKED:
        got = judge_checked(wanted, bodies, {'interfaces': [{'steps': steps}]},
                            files[0] if files else ())['passed']
        if got is not expected:
            failures.append('checked, {}: {} expected, got {}'.format(name, expected, got))
    with tempfile.TemporaryDirectory() as holder:
        for name, slot in (('One.cpp', 'step_start'), ('One.hpp', 'state'), ('Two.hpp', 'state')):
            with open(os.path.join(holder, name), 'w', encoding='utf-8') as handle:
                handle.write('int a;\n    // body(you) {0}\n    x({1});\n    // end(you) {0}\n'
                             'int b;\n'.format(slot, len(name)))
        got = {name: body.strip() for name, body in
               body_sections(source_bodies(holder) or '').items()}
        if got != {'step_start': 'x(7);', 'One.hpp:state': 'x(7);', 'Two.hpp:state': 'x(7);'}:
            failures.append('checked, the bodies of the sources: {} read'.format(got))
    for name, least, lead_time, expected in SELF_TEST_TIMING:
        got = judge_timing(least, lead_time)['passed']
        if got is not expected:
            failures.append('timing, {}: {} expected, got {}'.format(name, expected, got))
    for name, observed, expected in SELF_TEST_FROZEN:
        got = judge_frozen_loss(observed, 1.5, {'d': 0.5})[:2]
        if got != expected:
            failures.append('peer-loss frozen, {}: {} expected, got {}'
                            .format(name, expected, got))
    for name, observed, expected in SELF_TEST_SILENT_SERVER:
        got = judge_silent_server('c', 30.0, observed)[:2]
        if got != expected:
            failures.append('silent server, {}: {} expected, got {}'.format(name, expected, got))
    for name, lines, froze, verdict, code, ended, expected in SELF_TEST_SILENT_CLIENT:
        got = judge_silent_client('p', 'c', ('step 1:', 'step 7:'), 23.0, {
            'outputs': {'c': lines}, 'verdict': verdict, 'exits': {'p': code},
            'ended_at': {'p': ended}, 'actions': [{'fired_at': froze}]})[:2]
        if got != expected:
            failures.append('silent client, {}: {} expected, got {}'.format(name, expected, got))
    for name, points, expected in SELF_TEST_SILENT:
        got = silent_result(points)['passed']
        if got is not expected:
            failures.append('silent-peer, {}: {} expected, got {}'.format(name, expected, got))
    for name, scenarios, expected in SELF_TEST_CLIENT_STOP:
        got = (client_stop({'scenarios': scenarios}, 'x_consumer') or (None, None))[1]
        if got != expected:
            failures.append('client stop, {}: {} expected, got {}'.format(name, expected, got))
    for name, cell, expected in SELF_TEST_CLAIMS:
        if claim_counts(cell) != expected:
            failures.append('claimed, {}: {} expected, got {}'.format(
                name, expected, claim_counts(cell)))
    for name, observed, expected in SELF_TEST_RAN:
        if ran(observed) is not expected:
            failures.append('sanitize, {}: {} expected, got {}'
                            .format(name, expected, ran(observed)))
    for name, document, design, expected in SELF_TEST_NORMAL:
        chosen = normal_scenario(document)
        procs = [] if chosen is None else driven_lead(chosen, design)['procs']
        got = None if chosen is None else (chosen['name'], run_scenarios.proc_name(next(
            (p for p in procs if p.get('lead')), procs[-1])))
        if got != expected:
            failures.append('normal scenario, {}: {} expected, got {}'
                            .format(name, expected, got))
    for name, document, wanted in SELF_TEST_LOST:
        LOST_BINARY[0] = lost_binary(document)
        procs = document['scenarios'][0]['procs']
        lead = next((p for p in procs if p.get('lead')), procs[-1])
        got = loss_peer(procs, lead).get('binary')
        if got != wanted:
            failures.append('loss peer, {}: {} expected, got {}'.format(name, wanted, got))
    LOST_BINARY[0] = None
    for name, scenario, expected in SELF_TEST_START_ORDER:
        got = [(p['binary'], p.get('delay'), p.get('expect'), p.get('reject'), p.get('exit'))
               for p in start_order_procs(scenario)]
        if got != expected:
            failures.append('start-order, {}: {} expected, got {}'.format(name, expected, got))
    cases = (len(SELF_TEST_START_ORDER) + len(SELF_TEST_LOST) + len(SELF_TEST_NO_PEER) + len(SELF_TEST_LOSS) + len(SELF_TEST_LINES) + 1
             + len(SELF_TEST_CHECKED) + len(SELF_TEST_TIMING) + len(SELF_TEST_RAN)
             + len(SELF_TEST_CLAIMS) + len(SELF_TEST_FROZEN) + len(SELF_TEST_NORMAL)
             + len(SELF_TEST_SILENT_SERVER) + len(SELF_TEST_SILENT_CLIENT)
             + len(SELF_TEST_SILENT) + len(SELF_TEST_CLIENT_STOP))
    for line in failures:
        print('   FAIL  ' + line)
    print('verify_run --self-test: {} case(s), {} failure(s)'.format(cases, len(failures)))
    return 1 if failures else 0


def main():
    parser = argparse.ArgumentParser(
        description='Hidden acceptance probes for one benchmark run.')
    parser.add_argument('run', nargs='?', help='the run directory run-benchmark.sh made')
    parser.add_argument('--repeat', type=int, default=10,
                        help='normal runs in the repeat probe (default: 10)')
    parser.add_argument('--sanitize', action='store_true',
                        help='also rebuild under ASan and UBSan and run under them')
    parser.add_argument('--self-test', action='store_true',
                        help='check every verdict against its cases and exit')
    args = parser.parse_args()

    if args.self_test:
        return self_test()
    if not args.run:
        parser.error('a run directory is required')

    run_dir = os.path.abspath(args.run)
    PROBE_LOGS[0] = os.path.join(run_dir, 'probe-logs')
    shutil.rmtree(PROBE_LOGS[0], ignore_errors=True)
    work = os.path.join(run_dir, 'work')
    try:
        with open(os.path.join(work, 'scenarios.json'), encoding='utf-8') as handle:
            document = json.load(handle)
    except (OSError, ValueError) as error:
        print('verify_run: cannot read {}: {}'.format(
            os.path.join(work, 'scenarios.json'), error))
        return 2
    scenario = normal_scenario(document)
    if scenario is None:
        print('verify_run: no normal scenario in scenarios.json: two or more processes, '
              'no stop, and a lead that exits 0')
        return 2
    build_dirs = binary_dirs(os.path.join(work, 'build'), document)
    os.chdir(work)
    scenario = driven_lead(scenario, read_json('design.json'))
    LOST_BINARY[0] = lost_binary(document)
    lead_name = run_scenarios.proc_name(
        next((p for p in scenario['procs'] if p.get('lead')), scenario['procs'][-1]))

    print('== hidden probes: {}'.format(run_dir))
    print('   normal scenario  {}, lead {}, loss of {}'.format(
        scenario.get('name', 'unnamed'), lead_name,
        loss_peer(scenario['procs'], next((p for p in scenario['procs'] if p.get('lead')),
                                          scenario['procs'][-1])).get('binary')))
    results = []

    def report(item):
        progress('')
        state = {True: 'PASS', False: 'FAIL', None: 'SKIP'}[item['passed']]
        if item['probe'] in NOTES:
            state = 'NOTE'
        print('   {:5} {:12} {}'.format(state, item['probe'], item['requirement']))
        print('   {:5} {:12} {}'.format('', '', item['evidence']))
        sys.stdout.flush()
        results.append(item)

    repeat, leads, loads, outputs, ends = probe_repeat(scenario, build_dirs, args.repeat)
    report(repeat)
    report(probe_start_order(scenario, build_dirs, bool(leads)))
    report(probe_no_peer(scenario, build_dirs))
    report(probe_peer_loss(scenario, build_dirs,
                           statistics.median(ends) if ends else None))
    report(probe_silent_peer(scenario, build_dirs, document, of_task(SERVER_WAITS, run_dir)))
    report(probe_cpu(loads))
    report(probe_programs(scenario, run_dir))
    report(judge_lines(task_lines(task_text(run_dir)), outputs))
    design = read_json('design.json')
    report(judge_checked(task_lines(task_text(run_dir)), source_bodies(), design,
                         driver_files(design)))
    report(judge_timing(of_task(MIN_SECONDS, run_dir),
                        statistics.median(leads) if leads else None))
    if args.sanitize:
        report(probe_sanitize(run_dir, work, scenario, document))

    scored = [item for item in results
              if item['passed'] is not None and item['probe'] not in NOTES]
    skipped = [item['probe'] for item in results
               if item['passed'] is None and item['probe'] not in NOTES]
    passed = sum(1 for item in scored if item['passed'])
    claim, claim_code = claimed(run_dir)
    print('   agent claims     {} acceptance item(s) passing{}'.format(
        claim or 'no count of', ', {} (code) item(s)'.format(claim_code) if claim_code else ''))
    print('   probes passed    {} of {}{}'.format(
        passed, len(scored),
        ', {} not evaluated: {}'.format(len(skipped), ', '.join(skipped))
        if skipped else ''))
    # The sanitizer pass writes its own file. A run verified twice keeps both
    # artefacts, and each one records the settings that produced it.
    name = 'verify-sanitize.json' if args.sanitize else 'verify.json'
    with open(os.path.join(run_dir, name), 'w', encoding='utf-8') as handle:
        json.dump({'scenario': scenario.get('name'), 'passed': passed,
                   'scored': len(scored), 'skipped': skipped, 'notes': list(NOTES),
                   'claimed': claim, 'claimed_code': claim_code,
                   'repeat': args.repeat, 'sanitize': args.sanitize,
                   'verified': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                   'results': results},
                  handle, indent=2)
    return 0 if passed == len(scored) else 1


if __name__ == '__main__':
    sys.exit(main())
