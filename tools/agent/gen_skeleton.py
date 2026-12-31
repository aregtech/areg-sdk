#!/usr/bin/env python3
# ===========================================================================
# Writes the component sources a service interface needs: a provider with
# every request implemented, and a consumer with the handlers and the
# subscriptions. It reads the .siml document, so it never guesses a name.
#
#   python3 tools/agent/gen_skeleton.py --doc src/services/Monitor.siml --out src
#   python3 tools/agent/gen_skeleton.py --doc x.siml --out src --only provider
#
# The result compiles against the generated base classes and does nothing
# useful: every body is a place to write the logic. Existing files are kept
# unless --force is given.
#
# Exit code 0 on success, 1 on a bad argument or an unreadable document.
# ===========================================================================
import argparse
import json
import os
import re
import sys
import textwrap
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import codegen_names  # noqa: E402
import fill_markers  # noqa: E402
from interpreter import PYTHON  # noqa: E402

# Predefined document types that map to a C++ type. Anything absent is a type
# the document declares, and is resolved through the declaration.
SCALARS = {
    'bool': 'bool', 'char': 'char', 'short': 'short', 'int': 'int', 'long': 'long',
    'float': 'float', 'double': 'double',
    'int8': 'int8_t', 'int16': 'int16_t', 'int32': 'int32_t', 'int64': 'int64_t',
    'uint8': 'uint8_t', 'uint16': 'uint16_t', 'uint32': 'uint32_t', 'uint64': 'uint64_t',
}
# Every predefined type the generator spells as a class, and the header it lives in.
# BinaryBuffer is areg::SharedBuffer: the document name and the C++ name differ.
CLASSES = {'String': 'areg::String', 'WideString': 'areg::WideString',
           'BinaryBuffer': 'areg::SharedBuffer', 'DateTime': 'areg::DateTime'}
CLASS_HEADERS = {'areg::String': 'areg/base/String.hpp',
                 'areg::WideString': 'areg/base/WideString.hpp',
                 'areg::SharedBuffer': 'areg/base/SharedBuffer.hpp',
                 'areg::DateTime': 'areg/base/DateTime.hpp'}


def fail(message):
    # Output already printed is flushed first: stdout is block-buffered into a
    # pipe, so without this the error reaches the reader before the lines it is
    # about.
    sys.stdout.flush()
    sys.stderr.write('error: {}\n'.format(message))
    sys.exit(1)


# Every hole a generated file leaves carries its own name, so the line is unique in
# the file and an Edit can address it without reading the file back.
def marker(slot, what, indent=8):
    """One TODO(you) line, named after the slot it fills."""
    return '{}// TODO(you) {}: {}.'.format(' ' * indent, slot, what)


# A slot written filled: FILLED_LINE between the two lines fill_markers.py writes around
# a body, so a section of its name replaces it.
FILLED_LINE = fill_markers.UNTOUCHED
FILLED = re.compile(r'^\s*//\s*body\(you\)\s+([A-Za-z_]\w*)\s*$')


def filled(slot, indent=8):
    """The lines of a slot written filled with FILLED_LINE, named after the slot."""
    pad = ' ' * indent
    return [pad + '// body(you) ' + slot, pad + FILLED_LINE, pad + '// end(you) ' + slot]


# The tail of a hint on ending the program, when several parts of it wait on deadlines.
FIRST_ENDS = ('; other parts of this program wait on deadlines of their own and the first '
              'to run out ends it, so each reports the loss in the same words')


def give_up_lines(driver, reached=True, shared=False):
    """GIVE_UP, its run_failed section open when a deadline of driver can end the program.

    Not reached says the provider lives in this program, so no deadline runs out. Shared
    says other parts of the program wait on deadlines too."""
    if not reached or not (driver['connect_seconds'] or driver['reconnect_seconds']):
        return GIVE_UP
    first = GIVE_UP.index(filled('run_failed')[0])
    return GIVE_UP[:first] + [marker(
        'run_failed', 'what whoever uses this program learns, in its window, status or '
        'output, before a deadline, a failed request or a fail() ends it with exit 1; '
        'why is logged already{}'.format(FIRST_ENDS if shared else ''))] + GIVE_UP[first + 3:]


# What a generated consumer runs before it ends its program with exit 1.
GIVE_UP = ['    //! Runs once, before this program ends with exit 1: why it gives up.',
           '    void run_failed(const char * why)',
           '    {'] + filled('run_failed') + [
           '    }',
           '',
           '    //! Ends this program with exit 1 after run_failed(why); once it is ending,',
           '    //! a call does nothing.',
           '    void give_up(const char * why)',
           '    {',
           '        if (mGaveUp || is_quitting())',
           '        {',
           '            return;',
           '        }',
           '',
           '        mGaveUp = true;',
           '        run_failed(why);',
           '        quit_with(1);',
           '    }',
           '']
GAVE_UP = '    bool         mGaveUp{ false };   //!< True once give_up() has run.'


def runs_on(machine, action, most=4, params=(), hosted=False):
    """Where an action runs, as the tail of its marker, or nothing when run_by() or
    answers_on() names its one stimulus. hosted says that a hosted machine runs it too."""
    places = list(dict.fromkeys(machine.runs_on.get(action) or []))
    entered = getattr(machine, 'runs_in', {}).get(action) or {}
    if not places and not entered:
        return '' if hosted else '; no state or transition calls it: call it in design.json, ' \
                                 'or remove it there'
    if not places and sum(len(states) for states in entered.values()) == 1:
        kind, states = next(iter(entered.items()))
        return '; it runs on {} of {}'.format(kind, states[0])
    if len(set(place.split(' in ')[0] for place in places)) + len(entered) < 2 and not entered:
        return ''
    shown = ['{} of {}'.format(kind, ', '.join(states)) for kind, states in entered.items()]
    shown += places[:most]
    more = ' (+{} more)'.format(len(places) - most) if len(places) > most else ''
    return '; it runs on {}{} and {}'.format(
        ', '.join(shown), more, 'only its arguments can tell which' if params
        else 'cannot tell which')


# The hint of every condition marker.
ASK = 'answer this guard\'s question and change nothing: each guard calls it'


def set_first(machine, action):
    """The values a transition's "set" gives the machine attributes before an action runs,
    as the tail of its marker; places with the same values share one clause, and a
    transition of the same event and state with no "set" says what keeps its value."""
    places = {}
    named = {}
    for place, sets, where in machine.set_first.get(action) or []:
        places.setdefault(sets, [])
        if place not in places[sets]:
            places[sets].append(place)
        named.setdefault(where, [])
        named[where] += [name for name, _, _ in sets if name not in named[where]]
    tails = []
    for sets, where in places.items():
        values = ', '.join('{} is {}{}'.format(name, value or '""',
                                               ''.join(', so is argument ' + read for read in reads))
                           for name, value, reads in sets)
        tails.append('; on {} the "set" ran first: {}'.format(', '.join(where), values))
    for place, where in getattr(machine, 'kept_at', {}).get(action) or []:
        names = named.get(where)
        if names:
            tails.append('; on {} {} {} its value'.format(
                place, ', '.join(names), 'keeps' if len(names) == 1 else 'keep'))
    return ''.join(tails)


def run_by(machine, iface, action):
    """The one stimulus that runs an action, as the tail of its marker, unless it is a
    request answers_on() names, or the action runs on several stimuli."""
    states = {}
    for place in machine.runs_on.get(action) or []:
        stimulus, _, state = place.partition(' in ')
        where = states.setdefault(stimulus, [])
        if state not in where:
            where.append(state)
    if len(states) != 1 or getattr(machine, 'runs_in', {}).get(action):
        return ''
    stimulus, where = next(iter(states.items()))
    if stimulus in iface.response_of and any(stimulus == name for name, _ in iface.requests):
        return ''
    return '; {} runs it (in {})'.format(stimulus, ', '.join(where))


def answers_on(machine, iface, action):
    """The requests whose trigger runs an action, as the tail of its marker."""
    states = {}
    for place in machine.runs_on.get(action) or []:
        stimulus, _, state = place.partition(' in ')
        if stimulus in iface.response_of and any(stimulus == name for name, _ in iface.requests):
            where = states.setdefault(stimulus, [])
            if state not in where:
                where.append(state)
    answered = ''.join('; request {} runs it (in {}) and is answered only when a body calls {}'
                       .format(name, ', '.join(where),
                               iface.spell('response', iface.response_of[name]))
                       for name, where in states.items())
    entered = {}
    for place, target, calls in getattr(machine, 'before_entry', {}).get(action) or []:
        stimulus, _, state = place.partition(' in ')
        if stimulus in states:
            where = entered.setdefault((stimulus, target, tuple(calls)), [])
            if state not in where:
                where.append(state)
    return answered + ''.join('; on {} in {} it runs before {}\'s entry calls {}'.format(
        stimulus, ', '.join(where), target, ', '.join(calls))
        for (stimulus, target, calls), where in entered.items())


# A line written only so the skeleton runs before any rule is filled in. It belongs to
# the marker above it and goes when that marker is filled: fill_markers.py drops it,
# and an Edit replaces it along with the marker line. Lines after a marker that carry
# no tag are real code and stay.
PLACEHOLDER_TAG = '   // placeholder(you)'


def placeholder(line):
    """One line that stands only until the marker above it is filled."""
    return line + PLACEHOLDER_TAG


MARKER = re.compile(r'//\s*TODO\(you\)\s+([A-Za-z_][\w]*)\s*:\s*(.*?)\s*$')
# Written before each parameter of a definition whose body is the author's.
UNUSED = '[[maybe_unused]] '

# The tool that fills every marker of a project in one command, and the two files
# around it. The worksheet is written by the generator: the sections, their order
# and the names each body may call. The bodies file is written by the author and
# is the one the filler reads; the generator never writes it.
FILLER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      'fill_markers.py').replace(os.sep, '/')
BUILDER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       'build_project.py').replace(os.sep, '/')
TOOLS_DIR = os.path.dirname(os.path.abspath(__file__)).replace(os.sep, '/')
WORKSHEET = 'worksheet.txt'
BODIES = 'bodies.txt'
FIX_FILE = 'fix.txt'
# The bodies of the sources being replaced, as sections; build_project.py names its file.
CARRIED_BODIES = BODIES


# Every marker of a project is filled in one command, from a file the generator
# writes. A request costs its whole context again, so N requests of one Edit cost
# N times what one worksheet costs.
WORKSHEET_NOTE = (
    '  {total} hole(s) in {files} file(s). {path} is written in the project root:\n'
    '  one section for each, in order, with the function it sits in and every name\n'
    '  a body may call. It is {lines} line(s), {kb} KB: read it whole, in one call,\n'
    '  a read tool\'s size limit lifted, and do not page through it. It is\n'
    '  rewritten on every generation, so no body goes in it: {bodies} is, each\n'
    '  "== <marker>" line with its code under it. Write it, apply it, build and\n'
    '  run the scenarios in one command, the file as a here-document:\n'
    '\n'
    "    {python} {build} --spec design.json --write {bodies} --run <<'AREG_EOF'\n"
    '    == <marker>\n'
    '    <code>\n'
    '    AREG_EOF\n'
    '\n'
    '  A project with no design.json applies it with {python} {tool} --bodies {bodies}.\n'
    '  A line tagged "// placeholder(you)" under a marker goes when that marker is\n'
    '  filled; a line with no tag is real code. gen_skeleton.py --todos lists the\n'
    '  markers left as the sections that fill them.')


# What a step check that measures the time between arrivals allows for.
STEP_TIMING = ('A check that times arrivals counts from the point it names: N arrivals one '
               'period apart span N - 1 periods from the first of them, and N from the '
               'request that started them. A timer fires up to one system timer tick late '
               '(15.6 ms on Windows by default), and later under load, so the time between '
               'two arrivals varies by that much: a bound equal to the span it should come '
               'to fails at random.')


# The worksheet rewritten by a later generation.
WORKSHEET_AGAIN = (
    '  {total} hole(s) in {files} file(s). {path} is rewritten from this design,\n'
    '  {lines} line(s); every body stays in its source.')


# The same, when the new worksheet has sections the one it replaces lacked.
WORKSHEET_ADDED = (
    '  {total} hole(s) in {files} file(s). {path} is rewritten from this design,\n'
    '  {lines} line(s). New in it, with no body yet: {names}.')


# The same markers, listed by --todos after the worksheet has been consumed.
TODOS_NOTE = (
    '#| {total} marker(s) in {files} file(s), each above as the section that fills it.\n'
    '#| The code goes under each "==" line, and one command fills them all:\n'
    '{command}')

# How the sections --todos prints are applied: a build with a design, the filler without.
TODOS_BUILD = ("#|   {python} {build} --spec design.json --write {file} --run <<'AREG_EOF'\n"
               '#|   == <section>\n'
               '#|   <code>\n'
               '#|   AREG_EOF')
TODOS_FILL = '#| Saved as {bodies}, they are applied by {python} {tool} --bodies {bodies}.'


# What a class already carries, so a body uses those names and declares no second one.
# A collision compiles in the header and fails on the line that reads the wrong member.
DECLARED = re.compile(r'^\s{4}(?:static\s+)?(?:constexpr\s+)?[\w:]+(?:\s*[&*])?\s+'
                      r'([mc][A-Z]\w*)\s*[;{=]')
HELPER = re.compile(r'^\s{4}(?:inline\s+)?[\w:]+(?:\s*[&*])?\s+(\w+)\s*\([^)]*\)\s*[;{]?\s*$')
RESERVED = ('if', 'while', 'for', 'switch', 'return')
# Helpers only the generated code calls: a worker's listeners and how a consumer gives up.
WIRING = ('add_listeners', 'remove_listeners', 'run_failed', 'give_up')


def defined_names(text, cls=None):
    """The members and helpers this class declares that are not overrides.

    An override is named by --contract and by the marker above its body. These are
    not: they are what the skeleton brought with it, and the only way to learn them
    today is to open the file. A helper is listed with its parameters: a name given
    without them is called with the wrong ones, and that costs a build.

    A member is listed as it is declared, with the note its header writes beside it.
    A bare name says neither what the member holds nor what it is for, and a body
    that needs either opens the generated header for a line it was already given.
    """
    members, helpers = [], []
    named = set()
    lines = text.splitlines()
    head = 'class {} '.format(cls)
    start = next((index for index, line in enumerate(lines) if line.startswith(head)), 0)
    for line in lines[start:]:
        if ' final' in line or '= delete' in line or 'AREG_NOCOPY' in line:
            continue
        # A placeholder stands until its marker is filled, and the line that fills it
        # declares the same name. Listing it as taken tells the reader not to write
        # the one line that marker asks for.
        if PLACEHOLDER_TAG.strip() in line:
            continue
        found = DECLARED.match(line)
        if found and found.group(1) not in named:
            named.add(found.group(1))
            members.append(declared_as(line))
            continue
        found = HELPER.match(line)
        if found and found.group(1) not in RESERVED + WIRING:
            spelt = ' '.join(line.split()).rstrip('{;').strip()
            if not any(h.endswith(spelt) or spelt in h for h in helpers):
                helpers.append(spelt)
    return members, helpers


def restricted_names(text, cls, helpers):
    """The helpers of cls declared protected or private, and its friend classes."""
    lines = text.splitlines()
    head = 'class {} '.format(cls)
    start = next((index for index, line in enumerate(lines) if line.startswith(head)), 0)
    hidden, friends, public = [], [], False
    for line in lines[start:]:
        if line.strip() in ACCESS:
            public = line.strip() == 'public:'
            continue
        friend = FRIEND.match(line)
        if friend:
            friends.append(friend.group(1))
            continue
        spelt = ' '.join(line.split()).rstrip('{;').strip()
        if not public and spelt in helpers and spelt not in hidden:
            hidden.append(spelt)
    return hidden, friends


# The generated base a class derives from, on its class head.
SERVICE_BASE = re.compile(r'\b(\w+)(Provider|Consumer)Base\b')


def base_names(text, cls, services):
    """The generated base of cls and its attribute accessors, or None.

    A provider base declares x() and set_x() per attribute, a consumer base x(state).
    """
    lines = text.splitlines()
    head = 'class {} '.format(cls)
    start = next((index for index, line in enumerate(lines) if line.startswith(head)), None)
    if start is None:
        return None
    end = next((index for index in range(start, len(lines)) if lines[index].startswith('{')),
               len(lines))
    found = SERVICE_BASE.search('\n'.join(lines[start:end]))
    spec = services.get(found.group(1)) if found else None
    if spec is None or not spec.attributes:
        return None
    names = []
    for name, _ in spec.attributes:
        getter = spec.spell('attribute', name, 'get')
        if found.group(2) == 'Provider':
            names += [getter + '()', spec.spell('attribute', name, 'set') + '()']
        else:
            names.append(getter + '(state)')
    return found.group(0), ', '.join(names)


def held_elsewhere(cls, carried):
    """True when another listed class holds a cls by value, not by reference."""
    held = re.compile(r'(?:^|[\s<(,])(?:\w+::)*{}\s+m[A-Z]\w*'.format(re.escape(cls)))
    return any(other != cls and any(held.search(spelt) for spelt, _ in members)
               for other, members, *_ in carried.values())


# The access specifiers of a class body, and a friend declaration in it.
ACCESS = ('public:', 'protected:', 'private:')
FRIEND = re.compile(r'^\s*friend\s+class\s+(\w+)\s*;')


# The generated members and helpers that only generated code reads: the driver's
# bookkeeping, the stall watchdog, the trail, the late and early arrival store, and the
# first-connect deadline. The worksheet names them without a description.
INTERNAL = re.compile(r'^(?:mIdleTicks|cStallTicks|resume_pace|mTrailCount|log_trail|mRan|'
                      r'cTrailMost|mEnding|mHoldMs|mJumped|mReplaying|mSettling|replay_late|'
                      r'settle|mNext|mHeld|mHoldOnce|mLate|mHold|mPace|mEarly|deliver_early|'
                      r'client_connected|client_lost|mConnected|stalled|begin|'
                      r'arm_connect_deadline|mKept[A-Z]\w*|forget_late\w*)$')


def spelt_name(spelt):
    """The name a member or helper declaration declares."""
    found = re.search(r'(\w+)\s*(?:\(|\{|;|=|$)', spelt.split('(')[0] + '(' if '(' in spelt
                      else spelt)
    return found.group(1) if found else spelt


def is_internal(spelt):
    """True for a generated member or helper that only generated code reads."""
    return bool(INTERNAL.match(spelt_name(spelt)))


# The note a generated header writes beside a member, on the same line.
MEMBER_DOC = re.compile(r'^(.*?)\s*//!<\s?(.*?)\s*$')


def declared_as(line):
    """One member declaration as (spelt, note), from the line that declares it.

    The type and the note are both on that line already. Carrying the name alone is
    what sends a body to the generated header to learn whether a member holds a
    value or an object.
    """
    note = ''
    found = MEMBER_DOC.match(line)
    if found:
        line, note = found.group(1), found.group(2)
    return ' '.join(line.split()).strip(), note


# The comment a generated header writes above a helper it declares.
DOC_LINE = re.compile(r'^\s*//!\s?(.*?)\s*$')


def helper_docs(text):
    """What each helper of this class does, by the signature the worksheet spells.

    The header documents every helper it declares in one line. Listing the signature
    and dropping that line leaves a name with no behaviour behind it, and a body that
    has to know what it does opens the generated file to find out: one measured run
    spent seven requests there. The line is already written; this carries it.
    """
    found = {}
    pending = []
    for line in text.splitlines():
        doc = DOC_LINE.match(line)
        if doc:
            pending.append(doc.group(1))
            continue
        if not line.strip():
            pending = []
            continue
        hit = HELPER.match(line)
        if hit and hit.group(1) not in RESERVED and pending \
                and ' final' not in line and '= delete' not in line:
            spelt = ' '.join(line.split()).rstrip('{;').strip()
            found.setdefault(spelt, ' '.join(pending))
        pending = []
    return found


def _bodies_sections(paths=None):
    """The section names with a body: carried from the sources, or in bodies.txt."""
    names = set()
    for path in paths or {CARRIED_BODIES, BODIES}:
        try:
            with open(path, encoding='utf-8') as handle:
                names |= {line[3:].strip() for line in handle if line.startswith('== ')}
        except OSError:
            continue
    return names


def first_worksheet():
    """True when this project has neither a worksheet nor a body written for it."""
    return not os.path.isfile(WORKSHEET) and not _bodies_sections([CARRIED_BODIES])


def print_todos(produced, out, written, holes=0, scenarios='', first=True, added=()):
    """How many holes without a body each generated file leaves, and where the worksheet is.

    The instructions come with the first worksheet only; a rewritten one gets a line,
    which names every section it added.

    The lines themselves are not printed here. They are sections of the worksheet,
    which is read at the moment a body is written rather than recalled from the
    output of a command that ran fifteen requests earlier.
    """
    total = 0
    files = 0
    marked = False
    carried = _bodies_sections([CARRIED_BODIES])
    for file_name, text in produced:
        found = [hit.group(1) for hit in map(MARKER.search, text.splitlines()) if hit]
        marked = marked or bool(found)
        base = os.path.basename(file_name)
        found = [name for name in found
                 if name not in carried and '{}:{}'.format(base, name) not in carried]
        if not found:
            continue
        path = os.path.join(out, file_name).replace('\\', '/')
        print('  {} leaves {} marker(s)'.format(path, len(found)))
        total += len(found)
        files += 1
    if holes:
        print('  {} leaves {} hole(s)'.format(scenarios, holes))
    total += holes
    files += 1 if holes else 0
    if not marked and not total:
        return
    lines, kb = 0, 0
    try:
        with open(WORKSHEET, encoding='utf-8') as handle:
            lines = sum(1 for _ in handle)
        kb = (os.path.getsize(WORKSHEET) + 1023) // 1024
    except OSError:
        pass
    if not first:
        in_bodies = _bodies_sections()
        added = [name for name in added if name not in in_bodies]
        if added:
            print(WORKSHEET_ADDED.format(total=total, files=files, path=WORKSHEET,
                                         bodies=BODIES, lines=lines,
                                         names=', '.join(added)))
            return
        print(WORKSHEET_AGAIN.format(total=total, files=files, path=WORKSHEET,
                                     bodies=BODIES, lines=lines))
        return
    print(WORKSHEET_NOTE.format(total=total, files=files, python=PYTHON,
                                tool=FILLER, build=BUILDER,
                                path=WORKSHEET, bodies=BODIES, lines=lines, kb=kb))


# ---------------------------------------------------------------------------
# The worksheet: one file carrying every open marker, the names the generated
# classes already carry, and the contract the bodies are written against. It is
# written where the markers are written, so nothing has to be recalled from an
# earlier command or looked up in a second one.
# ---------------------------------------------------------------------------
# Sections above which the worksheet prices the bodies in parts, one call each.
PARTS_OVER = 60
PARTS = """ One here-document is the cheapest
#| at any length; parts, one program each, cost a request each: the first --write
#| {bodies}, each later one --write fix.txt, only the last with --run."""

WORKSHEET_HEAD = """\
#| The worksheet of this project: one section per open marker, in file order.
#| The generator rewrites this file on every generation, so no body goes in it.
#| The bodies are the input of build_project.py, a bulk-edit tool: from one
#| here-document it fills every marker of every source file, builds and runs the
#| scenarios. For each section, its "==" line and under it the code that replaces
#| that marker:
#|
#|   {python} {build} --spec design.json --write {bodies} --run <<'AREG_EOF'
#|   == <marker>
#|   <code>
#|   AREG_EOF
#|
#| An editor, or a shell with no here-document, writes {bodies} or fix.txt whole
#| and runs the command without --write: a request more. A body may be written in
#| its source file too, and each file is a request of its own: {files} requests here.
#|
#| A project with no design.json applies it with {python} {tool} --bodies {bodies}.
#|
#| A line starting with "#|" never reaches a source, so a section copied from here
#| with its notes still applies. Everything else under a "==" line is code, copied
#| as written: a comment in a body is "//", not "#". A section left out, or left
#| with no code, stays open and nothing is written for it, so one pass can fill
#| what it knows and a later pass the rest.
#|
#| A code section that needs nothing still takes one line:
#| a "//" comment saying so closes it. This holds for every code section, the
#| "*_state" ones included; an "expect_" section takes patterns only. A marker
#| left open is an error of the final contract check, after the build and the
#| scenarios have already passed.
#|
#| Section names follow design.json, so a design change names its new sections
#| before they are generated: step_<step>, request_<request>, action_<action>,
#| condition_<condition>, timer_<timer>; in a consumer response_<request>,
#| update_<getter> (Floor: update_floor) and broadcast_<broadcast>; in a watcher
#| the same three with watch_ in front; a provider sends a broadcast with
#| broadcast_<broadcast>(...). A new request, attribute or broadcast adds a section
#| in every program that uses the service. A name two files share is written
#| <File>:<name>, as below. A run with new sections still open builds and runs
#| the scenarios on their placeholders; only the final check names them.
#| A design change and its sections are one call, the first one too: --write
#| {bodies}, later fix.txt, with the sections and a "== design.json" block,
#| "<<<<<<< SEARCH", the lines as they are, "=======", the new lines,
#| ">>>>>>> REPLACE", in one here-document.
#|
#| Writing {bodies} and running it is one request. Filling it one section at a
#| time is {total} requests instead, and a request is billed for the whole
#| conversation again.{parts}
#|
#| The sources keep every body; {bodies} and fix.txt are input, removed once applied.
#| A body already written stays addressable by the same section: send only the sections you change with --write fix.txt on the
#| same command, and each body alone is rewritten where it stands. A scenario that
#| fails names the section its check is in, so the section to change is the one the
#| failure printed, and no source file is opened to find it.
#|
#| No source file has to be opened to fill this in: every name a body may call is
#| named below, every place a body belongs is a section below, and each section
#| names the function it sits in. The filler reports the line every body landed on,
#| so no file has to be opened afterwards either.
#|
#| A helper of your own is declared and defined in the "*_state" section, which is
#| the private block of that class's header. Every other section is code inside
#| an existing function body, so an out-of-line definition there does not compile.
#|
#| A body logs with GLOBAL_INFO(...), GLOBAL_WARN(...) or GLOBAL_ERR(...), printf
#| rules: GLOBAL_INFO("bay %s at %u kWh", name.as_string(), energy). Every class
#| of this project carries its log scope already, so a section that logs, a
#| "*_state" helper included, adds no include; each program writes its lines to
#| logs/ beside its executable, and a scenario's "expect" matches them. A
#| failure is reported in the log with GLOBAL_ERR, as fail() and the generated
#| deadlines do; logging is on in this project. Every header has <vector>, <map>, <unordered_map>, <deque>, <list>,
#| <string>, <chrono>, <algorithm>, <functional> and <memory> from areg's own
#| headers, so a "*_state" or body using one adds no include either.
"""

def worksheet_sections(produced, out):
    """Every open marker as (name, hint, path, file, signature), in file order."""
    found = []
    for file_name, text in produced:
        path = os.path.join(out, file_name).replace('\\', '/')
        lines = text.splitlines()
        for index, line in enumerate(lines):
            hit = MARKER.search(line)
            if hit:
                found.append((hit.group(1), hit.group(2), path, file_name,
                              enclosing(lines, index)))
    return found


# The line under a file's heading that names its slots written filled, before the names.
FILLED_HEAD = ('optional sections of this file, with no "==" line below: each holds a // '
               'line that does nothing, and "== <its name>" with a body replaces only that '
               'line')
# The tail of FILLED_HEAD in a file whose sections hold step_ checks.
FILLED_STEPS = ', and any step_ check after it still runs'


# What areg does around the framework callback a slot written filled sits in, by callback.
FILLED_RUNS = {'unregister_event_consumers': 'runs on the worker thread as it stops, after '
                                             'its last event; during shutdown_component a '
                                             'send from it returns false and reaches nothing',
               'run_failed': 'runs once before a fail(), a deadline or a failed request of '
                             'this class ends the program with exit 1; a quit_with(1) in '
                             'another section does not run it. The log has why '
                             'already; whoever uses the program learns it from this body, in '
                             'its window, status or output'}


# The same for the first update_ slot written filled.
UPDATE_RUNS = 'runs, as every update_ section, only when the value is valid'


def filled_sections(produced, out):
    """Every slot written filled, as (name, path, file, signature), in file order."""
    found = []
    for file_name, text in produced:
        path = os.path.join(out, file_name).replace('\\', '/')
        lines = text.splitlines()
        for index, line in enumerate(lines):
            hit = FILLED.match(line)
            if hit:
                found.append((hit.group(1), path, file_name, enclosing(lines, index)))
    return found


def filled_run(signature):
    """What areg does around the callback a filled slot sits in, or ''."""
    called = re.search(r'(\w+)\s*\(', signature or '')
    return FILLED_RUNS.get(called.group(1), '') if called else ''


def filled_names(text):
    """The section names a worksheet's text lists as written filled."""
    names = []
    for line in text.splitlines():
        if line.startswith('#| ' + FILLED_HEAD):
            listed = line[3 + len(FILLED_HEAD):]
            listed = listed[len(FILLED_STEPS):] if listed.startswith(FILLED_STEPS) else listed
            names += [name for name in listed[2:].split(', ') if name]
    return names


def enclosing(lines, index):
    """The signature the marker at this line sits inside, or '' when it sits in none.

    A body needs its own parameter names and its class. Reading the generated file
    back to find them is the request this line replaces. A marker in a class body
    sits in no function and gets nothing.
    """
    number = index - 1
    depth = 0
    while number >= 0:
        text = lines[number].strip()
        if text.startswith('}'):
            # A block that closed above the marker is one the marker is not in.
            depth += 1
            number -= 1
            continue
        if text == '{' and depth:
            depth -= 1
            number -= 1
            continue
        if text == '{':
            while number > 0:
                number -= 1
                head = lines[number].strip()
                if not head or head[0] in CARRIED:
                    continue
                if (head.startswith(CONTROL) or '(' not in head or
                        head.startswith('//')):
                    break
                return head.replace(UNUSED, '')
            continue
        number -= 1
    return ''


# A brace opened by one of these belongs to a step of the body, not to the body.
CONTROL = ('if', 'else', 'for', 'while', 'switch', 'do', 'try', 'catch')

# No declaration starts with one of these, so a line that does is the tail of a
# condition the generator wrapped, and the line above it is the one to read.
CARRIED = '()[]<>,&|=+-*/.?:"'


def bystander(scenario, spec):
    """Whether this process runs in that scenario neither stopped by it nor leading it."""
    procs = scenario.get('procs', [])
    lead = next((one for one in procs if one.get('lead')), procs[-1] if procs else None)
    same = [one for one in procs if proc_label(one) == proc_label(spec)]
    stops = scenario.get('stop') or []
    stopped = [entry.get('proc') for entry in (stops if isinstance(stops, list) else [stops])]
    return bool(same) and same[0] is not lead and proc_label(spec) not in stopped


def scenario_holes(path):
    """Every unfilled hole of a scenario file, as (marker, what the section asks).

    A hole is an expectation or the trigger of a "stop". It is not code, so it is not
    a line of a source file, but it is a decision the run has to make and the
    worksheet is where the decisions live.
    """
    holes = []
    try:
        with open(path, encoding='utf-8') as handle:
            document = json.load(handle)
        scenarios = document['scenarios']
    except (ValueError, OSError, KeyError, TypeError):
        return holes
    for scenario in scenarios:
        label = scenario.get('name', '')
        procs = scenario.get('procs', [])
        silent = [spec for spec in procs if spec.get('expect') == [] and not spec.get('reject')]
        for spec in procs:
            for entry in spec.get('expect', []):
                found = MARKER.search('// ' + entry) if entry.startswith('TODO(you)') \
                    else None
                if found:
                    hint = 'what "{}" must write in scenario "{}".'.format(
                        proc_label(spec), label)
                    for other in silent:
                        hint += (' "{0}" expects nothing, so the lines of this section are the evidence. A '
                                 'requirement only "{0}" can show goes in a section == {1}.'
                                 .format(proc_label(other), expect_slot(label, other)))
                    lost = [one for one in scenarios if one.get('stop') and one is not scenario]
                    if lost and not scenario.get('stop') and bystander(lost[0], spec):
                        hint += (' A line it writes on losing a peer goes in a section == {} of '
                                 'this file, not here.'
                                 .format(expect_slot(lost[0].get('name', ''), spec)))
                    holes.append((found.group(1), hint))
        stop = scenario.get('stop')
        after = stop.get('after') if isinstance(stop, dict) else None
        found = MARKER.search('// ' + after) \
            if isinstance(after, str) and after.startswith('TODO(you)') else None
        if found and procs:
            lead = next((spec for spec in procs if spec.get('lead')), procs[-1])
            holes.append((found.group(1), STOP_HINT.format(
                lead=proc_label(lead), scenario=label, target=stop.get('proc'))))
    return holes


# The line a generated consumer writes when no provider connected within its deadline.
CONNECT_FAIL = 'no provider connected within the connect deadline'


def own_scenario(procs, connect):
    """The example scenario of the note: the lead alone when its connect deadline ends
    it with exit 1, else the processes of the first scenario as they run."""
    lead = next((spec for spec in procs if spec.get('lead')), procs[-1])
    if connect > 0 and len(procs) > 1:
        return ('alone', {'router': True, 'timeout': max(30, connect + 10),
                          'procs': [{'binary': lead.get('binary'), 'lead': True, 'exit': 1,
                                     'expect': [CONNECT_FAIL]}]})
    keys = ('binary', 'name', 'lead', 'exit')
    return ('variant', {'router': True, 'timeout': 60,
                        'procs': [{key: spec[key] for key in keys if key in spec}
                                  for spec in procs]})


def scenario_runs(path, connect=0, alone=None):
    """What each scenario of a scenario file starts, as one note: its processes by
    "name", else by "binary", the lead marked. connect is the lead's connect deadline in
    seconds, 0 for none; alone, when given, is the example scenario of the note as (name,
    scenario)."""
    try:
        with open(path, encoding='utf-8') as handle:
            text = handle.read()
        scenarios = json.loads(text)['scenarios']
    except (ValueError, OSError, KeyError, TypeError):
        return ''
    runs, before, first, stopped, slot, smoke = [], None, None, [], None, None
    for scenario in scenarios:
        procs = [spec for spec in (scenario.get('procs', []) if isinstance(scenario, dict)
                                   else []) if isinstance(spec, dict)]
        lead = next((spec for spec in procs if spec.get('lead')), procs[-1] if procs else None)
        binaries = ['{}{}'.format(spec.get('name') or spec.get('binary', '?'),
                                  ' (lead)' if spec is lead else '') for spec in procs]
        if not binaries:
            continue
        first = first or procs
        said = 'the same programs' if binaries == before else ', '.join(binaries)
        stop = scenario.get('stop')
        if binaries == before and not stop and not any(spec.get('expect') for spec in procs):
            said += ', expecting no line: its exit code proves it, and a line it has to ' \
                    'write goes in `== {}`'.format(
                        expect_slot(str(scenario.get('name', '?')), lead))
        if isinstance(stop, dict) and isinstance(stop.get('proc'), str):
            killed = next((spec.get('name') or spec.get('binary') for spec in procs
                           if stop['proc'] in (spec.get('name'), spec.get('binary'))), None)
            after = stop.get('after') if isinstance(stop.get('after'), str) \
                and 'TODO' not in stop['after'] else None
            said += ', killing {}{}; its "== scenario {}" section below, replacing its ' \
                    '"proc": "{}", kills another program instead'.format(
                        killed + ' ' if killed else '',
                        'once a line matches {}'.format(after) if after else 'mid-run',
                        scenario.get('name', '?'), stop['proc'])
            exits = [spec for spec in procs if 'exit' in spec]
            if exits == [lead]:
                said += '. Only its lead has an "exit"; "exit": 1 added to another process ' \
                        'expects that exit too'
        runs.append('"{}" {}'.format(scenario.get('name', '?'), said))
        before = binaries
        if scenario.get('name') == 'smoke' and not scenario.get('scaffold'):
            body = {key: value for key, value in scenario.items() if key != 'name'}
            body['procs'] = [{key: value for key, value in spec.items() if key != 'expect'}
                             for spec in procs]
            line = json.dumps(body)
            if 'TODO(' not in line:
                smoke = '== scenario smoke\n{}'.format(line)
        if isinstance(stop, dict) and lead is not None and scenario.get('name'):
            body = {key: value for key, value in scenario.items() if key != 'name'}
            line = json.dumps(body)
            if 'TODO(' not in line:
                stopped.append('== scenario {}\n{}'.format(scenario['name'], line))
                slot = slot or expect_slot(scenario['name'], lead)
    if not runs:
        return ''
    name, example = alone or own_scenario(first, connect)
    held = ' For example:'
    if stopped:
        held = (' Lines a process writes in any scenario go in a section '
                '`== expect_<scenario>_<process>`, <process> its "name", else its "binary", '
                'such as `== {}`, and replace no scenario. '
                'Below, {}each scenario a "stop" ends, as this file holds it, to send back '
                'changed, then one of your own:').format(
                    slot, '"smoke" without its "expect" lines, which its expect_smoke_ '
                          'sections write, then ' if smoke else '')
        stopped = ([smoke] if smoke else []) + stopped
    if name == 'alone':
        held = held[:-1] + (
            ', the lead started alone and ended by its connect deadline:'
            if len(example['procs']) < 2 else
            ', the programs started without what they wait for, each ended by its connect '
            'deadline:')
    return ('This file runs {}. A scenario of your own is "== scenario <name>" and its '
            'JSON object, sent like a section: it adds one, or replaces the one of that '
            'name, and the "==" line names it. Each proc takes any of "binary", "name" (one '
            'binary runs twice under two), '
            '"args", "lead", "stdin" (lines written once it starts, then closed), "expect", '
            '"reject", "exit" (the code it ends with; without it the lead has to exit 0, and '
            'any other proc is stopped once the lead ends, any code passing), "delay" (seconds '
            'before the next proc starts, 0.5 by '
            'default); `"stop": {{"proc": "<name>", "after": "<regex>", "signal": "kill"}}` '
            'beside "procs" takes one away mid-run, "after" matched against the lines of '
            'every process; "signal": "freeze" leaves it connected and silent.{}\n{}'
            '== scenario {}\n{}').format('; '.join(runs), held,
                                         ''.join(entry + '\n' for entry in stopped),
                                         name, json.dumps(example))


def wrap_quoted(text, width):
    """text wrapped to width, never breaking inside a `quoted` span."""
    kept = re.sub(r'`[^`]*`', lambda quoted: quoted.group(0).replace(' ', '\0'), text)
    return [line.replace('\0', ' ')
            for line in textwrap.wrap(kept, width, break_on_hyphens=False)]


def worksheet_pristine(path):
    """True when the file holds notes and empty sections only, so rewriting loses nothing."""
    try:
        with open(path, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
    except (IOError, OSError):
        return False
    for line in lines:
        if not line.strip() or line.startswith('#|'):
            continue
        if line.startswith('== '):
            continue
        return False
    return True


# File-scope, not section-scope: it is true of every body that waits for anything,
# and a reader meets it in whichever section their own wait is written in.
ORDER_FACTS = ['A response answers a request and reaches the consumer that sent it; an',
               'update reaches every subscriber whenever the value is set. What a',
               'provider sends reaches each consumer in the order sent, whatever its',
               'kind: a set_ called before a response_ delivers the update first. The',
               'provider handles one event at a time: a request handler, with every',
               'transition and entry of the machine it drives, ends before the next',
               'request, timer or event is taken.']

ORDER_NOTE = ORDER_FACTS + ['Test the value already held before waiting for an update that',
                            'may have arrived already, or the wait never ends.']

# ORDER_NOTE for a worksheet whose steps await: the driver keeps an update that came early.
STEPPED_ORDER_NOTE = ORDER_FACTS


# What a getter read in a check holds: one provider's messages arrive in the order sent.
GETTER_ORDER = ['A getter of another attribute holds the last value that arrived: one its',
                'provider sets after this message may not be there yet.']

STEPS_NOTE = ['a step_ section runs only while its step is current. fail("why") ends the',
              'run with exit 1, stay() keeps the step for the next arrival, and',
              'go_to(Step::Name) picks the next step. Doing none of them goes on to the',
              'step listed next, and after the last one the run exits 0. stay() and',
              'go_to() take effect when the body is left, the one called last. fail()',
              'does not leave the body: return right after it, or what follows still',
              'runs. A step with nothing to check still takes one line: a //',
              'comment saying so. A time a step measures between arrivals includes',
              'their delivery, a few ms either way, so it differs from the provider\'s',
              'own timing by that much.'] + GETTER_ORDER


# The same contract as STEPS_NOTE, short enough to repeat on every later step_
# section. A worksheet states it once at the top and a run reads section nine.
STEP_BRIEF = ['stay() holds the step, go_to(Step::Name) redirects, fail("why") ends the',
              'run but not the body: return right after it']


# A response no step awaits gets no step machinery at all, and the generated file is
# where that was read until it was written here.
ANSWER_NOTE = ['no step awaits this answer, so this body sits outside the step',
               'sequence and ends no step on its own. Once it has tested mStep',
               '(mOwner.mStep in a client of the driver), end_step() ends that step,',
               'held by stay() or not. A step that has to react to this answer',
               'awaits it in design.json, which puts its check in a step_ section.',
               'With nothing to do here, write one // line: left out, it stays open']


# The head of the same note when a step awaits the answer from another role: the roles
# take the place of its first line.
ANSWER_ROLES = ['only from {} does a step await this answer, in the section of that client;',
                'from this provider no step does, so this body sits outside the step']


# The section that is a header's private block. Two runs opened a generated header
# to ask where a helper of their own may live; the preamble says it 130 lines above.
STATE_NOTE = ["this section is the private block of that class's header: a helper of",
              'your own is declared and defined here, and nowhere else']

# The generated base a provider header derives from.
PROVIDER_BASE = re.compile(r'^\s*, protected (\w+ProviderBase)\s*$', re.M)

# A provider's private block: the one place a provider learns that a consumer left.
# Formatted with the provider's base class.
CONSUMER_LEFT_NOTE = ['a consumer that connects or leaves calls this provider\'s',
                      'bool consumer_connected(const areg::ProxyAddress & client,',
                      'areg::ServiceConnectionState status) override. Defined here, it starts with',
                      'const bool result = {}::consumer_connected(client, status);',
                      'and returns result; areg::is_service_connected(status) false is that',
                      'consumer gone, and areg::is_connection_lost(status) true when its process',
                      'died or its connection broke rather than it released its client, as a',
                      'program ending through quit_with() does, whatever its exit code. A request',
                      'body names its caller as areg::ProxyAddress(*current_event()->header()),',
                      'equal to that client. A "consumers" block of the interface in design.json',
                      'generates the override instead, and a consumer_left section']

# The same place in a provider whose interface has a "consumers" block: the override is generated.
CONSUMERS_NOTE = ['consumer_connected() is generated: mConsumers, a',
                  'std::vector<areg::ProxyAddress>, holds the consumers connected now,',
                  'consumer_left runs for each one that left and, with a deadline that is',
                  'not 0, consumers_gone when it ran out. A request body names its caller as',
                  'areg::ProxyAddress(*current_event()->header()), equal to an entry of it']


# Sends a section to the bodies quoted at the top rather than to the file they are
# in. It goes on the first section of the file they came from.
DRIVEN_POINTER = ('the generated {} of this file {} quoted whole at the top of this '
                  'worksheet, under "What these do", so no source file is opened to '
                  'see what surrounds a body')


# The generated function every section of a consumer .cpp sits downstream of, too
# long to quote and not covered by any section. A scenario with steps is entered
# from it; a scenario without them sends its first request inside it.
CONNECT_NOTE = ['service_connected() is generated and runs before any body below: it',
                'subscribes to every broadcast and attribute the document declares,',
                'starts the pace timer and enters the first step. It runs again on',
                'every reconnection, and the step the scenario reached is kept']

CONNECT_INSIDE = ['the rest of service_connected() is generated: every broadcast and',
                  'attribute the document declares is subscribed to above this body,',
                  'and the pace timer starts below it. It runs again on every',
                  'reconnection, so this body sends the first request each time']

CONNECT_ONLY = ['service_connected() is generated and runs before any body below: it',
                'subscribes to every broadcast and attribute the document declares.',
                'It runs again on every reconnection']


UPDATE_NOTE = ['an update_ body runs on every arrival, whatever step is current, and',
               'before the step_ check of the same update. That check runs while its',
               'step is current, and once as it begins if one arrived since the last',
               'request to its service; the body does not run again.',
               'Both run inside the check the generated handler makes, so the value is',
               'valid and no test of state is needed:',
               '    if (state == areg::DataState::DataIsOK)',
               '    {',
               '        <the body>',
               'An invalidated value skips the body, so a copy kept in a member stays',
               'stale. Any other section reads the getter and tests the state it returns.'] \
    + GETTER_ORDER

# UPDATE_NOTE for every later update_ section, which is read on its own.
UPDATE_BRIEF = ['runs before the step_ check of the same update, and only for a valid',
                'value. Elsewhere read the getter and test its state: a copy misses an',
                'invalidation']

# The tail of the hint of an update_ marker that a step check follows.
UPDATE_CHECKED = 'it runs before the step_ check of the same update'

# The notes of an update_ section that no step awaits, first and later.
UPDATE_PLAIN = ['an update_ body runs on every arrival. No step awaits this update, so no',
                'step_ check follows it and no step ends or stays on it.',
                'The body runs inside the check the generated handler makes, so the',
                'value is valid and no test of state is needed:'] + UPDATE_NOTE[6:]

UPDATE_PLAIN_BRIEF = ['runs only for a valid value, and no step awaits it. Elsewhere read',
                      'the getter and test its state: a copy misses an invalidation']

# The same two for a program with no steps.
UPDATE_STEPLESS = ['an update_ body runs on every arrival.'] + UPDATE_PLAIN[2:]

UPDATE_STEPLESS_BRIEF = ['runs only for a valid value. Elsewhere read the getter and test',
                         'its state: a copy misses an invalidation']


PEER_LOST_NOTE = ['the body only reports the loss: the framework reconnects on its own. With a',
                  'cReconnectSeconds that is not 0, a provider not back in that time ends the',
                  'run through fail(), exit 1; with 0 the program goes on waiting']

WATCH_LOST_NOTE = ['the body only reports the loss: the framework reconnects on its own. With a',
                   'cReconnectSeconds that is not 0, a provider not back in that time ends the',
                   'run with exit 1; with 0 the program goes on waiting. While the provider',
                   'is connected no deadline runs: its leaving, in order or lost, runs this section']

# Added to each section where a client learns its provider left: whole to the first.
LOST_SECTIONS = ('lost', 'peer_lost', 'watch_lost')
LOST_STATUS_AGAIN = ['areg::is_connection_lost(status): it died, and did not end in order']
LOST_STATUS_NOTE = ['areg::is_connection_lost(status) is true when the provider\'s process died',
                    'or its connection broke, false (Disconnected) when it ended in order, as a',
                    'program ending through quit_with() does']

# Added to the first update_ section of a file whose attributes carry a mFresh flag.
FRESH_NOTE = ['mFresh<Name> is true in the body of the value subscribing delivers, on',
              'every connection: the current value, not a change. It is false from the',
              'next arrival on']


REFUSED_NOTE = ['the body only reports it. The framework does not reconnect from here: the',
                'run ends with exit 1 when cReconnectSeconds is not 0, else it goes on']


# Formatted with the pacing interval, which is declared further down.
PACE_NOTE = ['this body runs once per pace tick, every {} ms, and only then. A request',
             'that has to follow an answer or an update at once is sent from that',
             'answer\'s or update\'s own body: a provider can finish a timed stage in',
             'less than a tick. Call progressed() wherever the scenario advances, or',
             'the stall watchdog ends the run after cStallTicks ticks']


def header_notes(sections, awaited=()):
    """The warnings that belong to the whole worksheet, in the order they are shown.

    A fact stated on a page the build path does not open is a fact a run pays to
    rediscover, so it is written here. A fact about two bodies is written once at the
    top and not under whichever of them happens to come first: the reader meets it
    before any section, and it cannot land on the section they are not filling.

    A step that awaits a response or an update carries its check in a "step_" section
    rather than a "response_" or "update_" one, so the sections alone do not say that
    both deliveries are in play. "awaited" is the kinds the steps wait on, and without
    it a scenario -- the one shape where the race decides the order of the steps --
    is the one worksheet the note is missing from.
    """
    answers = [name for name, _, _, _, _ in sections if name.startswith('response_')]
    updates = [name for name, _, _, _, _ in sections if name.startswith('update_')]
    if not ((answers or 'response' in awaited) and (updates or 'update' in awaited)):
        return []
    return STEPPED_ORDER_NOTE if awaited else ORDER_NOTE


def spelt(names):
    """A list of names as a sentence reads them."""
    return names[0] if len(names) < 2 else \
        ', '.join(names[:-1]) + ' and ' + names[-1]


def connecting(produced):
    """The .cpp files that carry a generated service_connected(), each with the note
    that says what it does: enter the steps, hold the first request, or subscribe."""
    return dict((file_name, CONNECT_NOTE if 'begin(Step::' in body else
                 CONNECT_INSIDE if 'TODO(you) first_request:' in body else CONNECT_ONLY)
                for file_name, body in produced
                if file_name.endswith('.cpp') and '::service_connected(' in body)


def first_sections(sections):
    """The first section of each .cpp, keyed by the class the file is named after."""
    first = {}
    for name, _, _, file_name, _ in sections:
        if file_name.endswith('.cpp'):
            first.setdefault(os.path.basename(file_name)[:-4], (name, file_name))
    return first


def section_notes(sections, driven=(), connected=None, stepless=(), fresh=(), steps=(),
                  bases=None):
    """The warnings that belong to one section, keyed by its marker name.

    "driven" is what driven_body() quoted and "connected" the files with a generated
    service_connected(): both name a body no section covers, and the note that points
    at it goes on the first section of its own file, once per worksheet. "stepless"
    are the files no step reaches, whose notes say nothing of steps. "steps" carry the
    note of an awaited update when no update_ section is left to carry it.
    """
    notes = {}
    # Keyed by file as well: one attribute name can be awaited in one file and not in
    # another.
    for checked, first, later in ((True, UPDATE_NOTE, UPDATE_BRIEF),
                                  (False, UPDATE_PLAIN, UPDATE_PLAIN_BRIEF)):
        updates = [(file_name, name) for name, hint, _, file_name, _ in sections
                   if name.startswith('update_') and (UPDATE_CHECKED in hint) == checked]
        for index, key in enumerate(updates):
            if key[0] in stepless and not checked:
                notes[key] = UPDATE_STEPLESS_BRIEF if index else UPDATE_STEPLESS
            else:
                notes[key] = later if index else first
    # "fresh" are the files whose attributes carry a mFresh flag.
    noted = set()
    for name, _, _, file_name, _ in sections:
        if name.startswith('update_') and file_name in fresh and file_name not in noted:
            noted.add(file_name)
            notes[(file_name, name)] = notes[(file_name, name)] + FRESH_NOTE
    # The brief goes on the first step_ section of each handler, not on all of them:
    # the sections of one handler are read together.
    checks = [(name, signature) for name, _, _, _, signature in sections
              if name.startswith('step_')]
    if checks:
        notes[checks[0][0]] = STEPS_NOTE
    seen = set(signature for _, signature in checks[:1])
    for name, signature in checks[1:]:
        if signature not in seen:
            seen.add(signature)
            notes[name] = STEP_BRIEF
    if not any(name.startswith('update_') and UPDATE_CHECKED in hint
               for name, hint, _, _, _ in sections):
        waits = [name for name in ('step_' + step['name'] for step in steps
                                   if step.get('awaits') and step['awaits'][0] == 'update')
                 if name in dict(checks)]
        if waits:
            noted = notes.get(waits[0], [])
            notes[waits[0]] = noted + [line for line in UPDATE_NOTE
                                       if line not in GETTER_ORDER or line not in noted]
    for name, hint, _, file_name, _ in sections:
        if (name.startswith('response_') and 'before the step_ check' not in hint
                and file_name not in stepless):
            others = sorted(set(step['role'] for step in steps
                                if step.get('role') and step.get('awaits')
                                and step['awaits'][0] == 'response'
                                and 'response_' + snake(step['awaits'][1]) == name))
            notes[(file_name, name)] = ANSWER_NOTE if not others else [
                line.format(', '.join('"{}"'.format(role) for role in others))
                for line in ANSWER_ROLES] + ANSWER_NOTE[1:]
    # A header carries its class's private block and its includes. Matching the
    # name instead takes "update_machine_state" with it.
    for name, hint, _, file_name, _ in sections:
        if file_name.endswith('.hpp') and not name.split(':')[-1].endswith('includes') \
                and not hint.startswith(OWN_HEADER):
            notes[(file_name, name)] = STATE_NOTE
            break
    watching = set(file_name.rsplit('.', 1)[0] for name, _, _, file_name, _ in sections
                   if name.split(':')[-1] == 'consumer_left')
    for name, _, _, file_name, _ in sections:
        base = (bases or {}).get(file_name)
        if name.split(':')[-1] == 'provider_state' and base:
            notes[(file_name, name)] = notes.get((file_name, name), []) + (
                CONSUMERS_NOTE if file_name.rsplit('.', 1)[0] in watching else
                [line.format(base) for line in CONSUMER_LEFT_NOTE])
    names = [name for name, _, _, _, _ in sections]
    if 'peer_lost' in names:
        notes['peer_lost'] = PEER_LOST_NOTE
    if 'watch_lost' in names:
        notes['watch_lost'] = WATCH_LOST_NOTE
    told = False
    for name, _, _, file_name, _ in sections:
        if name.split(':')[-1] in LOST_SECTIONS:
            notes[(file_name, name)] = notes.get((file_name, name), notes.get(name, [])) + (
                LOST_STATUS_AGAIN if told else LOST_STATUS_NOTE)
            told = True
    if 'service_refused' in names:
        notes['service_refused'] = REFUSED_NOTE
    if any(name == 'next_step' for name, _, _, _, _ in sections):
        notes['next_step'] = [line.format(STEP_INTERVAL_MS) for line in PACE_NOTE]
    # Last, and appended: the first section of a file carries whatever note that
    # section earned on its own, and the pointer to the file's own generated bodies
    # after it.
    quoted = {}
    for cls, wanted, _ in driven:
        quoted.setdefault(cls, []).append(wanted + '()')
    told = set()
    for cls, (name, file_name) in first_sections(sections).items():
        said = []
        if cls in quoted:
            said.append(tuple(textwrap.wrap(DRIVEN_POINTER.format(
                spelt(quoted[cls]), 'is' if len(quoted[cls]) < 2 else 'are'), 74)))
        if file_name in (connected or {}):
            said.append(tuple(connected[file_name]))
        said = [note for note in said if note not in told]
        told.update(said)
        said = [line for note in said for line in note]
        if said:
            notes[(file_name, name)] = notes.get((file_name, name),
                                                 notes.get(name, [])) + said
    return notes


# The base-API spellings a body writes, carried into the worksheet so the page is not
# opened to spell a call the section above already asked for. Every name here is
# checked against docs/agent/members.json and against 40-base-api.md by check_corpus.py
# case "base-api-parity": this is a second copy, and a second copy that drifts is worse
# than none. The floor sentence is part of the block and not decoration -- an enumerated
# list of what a type carries is read as the list of what it carries, and that belief
# once survived contact with the header contradicting it.
BASE_API = [
    'areg::String and the containers, for the bodies below. A list here is a floor, not',
    'a limit: it says what you may use without looking it up, never what exists. For',
    'anything else ask "{python} {tools}/api_help.py <name>", or --search <word> when the',
    'name is what you are missing. Never a header, and never grep.',
    '',
    '  areg::String s("text")       a const char * converts to a String wherever one is wanted',
    '  s.as_string()                const char *, and what a printf "%s" needs',
    '  s.is_empty()                 bool',
    '  s.clear()                    empties it',
    '  s.length()                   areg::CharCount',
    '  s.find_first(x)              areg::CharPos, the search for x; x here and below is a String, a const char * or a char',
    '  s.is_valid_position(pos)     bool; a search that found nothing returns areg::END_POS',
    '  s.compare(other)             areg::Ordering: Smaller, Equal, Bigger; s == x, s != x are bool',
    '  s = x, s += x, s + x         assign, append; never a number: s + areg::String::make_string(n)',
    '  s.format(fmt, ...)           String &, printf rules, fills this string and chains',
    '  s.to_int32()                 int32_t; to_uint32, to_int64, to_uint64, to_float, to_double, to_bool alike',
    '  s.from_int32(n)              String &, a member that fills s and chains; from_uint32 and the rest alike',
    '',
    '  A String passed where a printf "%s" is wanted is the commonest compile error in',
    '  application code: LOG_INFO("[ %s ]", name.as_string()), never LOG_INFO("[ %s ]", name).',
]

# How a body ends its program, printed when the application defines quit_with().
QUIT_NOTE = ['quit_with(code) ends this program with that exit code once the handler',
             'returns, and a later call does nothing; is_quitting() is true from the first',
             'call. Every main() defines both.',
             'What this program sent just before the call may never leave it: runbook section 3.']

# The names of BASE_API, for the check that holds this copy and the page together.
BASE_API_NAMES = ('as_string', 'is_empty', 'clear', 'length', 'find_first',
                  'is_valid_position', 'compare', 'format', 'to_int32', 'from_int32',
                  'make_string')

# The container spellings, printed under BASE_API when a contract below names a container.
BASE_API_CONTAINERS = [
    '',
    '  The containers the types below name, l one of them:',
    '  l.size(), l.is_empty()       uint32_t, bool',
    '  l[i], l.clear()              the element at index i (a map: the value at key i); empties it',
    '  l.add(v)                     appends to an areg::ArrayList; l.push_last(v) to a LinkedList;',
    '                               a map takes l[key] = v',
    '  l.contains(v), l.remove_at(i)  bool, of a map for key v; removes index i of an ArrayList (a map: key i)',
    '  l.data()                     the std container it wraps, const: std::vector for an ArrayList.',
    '                               l has no begin()/end(); a range-for goes over l.data()',
    '  Anything else: api_help.py <the class its type line names> --class.',
]

# The buffer spellings, printed under BASE_API when a document declares a BinaryBuffer.
BASE_API_BUFFER = [
    '',
    '  areg::SharedBuffer, the BinaryBuffer of the contracts below, b one of them; one',
    '  message carries it whole, up to 0x7FFFFFFF bytes:',
    '  areg::SharedBuffer b            empty: size_used() is 0',
    '  areg::SharedBuffer b(bytes, n)  a copy of n bytes from a const uint8_t *',
    '  b.buffer(), b.size_used()       const uint8_t * to the bytes; how many there are',
    '  b.write(bytes, n), b.reset()    appends n bytes; rewinds the read position',
    '  Anything else: api_help.py SharedBuffer --class.',
]

def carries_buffer(documents):
    """True when a document, or a .dtml beside it, declares a BinaryBuffer."""
    folders = set(os.path.dirname(os.path.abspath(doc)) for doc in documents if doc)
    for folder in folders:
        for name in (os.listdir(folder) if os.path.isdir(folder) else []):
            if not name.endswith(('.siml', '.dtml')):
                continue
            try:
                with open(os.path.join(folder, name), encoding='utf-8') as handle:
                    if 'BinaryBuffer' in handle.read():
                        return True
            except OSError:
                continue
    return False


# The names of BASE_API_BUFFER, held to 42-runtime-api.md.
BASE_API_BUFFER_NAMES = ('buffer', 'size_used', 'write', 'reset')

# The names of BASE_API_CONTAINERS, held to the page as BASE_API_NAMES is.
BASE_API_CONTAINER_NAMES = ('size', 'is_empty', 'clear', 'add', 'push_last', 'contains',
                            'remove_at', 'data')


# The generated functions whose behaviour no name gives away. A worksheet lists
# mPace, cStallTicks, mStep and complete() as taken, and a body that has to know when
# the stall watchdog fires, or when mStep moves, cannot read that out of the names:
# one measured run opened seven generated files for it. These bodies are the answer.
# "head" quotes down to the switch, whose cases are the sections of this worksheet.
DRIVEN_BY = (('process_timer', 'all'), ('complete', 'all'), ('begin', 'head'))

# A body longer than this is a generated switch, one case per step, and the worksheet
# already carries a section per case. The limit only ever drops such a body: quoting
# fewer lines than the reader needs is how this facility silently stopped applying to
# any project with a timed step, whose process_timer runs one line past 20.
DRIVEN_LIMIT = 32
DRIVEN_HEAD = ('#| What these do, which no name above says. This is the generated\n'
               '#| code, quoted so no file has to be opened for it:\n#|')


def driven_body(produced):
    """Each generated function of DRIVEN_BY, as (class, name, lines), in file order."""
    found = []
    for file_name, text in produced:
        if not file_name.endswith('.cpp'):
            continue
        lines = text.splitlines()
        for wanted, keep in DRIVEN_BY:
            body = one_driven(lines, wanted, keep)
            if body:
                found.append((os.path.basename(file_name)[:-4], wanted, body))
    return found


def one_driven(lines, wanted, keep):
    """One generated function of a .cpp, quoted whole or down to its switch."""
    for index, line in enumerate(lines):
        if '::' + wanted + '(' not in line or line.startswith(' '):
            continue
        end = index
        while end < len(lines) and lines[end] != '}':
            end += 1
        body = lines[index:end + 1]
        if keep == 'head':
            cut = next((n for n, one in enumerate(body)
                        if one.strip().startswith('switch')), None)
            if cut is None:
                return []
            return body[:cut] + ['    // ... one case per step, each of them a '
                                 'section of this worksheet.', '}']
        # A body that is nothing but its own marker teaches nothing. One that
        # carries generated control flow is quoted whole, the marker included:
        # where the author's own code goes relative to it is the other half of
        # the answer.
        real = [one for one in body[2:-1]
                if one.strip() and not MARKER.search(one)
                and PLACEHOLDER_TAG.strip() not in one]
        return body if real and len(body) <= DRIVEN_LIMIT else []
    return []


def worksheet_lines(produced, out, iface, document, machine, machine_doc,
                    scenarios=None, steps=(), contracts=None, extra=(), connect=0, alone=None):
    """The whole worksheet, ready to write."""
    sections = worksheet_sections(produced, out)
    holes = scenario_holes(scenarios) if scenarios else []
    if not (sections or holes):
        return []
    carried = {}
    services = dict((spec.name, spec) for spec, doc in
                    contracts or ((iface, document),)
                    if spec is not None and doc.lower().endswith('.siml'))
    for file_name, text in produced:
        if file_name.endswith('.hpp'):
            cls = os.path.basename(file_name)[:-4]
            members, helpers = defined_names(text, cls)
            hidden, friends = restricted_names(text, cls, helpers)
            inherited = base_names(text, cls, services)
            if members or helpers or inherited:
                carried[file_name] = (os.path.basename(file_name)[:-4], members, helpers,
                                      helper_docs(text), hidden, friends, inherited)

    total = len(sections) + len(holes)
    files = len(set(file_name for _, _, _, file_name, _ in sections)) + (1 if holes else 0)
    lines = [WORKSHEET_HEAD.format(python=PYTHON, tool=FILLER, build=BUILDER,
                                   bodies=BODIES, total=total, files=files,
                                   parts=PARTS.format(bodies=BODIES)
                                   if total > PARTS_OVER else '')]
    if carried:
        lines.append('#| These names are taken already. Declaring one of them again in\n'
                     '#| a section below shadows it, and the compiler points at the line\n'
                     '#| that reads the wrong one, not at the declaration. A helper is\n'
                     '#| listed with what it does, so a body calls it without reading\n'
                     '#| the generated file it is declared in:\n#|')
        for _, (cls, members, helpers, docs, hidden, friends, inherited) in \
                sorted(carried.items()):
            lines.append('#|   {}'.format(cls))
            if inherited:
                for line in textwrap.wrap('from {}: {}'.format(*inherited), 79):
                    lines.append('#|     {}'.format(line))
            internal = []
            for spelt, note in members:
                if is_internal(spelt):
                    internal.append(spelt_name(spelt))
                    continue
                lines.append('#|     {}'.format(spelt))
                if note:
                    lines.append('#|         {}'.format(note))
            for spelt in helpers:
                if is_internal(spelt):
                    internal.append(spelt_name(spelt) + '()')
                    continue
                lines.append('#|     {}'.format(spelt))
                said = docs.get(spelt)
                if said:
                    lines.append('#|         {}'.format(said))
            if internal:
                for line in textwrap.wrap('generator state no body reads: ' + ', '.join(
                        dict.fromkeys(internal)), 79):
                    lines.append('#|     {}'.format(line))
            hidden = [spelt_name(spelt) + '()' for spelt in hidden if not is_internal(spelt)]
            if hidden and held_elsewhere(cls, carried):
                for line in textwrap.wrap('protected or private, so only sections of {} '
                                          'call: {}'.format(' and '.join([cls] + friends),
                                                            ', '.join(dict.fromkeys(hidden))),
                                          79):
                    lines.append('#|     {}'.format(line))
        lines.append('#|')
    driver_cls = driver_class(produced) if steps else None
    hold = peer_hold(steps, driver_cls) if steps else None
    if hold and not any('Step::' + hold['enum'] in text for _, text in produced):
        hold = None
    if steps:
        lines.append('#| The steps of the scenario, in order. go_to() takes one of these\n'
                     '#| names; a step with no step_ section below has nothing to check.')
        if driver_cls:
            for line in textwrap.wrap(
                    'A check while such a step runs, a wait, goes in the section of what it '
                    'watches, testing mStep == Step::<Name>; a client of the driver tests '
                    'mOwner.mStep == {}::Step::<Name>. Such a section ends the step it '
                    'tested with end_step(), held by stay() or not.{}'.format(
                        driver_cls, ' No section runs as a wait ends: what follows it goes in '
                        'the next step_ section.' if any(step['wait'] and not step['awaits']
                                                         for step in steps) else ''), 74):
                lines.append('#| ' + line)
        lines += ['#| ' + line for line in textwrap.wrap(STEP_TIMING, 74)]
        lines.append('#|')
        listed = with_hold(steps, hold)
        width = max(len(step['enum']) for step in listed) + 6
        for step in listed:
            said = step_said(step)
            if step.get('hold'):
                said = 'with {} only, {}{}; without it, ends at once'.format(
                    HOLD_FLAG, said, '' if step.get('keep') else
                    ', while {} stops the provider'.format(PEER_LOST_SCENARIO))
            lines.append('#|   {:{}} {}'.format('Step::' + step['enum'], width, said))
        if hold:
            lines += ['#| ' + line for line in textwrap.wrap(hold_place(steps, hold), 74)]
        lines.append('#|')
    driven = driven_body(produced)
    if driven:
        lines.append(DRIVEN_HEAD)
        shown = []
        for cls, _, body in driven:
            same = next(((other, pair) for other, quoted in shown
                         for pair in [renamed(quoted, other, body, cls)] if pair is not None),
                        None)
            if same:
                lines.append('#|   {} is {}\'s above{}'.format(
                    body[0].strip(), same[0], ', {} in place of {}'.format(
                        same[1][1], same[1][0]) if same[1] else ''))
                lines.append('#|')
                continue
            shown.append((cls, body))
            for line in body:
                lines.append(('#|   ' + line).rstrip())
            lines.append('#|')
    specs = [spec for spec, _ in contracts or ((iface, document), (machine, machine_doc))
             if spec is not None]
    containers = any(getattr(spec, 'containers', None) for spec in specs)
    buffers = carries_buffer([doc for _, doc in contracts or ((iface, document),)])
    for line in (BASE_API + (BASE_API_CONTAINERS if containers else [])
                 + (BASE_API_BUFFER if buffers else [])):
        lines.append(('#| ' + line.format(python=PYTHON, tools=TOOLS_DIR)).rstrip())
    lines.append('#|')
    if any(file_name.endswith('main.cpp') and 'void quit_with(int code)' in text
           for file_name, text in produced):
        for line in QUIT_NOTE:
            lines.append('#| ' + line)
        lines.append('#|')
    lines.append('#| The names these bodies may call, spelt as the generator emits them.\n'
                 '#| A name spelt in another namespace than the one below does not\n'
                 '#| compile. A generated consumer or client subscribes to everything\n'
                 '#| its document declares as it connects. A body calls notify_on_*\n'
                 '#| of its consumer or client member only to stop (false) or resume\n'
                 '#| (true), and only while connected: disconnected, the call reaches no\n'
                 '#| provider and an attribute reports invalid once. Each reconnection\n'
                 '#| subscribes to everything again. One it never needs is turned off in\n'
                 '#| its own handler, which runs only while connected: after a\n'
                 '#| reconnection it arrives once more and is turned off again. Resuming\n'
                 '#| an attribute delivers the value the proxy holds at once: valid when\n'
                 '#| another consumer of that proxy stayed subscribed, otherwise invalid,\n'
                 '#| then the provider\'s value. A broadcast or response comes only when\n'
                 '#| sent after the resume. The consumers of one provider in one\n'
                 '#| thread share its proxy; those of another thread have their own:\n#|')
    # A type or a rule two documents share is listed under the first; a member line
    # belongs to its own document, so two interfaces declaring the same signature keep both.
    listed = set()
    names = set(name for name, _, _, _, _ in sections)
    pairs = [pair for pair in contracts or ((iface, document), (machine, machine_doc))
             if pair[0] is not None]
    serviced = set(spec.spell('attribute', name, 'get') for spec, doc in pairs
                   if doc.lower().endswith('.siml') for name, _ in spec.attributes)
    for spec, doc in pairs:
        folded = False
        owner = doc
        for line in contract_lines(spec, doc, serviced):
            if line.startswith('document:'):
                owner = line.split(None, 1)[1].split(', hosted by ')[0]
            if len(line) >= 30 and line.startswith('  '):
                key = (owner, line) if line.startswith(MEMBER_LINES) else line
                if key in listed:
                    continue
                listed.add(key)
            hit = OVERRIDE.match(line)
            if hit and (hit.group(2) if hit.group(1) == 'void' else
                        'condition_' + hit.group(2)) in names:
                if not folded:
                    lines.append('#| ' + OVERRIDE_FOLDED)
                    folded = True
                continue
            folded = folded and not line.startswith('document:')
            lines.append(('#| ' + line).rstrip())
    lines.append('#|')
    prefilled = filled_sections(produced, out)
    signatures = [HOOK_SIGNATURES.get((file_name, name), signature)
                  for name, _, _, file_name, signature in sections] + \
                 [entry[3] for entry in prefilled]
    hidden = hidden_getters(serviced, [text[text.index('(') + 1:text.rindex(')')]
                                       for text in signatures if text and '(' in text])
    if hidden:
        lines += ['#| ' + line for line in hidden] + ['#|']
    if extra:
        lines += [('#| ' + line).rstrip() for line in extra] + ['#|']
    heading = header_notes(sections, set(step['awaits'][0] for step in steps
                                         if step['awaits']))
    for line in heading:
        lines.append(('#| ' + line).rstrip())
    if heading:
        lines.append('#|')

    stepless = set(file_name for file_name, body in produced
                   if 'Step::' not in body and 'client_connected()' not in body)
    fresh = set(file_name for file_name, body in produced
                if file_name.endswith('.cpp') and 'mFresh' in body)
    bases = dict((file_name, found.group(1)) for file_name, found in
                 ((file_name, PROVIDER_BASE.search(body)) for file_name, body in produced)
                 if found and file_name.endswith('.hpp'))
    notes = section_notes(sections, driven, connecting(produced), stepless, fresh, steps,
                          bases)
    falls = fall_through(steps, hold)
    # A name more than one file carries is addressed through its file.
    counts = {}
    for name in [entry[0] for entry in sections] + [entry[0] for entry in prefilled]:
        counts[name] = counts.get(name, 0) + 1

    def address(name, file_name):
        return name if counts[name] == 1 else '{}:{}'.format(os.path.basename(file_name), name)

    written = {}
    runs = {}
    valued = False
    for name, path, file_name, signature in prefilled:
        written.setdefault(path, []).append(address(name, file_name))
        if signature:
            run = filled_run(signature)
            if name.startswith('update_') and not valued:
                run, valued = UPDATE_RUNS, True
            runs.setdefault(path, []).append('#| {} runs in {}{}.'.format(
                address(name, file_name), signature, ': it ' + run if run else ''))
    paths = [os.path.join(out, file_name).replace('\\', '/') for file_name, _ in produced]
    for path in written:
        if not any(path == entry[2] for entry in sections):
            sections.append((None, None, path, None, None))
    sections.sort(key=lambda entry: paths.index(entry[2]) if entry[2] in paths else len(paths))
    current = None
    for name, hint, path, file_name, signature in sections:
        if path != current:
            lines.append('\n#| ---- {}'.format(path))
            current = path
            if path in written:
                stepped = any(os.path.dirname(entry[2]) == os.path.dirname(path)
                              and (entry[0] or '').startswith('step_') for entry in sections)
                lines.append('#| {}{}: {}'.format(FILLED_HEAD, FILLED_STEPS if stepped else '',
                                                  ', '.join(written[path])))
                lines.extend(runs.get(path, []))
                lines.append('')
        if name is None:
            continue
        lines.append('== {}'.format(address(name, file_name)))
        lines.append('#| {}'.format(hint))
        signature = HOOK_SIGNATURES.get((file_name, name), signature)
        if signature:
            lines.append('#| in: {}'.format(signature))
            lines += ['#| ' + line for line in hook_getters(serviced, signature)]
        if name in falls:
            lines.extend('#| {}'.format(line) for line in falls[name].split('\n'))
        for line in notes.get((file_name, name), notes.get(name, [])):
            lines.append('#| {}'.format(line))
        lines.append('')
    if holes:
        lines.append('\n#| ---- {}: what a run has to write to prove a requirement.'
                     .format(scenarios))
        lines.append('#| One regular expression per line, and every one of them has to')
        if steps:
            lines.append('#| match. Each line comes')
        else:
            lines.append('#| match. The generated main() writes nothing, so each line comes')
        lines.append('#| from a body above: the expectation and the code that satisfies')
        lines.append('#| it are written together, in this file, or the run proves')
        lines.append('#| nothing. A "//" line is a pattern here, not a comment; a section')
        lines.append('#| of the one line [] expects nothing of that process. A pattern')
        lines.append('#| matches a line the process prints, or the message of a line it logs')
        lines.append('#| without its time, thread and priority: the run shows both unmarked.')
        lines.append('#| One line per requirement of the task a run can show, each refusal')
        lines.append('#| and limit included, written by the body that proves it; a step it')
        lines.append('#| still needs goes into design.json in the same call. What areg')
        lines.append('#| guarantees (runbook section 8) needs none. A run that passes with')
        lines.append('#| all of them matched is final. A requirement no run can show is')
        lines.append('#| implemented and reported as not shown.')
        lines.append('#| The dialect is Python re, searched and not anchored, with')
        lines.append('#| MULTILINE on: ^ and $ meet every line, and a plain substring')
        lines.append('#| is a valid pattern. Escape . ( ) [ ] * + ? that mean themselves.')
        lines.append('#| [\\s\\S]* joins two lines in their order, both printed or both logged.')
        lines.append('#| A value the run measures, a time or a count that can vary, is a')
        lines.append('#| pattern such as \\d+ ms, never the number it should come to.')
        note, _, example = scenario_runs(scenarios, connect, alone).partition('\n')
        for line in wrap_quoted(note, 77) + example.splitlines():
            lines.append('#| {}'.format(line))
        for name, hint in holes:
            lines.append('== {}'.format(name))
            for line in textwrap.wrap(hint, 77):
                lines.append('#| {}'.format(line))
            lines.append('')
    return lines


def fall_through(steps, hold=None):
    """The fall-through line of each step_ section, keyed by the section name."""
    falls = {}
    for index, step in enumerate(steps):
        after = steps[index + 1] if index + 1 < len(steps) else None
        falls['step_' + step['name']] = \
            'falling through begins Step::{}'.format(after['enum']) if after \
            else 'falling through ends the run with exit 0'
        if hold and index == hold['after'] and after:
            falls['step_' + step['name']] += '; with {}, Step::{} and Step::{} run first' \
                .format(HOLD_FLAG, hold['lead']['enum'], hold['enum'])
        if hold and index == hold['after'] + 1 and step['awaits'] and not step['send']:
            falls['step_' + step['name']] += '\n' + LATE_CHECK.format(
                HOLD_FLAG, (HOLD_LEAD_MS + HOLD_MS) / 1000.0)
        unchecked = unchecked_answer(step, steps[index + 1:], steps)
        if unchecked:
            falls['step_' + step['name']] += '\n' + unchecked
    return falls


def unchecked_answer(step, later, steps=()):
    """The note of a step whose sent request's answer reaches no section, or None.

    A step that sends and awaits another message, or sends and waits, leaves the answer
    to a later step that only awaits it; without one no body sees the answer. When a
    step of no role awaits that response, the response_ section does not exist.
    """
    send = step['send']
    mine = step['source'].response_of.get(send) if send is not None else None
    awaits = step['awaits'][1] if step['awaits'] else None
    if mine is None or (not step['wait'] and awaits in (None, mine)):
        return None
    if any(each['send'] is None and each['awaits'] and each['awaits'][1] == mine
           and each['source'] is step['source'] and each.get('role') == step.get('role')
           for each in later):
        return None
    if not step.get('role') and any(each['awaits'] == ('response', mine) and not each.get('role')
                                    and each['source'] is step['source'] for each in steps):
        return ('the answer to {} reaches no section: the steps that await response_{} take it, '
                'and here it is dropped; a step of its own that sends it, before this one, checks it'
                .format(send, mine))
    return ('the answer to {} reaches no step_ section, only response_{} outside the '
            'steps: a step of its own that sends it, before this one, checks it'
            .format(send, mine))


def section_names(text):
    """The "== " section names of a worksheet's text, in order."""
    return [line[3:].strip() for line in text.splitlines() if line.startswith('== ')]


def fall_lines(text):
    """The fall-through line of each step_ section of a worksheet's text."""
    found, section = {}, None
    for line in text.splitlines():
        if line.startswith('== '):
            section = line[3:].strip()
        elif section and line.startswith('#| falling through '):
            found[section] = line[3:]
    return found


def driver_class(produced):
    """The class with the steps of the scenario, or None."""
    return next((os.path.basename(file_name)[:-4] for file_name, text in produced
                 if file_name.endswith('.hpp') and 'enum class Step' in text), None)


def read_kept_hold(out):
    """Fills KEPT_HOLD from the generated classes under out, before they are replaced."""
    KEPT_HOLD.clear()
    for folder, _, names in os.walk(os.path.join(out, GENERATED_DIR)):
        for name in names:
            if not name.endswith(GENERATED + '.hpp'):
                continue
            with open(os.path.join(folder, name), encoding='utf-8', errors='replace') as handle:
                found = HOLD_ENUM.search(handle.read())
            if found:
                KEPT_HOLD[name[:-len(GENERATED + '.hpp')]] = found.group(1)


def hold_place(steps, hold):
    """What the worksheet says about the place of the hold steps in the declared steps."""
    watched = [index for index, step in enumerate(steps)
               if step['awaits'] and step['awaits'][0] in ('update', 'broadcast')]
    late = watched and watched[-1] <= hold['after']
    return HOLD_PLACE.format(steps[hold['after']]['enum']) + (
        HOLD_LATE.format(PEER_LOST_SCENARIO) if late else '')


def hold_follows(text):
    """The step the hold steps follow in a worksheet's step list, or None without them."""
    previous = None
    for line in text.splitlines():
        if line.startswith('#|   Step::'):
            if ' with {} only, '.format(HOLD_FLAG) in line:
                return previous
            previous = line[len('#|   Step::'):].split()[0]
    return None


def write_worksheet(produced, out, iface, document, machine, machine_doc,
                    scenarios=None, steps=(), contracts=None, extra=(), connect=0, alone=None):
    """Write the worksheet. It carries no work, so it is rewritten every time.

    A bodies file holding only notes and empty sections is removed: it is the
    worksheet an earlier generator wrote in its place, and it carries no work either.
    A step_ section whose fall-through target differs from the worksheet it replaces
    is named, and so is a new place of the --hold steps.

    Returns the sections the worksheet it replaces lacked, in order, every section
    when it replaces none, or None when there is no worksheet to write.
    """
    lines = worksheet_lines(produced, out, iface, document, machine, machine_doc,
                            scenarios, steps, contracts, extra, connect, alone)
    if not lines:
        return None
    before, known = {}, None
    if os.path.exists(WORKSHEET):
        with open(WORKSHEET, encoding='utf-8', errors='replace') as handle:
            text = handle.read()
        before, known = fall_lines(text), set(section_names(text) + filled_names(text))
    after = fall_lines('\n'.join(lines))
    added = [name for name in section_names('\n'.join(lines))
             if known is None or name not in known]
    for name in sorted(set(before) & set(after)):
        if before[name] != after[name]:
            print('  {}: {}, where it was "{}". Check its body still means that.'
                  .format(name, after[name], before[name]))
    was, now = KEPT_HOLD.get(driver_class(produced)), hold_follows('\n'.join(lines))
    if was and was != now:
        print('  the {} steps {}, where they followed Step::{}{}.'.format(
            HOLD_FLAG, 'now follow Step::{}'.format(now) if now else 'are gone', was,
            '; {} stops the provider while they hold'.format(PEER_LOST_SCENARIO)
            if now else ''))
    with open(WORKSHEET, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write('\n'.join(lines).rstrip() + '\n')
    if known is not None:
        old_files, new_files = file_sections(text), file_sections('\n'.join(lines))
        carried = carry_renamed_sections(old_files, new_files)
        added = [name for name in added if name not in carried]
        lost = (set(os.path.basename(path) for path in old_files.values()) -
                set(os.path.basename(path) for path in new_files.values()))
        drop_removed_sections(known, kept_sections('\n'.join(lines), scenarios), lost)
    if os.path.exists(BODIES) and worksheet_pristine(BODIES):
        os.remove(BODIES)
    return added


def kept_sections(text, scenarios):
    """The sections a body may still name: the worksheet's, the slots it lists as
    written filled, and each expectation and stop of the scenario file, filled or open."""
    import fill_markers
    kept = section_names(text) + filled_names(text)
    if scenarios:
        kept += list(fill_markers.expectations_of(scenarios)[0])
    return kept


def file_sections(text):
    """Each "== " section of a worksheet's text, mapped to the source file the "#| ---- "
    line above it names."""
    found, path = {}, None
    for line in text.splitlines():
        if line.startswith('#| ---- '):
            path = line[8:].split(':')[0].strip()
        elif line.startswith('== ') and path:
            found[line[3:].strip()] = path
    return found


def renamed_sections(before, after):
    """The section names of each source the replaced worksheet has and this one lacks,
    mapped to the same marker in the new source of the same folder whose file name is the
    lost one's with the program's prefix added or removed, keyed by (file name, bare
    marker) and by (None, section). A state slot takes the new class's prefix."""
    def bare(name):
        return name.rpartition(':')[2]
    lost = set(before.values()) - set(after.values())
    fresh = set(after.values()) - set(before.values())
    renamed = {}
    for path in lost:
        folder, name = os.path.split(path)
        prefix = pascal(os.path.basename(folder))
        names = [prefix + name] + ([name[len(prefix):]] if name.startswith(prefix) else [])
        hits = [new for new in fresh if os.path.dirname(new) == folder and
                os.path.basename(new) in names]
        if len(hits) != 1:
            continue
        old_prefix = snake(os.path.splitext(name)[0]) + '_'
        new_prefix = snake(os.path.splitext(os.path.basename(hits[0]))[0]) + '_'
        targets = dict((bare(section), section) for section, where in after.items()
                       if where == hits[0])
        for section, where in before.items():
            if where != path:
                continue
            marker = bare(section)
            if marker.startswith(old_prefix):
                marker = new_prefix + marker[len(old_prefix):]
            if marker in targets:
                renamed[(name, bare(section))] = targets[marker]
                renamed[(None, section)] = targets[marker]
    return renamed


def carry_renamed_sections(before, after):
    """Renames in the carried bodies each section of a source a design change renamed, so its
    body fills the same marker of the renamed class. Returns the new names carried."""
    renamed = renamed_sections(before, after)
    if not renamed or not os.path.exists(CARRIED_BODIES):
        return set()
    with open(CARRIED_BODIES, encoding='utf-8', errors='replace') as handle:
        lines = handle.read().splitlines()
    carried = []
    for index, line in enumerate(lines):
        if not line.startswith('== '):
            continue
        name = line[3:].strip()
        qualifier, _, marker = name.rpartition(':')
        target = renamed.get((None, name)) or (renamed.get((qualifier, marker))
                                               if qualifier else None)
        if target and target != name:
            lines[index] = '== ' + target
            carried.append((name, target))
    if not carried:
        return set()
    with open(CARRIED_BODIES, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write('\n'.join(lines).rstrip('\n') + '\n')
    print('  a class this design renamed keeps its bodies: {}.'
          .format(', '.join('{} is now {}'.format(old, new) for old, new in carried)))
    return set(new for _, new in carried)


# The most lines of a removed body printed back.
REMOVED_LINES_SHOWN = 30


def drop_removed_sections(known, kept, lost=()):
    """Remove from the carried bodies, and from the bodies sent with this call, each section
    of a marker the replaced worksheet had and this one lacks. A carried one spelt with a
    file name in lost goes too."""
    def bare(name):
        return name.rpartition(':')[2]
    gone = set(bare(name) for name in known) - set(bare(name) for name in kept)
    drop_sections(CARRIED_BODIES, gone, set(lost))
    for path in (BODIES, 'fix.txt'):
        if path != CARRIED_BODIES:
            drop_sections(path, gone)


def drop_sections(path, gone, lost=()):
    """Remove from path each section whose marker is in gone or whose file name is in lost,
    and name every one removed. A file left without a section is removed."""
    if not (gone or lost) or not os.path.exists(path):
        return
    with open(path, encoding='utf-8', errors='replace') as handle:
        lines = handle.read().splitlines()
    if any(line.startswith('<<<<<<< ') for line in lines):
        return
    out, dropped, skipping = [], [], False
    for line in lines:
        if line.startswith('== '):
            name = line[3:].strip()
            skipping = name.rpartition(':')[2] in gone or name.rpartition(':')[0] in lost
            if skipping:
                dropped.append((line[3:].strip(), []))
                continue
        if skipping:
            dropped[-1][1].append(line)
        else:
            out.append(line)
    if not dropped:
        return
    if path != CARRIED_BODIES and not any(line.startswith('== ') for line in out):
        os.remove(path)
    else:
        with open(path, 'w', encoding='utf-8', newline='\n') as handle:
            handle.write('\n'.join(out).rstrip('\n') + '\n')
    print('  removed {}, the body of a marker this design no longer has.'
          .format(', '.join(name for name, _ in dropped)))
    for name, body in dropped:
        code = [line for line in body if line.strip() and not line.strip().startswith('//')]
        if not code:
            continue
        print('  The code of {} now runs nowhere; what it still has to do goes into a section '
              'this worksheet has. It was:'.format(name))
        print('\n'.join('    ' + line for line in body[:REMOVED_LINES_SHOWN]).rstrip())
        if len(body) > REMOVED_LINES_SHOWN:
            print('    ... {} more line(s)'.format(len(body) - REMOVED_LINES_SHOWN))


def fields_of(declared):
    """The field names of one enumeration declaration, in document order."""
    return [entry.get('Name')
            for entry in declared.findall('./FieldList/EnumEntry')
            if entry.get('Name')]


def members_of(declared, space='', local=()):
    """(name, type) of each field of one structure declaration, in document order.

    A field type the same document declares is qualified with its space.
    """
    members = []
    for field in declared.findall('./FieldList/Field'):
        if not field.get('Name'):
            continue
        type_name = field.get('DataType') or ''
        if space and type_name in local:
            type_name = '{}::{}'.format(space, type_name)
        members.append((field.get('Name'), type_name))
    return members


# The areg class each document container kind is generated as, from tools/schema/datatype.xml.
CONTAINERS = {'Array': 'areg::ArrayList', 'LinkedList': 'areg::LinkedList',
              'HashMap': 'areg::HashMap', 'Map': 'areg::OrderedMap',
              'Pair': 'areg::KeyValuePair'}


def container_of(declared, space='', local=()):
    """The C++ spelling of one container declaration, or '' for a kind not in CONTAINERS."""
    kind = (declared.findtext('Container') or '').strip()
    if kind not in CONTAINERS:
        return ''
    args = []
    for tag in ('BaseTypeKey', 'BaseTypeValue'):
        name = (declared.findtext(tag) or '').strip()
        if not name:
            continue
        if name in SCALARS:
            name = SCALARS[name]
        elif name in CLASSES:
            name = CLASSES[name]
        elif space and name in local:
            name = '{}::{}'.format(space, name)
        args.append(name)
    return '{}<{}>'.format(CONTAINERS[kind], ', '.join(args))


class Interface:
    """The parts of a .siml document the components have to match."""

    def __init__(self, path):
        self.path = path
        self._generated = None
        try:
            root = ET.parse(path).getroot()
        except (ET.ParseError, OSError) as error:
            fail('cannot read {}: {}'.format(path, error))

        overview = root.find('Overview')
        if overview is None or not overview.get('Name'):
            fail('the document has no Overview/@Name')
        self.name = overview.get('Name')

        # A declared type is passed by value when it is an enumeration, and by
        # const reference otherwise.
        self.by_value = set()
        self.declared = set()
        self.imported = set()
        # The types this document declares, in document order, with their kind.
        self.types = []
        # The same, for every document this one includes: (document, space, name, kind).
        self.imported_types = []
        # The field names of every enumeration in reach, by every spelling of its type.
        self.enum_fields = {}
        # (name, type) of each field of every structure in reach, by every spelling.
        self.struct_fields = {}
        # The C++ spelling of every container in reach, by every spelling of its type.
        self.containers = {}
        local = set(declared.get('Name') for declared in
                    root.findall('./DataTypeList/DataType'))
        for declared in root.findall('./DataTypeList/DataType'):
            kind = (declared.get('Type') or '').lower()
            type_name = declared.get('Name')
            if not type_name:
                continue
            self.declared.add(type_name)
            self.types.append((type_name, kind))
            if kind in ('enumeration', 'enumerate'):
                self.by_value.add(type_name)
                self.enum_fields[type_name] = fields_of(declared)
            elif kind == 'structure':
                self.struct_fields[type_name] = members_of(declared)
            elif kind == 'container':
                self.containers[type_name] = container_of(declared, self.name, local)

        self.constants = []
        for constant in root.findall('./ConstantList/Constant'):
            if constant.get('Name'):
                self.constants.append((constant.get('Name'),
                                       constant.get('DataType')))

        self._read_included(root, path)

        # The (kind, name) of each message and attribute whose values stay out of the logs.
        self.hidden = set(
            ((entry.get('MethodType') or 'update').lower(), entry.get('Name'))
            for path in ('./MethodList/Method', './AttributeList/Attribute')
            for entry in root.findall(path)
            if (entry.get('LogValue') or '').lower() == 'false')

        self.requests = []
        # The response each request is answered with, by request name.
        self.response_of = {}
        self.responses = []
        self.broadcasts = []
        # A .fsml declares its methods in the same list, under two other kinds.
        self.actions = []
        self.triggers = []
        # A Condition is a third .fsml kind: a guard calls it, it carries its own
        # return type, and its generated name has no prefix.
        self.conditions = []
        for method in root.findall('./MethodList/Method'):
            kind = (method.get('MethodType') or '').lower()
            entry = (method.get('Name'), self._params(method))
            if kind == 'condition':
                self.conditions.append((method.get('Name'), self._params(method),
                                        method.get('Return') or 'bool'))
                continue
            if kind == 'request':
                self.requests.append(entry)
                if method.get('Response'):
                    self.response_of[method.get('Name')] = method.get('Response')
            elif kind == 'response':
                self.responses.append(entry)
            elif kind == 'broadcast':
                self.broadcasts.append(entry)
            elif kind == 'action':
                self.actions.append(entry)
            elif kind == 'trigger':
                self.triggers.append(entry)

        # Where each action runs: "<stimulus> in <state>", one per transition.
        self.runs_on = {}
        # Action -> {"entry": [states], "exit": [states]}: the states whose entry or exit runs it.
        self.runs_in = {}
        for state in root.iter('State'):
            for kind, tag in (('entry', 'EntryList'), ('exit', 'ExitList')):
                for call in state.findall('./{}/ActionCall'.format(tag)):
                    states = self.runs_in.setdefault(call.get('Action'), {}).setdefault(kind, [])
                    if state.get('Name') not in states:
                        states.append(state.get('Name'))
        # Action -> (place, ((attribute, new value, arguments reading it), ...), where):
        # the attributes its transition's "set" assigns before the action runs; a place
        # names the guard and target of a transition whose event and state another shares.
        self.set_first = {}
        # Action -> [(place, where)]: transitions with no "set" at a place another shares.
        self.kept_at = {}
        moves = [(state, move, '{} in {}'.format(move.get('Stimulus'), state.get('Name')))
                 for state in root.iter('State')
                 for move in state.findall('./TransitionList/Transition')
                 if move.get('Stimulus')]
        shared = {}
        for _, _, where in moves:
            shared[where] = shared.get(where, 0) + 1
        states = {state.get('ID'): state.get('Name') for state in root.iter('State')}
        entries = {state.get('ID'): [call.get('Action') for call in
                                     state.findall('./EntryList/ActionCall')]
                   for state in root.iter('State')}
        # Action -> [(where, target, entry actions)]: a transition into another state whose
        # entry calls actions, which run after this action.
        self.before_entry = {}
        for state, move, where in moves:
            target = move.get('To')
            if target and target != state.get('ID') and entries.get(target):
                for call in move.iter('ActionCall'):
                    self.before_entry.setdefault(call.get('Action'), []).append(
                        (where, states.get(target, target), entries[target]))
        # Trigger -> the states that take it, those inside a composite that does included.
        self.taken_in = {}
        for state, move, _ in moves:
            if move.get('StimulusKind') == 'Trigger':
                self.taken_in.setdefault(move.get('Stimulus'), set()).update(
                    inside.get('Name') for inside in state.iter('State'))
        # Trigger -> ["STATE -> TARGET"]: its transitions that call no action.
        self.bare_moves = {}
        for state, move, where in moves:
            if move.get('StimulusKind') == 'Trigger' and move.find('.//ActionCall') is None:
                self.bare_moves.setdefault(move.get('Stimulus'), []).append('{} -> {}'.format(
                    state.get('Name'), states.get(move.get('To'), 'itself')
                    if move.get('To') else 'itself'))
        for state, move, where in moves:
            place = where
            if shared[where] > 1:
                bits = ['guarded' if move.find('Guard') is not None else 'no guard']
                if move.get('To'):
                    bits.append('to ' + states.get(move.get('To'), move.get('To')))
                place = '{} ({})'.format(where, ', '.join(bits))
            sets = {}
            for change in move.iter('AttributeSet'):
                sets[change.get('Attribute')] = (change.findtext('Expression') or
                                                 change.get('Value') or '').strip()
            for call in move.iter('ActionCall'):
                self.runs_on.setdefault(call.get('Action'), []).append(where)
                if not sets:
                    if place != where and (place, where) not in \
                            self.kept_at.get(call.get('Action'), []):
                        self.kept_at.setdefault(call.get('Action'), []).append((place, where))
                    continue
                reads = {}
                for argument in call.iter('Argument'):
                    if argument.get('Source') == 'Attribute' and argument.get('Value') in sets:
                        reads.setdefault(argument.get('Value'), []).append(argument.get('Name'))
                self.set_first.setdefault(call.get('Action'), []).append(
                    (place, tuple((name, value, tuple(reads.get(name, ())))
                                  for name, value in sets.items()), where))

        # The events of a .fsml no EventSend and no OnFinal raises: a body sends them.
        raised = set(send.get('Event') for send in root.iter('EventSend'))
        raised.update(state.get('OnFinal') for state in root.iter('State'))
        self.unraised = [event.get('Name') for event in root.findall('./EventList/Event')
                         if event.get('Name') not in raised]

        self.attributes = []
        for attribute in root.findall('./AttributeList/Attribute'):
            self.attributes.append((attribute.get('Name'), attribute.get('DataType')))

        # The machines this one hosts: (alias, document, hosting states in document
        # order). load_imports() reads each into self.imports.
        places = {}
        for state in root.iter('State'):
            if state.get('Submachine'):
                places.setdefault(state.get('Submachine'), []).append(state.get('Name'))
        self.hosted = [(location.get('Alias'), location.get('Name'),
                        places.get(location.get('Alias'), []))
                       for location in root.findall('./IncludeList/Location')
                       if location.get('Alias') and location.get('Name')]
        self.imports = []

    def load_imports(self, hosts=()):
        """Reads every hosted machine: (its Interface, its document, its hosting states),
        each with the machines it hosts in turn."""
        self.imports = []
        hosts = hosts + (os.path.abspath(self.path),)
        for alias, document, states in self.hosted:
            if not os.path.isfile(document):
                fail('{} hosts machine {} from {}, and there is no such file. The path is '
                     'spelled from the project root.'.format(self.path, alias, document))
            if os.path.abspath(document) in hosts:
                fail('{} hosts machine {} from {}, which hosts {} in turn.'.format(
                    self.path, alias, document, self.path))
            inner = Interface(document)
            inner.load_imports(hosts)
            self.imports.append((inner, document, states))
        return self.imports

    def all_imports(self):
        """Every machine hosted at any depth, once each: (Interface, document, the
        states hosting it)."""
        merged = {}
        for inner, document, states in self.imports:
            for entry in [(inner, document, states)] + inner.all_imports():
                held = merged.setdefault(os.path.normpath(entry[1]), (entry[0], entry[1], []))
                held[2].extend(state for state in entry[2] if state not in held[2])
        return list(merged.values())

    def hosting(self):
        """By hosted document, at any depth: "<host> in <its hosting states>" per host."""
        places = {}
        for inner, document, states in self.imports:
            held = places.setdefault(os.path.normpath(document), [])
            held.append('{} in {}'.format(self.name, ', '.join(states)))
            for key, deeper in inner.hosting().items():
                held = places.setdefault(key, [])
                held.extend(place for place in deeper if place not in held)
        return places

    def hosted_instances(self):
        """The hosted instances codegen.jar declares a handler for: one per hosting
        state, and each instance's own in turn."""
        return sum(len(states) * (1 + inner.hosted_instances())
                   for inner, _, states in self.imports)

    def _params(self, method):
        result = []
        for param in method.findall('./ParamList/Parameter'):
            result.append((param.get('Name'), param.get('DataType')))
        return result

    def _read_included(self, root, path):
        """Registers the types an included document declares.

        An enumeration is passed by value wherever it was declared, so a document
        that only imports one still has to know it is an enumeration. Without this
        the skeleton writes a const reference, the generated base declares the same
        method by value, and the override is refused as not virtual.
        """
        folder = os.path.dirname(os.path.abspath(path))
        for location in root.findall('./IncludeList/Location'):
            name = location.get('Name')
            if not name:
                continue
            for candidate in (os.path.join(folder, os.path.basename(name)),
                              os.path.join(folder, name),
                              os.path.abspath(name)):
                if os.path.isfile(candidate):
                    self._read_types_of(candidate)
                    break

    def _read_types_of(self, path):
        """The declarations of an included document, qualified by its namespace."""
        try:
            included = ET.parse(path).getroot()
        except (ET.ParseError, OSError):
            return
        overview = included.find('./Overview')
        space = overview.get('Name') if overview is not None else ''
        local = set(declared.get('Name') for declared in
                    included.findall('./DataTypeList/DataType'))
        for declared in included.findall('./DataTypeList/DataType'):
            type_name = declared.get('Name')
            if not type_name:
                continue
            kind = (declared.get('Type') or '').lower()
            self.imported_types.append((os.path.basename(path), space, type_name, kind))
            spellings = [type_name]
            if space:
                spellings.append('{}::{}'.format(space, type_name))
            for spelling in spellings:
                self.imported.add(spelling)
                if kind in ('enumeration', 'enumerate'):
                    self.by_value.add(spelling)
                    self.enum_fields[spelling] = fields_of(declared)
                elif kind == 'structure':
                    self.struct_fields[spelling] = members_of(declared, space, local)
                elif kind == 'container':
                    self.containers[spelling] = container_of(declared, space, local)

    def cpp_type(self, type_name):
        """The C++ spelling of a document type, and how it is passed.

        The generator passes a primitive and an enumeration by value and
        everything else by const reference: String, BinaryBuffer, Structure,
        Container and Imported. An override that disagrees is refused as not
        virtual, so an enumeration declared in an included document has to be
        known here as one.
        """
        if type_name in SCALARS:
            return SCALARS[type_name], False
        if type_name in CLASSES:
            return CLASSES[type_name], True
        if type_name in self.declared:
            qualified = '{}::{}'.format(self.name, type_name)
            return qualified, type_name not in self.by_value
        # A type from an included document already carries its namespace. An
        # enumeration among them is a primitive and is passed by value.
        return type_name, ('::' in type_name) and (type_name not in self.by_value)

    def signature(self, params):
        if not params:
            return ''
        parts = []
        for param_name, type_name in params:
            cpp, by_ref = self.cpp_type(type_name)
            parts.append('const {} & {}'.format(cpp, param_name) if by_ref
                         else '{} {}'.format(cpp, param_name))
        return ' ' + ', '.join(parts) + ' '

    def passed_as(self, type_name):
        """How a value of this type appears in a generated parameter list.

        A primitive and an enumeration are passed by value, everything else by
        const reference. This is the method-parameter rule, and an override that
        disagrees with it is refused as not virtual.
        """
        cpp, by_ref = self.cpp_type(type_name)
        return 'const {} &'.format(cpp) if by_ref else cpp

    def attribute_setter(self, type_name, machine):
        """How a generated attribute setter takes its value.

        The two generators differ here and neither follows the parameter rule
        above: a .siml provider base takes every attribute by const reference,
        a scalar included, while a .fsml machine applies the parameter rule.
        """
        if machine:
            return self.passed_as(type_name)
        return 'const {} &'.format(self.cpp_type(type_name)[0])

    def generated(self):
        """The names codegen.jar generated for this document."""
        if self._generated is None:
            try:
                self._generated = codegen_names.names_of_one(self.path)
            except codegen_names.CodegenError as error:
                fail(str(error))
        return self._generated

    def spell(self, kind, name, role='call'):
        """The C++ name codegen.jar gave one role of one element of this document."""
        try:
            return self.generated().name(kind, name, role)
        except codegen_names.CodegenError as error:
            fail(str(error))

    def generated_params(self, kind, name, role='call'):
        """The parameter list codegen.jar declared for that role, defaults removed."""
        self.spell(kind, name, role)
        return self.generated().params(kind, name, role)


def provider_files(iface, class_name, include_root):
    header = ['/**',
              ' * \\file    {}.hpp'.format(class_name),
              ' * \\brief   Provider of the {} service.'.format(iface.name),
              ' **/',
              '#ifndef {}_HPP'.format(class_name.upper()),
              '#define {}_HPP'.format(class_name.upper()),
              '',
              '#include "areg/base/areg_global.h"',
              '#include "areg/component/Component.hpp"',
              '#include "{}/{}ProviderBase.hpp"'.format(include_root, iface.name),
              '',
              'class {} final : public    areg::Component'.format(class_name),
              '{}, protected {}ProviderBase'.format(' ' * (len(class_name) + 13), iface.name),
              '{',
              'public:',
              '    {}(const areg::ComponentEntry & entry, areg::ComponentThread & owner);'.format(class_name),
              '',
              'protected:']
    for name, params in iface.requests:
        header.append('    //!< Implements the {} request.'.format(name))
        header.append('    void {}({}) final;'.format(iface.spell('request', name),
                                                     iface.generated_params('request', name)))
    header += ['',
               'private:',
               '    //! This component as a reference, for a member initialiser that takes one.',
               '    inline {} & self()'.format(class_name),
               '    {   return (*this); }',
               '',
               '    {}() = delete;'.format(class_name),
               '    AREG_NOCOPY_NOMOVE({});'.format(class_name),
               '};',
               '',
               '#endif // {}_HPP'.format(class_name.upper()),
               '']

    source = ['/**',
              ' * \\file    {}.cpp'.format(class_name),
              ' * \\brief   Provider of the {} service.'.format(iface.name),
              ' **/',
              '#include "{}.hpp"'.format(class_name),
              '',
              '#include "areg/component/ComponentThread.hpp"',
              '',
              '{}::{}(const areg::ComponentEntry & entry, areg::ComponentThread & owner)'.format(class_name, class_name),
              '    : areg::Component(entry, owner)',
              '    , {}ProviderBase(static_cast<areg::Component &>(*this))'.format(iface.name),
              '{']
    if iface.attributes:
        source.append('    // An attribute is invalid until it is set once.')
        for attr_name, type_name in iface.attributes:
            source.append('    // {}( value );'.format(
                iface.spell('attribute', attr_name, 'set')))
    source += ['}', '']

    responses = {name for name, _ in iface.responses}
    for name, params in iface.requests:
        source.append('void {}::{}({})'.format(class_name, iface.spell('request', name),
                                               iface.generated_params('request', name)))
        source.append('{')
        source.append('    // TODO: implement the request.')
        if name in responses:
            answer = next(p for n, p in iface.responses if n == name)
            if answer:
                # The answer carries values this stub cannot invent, so the call
                # is written out with its types for the implementation to fill.
                source.append('    // Answer with:')
                source.append('    // {}({});'.format(
                    iface.spell('response', name),
                    iface.generated_params('response', name).strip()))
            else:
                source.append('    {}();'.format(iface.spell('response', name)))
        source.append('}')
        source.append('')
    return '\n'.join(header), '\n'.join(source)


def consumer_files(iface, class_name, include_root):
    header = ['/**',
              ' * \\file    {}.hpp'.format(class_name),
              ' * \\brief   Consumer of the {} service.'.format(iface.name),
              ' **/',
              '#ifndef {}_HPP'.format(class_name.upper()),
              '#define {}_HPP'.format(class_name.upper()),
              '',
              '#include "areg/base/areg_global.h"',
              '#include "areg/component/Component.hpp"',
              '#include "{}/{}ConsumerBase.hpp"'.format(include_root, iface.name),
              '',
              'class {} final : public    areg::Component'.format(class_name),
              '{}, protected {}ConsumerBase'.format(' ' * (len(class_name) + 13), iface.name),
              '{',
              'public:',
              '    {}(const areg::ComponentEntry & entry, areg::ComponentThread & owner);'.format(class_name),
              '',
              'protected:',
              '    //!< Called on every connection change. The first place a request may be sent.',
              '    bool service_connected(areg::ServiceConnectionState status, areg::ProxyBase & proxy) final;']
    for name, params in iface.responses:
        header.append('    //!< Answer of the {} request.'.format(name))
        header.append('    void {}({}) final;'.format(iface.spell('response', name),
                                                     iface.generated_params('response', name)))
    for name, params in iface.requests:
        header.append('    //!< The {} request could not be executed.'.format(name))
        header.append('    void {}({}) final;'.format(
            iface.spell('request', name, 'failed'),
            iface.generated_params('request', name, 'failed').strip()))
    for name, params in iface.broadcasts:
        header.append('    //!< Broadcast {}.'.format(name))
        header.append('    void {}({}) final;'.format(iface.spell('broadcast', name),
                                                     iface.generated_params('broadcast', name)))
    for attr_name, type_name in iface.attributes:
        header.append('    //!< New value of the {} attribute.'.format(attr_name))
        header.append('    void {}({}) final;'.format(
            iface.spell('attribute', attr_name, 'on_update'),
            iface.generated_params('attribute', attr_name, 'on_update').strip()))
    header += ['',
               'private:',
               '    {}() = delete;'.format(class_name),
               '    AREG_NOCOPY_NOMOVE({});'.format(class_name),
               '};',
               '',
               '#endif // {}_HPP'.format(class_name.upper()),
               '']

    source = ['/**',
              ' * \\file    {}.cpp'.format(class_name),
              ' * \\brief   Consumer of the {} service.'.format(iface.name),
              ' **/',
              '#include "{}.hpp"'.format(class_name),
              '',
              '#include "areg/appbase/Application.hpp"',
              '#include "areg/component/ComponentThread.hpp"',
              '',
              '{}::{}(const areg::ComponentEntry & entry, areg::ComponentThread & owner)'.format(class_name, class_name),
              '    : areg::Component(entry, owner)',
              '    , {}ConsumerBase(entry.mDependencyServices[0].mRoleName, owner)'.format(iface.name),
              '{',
              '}',
              '',
              'bool {}::service_connected(areg::ServiceConnectionState status, areg::ProxyBase & proxy)'.format(class_name),
              '{',
              '    bool result{ false };',
              '    if ({}ConsumerBase::service_connected(status, proxy))'.format(iface.name),
              '    {',
              '        result = true;',
              '        if (areg::is_service_connected(status))',
              '        {']
    if iface.attributes or iface.broadcasts:
        source.append('            // Subscriptions are made here, and again after every reconnection.')
    for attr_name, _ in iface.attributes:
        source.append('            {}(true);'.format(
            iface.spell('attribute', attr_name, 'notify')))
    for name, _ in iface.broadcasts:
        source.append('            {}(true);'.format(iface.spell('broadcast', name, 'notify')))
    source += ['            // TODO: send the first request here.',
               '        }',
               '    }',
               '',
               '    return result;',
               '}',
               '']

    for name, params in iface.responses:
        source += ['void {}::{}({})'.format(class_name, iface.spell('response', name),
                                            iface.generated_params('response', name)),
                   '{', '    // TODO: handle the answer.', '}', '']
    for name, _ in iface.requests:
        source += ['void {}::{}(areg::ResultType /*reason*/)'.format(
                       class_name, iface.spell('request', name, 'failed')),
                   '{', '    // TODO: retry when is_connected(), or report.', '}', '']
    for name, params in iface.broadcasts:
        source += ['void {}::{}({})'.format(class_name, iface.spell('broadcast', name),
                                            iface.generated_params('broadcast', name)),
                   '{', '    // TODO: handle the broadcast.', '}', '']
    for attr_name, type_name in iface.attributes:
        source += ['void {}::{}({})'.format(
                       class_name, iface.spell('attribute', attr_name, 'on_update'),
                       iface.generated_params('attribute', attr_name, 'on_update').strip()),
                   '{',
                   '    if (state == areg::DataState::DataIsOK)',
                   '    {',
                   '        // TODO: use the new value.',
                   '    }',
                   '}',
                   '']
    return '\n'.join(header), '\n'.join(source)


def handler_casts(machine):
    """The arguments of the machine's constructor: its own handler, then one per hosted
    instance, in the order codegen.jar declared them."""
    casts = ['static_cast<{}ActionHandler &>(self())'.format(machine.name)]
    handlers = machine.generated().entries('handler')
    if machine.imports and len(handlers) != machine.hosted_instances():
        fail('codegen.jar declared {} hosted handler(s) for {}, which hosts {} instance(s). '
             'This is a defect of the tool, not of the document.'.format(
                 len(handlers), machine.path, machine.hosted_instances()))
    for entry in handlers.values():
        casts.append('static_cast<{} &>(self())'.format(entry['returns']['call']))
    return casts


def hosted_bases(machine):
    """The action handler class of each machine this one hosts, once each."""
    return list(dict.fromkeys('{}ActionHandler'.format(inner.name)
                              for inner, _, _ in machine.all_imports()))


def hosted_runs(machine, kind, spelled, service=None):
    """The note tail of a host's own action or condition that a hosted machine declares
    too: one override serves both, so each such machine is named with its states."""
    tails = []
    for inner, _, states in machine.all_imports():
        if kind == 'condition':
            names = [name for name, _, _ in inner.conditions
                     if inner.generated().has('condition', name)]
        else:
            names = [name for name, _ in inner.actions]
        for name in names:
            if inner.spell(kind, name) != spelled:
                continue
            tail = '; {} runs it too, in {}'.format(inner.name, ', '.join(states))
            if kind == 'action':
                tail += set_first(inner, name) + (answers_on(inner, service, name)
                                                  if service else '')
            tails.append(tail)
    return ''.join(tails)


def hosted_overrides(machine, indent=4, service=None):
    """The actions and conditions of every hosted machine: one body serves every
    instance. A name the host already declares is written once. With service, the
    interface of the provider, an action names the requests its trigger leaves open. The
    note of a name names every machine that runs it."""
    runners = {}
    for inner, _, states in machine.all_imports():
        for name, _, _ in inner.conditions:
            if inner.generated().has('condition', name):
                runners.setdefault(('condition', inner.spell('condition', name)), []).append(
                    (inner, states, name))
        for name, _ in inner.actions:
            runners.setdefault(('action', inner.spell('action', name)), []).append(
                (inner, states, name))

    def where(kind, spelled):
        """Each machine that runs a name, in its states."""
        return '; '.join('{} runs it, in {}{}'.format(
            inner.name, ', '.join(states), '' if kind != 'action' else set_first(inner, name)
            + (answers_on(inner, service, name) if service else ''))
            for inner, states, name in runners[(kind, spelled)])
    done = set(machine.spell('action', name) for name, _ in machine.actions)
    done.update(machine.spell('condition', name) for name, _, _ in machine.conditions
                if machine.generated().has('condition', name))
    pad = ' ' * indent
    lines = []
    for inner, _, states in machine.all_imports():
        for name, params, returns in inner.conditions:
            if not inner.generated().has('condition', name):
                continue
            spelled = inner.spell('condition', name)
            if spelled in done:
                continue
            done.add(spelled)
            lines += ['{}{} {}({}) final'.format(pad, inner.generated().returns('condition', name),
                                                 spelled,
                                                 inner.generated_params('condition', name)),
                      pad + '{',
                      marker('condition_' + name, ASK + '; ' + where('condition', spelled),
                             indent + 4),
                      placeholder('{}    return {};'.format(pad, default_expr(inner, returns))),
                      pad + '}',
                      '']
        for name, params in inner.actions:
            spelled = inner.spell('action', name)
            if spelled in done:
                continue
            done.add(spelled)
            lines += ['{}void {}({}) final'.format(pad, spelled,
                                                   inner.generated_params('action', name)),
                      pad + '{',
                      marker(spelled, 'perform the effect; ' + where('action', spelled),
                             indent + 4),
                      pad + '}',
                      '']
    return lines


def request_failed_report(name, who=None):
    """The lines a request_<name>_failed handler logs its reason with; who is a C string
    expression naming the client, or None."""
    return ['        GLOBAL_ERR("{}request {} failed, reason %s%s"{}, areg::as_string(reason),'
            .format('%s: ' if who else '', name, ', ' + who if who else ''),
            '                   (reason == areg::ResultType::RequestBusy ? ": the provider '
            'has not answered the previous {}"'.format(name),
            '                    : reason == areg::ResultType::RequestUnsupported ? ": provider '
            'and consumer were not built from one definition of the interface"',
            '                    : ""));']


FORWARD_ACTIVE = re.compile(r'whichever instance of (\w+) is active now')
FORWARD_STATE = re.compile(r'hosted by state (\w+)')


def forward_reach(entry):
    """What a forwarded trigger reaches, as codegen.jar's brief states it, or ''."""
    brief = entry.get('brief', '')
    active, state = FORWARD_ACTIVE.search(brief), FORWARD_STATE.search(brief)
    if active:
        return ('   -- the {} instance active now; false if none: nothing ran, so a request '
                'body answers its caller itself'.format(active.group(1)))
    if state:
        return '   -- only the one {0} hosts; false when {0} is not active'.format(state.group(1))
    return ''


def forwarded(machine):
    """The forwarded triggers of a host machine, the one reaching the active instance first."""
    entries = machine.generated().entries('forward').items()
    return sorted(entries, key=lambda item: not FORWARD_ACTIVE.search(item[1].get('brief', '')))


def forward_call(name, entry):
    """The call of one forwarded trigger, with its parameter names."""
    return 'mFsm.{}({})'.format(name, ', '.join(
        part.split()[-1].lstrip('&*') for part in
        codegen_names.split_params(entry['params']['call'])))


FORWARD_TRIGGER = re.compile(r'Forwards the trigger (\w+) to')


def raised_calls(machine):
    """{trigger: the calls a request body raises it with, in order}: the one call that
    reaches it, else each hosting state's forwarder and then the host's own trigger."""
    reach, active = {}, set()
    for name, entry in forwarded(machine) if machine.imports else []:
        trigger = FORWARD_TRIGGER.search(entry.get('brief', ''))
        key = trigger.group(1) if trigger else name
        if FORWARD_ACTIVE.search(entry.get('brief', '')):
            reach[key] = [forward_call(name, entry)]
            active.add(key)
        elif key not in active:
            reach.setdefault(key, []).append(forward_call(name, entry))
    for name, params in machine.triggers:
        reach.setdefault(name, []).append('mFsm.{}({})'.format(
            machine.spell('trigger', name), ', '.join(pname for pname, _ in params)))
    return reach


def raise_rule(calls, params):
    """What a request body does with the calls that raise its trigger. An argument that is
    no parameter of the request is named as the trigger's own."""
    said = '; on false '.join(calls)
    passed = [arg for call in calls for arg in call[call.index('(') + 1:-1].split(', ') if arg]
    own = [arg for arg in dict.fromkeys(passed) if arg not in params]
    if not own:
        return 'raise {} and decide nothing'.format(said)
    return ('raise {}, where the parameter{} the trigger\'s: pass the value this request gives '
            'it, and decide nothing else'.format(
                said, ' {} is'.format(own[0]) if len(own) == 1
                else 's {} are'.format(', '.join(own))))


def hosted_first(machine, trigger, raised, asked):
    """The addition to the rule of a request whose trigger returns false in states hosting
    a machine with triggers no request is named after, or ''."""
    said = []
    own = set(name for name, _ in machine.triggers)
    for inner, _, states in machine.imports:
        left = [state for state in states if state not in machine.taken_in.get(trigger, ())]
        calls = [call for name, _ in inner.triggers if name not in own and name not in asked
                 for call in raised.get(name, [])]
        if left and calls:
            said.append('; in {} it returns false: a request the {} hosted there takes goes '
                        'to {} first, and here on false'.format(
                            ', '.join(left), inner.name, ' or '.join(calls)))
    return ''.join(said)


def bare_answer(machine, trigger, chained):
    """How a request raising trigger is answered, when some of its transitions run no action."""
    bare = list(machine.bare_moves.get(trigger, []))
    every = sum(1 for place in [p for places in machine.runs_on.values() for p in places]
                if place.split(' in ')[0] == trigger)
    for inner, _, _ in machine.all_imports():
        bare += [move for move in inner.bare_moves.get(trigger, []) if move not in bare]
        every += sum(1 for places in inner.runs_on.values() for place in places
                     if place.split(' in ')[0] == trigger)
    last = 'the last' if chained else 'it'
    if not bare:
        return (': the action it runs answers, and this body answers only when {} returns '
                'false'.format(last))
    named = ', '.join(bare[:4]) + (' and {} more'.format(len(bare) - 4) if len(bare) > 4 else '')
    runs = 'runs' if len(bare) == 1 else 'run'
    if every:
        return (': the action it runs answers, and this body answers only when {0} returns '
                'false. {1} {2} no action: a request taken there is answered only by an action '
                'of a later transition'.format(last, named, runs))
    return ('; this body answers when {0} returns false. {1} {2} no action: a request taken '
            'there is answered by an action of a later transition, or by this body when {3} '
            'returns true'.format(last, named, runs, 'one' if chained else 'it'))


def forward_calls(machine):
    """How a request handler reaches the hosted instances, as comment lines."""
    return ['    //   {};'.format(forward_call(name, entry)) for name, entry in forwarded(machine)]


def machine_files(iface, class_name, include_root):
    """The component that hosts a state machine and implements its actions."""
    guard = class_name.upper() + '_HPP'
    header = ['/**',
              ' * \\file    {}.hpp'.format(class_name),
              ' * \\brief   Host of the {} state machine.'.format(iface.name),
              ' **/',
              '#ifndef {}'.format(guard),
              '#define {}'.format(guard),
              '',
              '#include "areg/base/areg_global.h"',
              '#include "areg/component/Component.hpp"',
              '#include "{}/{}ActionHandler.hpp"'.format(include_root, iface.name),
              '#include "{}/{}FSM.hpp"'.format(include_root, iface.name)]
    header += ['#include "{}/{}ActionHandler.hpp"'.format(
        os.path.dirname(document).replace('\\', '/'), inner.name)
        for inner, document, _ in iface.all_imports()]
    header += ['',
              'class {} final : public    areg::Component'.format(class_name),
              '{}, protected {}ActionHandler'.format(' ' * (len(class_name) + 13), iface.name)]
    header += ['{}, protected {}'.format(' ' * (len(class_name) + 13), base)
               for base in hosted_bases(iface)]
    header += ['{',
              'public:',
              '    {}(const areg::ComponentEntry & entry, areg::ComponentThread & owner);'.format(class_name),
              '',
              'protected:',
              '    void startup_component(areg::ComponentThread & comThread) final;',
              '',
              '    void shutdown_component(areg::ComponentThread & comThread) final;',
              '']
    for name, params in iface.actions:
        header.append('    //!< Runs the {} action of the machine.'.format(name))
        header.append('    void {}({}) final;'.format(iface.spell('action', name),
                                                     iface.generated_params('action', name)))
    header += ['']
    header += hosted_overrides(iface)
    header += ['',
               'private:',
               '    //! This component as a reference, for a member initialiser that takes one.',
               '    inline {} & self()'.format(class_name),
               '    {   return (*this); }',
               '',
               '    {}FSM  mFsm;    //!< The state machine.'.format(iface.name),
               '',
               '    {}() = delete;'.format(class_name),
               '    AREG_NOCOPY_NOMOVE({});'.format(class_name),
               '};',
               '',
               '#endif // {}'.format(guard),
               '']

    source = ['/**',
              ' * \\file    {}.cpp'.format(class_name),
              ' * \\brief   Host of the {} state machine.'.format(iface.name),
              ' **/',
              '#include "{}.hpp"'.format(class_name),
              '',
              '#include "areg/component/ComponentThread.hpp"',
              '',
              '{}::{}(const areg::ComponentEntry & entry, areg::ComponentThread & owner)'.format(class_name, class_name),
              '    : areg::Component(entry, owner)',
              '    , {}ActionHandler()'.format(iface.name)]
    source += ['    , {}()'.format(base) for base in hosted_bases(iface)]
    source += ['    , mFsm({})'.format(', '.join(handler_casts(iface))),
              '{',
              '}',
              '',
              'void {}::startup_component(areg::ComponentThread & comThread)'.format(class_name),
              '{',
              '    areg::Component::startup_component(comThread);',
              '    mFsm.init_fsm(&comThread);',
              '}',
              '',
              'void {}::shutdown_component(areg::ComponentThread & comThread)'.format(class_name),
              '{',
              '    mFsm.release_fsm();',
              '    areg::Component::shutdown_component(comThread);',
              '}',
              '']
    for name, params in iface.actions:
        source += ['void {}::{}({})'.format(class_name, iface.spell('action', name),
                                            iface.generated_params('action', name)),
                   '{',
                   '    // TODO: perform the effect. Never raise a stimulus from here.',
                   '}',
                   '']
    if iface.triggers:
        source += ['// Stimulus the machine accepts, to be called from a request handler:',
                   '//   ' + '  '.join('mFsm.{}();'.format(iface.spell('trigger', name))
                                       for name, _ in iface.triggers),
                   '']

    return '\n'.join(header), '\n'.join(source)


DECLARATION = re.compile(r'^\s{4}(?!//)([A-Za-z_].*\(.*\).*;)\s*$')


def write(path, text, force, quiet=False):
    """Writes the file or keeps the one that is there. Returns what is on disk.

    A kept file returns its own content, never the text that was proposed for it.
    Every report downstream -- the markers, the worksheet -- is derived from what
    the return value holds, and a report of sections no file contains is filled
    into nothing.
    """
    if os.path.exists(path) and not force:
        print('kept   {}'.format(path))
        try:
            with open(path, encoding='utf-8', errors='replace') as handle:
                return handle.read()
        except OSError:
            return text
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    if quiet and os.path.isfile(path):
        with open(path, encoding='utf-8', errors='replace') as handle:
            if handle.read() == text:
                return text
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(text)
    if not quiet:
        print('wrote  {}'.format(path))
    return text


def print_index(path, text):
    """List the declarations a header carries, so the file needs no second read."""
    found = [DECLARATION.match(line).group(1)
             for line in text.splitlines() if DECLARATION.match(line)]
    # The deleted constructor and the copy guard are boilerplate, not work.
    found = [d for d in found if '= delete' not in d and 'AREG_NOCOPY' not in d]
    if not found:
        return
    print('  {} declares:'.format(os.path.basename(path)))
    for line in found:
        print('    {}'.format(line))


BODY_NOTE = ('  Every declaration above is already overridden in the .cpp with an empty\n'
             '  body: open the .cpp and fill them in. The .hpp needs no second read,\n'
             '  and no name on a generated base class is ever invented.\n'
             '  Include these from your own sources by name alone, for example\n'
             '  #include "{}". Only generated headers take a src/ prefix: they are\n'
             '  written into a mirror tree, and your own files are not in it.')

HOST_NOTE = ('  {name} is a standalone component that owns the machine. Delete both\n'
             '  files and hold the machine as a member of the provider instead when the\n'
             '  provider is what drives it.')


# A machine override whose section below spells it, and the one line all of them fold to.
OVERRIDE = re.compile(r'^  override (\w+) (\w+)\(')
# The contract lines that name a member of their own document, not a shared type or rule.
MEMBER_LINES = ('  provider ', '  call ', '  override ', '  in an update_ section')
OVERRIDE_FOLDED = '  override each action_ and condition_ section below, as its "in:" line spells it'


def renamed(first, first_cls, second, second_cls):
    """The (name, name) pair that turns the first quoted body into the second, () when
    they match with their own class names aside, or None when they differ otherwise."""
    if len(first) != len(second):
        return None
    pairs = set()
    for one, two in zip(first, second):
        one = re.split(r'(\W+)', re.sub(r'\b{}\b'.format(re.escape(first_cls)), '\0', one))
        two = re.split(r'(\W+)', re.sub(r'\b{}\b'.format(re.escape(second_cls)), '\0', two))
        if len(one) != len(two):
            return None
        pairs.update((a, b) for a, b in zip(one, two) if a != b)
    if len(pairs) > 1 or any(not re.match(r'^\w+$', a + b) for a, b in pairs):
        return None
    return next(iter(pairs), ())


def param_names(params):
    """The parameter names of a generated parameter list, in order."""
    names, depth, part = [], 0, ''
    for char in params + ',':
        depth += (char in '<(') - (char in '>)')
        if char == ',' and depth == 0:
            found = re.findall(r'[A-Za-z_]\w*', part.split('=')[0])
            if found:
                names.append(found[-1])
            part = ''
        else:
            part += char
    return names


def hidden_getters(getters, signatures):
    """The lines naming each getter a parameter of these signatures hides, or none."""
    taken = set(name for params in signatures for name in param_names(params))
    hidden = sorted(set(getters) & taken)
    if not hidden:
        return []
    return textwrap.wrap('A parameter hides the getter, and any name of yours, spelt like it. '
                         'Where a function below has a parameter {0}, call the getter as '
                         'this->{1}() in a provider, this->{1}(ds) in a consumer.'
                         .format(' or '.join(hidden), hidden[0]), 76)


def hook_getters(getters, signature):
    """The note of a section whose framework parameters hide a getter, or none."""
    if 'ServiceConnectionState status' not in signature:
        return []
    params = signature[signature.index('(') + 1:signature.rindex(')')]
    return ['the parameter {0} hides the getter here: this->{0}() in a provider, '
            'this->{0}(ds) in a consumer'.format(name)
            for name in param_names(params) if name in getters]


def contract_lines(iface, document, serviced=()):
    """The names a document generates, and nothing about how it was written.

    This is what a caller needs from whoever authored the document: the class to
    build against, what to override and what to call. It is derived from the
    document, so it cannot disagree with what the generator emits.
    """
    out = ['document:  {}'.format(document),
           'interface: {}'.format(iface.name)]
    if document.lower().endswith('.fsml'):
        out.append('classes:   {n}FSM (the machine), {n}ActionHandler (implement this)'
                   .format(n=iface.name))
        # A trigger and an attribute are reached through the machine object; an action
        # and a condition are overrides on the component itself.
        out.append('  the machine object is mFsm in a generated provider: a "call" '
                   'below is mFsm.<name>(...)')
        if iface.triggers:
            out.append('  a trigger returns false when the current state has no transition '
                       'for it: nothing ran, so the request body answers its caller itself')
        out.append('  an action never calls a trigger of this machine: the transition is not '
                   'finished. send_event() queues an event instead')
        if iface.imports:
            out.append('  a machine it hosts, and the one hosting it, count as this machine')
        for name in iface.unraised:
            out.append('  call     void send_event({}::FsmEventValue::{})   -- no transition '
                       'sends {}: a body does'.format(iface.name, iface.spell('event', name), name))
        # Every name below is read from what codegen.jar generated for the document.
        for name, params in iface.triggers:
            out.append('  call     bool {}({})'.format(iface.spell('trigger', name),
                                                     iface.generated_params('trigger', name)))
        for name, entry in forwarded(iface):
            out.append('  call     bool {}({}){}'.format(name, entry['params']['call'],
                                                      forward_reach(entry)))
        for name, kind in iface.attributes:
            getter = iface.spell('attribute', name, 'get')
            out.append('  call     {} {}() / void {}({}){}'
                       .format(iface.cpp_type(kind)[0], getter,
                               iface.spell('attribute', name, 'set'),
                               iface.attribute_setter(kind, True),
                               '   -- a service attribute too: {g}() alone in its provider '
                               'reads the service\'s, mFsm.{g}() this one'.format(g=getter)
                               if getter in serviced else ''))
        for name, params in iface.actions:
            out.append('  override void {}({})'
                       .format(iface.spell('action', name),
                               iface.generated_params('action', name)))
        for name, params, returns in iface.conditions:
            if not iface.generated().has('condition', name):
                continue
            out.append('  override {} {}({})'.format(
                iface.generated().returns('condition', name), iface.spell('condition', name),
                iface.generated_params('condition', name)))
        out += type_lines(iface)
        places = iface.hosting()
        for inner, inner_doc, _ in iface.all_imports():
            out += hosted_contract(inner, inner_doc,
                                   '; '.join(places[os.path.normpath(inner_doc)]))
        return out
    if document.lower().endswith('.dtml'):
        out.append('classes:   none. {} is the namespace the types below are spelled in'
                   .format(iface.name))
        return out + type_lines(iface)
    out.append('classes:   {n}Provider and {n}Consumer build on the generated {n} base'
               .format(n=iface.name))
    for name, params in iface.requests:
        spelled = iface.spell('request', name)
        line = '  provider overrides {}({}); consumer calls {} {}(...) to send it'.format(
            spelled, iface.generated_params('request', name),
            iface.generated().returns('request', name), spelled)
        if iface.generated().has('request', name, 'failed'):
            line += ', overrides {}({}) if it fails'.format(
                iface.spell('request', name, 'failed'),
                iface.generated_params('request', name, 'failed').strip().rsplit(' ', 1)[0])
        if iface.generated().has('request', name, 'reject'):
            line += '; provider calls {}() to reject it (RequestError), {}() to cancel every ' \
                    'open call (RequestCanceled)'.format(iface.spell('request', name, 'reject'),
                                                         iface.spell('request', name, 'cancel'))
        out.append(line)
    for name, params in iface.responses:
        line = '  provider calls {}({}); consumer overrides it'.format(
            iface.spell('response', name), iface.generated_params('response', name))
        if iface.generated().has('response', name, 'notify'):
            line += ', also without a call after {}(true)'.format(
                iface.spell('response', name, 'notify'))
        out.append(line)
    for name, params in iface.broadcasts:
        out.append('  provider calls {}({}); consumer overrides it, subscribed by {}(true)'
                   .format(iface.spell('broadcast', name),
                           iface.generated_params('broadcast', name),
                           iface.spell('broadcast', name, 'notify')))
    for name, kind in iface.attributes:
        spelled = iface.spell('attribute', name, 'get')
        cpp = iface.cpp_type(kind)[0]
        read = iface.passed_as(kind)
        out.append('  provider calls {}({}); consumer overrides {}({}), subscribed by {}(true)'
                   .format(iface.spell('attribute', name, 'set'),
                           iface.attribute_setter(kind, False),
                           iface.spell('attribute', name, 'on_update'),
                           iface.generated_params('attribute', name, 'on_update'),
                           iface.spell('attribute', name, 'notify')))
        # The last value is readable at any time, on both sides, and the two
        # readers do not have the same signature. Reading the generated header to
        # find that out is what this line replaces.
        out.append('  provider reads {t} & {n}(); consumer reads {r} {n}('
                   'areg::DataState & state)'
                   .format(t=cpp, r=read, n=spelled))
    # The hooks the consumer base declares for invalid data, read from what it generated.
    hooks = dict((kind, '{}({})'.format(entry['names']['call'],
                                        entry['params']['call'].strip().rsplit(' ', 1)[0]))
                 for kind, entry in iface.generated().entries('invalid').items())
    data = [kind for kind in ('response', 'broadcast') if kind in hooks]
    parts = []
    if data:
        parts.append('{} for invalid data, which {} never receives'.format(
            ', '.join(hooks[kind] for kind in data), ' or '.join(k + '_' for k in data)))
    if 'request' in hooks:
        parts.append('{} for a failed request this interface does not declare'
                     .format(hooks['request']))
    if parts:
        out.append('  provider never calls these; consumer overrides {}'.format(
            ', and '.join(parts)))
    if list(iface.attributes):
        out.append('  Only a set_ call changes an attribute and notifies; a consumer value '
                   'holds only')
        out.append('  when its state is areg::DataState::DataIsOK. The other states: DataIsInvalid,')
        out.append('  DataIsUnavailable, DataIsUndefined, DataUnexpectedError.')
    # Which of these a consumer handler can trust is not readable from the signatures,
    # and the page that states it is not on the path a project takes.
    attributes = len(list(iface.attributes))
    if attributes > 1 or (attributes and (list(iface.broadcasts) or list(iface.responses))):
        out.append('  set_, broadcast_ and response_ calls in one function arrive in that '
                   'order.')
        out.append('  A consumer handler, and any getter it calls, sees only what arrived '
                   'before')
        out.append('  its own message: set last, or send last, the one whose arrival it '
                   'acts on.')
    return out + type_lines(iface)


def hosted_contract(inner, document, where):
    """What a provider owes a machine its own machine hosts, at any depth."""
    out = ['document:  {}, hosted by {}'.format(document, where),
           '  each hosting state runs its own instance, started afresh on entry; its',
           '  attributes keep their last value. One override below serves every instance.',
           '  A trigger of it is called on mFsm under the forwarded names above.']
    for name, params in inner.actions:
        out.append('  override void {}({})'.format(inner.spell('action', name),
                                                     inner.generated_params('action', name)))
    for name, params, returns in inner.conditions:
        if inner.generated().has('condition', name):
            out.append('  override {} {}({})'.format(
                inner.generated().returns('condition', name), inner.spell('condition', name),
                inner.generated_params('condition', name)))
    return out + type_lines(inner)


def print_contract(iface, document):
    """The contract of one document, on standard output."""
    for line in contract_lines(iface, document):
        print(line)
    return 0


def type_lines(iface):
    """The data types the signatures above are written in, declared here or included.

    A type an included document declares is spelled in that document's namespace and
    is named by every signature above, so the contract states it here rather than
    leaving the reader to open the included document or the generated header.
    """
    out = []
    for path, space, type_name, kind in iface.imported_types:
        spelling = '{}::{}'.format(space, type_name) if space else type_name
        out.append(type_line(space, type_name, kind, ' (from {})'.format(path),
                             iface.struct_fields.get(spelling, []),
                             iface.containers.get(spelling, ''), iface))
    for type_name, kind in iface.types:
        out.append(type_line(iface.name, type_name, kind, '',
                             iface.struct_fields.get(type_name, []),
                             iface.containers.get(type_name, ''), iface))
    for name, kind in iface.constants:
        out.append('  constant {}::{} of type {}'.format(iface.name, name, kind))
    return out


def type_line(space, type_name, kind, origin, fields=(), container='', iface=None):
    """One declared type: its C++ spelling, its fields, and what the generator gives it."""
    scope = '{}::'.format(space) if space else ''
    full = scope + type_name
    if kind in ('enumeration', 'enumerate'):
        return ('  enum class {}, with const char * {}as_string({} value), the value\'s own '
                'name as declared{}'.format(full, scope, full, origin))
    if kind == 'structure':
        if not fields:
            return '  struct {}, public fields none, with a field-by-field == and <<{}'.format(
                full, origin)
        named = ', '.join('{} {}'.format(iface.cpp_type(field_type)[0], field)
                          for field, field_type in fields)
        return ('  struct {}, public fields {}; constructed with no argument or from every '
                'field in this order, with a field-by-field == and <<{}'.format(
                    full, named, origin))
    if kind == 'imported':
        return '  {} names the type your own header declares{}'.format(full, origin)
    if container:
        return '  {} is {}{}'.format(full, container, origin)
    return '  {} is an alias to an areg container{}'.format(full, origin)


# The value a generated call passes until the rule that computes it is written.
# Every spelling below is valid C++17 for its type, so the program compiles and
# runs as generated.
def default_expr(iface, type_name):
    """A value-initialised expression of this document type."""
    if type_name == 'bool':
        return 'false'
    if type_name in SCALARS:
        return '0' if 'float' not in SCALARS[type_name] and \
                      'double' not in SCALARS[type_name] else '0.0'
    return '{}{{}}'.format(iface.cpp_type(type_name)[0])


# The thread argument of a timer a component owns: the component's own thread.
OWNER_THREAD = ', static_cast<areg::DispatcherThread &>(master_thread())'


def pooled_timer_helpers(timer, thread=OWNER_THREAD):
    """The start and stop helpers of a timer with instances, one instance per key."""
    member, size = timer['member'], timer['instances']
    return ['    //! Starts the {} instance of key again from now, or a free one when none runs for '
            'key: it fires once, at least {} ms after the call; an ms passed replaces the {}.'
            .format(timer['name'], timer['timeout'], timer['timeout']),
            '    //! Returns false when all {} run for other keys: nothing is started.'.format(size),
            '    inline bool {}(uint32_t key, uint32_t ms = {})'.format(timer['start'],
                                                                     timer['timeout']),
            '    {',
            '        for (uint32_t i = 0; i < {}; ++i)'.format(size),
            '        {',
            '            if ({0}Busy[i] && ({0}Key[i] == key))'.format(member),
            '            {',
            '                {}[i].start_timer(ms{}, 1);'.format(member, thread),
            '                return true;',
            '            }',
            '        }',
            '',
            '        for (uint32_t i = 0; i < {}; ++i)'.format(size),
            '        {',
            '            if ({}Busy[i] == false)'.format(member),
            '            {',
            '                {0}Busy[i] = true;'.format(member),
            '                {0}Key[i] = key;'.format(member),
            '                {}[i].start_timer(ms{}, 1);'.format(member, thread),
            '                return true;',
            '            }',
            '        }',
            '',
            '        return false;',
            '    }',
            '',
            '    //! Stops the {} instance running for key; safe when none does.'
            .format(timer['name']),
            '    inline void {}(uint32_t key)'.format(timer['stop']),
            '    {',
            '        for (uint32_t i = 0; i < {}; ++i)'.format(size),
            '        {',
            '            if ({0}Busy[i] && ({0}Key[i] == key))'.format(member),
            '            {',
            '                {0}[i].stop_timer();'.format(member),
            '                {0}Busy[i] = false;'.format(member),
            '            }',
            '        }',
            '    }',
            '',
            '    //! Stops every {} instance.'.format(timer['name']),
            '    inline void {}()'.format(timer['stop']),
            '    {',
            '        for (uint32_t i = 0; i < {}; ++i)'.format(size),
            '        {',
            '            {0}[i].stop_timer();'.format(member),
            '            {0}Busy[i] = false;'.format(member),
            '        }',
            '    }',
            '']


# The headers a class that declares a timer needs.
TIMER_INCLUDES = ['#include "areg/component/Timer.hpp"',
                  '#include "areg/component/TimerConsumer.hpp"']


def timer_includes(class_lines):
    """TIMER_INCLUDES when the emitted class names an areg timer type, else nothing."""
    return TIMER_INCLUDES if any('areg::Timer' in line for line in class_lines) else []

# The provider's own lifecycle sections, and the includes they need.
STARTUP_HINT = ('what this provider starts before its service is announced, comThread its '
                'thread, or one // line; a worker thread is a "workers" entry of the service '
                'in design.json')
STARTUP_HINT_WORKERS = ('what this provider starts before its service is announced, comThread '
                        'its thread, or one // line; its workers start and stop on their own')
STARTUP_HINT_MANUAL = ('what this provider starts before its service is announced, comThread '
                       'its thread, or one // line; {} starts a worker where a body calls it, '
                       'and the generated shutdown stops it')
SHUTDOWN_HINT = 'what it stops before the service stops, or one // line'
# Added to both hints when the provider owns a machine.
STARTUP_HINT_MACHINE = ('; the generated lines after this body call mFsm.init_fsm(&comThread), '
                        'and a second call asserts')
SHUTDOWN_HINT_MACHINE = '; the generated lines after this body call mFsm.release_fsm()'


def shutdown_tail(machine, timers, manual, automatic):
    """What the generated lines after the shutdown body stop, beyond the machine."""
    stops = (['stop its timers'] if timers else []) + \
        ['call {}(), which ends every hold() and waits for that thread to end, its {} '
         'section last on it'.format(worker['stop'], worker['exit'])
         for worker in manual]
    tail = ''
    if stops:
        tail = '; {} {}'.format('they also' if machine else 'the generated lines after this body',
                                ' and '.join(stops))
    if automatic:
        tail += '; {} areg::Component::shutdown_component() stops {} and waits for {} to end' \
            .format('then' if machine or stops else 'after this body',
                    ', '.join('the {} thread, its {} section last on it'
                              .format(worker['name'], worker['exit']) for worker in automatic),
                    'it' if len(automatic) == 1 else 'each')
    if manual or automatic:
        tail += '; a send from {} there returns false and reaches nothing'.format(
            ' or '.join(worker['exit'] for worker in list(manual) + list(automatic)))
    return tail
INCLUDES_HINT = ('the #include lines of your own files, of the standard library or of '
                 'areg this provider uses, or one // line')


def includes_marker(state_slot, what):
    """The includes marker of a header beside its state_slot."""
    return marker(state_slot.replace('_state', '_includes'),
                  INCLUDES_HINT.replace('provider', what), 0)


# The headers the consumers a provider watches need.
CONSUMERS_INCLUDES = ['#include <algorithm>', '#include <vector>']

# The line a provider that watches its consumers logs when the first one connects.
CONSUMER_JOINED = '{}: a consumer connected'


def consumer_includes(class_lines):
    """CONSUMERS_INCLUDES when the emitted class watches its consumers, else nothing."""
    return CONSUMERS_INCLUDES if any('mConsumers' in line for line in class_lines) else []


def timer_inits(timers):
    """The initialisers of the timers a class owns."""
    lines = []
    for timer in timers:
        if timer['instances'] > 1:
            lines.append('        , {}{{ {} }}'.format(timer['member'], ', '.join(
                'areg::Timer(static_cast<areg::TimerConsumer &>(self()), "{}_{}")'
                .format(timer['name'], index) for index in range(timer['instances']))))
        else:
            lines.append('        , {}(static_cast<areg::TimerConsumer &>(self()), "{}")'
                         .format(timer['member'], timer['name']))
    return lines


def timer_starts(timers):
    """The calls that start the timers which start with their owner."""
    return ['        {}();'.format(timer['start']) for timer in timers if timer['autostart']]


def timer_stops(timers):
    """The statements that stop every timer of a class."""
    return ['        {}();'.format(timer['stop']) if timer['instances'] > 1
            else '        {}.stop_timer();'.format(timer['member']) for timer in timers]


def timer_branches(timers, ends=False):
    """The process_timer() branch of each timer; with ends, each one returns."""
    lines = []
    pooled = [timer for timer in timers if timer['instances'] > 1]
    single = [timer for timer in timers if timer['instances'] == 1]
    for timer in pooled:
        lines += ['        for (uint32_t i = 0; i < {}; ++i)'.format(timer['instances']),
                  '        {',
                  '            if (&timer == &{}[i])'.format(timer['member']),
                  '            {',
                  '                {}Busy[i] = false;'.format(timer['member']),
                  '                [[maybe_unused]] const uint32_t key = {}Key[i];'
                  .format(timer['member']),
                  marker(timer['slot'], 'what happens when {} fires for key, the one {}() '
                         'took{}'.format(timer['name'], timer['start'], '' if ends else
                             '; a request answered here passes as key its session, from '
                             'unblock_current_request(), and answers with if '
                             '(prepare_response(key)) response_<name>(...) after the set_ '
                             'calls the answer reports'), 16),
                  '                return;',
                  '            }',
                  '        }']
    for index, timer in enumerate(single):
        lines += ['        {}if (&timer == &{})'.format(
                      '' if index == 0 or ends else 'else ', timer['member']),
                  '        {',
                  marker(timer['slot'], 'what happens each time {} fires'
                         .format(timer['name']), 12)] + (
                  ['            return;'] if ends else []) + [
                  '        }'] + ([''] if ends and index + 1 < len(single) else [])
    return lines


def timer_helpers(timers, thread=OWNER_THREAD):
    """The start and stop helpers of each timer; thread None fires it on the calling thread."""
    thread = thread or ''
    lines = []
    for timer in timers:
        if timer['instances'] > 1:
            lines += pooled_timer_helpers(timer, thread)
            continue
        every = 'every {} ms until stopped'.format(timer['timeout']) \
            if timer['count'].endswith('CONTINUOUSLY') \
            else 'once, at least {} ms after the call'.format(timer['timeout']) \
            if timer['count'] == '1' \
            else '{} times, every {} ms'.format(timer['count'], timer['timeout'])
        lines += ['    //! Starts {} again from now: it fires {}; an ms passed replaces the {}.'
                  .format(timer['name'], every, timer['timeout']),
                  '    inline void {}(uint32_t ms = {})'.format(timer['start'], timer['timeout']),
                  '    {',
                  '        {}.stop_timer();'.format(timer['member']),
                  '        {}.start_timer(ms{}, {});'.format(
                      timer['member'], thread, timer['count']),
                  '    }',
                  '',
                  '    //! Stops {}; safe whether or not it runs, which {}.is_active() tells.'
                  .format(timer['name'], timer['member']),
                  '    inline void {}()'.format(timer['stop']),
                  '    {',
                  '        {}.stop_timer();'.format(timer['member']),
                  '    }',
                  '']
    return lines


def timer_members(timers):
    """The members of each timer of a class."""
    lines = []
    for timer in timers:
        count = '[{}]'.format(timer['instances']) if timer['instances'] > 1 else ''
        lines += ['    areg::Timer {}{};    //!< {}'.format(
            timer['member'], count,
            timer['description'] or 'The timer "{}".'.format(timer['name'])),
            '']
        if count:
            lines += ['    uint32_t {}Key{}{{}};    //!< The key each instance runs for.'
                      .format(timer['member'], count),
                      '',
                      '    bool {}Busy{}{{}};    //!< True while an instance runs.'
                      .format(timer['member'], count),
                      '']
    return lines


def consumers_watch(iface, cls, timed=True):
    """The consumer_connected override of a provider that watches its consumers. Without
    timed no deadline runs, and consumer_left is written filled."""
    kept = ['    //! Called in the consumers_gone body, keeps the program running past it.',
            '    inline void keep_running()',
            '    {   mKeepRunning = true; }',
            '']
    return (kept if timed else []) + [
            '    bool consumer_connected(const areg::ProxyAddress & client, '
            'areg::ServiceConnectionState status) final',
            '    {',
            '        const bool result{{ {}ProviderBase::consumer_connected(client, status) }};'
            .format(iface.name),
            '        if (result == false)',
            '        {',
            '            return result;',
            '        }',
            '',
            '        const auto found{ std::find(mConsumers.begin(), mConsumers.end(), client) };',
            '        if (areg::is_service_connected(status))',
            '        {',
            '            if (found == mConsumers.end())',
            '            {',
            '                mConsumers.push_back(client);',
            '            }',
            '',
            ] + (['            mConsumerWait.stop_timer();'] if timed else []) + [
            '            if (mConsumers.size() == 1)',
            '            {',
            '                GLOBAL_INFO("{}");'.format(CONSUMER_JOINED.format(cls)),
            '            }',
            '        }',
            '        else if (found != mConsumers.end())',
            '        {',
            '            mConsumers.erase(found);',
            '            if (is_quitting() == false)',
            '            {',
            '                [[maybe_unused]] const bool lost{ areg::is_connection_lost(status) };',
            marker('consumer_left', 'what {} does when a consumer left: lost is true when '
                   'that consumer\'s process died or its connection broke, false when it '
                   'released its client, as a program ending through quit_with() does, '
                   'whatever its exit code; mConsumers holds the ones still connected. '
                   .format(cls) + (
                       'After this body, mConsumers empty and lost true start the '
                       'cConsumerReconnectSeconds deadline, which any consumer connecting '
                       'stops; lost false starts none, even for the last one' if timed else
                       'The provider goes on serving after it'), 16)] + ([
            '                if (mConsumers.empty() && lost && (cConsumerReconnectSeconds != 0))',
            '                {',
            '                    mConsumerWait.stop_timer();',
            '                    mConsumerWait.start_timer(cConsumerReconnectSeconds * 1000, '
            'static_cast<areg::DispatcherThread &>(master_thread()),',
            '                                              areg::TimerBase::ONE_TIME);',
            '                }'] if timed else []) + [
            '            }',
            '        }',
            '',
            '        return result;',
            '    }',
            '']


def provider_class(iface, cls, machine=None, timers=(), workers=(), consumers=None):
    """The provider component, with every request answered.

    Given a machine, the same component owns it: the action handler is a base, the
    machine is a member, and every action is declared here. A separate host component
    is what the pair used to need, and merging them is what removes it. Given timers,
    it is their consumer: each has a member, a start and a stop helper, and a section
    in process_timer. Given workers, it owns each: the consumer, its thread once started,
    a send helper per event to the worker, and it is the consumer of the events to it.
    Given consumers to watch, it keeps the consumers connected now and has a section for
    each that left; with a nonzero wait it also ends the run when none connected or came
    back in time.
    """
    watching = bool(consumers) and consumers['watch']
    timed = watching and bool(consumers['connect_seconds'] or consumers['reconnect_seconds'])
    pad = ' ' * (len(cls) + 13)
    inbound = [(worker, event) for worker in workers for event in worker['events']
               if event['to'] == 'provider']
    outbound = [(worker, event) for worker in workers for event in worker['events']
                if event['to'] == 'worker']
    reporting = [worker for worker in workers
                 if any(event['to'] == 'provider' for event in worker['events'])]
    lines = ['class {} final : public    areg::Component'.format(cls),
             '{}, protected {}ProviderBase'.format(pad, iface.name)]
    if machine:
        lines.append('{}, protected {}ActionHandler'.format(pad, machine.name))
        lines += ['{}, protected {}'.format(pad, base) for base in hosted_bases(machine)]
    if timers or timed:
        lines.append('{}, private   areg::TimerConsumer'.format(pad))
    lines += ['{}, protected {}'.format(pad, worker['report']['consumer'])
              for worker in reporting]
    lines += ['{',
              'public:',
              '    {}(const areg::ComponentEntry & entry, areg::ComponentThread & owner)'.format(cls),
              '        : areg::Component(entry, owner)',
              '        , {}ProviderBase(static_cast<areg::Component &>(*this))'.format(iface.name)]
    if machine:
        lines.append('        , {}ActionHandler()'.format(machine.name))
        lines += ['        , {}()'.format(base) for base in hosted_bases(machine)]
    if timers or timed:
        lines.append('        , areg::TimerConsumer()')
    lines += ['        , {}()'.format(worker['report']['consumer']) for worker in reporting]
    if machine:
        lines.append('        , mFsm({})'.format(', '.join(handler_casts(machine))))
    lines += timer_inits(timers)
    automatic =[worker for worker in workers if not worker['manual']]
    manual = [worker for worker in workers if worker['manual']]
    for worker in workers:
        if worker['manual']:
            lines.append('        , m{0}(entry.mRoleName + ":{0}", owner)'.format(worker['name']))
        else:
            lines.append('        , m{}(entry.mWorkerThreads[{}].mConsumerName, owner)'
                         .format(worker['name'], automatic.index(worker)))
    if watching:
        lines.append('        , mConsumers()')
    if timed:
        lines.append('        , mConsumerWait(static_cast<areg::TimerConsumer &>(self()), '
                     '"ConsumerWait")')
    lines.append('    {')
    lines += ['        {}::add_listener(static_cast<{} &>(self()), static_cast<areg::'
              'DispatcherThread &>(owner));'.format(worker['report']['event'],
                                                    worker['report']['consumer'])
              for worker in reporting]
    if iface.attributes:
        lines.append(marker('initial_values', 'the value each attribute starts with; an '
                            'attribute is invalid until it is set once'))
        for attr_name, type_name in iface.attributes:
            lines.append(placeholder('        {}({});'.format(
                iface.spell('attribute', attr_name, 'set'), default_expr(iface, type_name))))
    lines += ['    }', '', 'protected:']

    lines += ['    void startup_component(areg::ComponentThread & comThread) final',
              '    {',
              marker('startup', (STARTUP_HINT_WORKERS if automatic else
                                 STARTUP_HINT_MANUAL.format(', '.join(
                                     '{}()'.format(worker['start']) for worker in manual))
                                 if manual else STARTUP_HINT)
                     + (STARTUP_HINT_MACHINE if machine else '')),
              '        areg::Component::startup_component(comThread);']
    if machine:
        lines.append('        mFsm.init_fsm(&comThread);')
    lines += timer_starts(timers)
    if timed:
        lines += ['        if (cConsumerConnectSeconds != 0)',
                  '        {',
                  '            mConsumerWait.start_timer(cConsumerConnectSeconds * 1000, '
                  'static_cast<areg::DispatcherThread &>(comThread),',
                  '                                      areg::TimerBase::ONE_TIME);',
                  '        }']
    lines += ['    }',
              '',
              '    void shutdown_component(areg::ComponentThread & comThread) final',
              '    {',
              marker('shutdown', SHUTDOWN_HINT + (SHUTDOWN_HINT_MACHINE if machine else '')
                     + shutdown_tail(machine, timers, manual, automatic))]
    lines += timer_stops(timers)
    if timed:
        lines.append('        mConsumerWait.stop_timer();')
    lines += ['        {}();'.format(worker['stop']) for worker in manual]
    for worker in automatic:
        if any(event['to'] == 'worker' for event in worker['events']):
            lines += ['        if (m{0}Thread != nullptr)'.format(worker['name']),
                      '            m{0}.remove_listeners(*m{0}Thread);'.format(worker['name'])]
    lines += ['        {}::remove_listener(static_cast<{} &>(self()), static_cast<areg::'
              'DispatcherThread &>(comThread));'.format(worker['report']['event'],
                                                        worker['report']['consumer'])
              for worker in reporting]
    if machine:
        lines.append('        mFsm.release_fsm();')
    lines += ['        areg::Component::shutdown_component(comThread);']
    lines += ['        m{}Thread = nullptr;'.format(worker['name']) for worker in automatic]
    lines += ['    }',
              '']
    if automatic:
        lines += ['    areg::WorkerThreadConsumer * worker_thread_consumer(const areg::String & '
                  'consumerName, const areg::String & workerThreadName) final',
                  '    {']
        for worker in automatic:
            lines += ['        if (consumerName == m{}.consumer_name())'.format(worker['name']),
                      '            return &m{};'.format(worker['name'])]
        lines += ['        return areg::Component::worker_thread_consumer(consumerName, '
                  'workerThreadName);',
                  '    }',
                  '',
                  '    void notify_thread_started(areg::WorkerThreadConsumer & consumer, '
                  'areg::WorkerThread & workerThread) final',
                  '    {']
        for index, worker in enumerate(automatic):
            lines += ['        {}if (&consumer == &m{})'.format('' if index == 0 else 'else ',
                                                             worker['name']),
                      '        {',
                      '            m{}Thread = &workerThread;'.format(worker['name'])]
            if any(event['to'] == 'worker' for event in worker['events']):
                lines.append('            m{}.add_listeners(workerThread);'.format(worker['name']))
            lines.append('        }')
        lines += ['    }',
                  '']
    for worker in reporting:
        lines += worker_dispatch(worker['report'], [event for event in worker['events']
                                                    if event['to'] == 'provider'], 'report')
    for worker, event in inbound:
        lines += ['    void {}({})'.format(event['slot'], worker_args(iface, event['params'])),
                  '    {',
                  marker(event['slot'], 'what the provider does with {} from {}, on its own '
                         'thread'.format(event['name'], worker['name'])),
                  '    }',
                  '']
    if watching:
        lines += consumers_watch(iface, cls, timed)
    if timers or timed:
        lines += ['    void process_timer(areg::Timer & timer) final',
                  '    {']
        if timed:
            lines += ['        if (&timer == &mConsumerWait)',
                      '        {',
                      '            mKeepRunning = false;',
                      marker('consumers_gone', 'what {} reports when no consumer connected '
                             'within cConsumerConnectSeconds of its start, or none within '
                             'cConsumerReconnectSeconds of the last one lost; quit_with(1) '
                             'follows unless this body calls keep_running()'
                             .format(cls), 12),
                      placeholder('            GLOBAL_ERR("FAIL: no consumer of {} connected '
                                  'or came back");'.format(iface.name)),
                      '            if (!mKeepRunning)',
                      '            {',
                      '                quit_with(1);',
                      '            }',
                      '            return;',
                      '        }',
                      '']
        lines += timer_branches(timers)
        lines += ['    }',
                  '']

    answered = dict((name, params) for name, params in iface.responses)
    if machine and machine.triggers:
        lines.append('    // A request handler converts the call into a stimulus and '
                     'decides nothing:')
        for name, params in machine.triggers:
            lines.append('    //   mFsm.{}({});'.format(
                machine.spell('trigger', name), ', '.join(pname for pname, _ in params)))
    if machine and machine.imports:
        lines.append('    // A hosted machine\'s trigger, forwarded by the host:')
        lines += forward_calls(machine)
    raised = raised_calls(machine) if machine else {}
    asked = set(name for name, _ in iface.requests)
    unnamed = [calls[-1] for name, calls in raised.items() if name not in asked]
    for name, params in iface.requests:
        spelled = iface.spell('request', name)
        lines.append('    void {}({}) final'.format(spelled,
                                                    iface.generated_params('request', name)))
        lines.append('    {')
        if name in raised:
            calls = raised[name]
            rule = raise_rule(calls, [pname for pname, _ in params])
            if name in answered:
                rule += bare_answer(machine, name, len(calls) > 1)
                if len(calls) == 1:
                    rule += hosted_first(machine, name, raised, asked)
        else:
            rule = 'the rule this request carries out'
            if name in iface.response_of:
                rule += '; it is answered by {}({})'.format(
                    iface.spell('response', iface.response_of[name]),
                    ', '.join(pname for pname, _ in answered.get(iface.response_of[name], ())))
            if unnamed:
                rule += '; no trigger has its name: raise the one that stands for it, ' + (
                    'whose action answers, or answer here when the machine has no part in it'
                    if name in iface.response_of else
                    'or do the work here when the machine has no part in it')
        lines.append(marker(spelled, rule))
        if name in answered:
            args = ', '.join(default_expr(iface, t) for _, t in answered[name])
            lines.append(placeholder('        {}({});'
                                     .format(iface.spell('response', name), args)))
        lines.append('    }')
        lines.append('')

    if machine and machine.conditions:
        lines.append('    // Every condition a guard of the machine asks. Answer it and '
                     'change nothing.')
        for name, params, returns in machine.conditions:
            if not machine.generated().has('condition', name):
                continue
            lines.append('    {} {}({}) final'.format(
                machine.generated().returns('condition', name),
                machine.spell('condition', name),
                machine.generated_params('condition', name)))
            lines += ['    {',
                      marker('condition_' + name, ASK + hosted_runs(
                          machine, 'condition', machine.spell('condition', name))),
                      placeholder('        return {};'
                                  .format(default_expr(machine, returns))),
                      '    }',
                      '']

    if machine:
        lines.append('    // Every action the machine performs. Never raise a stimulus '
                     'from one.')
        for name, params in machine.actions:
            spelled = machine.spell('action', name)
            lines.append('    void {}({}) final'.format(spelled,
                                                        machine.generated_params('action', name)))
            hosted = hosted_runs(machine, 'action', spelled, iface)
            lines += ['    {',
                      marker(spelled, 'perform the effect'
                             + runs_on(machine, name, params=params, hosted=bool(hosted))
                             + run_by(machine, iface, name) + set_first(machine, name)
                             + answers_on(machine, iface, name) + hosted),
                      '    }',
                      '']
        lines += hosted_overrides(machine, service=iface)

    lines += timer_helpers(timers)
    for worker in manual:
        listens = any(event['to'] == 'worker' for event in worker['events'])
        lines += ['    //! Starts {}\'s thread; false when it runs already or did not start.'
                  .format(worker['name']),
                  '    inline bool {}()'.format(worker['start']),
                  '    {',
                  '        if (m{}Thread != nullptr)'.format(worker['name']),
                  '            return false;',
                  '        m{}.rearm();'.format(worker['name']),
                  '        m{0}Thread = create_worker_thread(m{0}.consumer_name(), m{0}, '
                  'master_thread());'.format(worker['name'])]
        if listens:
            lines += ['        if (m{}Thread != nullptr)'.format(worker['name']),
                      '            m{0}.add_listeners(*m{0}Thread);'.format(worker['name'])]
        lines += ['        return (m{}Thread != nullptr);'.format(worker['name']),
                  '    }',
                  '',
                  '    //! Stops {0}\'s thread, drops the events still queued for it, ends every '
                  'hold() at once and waits until its current handler returns: only work '
                  'outside hold() delays it.'.format(worker['name']),
                  '    //! {1}() then starts a new one on the same {0}, whose members keep their '
                  'values; events the stopped thread sent still reach this component, in the '
                  'order sent, what {2} sends last, after the handler that stopped it '
                  'returns: one that must not act after a stop tests the state the stop set.'
                  ' In shutdown_component this component takes no event: a send there '
                  'returns false and reaches nothing, which is not a failure.'
                  .format(worker['name'], worker['start'], worker['exit']),
                  '    inline void {}()'.format(worker['stop']),
                  '    {',
                  '        if (m{}Thread == nullptr)'.format(worker['name']),
                  '            return;',
                  '        m{}Thread->trigger_exit();'.format(worker['name']),
                  '        m{}.release();'.format(worker['name'])]
        if listens:
            lines.append('        m{0}.remove_listeners(*m{0}Thread);'.format(worker['name']))
        lines += ['        m{}Thread = nullptr;'.format(worker['name']),
                  '        delete_worker_thread(m{}.consumer_name());'.format(worker['name']),
                  '    }',
                  '']
    for worker, event in outbound:
        lines += ['    //! Sends {} to {}, whose on_{} runs on its thread; false before it '
                  'started.'.format(event['name'], worker['name'], event['name']),
                  '    inline bool send_{}({})'.format(event['name'],
                                                    worker_args(iface, event['params'])),
                  '    {',
                  '        if (m{}Thread == nullptr)'.format(worker['name']),
                  '            return false;',
                  ''] + worker_send(worker['command'], event,
                                    '*m{}Thread'.format(worker['name'])) + [
                  '    }',
                  '']
    lines += ['private:',
              '    //! This component as a reference, for a member initialiser that takes one.',
              '    inline {} & self()'.format(cls),
              '    {   return (*this); }',
              '']
    if machine:
        lines += ['    {}FSM  mFsm;    //!< The state machine this component drives.'
                  .format(machine.name), '']
    lines += timer_members(timers)
    for worker in workers:
        lines += ['    {0} m{0};    //!< The worker thread consumer {0}.'.format(worker['name']),
                  '',
                  '    areg::WorkerThread * m{}Thread{{ nullptr }};    //!< Its thread, once it started.'
                  .format(worker['name']),
                  '']
    if watching:
        lines += ['    std::vector<areg::ProxyAddress> mConsumers;    //!< The consumers connected now.',
                  '']
    if timed:
        lines += ['    areg::Timer mConsumerWait;    //!< How long a first or a lost consumer is waited for.',
                  '',
                  '    bool mKeepRunning{ false };    //!< Set by keep_running() in the consumers_gone body.',
                  '',
                  '    //! Seconds the first consumer is waited for from the start. 0 waits for ever.',
                  '    static constexpr uint32_t cConsumerConnectSeconds{{ {} }};'
                  .format(consumers['connect_seconds']),
                  '',
                  '    //! Seconds a lost consumer, or another, is waited for. 0 waits for ever.',
                  '    static constexpr uint32_t cConsumerReconnectSeconds{{ {} }};'
                  .format(consumers['reconnect_seconds']),
                  '']
    lines += ['    {}() = delete;'.format(cls),
              '    AREG_NOCOPY_NOMOVE({});'.format(cls),
              '};']
    return lines


# A consumer with one request needs no sequencing. With more than one the responses
# arrive asynchronously, so a straight-line sequence races and the steps are spaced by
# a timer instead.
STEP_INTERVAL_MS = 1000


def steps_scenario(iface):
    """True when the consumer walks a sequence and so needs a stepping timer."""
    return len(iface.requests) > 1


def pascal(name):
    """open_valve -> OpenValve; OpenValve stays as it is."""
    return ''.join(part[:1].upper() + part[1:] for part in name.split('_') if part)


# The Step values the driver declares itself.
STEP_SENTINELS = ('Start', 'Done')


def step_enum(name):
    """The Step value of a step: its name in PascalCase, with "Step" added to Start or Done."""
    value = pascal(name)
    return value + 'Step' if value.lower() in (s.lower() for s in STEP_SENTINELS) else value


# The document types whose values are written in C++ as a quoted literal.
TEXT_TYPES = ('String', 'WideString')

# A text value spelt as a C++ string constructor: String("bolt"), areg::String{"bolt"}.
TEXT_CONSTRUCTOR = re.compile(
    r'^\s*(?:(?:areg|std)::)?(?:W?String|w?string)\s*[({]\s*("(?:[^"\\]|\\.)*")\s*[)}]\s*$')


def cpp_value(value, type_name=None, iface=None, where=''):
    """A value of design.json as the C++ text an argument is written with.

    A design says what a value is, not how C++ spells it, so text given for a String
    parameter is quoted here and a field of an enumeration is qualified with its type.
    Text that already carries its own quotes stands as it is, and "raw:<c++>" or
    "expr:<c++>" passes anything through verbatim.
    """
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, (dict, list)):
        fail('{} gives {} for a "{}": a value is a number, a text or an enumeration '
             'field, and "raw:<c++>" passes C++ through'
             .format(where or 'a step', json.dumps(value), type_name))
    text = str(value)
    if text == '' and type_name is not None and type_name not in TEXT_TYPES:
        fail('{} gives "" for a "{}": only a String takes an empty value'
             .format(where or 'a step', type_name))
    for prefix in ('raw:', 'expr:'):
        if text.startswith(prefix):
            return text[len(prefix):]
    if type_name in TEXT_TYPES and isinstance(value, str):
        constructed = TEXT_CONSTRUCTOR.match(text)
        if constructed:
            return constructed.group(1)
        if len(text) > 1 and text.startswith('"') and text.endswith('"'):
            return text
        return '"{}"'.format(text.replace('\\', '\\\\').replace('"', '\\"'))
    if iface is not None and type_name in iface.enum_fields:
        return enum_value(text, type_name, iface, where)
    return text


def enum_value(text, type_name, iface, where):
    """One field of an enumeration as C++, from the field name or a qualified one.

    A bare field name does not compile on its own and the compiler names the call
    site, not the design that wrote it, so a name that is no field of this type is
    refused here instead. The qualifier a design writes is the type the parameter
    already declares, so any spelling of that type is taken and completed; one
    naming a different type is refused.
    """
    spelt = iface.cpp_type(type_name)[0]
    fields = iface.enum_fields[type_name]
    given = text.rsplit('::', 1)[-1]
    if given not in fields:
        fail('{} gives "{}" for a "{}", which has no such field. It has: {}; '
             'a C++ expression is "raw:<c++>"'
             .format(where or 'a step', text, type_name, ', '.join(fields) or 'none'))
    if '::' in text:
        qualifier = text.rsplit('::', 1)[0]
        if qualifier != spelt and not spelt.endswith('::' + qualifier):
            fail('{} gives "{}" for a "{}", and "{}" is not that type. C++ spells '
                 'this field "{}::{}"'
                 .format(where or 'a step', text, type_name, qualifier, spelt, given))
    return '{}::{}'.format(spelt, given)


def driver_of(specs, iface):
    """The driver settings the specs declare for this service, every key present."""
    import gen_docs
    settings = gen_docs.driver_of({})
    for path in specs:
        spec, _skipped = gen_docs.load_spec(path)
        for entry in spec.get('interfaces') or []:
            if isinstance(entry, dict) and entry.get('name') == iface.name:
                settings = gen_docs.driver_of(entry)
    return settings


def consumers_of(specs, iface):
    """How long this service's provider waits for its consumers: both keys, 0 when not given,
    and "watch", true when the interface has a "consumers" block."""
    import gen_docs
    settings = dict(gen_docs.consumers_of({}), watch=False)
    for path in specs:
        spec, _skipped = gen_docs.load_spec(path)
        for entry in spec.get('interfaces') or []:
            if isinstance(entry, dict) and entry.get('name') == iface.name:
                settings = dict(gen_docs.consumers_of(entry),
                                watch=isinstance(entry.get('consumers'), dict))
    return settings


def snake(name):
    """A declared name as the snake_case a generated helper carries."""
    return re.sub(r'(?<=[a-z0-9])([A-Z])', r'_\1', name).lower()


def timers_of(specs, iface, owner='provider'):
    """The timers the specs give this service's provider, or its consumer, in declaration order."""
    import gen_docs
    declared = []
    for path in specs:
        spec, _skipped = gen_docs.load_spec(path)
        for entry in spec.get('interfaces') or []:
            if isinstance(entry, dict) and entry.get('name') == iface.name:
                declared = entry.get('timers') or []
    return timer_entries(timer for timer in declared if timer.get('owner', 'provider') == owner)


def timer_entries(declared):
    """What the generators write for each timer of a "timers" list, in its order.

    Each is a dict: name, member, slot, start and stop (helper names), timeout (ms),
    count (C++ text), autostart and instances (more than 1: one timer per key).
    """
    timers = []
    for entry in declared or ():
        name, repeat = entry['name'], entry.get('repeat', 1)
        timers.append({'name': name, 'member': 'm' + pascal(name),
                       'slot': 'timer_' + snake(name),
                       'start': 'start_' + snake(name), 'stop': 'stop_' + snake(name),
                       'timeout': entry['timeout'],
                       'count': 'areg::TimerBase::CONTINUOUSLY' if repeat == 0
                       else str(repeat),
                       'autostart': bool(entry.get('start')),
                       'instances': entry.get('instances', 1),
                       'description': entry.get('description') or ''})
    return timers


def workers_of(specs, iface):
    """The worker threads the specs give this service's provider, in declaration order.

    Each is a dict: name (its class, PascalCase), slot (its state section), tick (its timer
    section, or None), period (ms or None), description, command and report (the data,
    event and consumer of the events to the worker and to the provider), and events, each
    a dict: name, to ('provider' or 'worker'), params [(name, type)], action (its Action
    value), args (its arguments struct), slot (its on_ section). A worker with "start":
    false is manual: no model entry, and start, stop and release name its two helpers and
    its release section.
    """
    import gen_docs
    declared = []
    for path in specs:
        spec, _skipped = gen_docs.load_spec(path)
        for entry in spec.get('interfaces') or []:
            if isinstance(entry, dict) and entry.get('name') == iface.name:
                declared = entry.get('workers') or []
    workers = []
    for entry in declared:
        declared_name = entry['name']
        name = pascal(declared_name)
        events = []
        for event in entry.get('events') or []:
            events.append({'name': event['name'], 'to': event['to'],
                           'params': [(p['name'], p['type']) for p in event.get('params') or []],
                           'action': pascal(event['name']),
                           'args': pascal(event['name']) + 'Args',
                           'slot': 'on_' + event['name'],
                           'description': event.get('description') or ''})
        period = entry.get('period_ms')
        manual = entry.get('start') is False
        workers.append({'timers': timer_entries(entry.get('timers')), 'name': name, 'slot': snake(declared_name) + '_state',
                        'tick': snake(declared_name) + '_tick' if period else None,
                        'exit': snake(declared_name) + '_exit',
                        'period': period, 'description': entry.get('description') or '',
                        'events': events, 'manual': manual,
                        'command': worker_event(name + 'Command'),
                        'report': worker_event(name + 'Report'),
                        'start': 'start_' + snake(declared_name) if manual else None,
                        'stop': 'stop_' + snake(declared_name) if manual else None})
    return workers


def worker_event(data):
    """The C++ names of one direction of a worker's events: data, event and consumer."""
    return {'data': data, 'event': data + 'Event', 'consumer': data + 'EventConsumer'}


def worker_args(iface, params):
    """The parameter list of one worker event's helper and handler."""
    return iface.signature(params).strip()


def worker_prelude(iface, worker):
    """What the worker header declares before the class: the quit helpers main() defines,
    then, for each direction that has events, its data and its event."""
    lines = list(QUIT_DECLARATION)
    for target, kind, what in (('worker', 'command', 'the provider sends to {}'),
                               ('provider', 'report', '{} sends to the provider')):
        events = [event for event in worker['events'] if event['to'] == target]
        if not events:
            continue
        names = worker[kind]
        lines += ['//! What {}: the event it is and its arguments.'.format(
                      what.format(worker['name'])),
                  'struct {}'.format(names['data']), '{',
                  '    enum class Action : uint8_t', '    {']
        lines += ['        {} {}    //!< {}'.format(',' if index else ' ', event['action'],
                                                    event['name'])
                  for index, event in enumerate(events)]
        lines += ['    };', '']
        for event in events:
            if not event['params']:
                lines += ['    struct {} {{ }};'.format(event['args']), '']
                continue
            lines += ['    struct {}'.format(event['args']), '    {']
            lines += ['        {} {}{{}};'.format(iface.cpp_type(type_name)[0], name)
                      for name, type_name in event['params']]
            lines += ['    };', '']
        lines += ['    Action action{{ Action::{} }};'.format(events[0]['action']),
                  '    std::variant<{}> args{{}};'.format(
                      ', '.join(event['args'] for event in events)),
                  '};', '',
                  'AREG_DECLARE_EVENT({}, {}, {})'.format(names['data'], names['event'],
                                                          names['consumer']), '']
    return lines


def worker_dispatch(names, events, value):
    """process_event() of one direction: the on_ call its Action names, with its arguments."""
    data = names['data']
    lines = ['    void process_event(const {} & {}) final'.format(data, value),
             '    {',
             '        switch ({}.action)'.format(value),
             '        {']
    for event in events:
        lines.append('        case {}::Action::{}:'.format(data, event['action']))
        if event['params']:
            lines += ['            if (const auto * args = std::get_if<{}::{}>(&{}.args))'
                      .format(data, event['args'], value),
                      '                {}({});'.format(event['slot'], ', '.join(
                          'args->' + name for name, _ in event['params']))]
        else:
            lines.append('            {}();'.format(event['slot']))
        lines.append('            break;')
    lines += ['        }',
              '    }',
              '']
    return lines


def worker_send(names, event, target):
    """The statement of a send_ helper: the data for this event, sent to target."""
    return ['        return {}::send_event({}{{ {}::Action::{}, {}::{}{} }},'.format(
                names['event'], names['data'], names['data'], event['action'], names['data'],
                event['args'], '{{ {} }}'.format(', '.join(name for name, _ in event['params']))
                if event['params'] else '{}'),
            '                   static_cast<areg::DispatcherThread &>({}));'.format(target)]


def hold_hint(worker):
    """The tail of a manual worker's handler hint: how a handler waits."""
    if not worker['manual']:
        return ''
    return ('; a wait is hold(ms), or hold() until {}(): it returns true when the worker '
            'stops, and the handler returns then'.format(worker['stop']))


def worker_class(iface, worker):
    """The worker thread consumer: its timer, the events it receives, and a helper per
    event it sends to the provider."""
    cls = worker['name']
    inbound = [event for event in worker['events'] if event['to'] == 'worker']
    outbound = [event for event in worker['events'] if event['to'] == 'provider']
    pad = ' ' * (len(cls) + 13)
    timers = worker['timers']
    lines = ['class {} final : public    areg::WorkerThreadConsumer'.format(cls)]
    if worker['period'] or timers:
        lines.append('{}, private   areg::TimerConsumer'.format(pad))
    command = worker['command']
    if inbound:
        lines.append('{}, protected {}'.format(pad, command['consumer']))
    lines += ['{',
              'public:',
              '    {}(const areg::String & name, areg::ComponentThread & owner)'.format(cls),
              '        : areg::WorkerThreadConsumer(name)']
    if worker['period'] or timers:
        lines.append('        , areg::TimerConsumer()')
    if inbound:
        lines.append('        , {}()'.format(command['consumer']))
    lines.append('        , mOwner(owner)')
    if worker['period']:
        lines.append('        , mTick(static_cast<areg::TimerConsumer &>(self()), "{}Tick")'
                     .format(cls))
    lines += timer_inits(timers)
    lines += ['    {   }', '']
    if worker['manual']:
        lines += ['    //! Ends every hold() of this worker until rearm(); {}() calls it on the '
                  'provider\'s thread.'.format(worker['stop']),
                  '    inline void release()',
                  '    {',
                  '        mStopping.set_signaled();',
                  '    }',
                  '',
                  '    //! Lets hold() wait again; {}() calls it before the thread exists.'
                  .format(worker['start']),
                  '    inline void rearm()',
                  '    {',
                  '        mStopping.reset();',
                  '    }',
                  '']
    if inbound:
        for verb, call in (('Adds', 'add_listener'), ('Removes', 'remove_listener')):
            lines += ['    //! {} the listener of the events this worker receives, for its thread.'
                      .format(verb),
                      '    inline void {}s(areg::WorkerThread & thread)'.format(call),
                      '    {',
                      '        {}::{}(static_cast<{} &>(self()), static_cast<areg::DispatcherThread &>'
                      '(thread));'.format(command['event'], call, command['consumer']),
                      '    }', '']
    lines += ['protected:']
    if worker['manual']:
        lines += ['    //! Waits until {}() or ms pass; true when the worker stops, and the handler '
                  'returns then.'.format(worker['stop']),
                  '    inline bool hold(uint32_t ms = areg::WAIT_INFINITE)',
                  '    {',
                  '        return mStopping.lock(ms);',
                  '    }',
                  '']
    if worker['period'] or timers:
        lines += ['    void register_event_consumers(areg::WorkerThread & {}, '
                  'areg::ComponentThread & /*masterThread*/) final'
                  .format('workThread' if worker['period'] else '/*workThread*/'),
                  '    {'] + ([
                  '        mTick.start_timer({}, static_cast<areg::DispatcherThread &>(workThread), '
                  'areg::TimerBase::CONTINUOUSLY);'.format(worker['period'])]
                  if worker['period'] else []) + timer_starts(timers) + [
                  '    }',
                  '',
                  '    //! Runs on this worker\'s thread as it ends.',
                  '    void unregister_event_consumers(areg::WorkerThread & /*workThread*/) final',
                  '    {'] + (['        mTick.stop_timer();'] if worker['period'] else []) + \
                  timer_stops(timers) + filled(worker['exit']) + [
                  '    }',
                  '',
                  '    void process_timer(areg::Timer & timer) final',
                  '    {'] + timer_branches(timers, True) + (
                      [''] if timers and worker['period'] else [])
        if worker['period']:
            lines += [
                  marker(worker['tick'], 'what {} does every {} ms on its own thread{}{}{}'.format(
                      cls, worker['period'], ': read, then {} to the provider'.format(
                          ' or '.join('send_{}(...)'.format(event['name']) for event in outbound))
                      if outbound else '', hold_hint(worker),
                      '; mTick repeats from the thread\'s start and does not drift: restarted '
                      'here, every period grows by this body\'s time{}'.format(
                          '. Ticks due while a handler is in hold() run back to back after it, '
                          'unless {}() ended it'.format(worker['stop'])
                          if worker['manual'] else '')))]
        lines += ['    }',
                  '']
        lines += timer_helpers(timers, None)
    else:
        lines += ['    //! Runs on this worker\'s thread as it ends.',
                  '    void unregister_event_consumers(areg::WorkerThread & /*workThread*/) final',
                  '    {'] + filled(worker['exit']) + [
                  '    }',
                  '']
    if inbound:
        lines += worker_dispatch(command, inbound, 'command')
    for event in inbound:
        lines += ['    void {}({})'.format(event['slot'], worker_args(iface, event['params'])),
                  '    {',
                  marker(event['slot'], 'what {} does with {} from the provider, on its own '
                         'thread{}'.format(cls, event['name'], hold_hint(worker))),
                  '    }',
                  '']
    for event in outbound:
        lines += ['    //! Sends {} to the provider, whose on_{} runs on its thread; false once it '
                  'stopped listening.'.format(event['name'], event['name']),
                  '    inline bool send_{}({})'.format(event['name'],
                                                    worker_args(iface, event['params'])),
                  '    {'] + worker_send(worker['report'], event, 'mOwner') + [
                  '    }',
                  '']
    lines += ['private:',
              '    //! This worker as a reference, for a member initialiser that takes one.',
              '    inline {} & self()'.format(cls),
              '    {   return (*this); }',
              '',
              '    areg::ComponentThread & mOwner;    //!< The provider\'s thread, where events to it go.',
              '']
    if worker['period']:
        lines += ['    areg::Timer mTick;    //!< Fires every {} ms on this worker\'s thread.'
                  .format(worker['period']), '']
    lines += timer_members(timers)
    if worker['manual']:
        lines += ['    areg::SyncEvent mStopping{{ true, false }};    //!< Signaled from {}() until '
                  '{}().'.format(worker['stop'], worker['start']), '']
    lines += ['    {}() = delete;'.format(cls),
              '    AREG_NOCOPY_NOMOVE({});'.format(cls),
              '};']
    return lines


WORKER_INCLUDES = ['#include "areg/component/EventTemplate.hpp"',
                   '#include "areg/component/WorkerThread.hpp"',
                   '#include "areg/component/WorkerThreadConsumer.hpp"',
                   '#include <variant>']


def worker_files(iface, worker, include_root):
    """The .hpp and .cpp of one worker thread consumer."""
    lines = worker_class(iface, worker)
    includes = WORKER_INCLUDES + (['#include "areg/base/SyncPrimitives.hpp"']
                                  if worker['manual'] else []) + timer_includes(lines) + \
        ['', '#include "{}/{}.hpp"'.format(include_root, iface.name)] + \
        [includes_marker(worker['slot'], 'worker')]
    return component_files(worker['name'], worker['description'] or
                           'A worker thread of the {} provider.'.format(iface.name),
                           includes, lines, worker['slot'], worker_prelude(iface, worker),
                           state_hint='the members this worker keeps between its calls{}, '
                                      'or one // line saying none is needed'.format(
                                          ' and across {}() and {}(), which reuse this '
                                          'object'.format(worker['stop'], worker['start'])
                                          if worker['manual'] else ''))


def worker_registration(workers, pad):
    """The model lines that declare each worker thread of one provider component."""
    return [pad + 'REGISTER_WORKER_THREAD("{0}Thread", "{0}")'.format(worker['name'])
            for worker in workers if not worker['manual']]


def awaitable(iface):
    """The names a step may await, as the document spells them, by kind."""
    said, shown = [], set()
    for kind, entries in (('response', iface.responses), ('broadcast', iface.broadcasts),
                          ('attribute', iface.attributes)):
        names = [name for name, _ in entries]
        if names:
            said.append('{} {}'.format(kind, ', '.join(names)))
            shown.update(names)
    answered = [name for name in sorted(iface.response_of) if name not in shown]
    if answered:
        said.append('the answer of request {}'.format(', '.join(answered)))
    return '; '.join(said) if said else 'nothing: it declares none'


def steps_of(specs, iface, used=None, driven_role=None):
    """The steps the specs declare for this service, resolved against its document.

    Each is a dict: name, enum, send (a request or None), args (C++ text in parameter
    order), awaits ((kind, name) or None), wait (milliseconds, 0 for none), role (the
    used provider role it sends to and awaits, or None) and source (that service).
    used maps a used role to (its Interface, the member holding its client).
    """
    import gen_docs
    declared = []
    for path in specs:
        spec, _skipped = gen_docs.load_spec(path)
        for entry in spec.get('interfaces') or []:
            if isinstance(entry, dict) and entry.get('name') == iface.name:
                declared = entry.get('steps') or []
    steps = []
    for step in declared:
        name, send = step.get('name'), step.get('send')
        where = 'step "{}"'.format(name)
        role, source, prefix = step.get('role'), iface, ''
        if role == driven_role:
            role = None
        if role is not None:
            if role not in (used or {}):
                fail('{} names role "{}", which this driver does not use. It uses: {}'
                     .format(where, role, ', '.join(sorted(used or {})) or 'none'))
            source, member = used[role]
            prefix = member + '.'
        requests = dict(source.requests)
        kinds = {}
        for kind, entries in (('update', source.attributes),
                              ('broadcast', source.broadcasts),
                              ('response', source.responses)):
            for entry_name, _ in entries:
                kinds[entry_name] = kind
        if send is not None and send not in requests:
            fail('{} sends "{}", which {} does not declare as a request. It sends one '
                 'of: {}'.format(where, send, source.name,
                                 ', '.join(requests) or 'nothing: it declares none'))
        args = step.get('args') or {}
        values, shown, raws = [], [], []
        for param, param_type in requests.get(send, []):
            if param not in args:
                fail('{} gives no value for "{}" of request "{}"'.format(where, param, send))
            value = cpp_value(args[param], param_type, source, where)
            shown.append(value)
            values.append(raw_call(name, param, args[param], param_type, source, raws) or value)
        target, wait = step.get('await'), step.get('wait') or 0
        if target is None and send is not None and not wait:
            target = source.response_of.get(send)
        elif target in source.response_of:
            target = source.response_of[target]
        if target is not None and target not in kinds:
            fail('{} awaits "{}", which is no response, broadcast or attribute of {}. '
                 'It awaits one of: {}'
                 .format(where, target, source.name, awaitable(source)))
        until = until_of(step.get('until'), target, kinds, source, where, name, raws)
        steps.append({'name': name, 'enum': step_enum(name), 'send': send,
                      'call': prefix + source.spell('request', send) if send is not None
                      else None,
                      'args': values, 'shown': shown, 'raws': raws,
                      'awaits': (kinds[target], target) if target is not None else None,
                      'wait': wait,
                      'until': ['({} == {})'.format(param, value) for param, value, _ in until],
                      'until_shown': ['({} == {})'.format(param, value)
                                      for param, _, value in until],
                      'until_pairs': [(param, value) for param, value, _ in until],
                      'send_hidden': ('request', send) in source.hidden,
                      'await_hidden': (kinds.get(target), target) in source.hidden,
                      'role': role, 'source': source, 'call_member': prefix})
    mark_collectors(steps)
    return steps


def held_range(steps):
    """The enumerators of the first and the last --hold step, or None when there is none."""
    held = [step['enum'] for step in steps if step.get('hold')]
    return (held[0], held[-1]) if held else None


def go_to_lines(steps):
    """The driver's go_to(). With --hold steps, a jump from before them to after them
    runs them once first, then goes where it was sent."""
    held = held_range(steps)
    if held is None:
        return ['    //! Makes this the next step instead of the one listed after the current.',
                '    void go_to(Step step)',
                '    {   mNext = step; mJumped = true; }']
    first, last = held
    return ['    //! Makes this the next step instead of the one listed after the current.',
            '    //! Until the hold has held, a jump past Step::{} goes through it.'.format(last),
            '    void go_to(Step step)',
            '    {',
            '        if (mHoldOnce && (mStep < Step::{}) && (step > Step::{}))'.format(first, last),
            '        {',
            '            mAfterHold = step;',
            '            step = Step::{};'.format(first),
            '        }',
            '',
            '        mNext = step;',
            '        mJumped = true;',
            '    }']


def complete_tail(steps):
    """The end of complete(): begins the next step, after the hold the one a jump chose."""
    held = held_range(steps)
    if held is None:
        return ['        begin(mJumped ? mNext : static_cast<Step>(static_cast<uint32_t>(mStep) '
                '+ 1));']
    return ['        Step next{ mJumped ? mNext : static_cast<Step>(static_cast<uint32_t>(mStep) '
            '+ 1) };',
            '        if ((mStep == Step::{}) && (mAfterHold != Step::Start))'.format(held[1]),
            '        {',
            '            next = mAfterHold;',
            '            mAfterHold = Step::Start;',
            '        }',
            '',
            '        begin(next);']


def mark_collectors(steps):
    """Sets "collects" on a step that only awaits an answer and takes several still owed:
    the names of the steps that sent them with "wait", as gen_docs.py counts them: apart
    for each provider, the driven one and each used role."""
    owed = {}
    for index, step in enumerate(steps):
        source = step['source']
        mine = source.response_of.get(step['send']) if step['send'] is not None else None
        awaits = step['awaits'][1] if step['awaits'] else None
        pending = owed.setdefault((id(source), step['role']), {})
        if mine is not None and awaits == mine:
            pending.pop(mine, None)
        elif awaits is not None and pending.get(awaits):
            take = 1
            if step['send'] is None and not step['until']:
                rest = 0
                for each in steps[index + 1:]:
                    if each['send'] is not None or each['wait'] or each['source'] is not source \
                            or each['role'] != step['role'] or each['awaits'] != step['awaits']:
                        break
                    rest += 1
                take = max(1, len(pending[awaits]) - rest)
            if take > 1:
                step['collects'] = pending[awaits][:take]
            del pending[awaits][:take]
        elif awaits is not None:
            pending.clear()
        if mine is not None and step['wait'] and step['awaits'] is None:
            pending.setdefault(mine, []).append(step['name'])


def await_key(step):
    """What a step awaits, told apart by the used role it comes from."""
    return step['awaits'] + (step['role'],) if step.get('role') else step['awaits']


def role_method(step):
    """The driver's method that runs the checks of what a used role sends, for one step."""
    kind, name = step['awaits']
    source = step['source']
    handler = source.spell('attribute', name, 'on_update') if kind == 'update' \
        else source.spell(kind, name)
    return '{}_{}'.format(step['role'], handler)


def role_params(step):
    """The parameters of a role method: the handler's, an update without its state."""
    kind, name = step['awaits']
    source = step['source']
    if kind == 'update':
        params = source.generated_params('attribute', name, 'on_update').strip()
        return re.sub(r',\s*(const\s+)?areg::DataState\s*&?\s*\w+\s*$', '', params)
    return source.generated_params(kind, name).strip()


def raw_call(step, key, value, type_name, iface, raws):
    """The call that gives a "raw:" or "expr:" value of a step, or None for another value.

    The expression becomes a function of the author's class, recorded in raws.
    """
    if not isinstance(value, str):
        return None
    for prefix in ('raw:', 'expr:'):
        if value.startswith(prefix):
            name = RAW_FUNCTION + re.sub(r'[^0-9A-Za-z]+', '_',
                                         '{}_{}'.format(step, key)).strip('_').lower()
            taken = [raw['name'] for raw in raws]
            if name in taken:
                name = '{}_{}'.format(name, len(taken))
            raws.append({'name': name, 'type': iface.cpp_type(type_name)[0],
                         'expr': value[len(prefix):].strip(),
                         'what': '"{}" of step {}'.format(key, step)})
            return name + '()'
    return None


def until_of(until, target, kinds, iface, where, step=None, raws=None):
    """(parameter, C++ value, value as the design wrote it) of a step's "until", all of
    which must hold. A raw value is a call recorded in raws."""
    if not until:
        return []
    if not isinstance(until, dict):
        fail('{} has "until" {!r}: it is an object, {{parameter: value}}'.format(where, until))
    if target is None:
        fail('{} has "until" and awaits nothing. "until" holds the step until what it '
             'awaits arrives with these values'.format(where))
    kind = kinds[target]
    if kind == 'update':
        params = [(target, dict(iface.attributes)[target])]
    else:
        params = dict(iface.broadcasts if kind == 'broadcast' else iface.responses)[target]
    types = dict(params)
    conditions = []
    for key, value in until.items():
        param, type_name = until_operand(key, types, iface)
        if param is None:
            fail('{} holds until "{}", which is no parameter of {} {}. It has: {}'
                 .format(where, key, kind, target, until_choices(types, iface)))
        if isinstance(value, dict) and type_name in iface.struct_fields:
            for field, field_value in value.items():
                operand, field_type = until_operand('{}.{}'.format(param, field),
                                                    {param: type_name}, iface)
                if operand is None or '.' not in operand:
                    fail('{} holds until "{}" field "{}", which {} does not have. It has: {}'
                         .format(where, key, field, type_name,
                                 until_choices({param: type_name}, iface)))
                written = cpp_value(field_value, field_type, iface, where)
                called = raw_call(step, 'until ' + operand, field_value, field_type, iface,
                                  raws) if raws is not None else None
                conditions.append((operand, called or written, written))
            continue
        written = cpp_value(value, type_name, iface, where)
        called = raw_call(step, 'until ' + param, value, type_name, iface,
                          raws) if raws is not None else None
        conditions.append((param, called or written, written))
    return conditions


def until_operand(key, types, iface):
    """(C++ operand, type) an "until" key names, or (None, None).

    The key is a parameter, or a field of a structure parameter, written alone or as
    "parameter.field". A parameter comes before a field and the exact spelling before
    another letter case; a key two candidates of one tier match is refused.
    """
    params = list(types.items())
    fields = [('{}.{}'.format(param, field), field_type)
              for param, type_name in params
              for field, field_type in iface.struct_fields.get(type_name, [])]
    for exact in (True, False):
        for candidates in (params, fields):
            found = [(operand, type_name) for operand, type_name in candidates
                     if until_names(key, operand, exact)]
            if len(found) == 1:
                return found[0]
            if found:
                return None, None
    return None, None


def until_names(key, operand, exact):
    """True if an "until" key names the operand "param" or "param.field"."""
    names = [operand] + ([operand.split('.', 1)[1]] if '.' in operand else [])
    if exact:
        return key in names
    return key.lower() in [name.lower() for name in names]


def until_choices(types, iface):
    """The parameters an "until" may name, each structure with its fields."""
    choices = []
    for param, type_name in types.items():
        fields = [field for field, _ in iface.struct_fields.get(type_name, [])]
        choices.append('{} (fields {})'.format(param, ', '.join(fields)) if fields else param)
    return ', '.join(choices) or 'none'


STEP_CHECK = {'response': 'check this answer', 'broadcast': 'check this broadcast',
              'update': 'check the new value'}

# Appended to the check of a step with "role", formatted with the role.
ROLE_ORDER = '; it comes from {}, in no order against what the driven service sends'

# Appended to the check of a step that sends and awaits an update.
SENT_UPDATE = "; one sent before this step's request may arrive first: stay() on it"

# Appended to the check of a step with "until": the generated test above it holds the step.
UNTIL_HELD = '; it runs only on the arrival its "until" names, the earlier ones already stay()'

# Appended to the check of a step that collects several answers, with their steps and count.
COLLECTS = ('; it collects the answers to {}: record each by an answer field that names it '
            'and stay() until all {} are in')
# The same, for an answer with no field a request also carries.
COLLECTS_COUNT = ('; it collects the answers to {}: no field of this answer repeats a field of '
                  'its request, so tell them apart by a value of the answer, or count them, '
                  'and stay() until all {} are in')


def answer_names_request(source, response):
    """True when the answer carries a field of the same name as a field of a request it
    answers, so a collecting step can tell the answers apart."""
    answers = dict(source.responses).get(response) or []
    asked = set(param for request, params in source.requests
                if source.response_of.get(request) == response for param, _ in params)
    return any(param in asked for param, _ in answers)

def unused_buffer(iface, name, params):
    """What the marker of a broadcast that carries a buffer adds when no step awaits it."""
    if not any('SharedBuffer' in type_name or type_name == 'BinaryBuffer'
               for _, type_name in params):
        return ''
    return ('; every copy arrives whole, so when nothing uses it this body calls {}(false)'
            .format(iface.spell('broadcast', name, 'notify')))


def subscribe_order(attributes, steps, roles):
    """The attribute names of one provider in subscription order: declaration order, with
    the one the first step awaiting an update of these roles names moved last."""
    names = [attr for attr, _ in attributes]
    first = next((each['awaits'][1] for each in steps if each['awaits']
                  and each['awaits'][0] == 'update' and each.get('role') in roles), None)
    if first in names:
        names.remove(first)
        names.append(first)
    return names


# What the log shows in place of a value the document hides.
HIDDEN_VALUE = '< value hidden >'


def step_said(step):
    """What one step sent and what it waits for, in plain words."""
    said = []
    if step['send']:
        said.append('sent {}({})'.format(step['call'],
                                         ', '.join(step.get('shown', step['args']))))
    if step['awaits']:
        said.append('awaits {} {}'.format(*step['awaits']))
        if step.get('role'):
            said[-1] += ' of {}'.format(step['role'])
        if step.get('until'):
            said[-1] += ' with {}'.format(' && '.join(step.get('until_shown',
                                                                step['until'])))
    elif step['wait']:
        said.append('waits {} ms'.format(step['wait']))
    return ' and '.join(said) if said else 'waits for nothing'


def step_kept(step):
    """Why a step whose check ran is still waiting, as a C++ string literal's contents."""
    kind, name = step['awaits']
    if step.get('until'):
        return ('. {} {} arrived, and none had the values its \\"until\\" names, or the '
                'step_{} body called stay() on the one that had them.'
                .format(kind.capitalize(), name, step['name']))
    return ('. {} {} arrived and the step_{} body ran on it and called stay(): what that '
            'body compared did not match what arrived.'
            .format(kind.capitalize(), name, step['name']))


def step_detail(step):
    """What one step sent and what it waits for, as a C++ string literal's contents.

    A stall names the step it stopped on. The step alone does not say what the run
    was waiting for, and reading that out of the design costs a request at the moment
    the answer is needed most. It is logged, so a value the document hides is not in it.
    """
    logged = dict(step)
    if step.get('send_hidden'):
        logged['shown'] = [HIDDEN_VALUE for _ in step['args']]
    if step.get('await_hidden'):
        logged['until_shown'] = ['({} == {})'.format(param, HIDDEN_VALUE)
                                 for param, _ in step['until_pairs']]
    return step_said(logged).replace('\\', '\\\\').replace('"', '\\"')


def generated_values(signature):
    """(C++ type held by value, name) of each parameter of a generated signature."""
    params, depth, current = [], 0, ''
    for char in signature + ',':
        depth += (char == '<') - (char == '>')
        if char == ',' and depth == 0:
            found = re.match(r'\s*(.*?)\s*\b(\w+)\s*$', current)
            if found and found.group(1):
                held = re.sub(r'^const\s+', '', found.group(1)).rstrip('& ').strip()
                params.append((held, found.group(2)))
            current = ''
        else:
            current += char
    return params


def late_latches(iface, steps):
    """What the driver keeps for a step that awaits an update or broadcast and sends nothing.

    Keyed by (kind, name): the flag member, and for a broadcast its arguments as
    (member, type, parameter).
    """
    latches = {}
    awaiting = {}
    for step in steps:
        if step['send'] is None and step['awaits'] is not None:
            awaiting[await_key(step)] = awaiting.get(await_key(step), 0) + 1
    for step in steps:
        if step['send'] is not None or step['awaits'] is None \
                or step['awaits'][0] not in ('update', 'broadcast') \
                or await_key(step) in latches:
            continue
        kind, name = step['awaits']
        source = step.get('source') or iface
        flag = 'mKept' + pascal(step.get('role') or '') + pascal(name)
        args = []
        # A broadcast several steps await is kept in a queue, one place per step.
        if kind == 'broadcast' and awaiting[await_key(step)] > 1:
            latches[await_key(step)] = {
                'queue': awaiting[await_key(step)], 'kind': kind,
                'type': 'Kept' + pascal(step.get('role') or '') + pascal(name),
                'member': flag, 'count': flag + 'Count',
                'args': [(param, held, param) for held, param in
                         generated_values(source.generated_params('broadcast', name))]}
            if step.get('role'):
                latches[await_key(step)]['method'] = role_method(step)
            continue
        if kind == 'broadcast':
            args = [(flag + pascal(param), held, param) for held, param in
                    generated_values(source.generated_params('broadcast', name))]
        elif not step.get('role'):
            args = [(flag + 'Value', held, param) for held, param in
                    generated_values(source.generated_params('attribute', name,
                                                             'on_update'))[:1]]
        latches[await_key(step)] = {'flag': flag, 'args': args}
        if step.get('role'):
            latches[await_key(step)]['method'] = role_method(step)
    latches.update(answer_queues(iface, steps))
    return latches


def answer_queues(iface, steps):
    """What the driver keeps of the answers of requests sent by a step that waits a time.

    Keyed by the step's await_key(), when a later step collects that answer of the same
    role without sending its request: the struct, the array and its count, sized by the
    number of such sends, and the fields as (field, type, parameter).
    """
    sizes = {}
    for step in steps:
        source = step.get('source') or iface
        answer = source.response_of.get(step['send']) if step['send'] else None
        if answer is not None and step['wait'] and step['awaits'] is None:
            key = (answer, step.get('role'))
            sizes[key] = sizes.get(key, 0) + 1
    queues = {}
    for step in steps:
        if step['awaits'] is None or step['awaits'][0] != 'response':
            continue
        source = step.get('source') or iface
        name, role = step['awaits'][1], step.get('role')
        if (name, role) not in sizes or source.response_of.get(step['send']) == name:
            continue
        member = 'mKept' + pascal(role or '') + pascal(name)
        queues[await_key(step)] = {
            'queue': sizes[(name, role)], 'type': 'Kept' + pascal(role or '') + pascal(name),
            'member': member, 'count': member + 'Count',
            'args': [(param, held, param) for held, param in
                     generated_values(source.generated_params('response', name))]}
        if role:
            queues[await_key(step)]['method'] = role_method(step)
    return queues


def flag_latches(latches, role=False):
    """The latches of updates and broadcasts: one flag each. With a role (None for the
    driven service), only those of what that role sends."""
    return dict((key, latch) for key, latch in latches.items() if 'flag' in latch
                and (role is False or (key[2] if len(key) > 2 else None) == role))


def forgotten_latches(latches, role=False):
    """The latches a request to that role forgets: the flags of updates and broadcasts
    and the queues of broadcasts. With a role (None for the driven service), only those
    of what that role sends."""
    return dict((key, latch) for key, latch in latches.items()
                if ('flag' in latch or latch.get('kind') == 'broadcast')
                and (role is False or (key[2] if len(key) > 2 else None) == role))


def forget_name(role):
    """The helper forgetting what one role, or the driven service with None, sent."""
    return 'forget_late' + ('_' + role if role else '')


def collects(step, latches, iface):
    """True when the step takes a kept answer: it awaits one that is queued and did not
    send its request itself."""
    latch = latches.get(await_key(step)) if step['awaits'] else None
    return bool(latch) and 'queue' in latch \
        and (step.get('source') or iface).response_of.get(step['send']) != step['awaits'][1]


def step_dispatch(steps, kind, name, indent, latch=None, role=None):
    """The check of every step waiting on this handler, then the end of that step.

    With a latch, an arrival no step checks is kept for a later step that awaits it.
    With a role, the steps awaiting what that used role sends.
    """
    waiting = [step for step in steps if step['awaits'] == (kind, name)
               and step.get('role') == role]
    pad = ' ' * indent
    what = '{} {}{}'.format(kind, name, ' of ' + role if role else '')
    fresh = fresh_flag(name) if kind == 'update' and not role else None
    if not waiting:
        return []
    lines = ['' if kind != 'response' else None,
             pad + '{} = false;'.format(latch['flag']) if latch and 'flag' in latch else None,
             pad + 'Arrival arrival(*this, "{}"{});'.format(what, ', ' + fresh if fresh else ''),
             pad + '{} = false;'.format(fresh) if fresh else None,
             pad + 'mHeld = false;', pad + 'mJumped = false;',
             pad + 'switch (mStep)', pad + '{']
    lines = [line for line in lines if line is not None]
    # The check is braced: a case body that declares a local and is not braced
    # makes the compiler reject every case label after it. StepEnd is the first
    # thing in that scope, so the step ends however the check leaves it.
    for step in waiting:
        lines += [pad + 'case Step::{}:'.format(step['enum']),
                  pad + '    {',
                  pad + '        StepEnd ending(*this);']
        if step.get('until'):
            lines += [pad + '        if (!({}))'.format(' && '.join(step['until'])),
                      pad + '        {']
            if latch and 'queue' in latch \
                    and step['source'].response_of.get(step['send']) != name:
                lines += [pad + '            ' + line for line in keep_answer(latch, kind, name)]
            lines += [pad + '            stay();',
                      pad + '            break;',
                      pad + '        }']
        lines += [marker('step_' + step['name'], STEP_CHECK[kind] + (
                      UNTIL_HELD if step.get('until') else
                      SENT_UPDATE if kind == 'update' and step.get('send') else '') + (
                      (COLLECTS if answer_names_request(step['source'], name) else COLLECTS_COUNT)
                      .format(', '.join('"{}"'.format(each) for each in step['collects']),
                              len(step['collects'])) if step.get('collects') else '') + (
                      ROLE_ORDER.format(role) if role else ''),
                  indent + 8),
                  pad + '    }',
                  pad + '    break;']
    # A message arriving on a step with no case for it is not an error: most steps
    # ignore most messages. It is remembered rather than reported, because the step
    # that did want it waits for ever and the stall report is where that is answered.
    if latch and 'queue' in latch:
        return lines + [pad + 'default:'] \
            + [pad + '    ' + line for line in keep_answer(latch, kind, name, role)] \
            + [pad + '    break;', pad + '}']
    lines += [pad + 'default:',
              pad + '    dropped();']
    if latch:
        lines.append(pad + '    {} = true;'.format(latch['flag']))
        lines += [pad + '    {} = {};'.format(member, param)
                  for member, _, param in latch['args']]
        lines.append(pad + '    mark("kept unchecked for a step that awaits it{}");'.format(
            '; its getter already returns it' if kind == 'update' else ''))
    lines += [pad + '    break;', pad + '}']
    return lines


def record_only(steps, kind, name, indent):
    """The trail entry of a message of the driven service that no step awaits."""
    if not steps:
        return []
    pad = ' ' * indent
    fresh = fresh_flag(name) if kind == 'update' else None
    lines = [pad + 'Arrival arrival(*this, "{} {}"{});'.format(kind, name,
                                                             ', ' + fresh if fresh else '')]
    if fresh:
        lines.append(pad + '{} = false;'.format(fresh))
    return lines + [pad + 'mark("no step awaits it");']


def fresh_flag(name):
    """The member that is true until the first value of this attribute after subscribing."""
    return 'mFresh' + pascal(name)


def fresh_attributes(steps, iface):
    """The attributes of the driven service, when steps drive it."""
    return sorted(name for name, _ in iface.attributes) if steps else []


def keep_answer(latch, kind, name, role=None):
    """Puts an answer at the end of its queue for a later step, or reports it dropped.
    A broadcast takes the place of the oldest one kept when the queue is full."""
    values = ', '.join(param for _, _, param in latch['args'])
    if latch.get('kind') == 'broadcast':
        return ['if ({} == {})'.format(latch['count'], latch['queue']),
                '{',
                '    for (uint32_t index = 1; index < {}; ++index)'.format(latch['queue']),
                '    {',
                '        {0}[index - 1] = {0}[index];'.format(latch['member']),
                '    }',
                '    --{};'.format(latch['count']),
                '}',
                '{}[{}++] = {}{{ {} }};'.format(latch['member'], latch['count'],
                                              latch['type'], values),
                'mark("kept for a later step that awaits it");']
    return ['if ({} < {})'.format(latch['count'], latch['queue']),
            '{',
            '    {}[{}++] = {}{{ {} }};'.format(latch['member'], latch['count'],
                                             latch['type'], values),
            '    mark("queued for a later step that collects it");',
            '}',
            'else',
            '{',
            '    dropped();',
            '}']


def role_methods(steps, latches):
    """One method per message of a used role a step awaits: the checks of those steps.

    The client of that role calls it from its own handler.
    """
    lines, done = [], set()
    for step in steps:
        if not step.get('role') or not step['awaits'] or await_key(step) in done:
            continue
        done.add(await_key(step))
        kind, name = step['awaits']
        dispatch = step_dispatch(steps, kind, name, 8, latches.get(await_key(step)),
                                 step['role'])
        while dispatch and dispatch[0] == '':
            dispatch.pop(0)
        lines += ['    //! The checks of the steps awaiting {} {} of {}.'.format(kind, name,
                                                                          step['role']),
                  '    void {}({})'.format(role_method(step), role_params(step)),
                  '    {'] + dispatch + ['    }', '']
    return lines


def driver_lines(steps, holds, cls, iface=None, latches=None):
    """The helpers that run the steps: begin one, end one, stay in one, jump to one."""
    latches = latches or {}
    lines = ['    //! Ends the current step when a check body is left, by falling off',
             '    //! its end or by return. stay() and go_to() take effect in',
             '    //! complete(), so every path reaches it; fail() ends the run, not the',
             '    //! body. A body that calls complete() itself ends the step there, and',
             '    //! leaving it does not end a second one.',
             '    struct StepEnd',
             '    {',
             '        explicit StepEnd({} & owner)'.format(cls),
             '            : mOwner(owner) { mOwner.mEnding = true; }',
             '        ~StepEnd(void)',
             '        {',
             '            mOwner.mRan = true;',
             '            if (mOwner.mEnding)',
             '            {',
             '                mOwner.complete();',
             '            }',
             '        }',
             '        StepEnd(void) = delete;',
             '        AREG_NOCOPY_NOMOVE(StepEnd);',
             '    private:',
             '        {} & mOwner;'.format(cls),
             '    };',
             '',
             '    //! Records one arrival in the trail and, when its handler returns,',
             '    //! what became of it.',
             '    struct Arrival',
             '    {',
             '        Arrival({} & owner, const char * what, bool first = false)'.format(cls),
             '            : mOwner(owner), mWhat(what), mAt(owner.mTrailCount++)',
             '            , mBefore(owner.mStep), mFirst(first)',
             '        {',
             '            const uint32_t slot{ mAt % cTrailMost };',
             '            mOwner.mTrailWhat[slot] = what;',
             '            mOwner.mTrailStep[slot] = mOwner.step_slot();',
             '            mOwner.mTrailDone[slot] = nullptr;',
             '            mOwner.mTrailFirst[slot] = first;',
             '            mOwner.mTrailLate[slot] = {};'.format(
                 'mOwner.mReplaying' if latches else 'false'),
             '        }',
             '        ~Arrival(void) { mOwner.settle(mAt, mBefore, mWhat, mFirst); }',
             '        Arrival(void) = delete;',
             '        AREG_NOCOPY_NOMOVE(Arrival);',
             '    private:',
             '        {} & mOwner;'.format(cls),
             '        const char * const mWhat;',
             '        const uint32_t mAt;',
             '        const Step mBefore;',
             '        const bool mFirst;',
             '    };',
             '',
             '    //! Begins a step: sends its request or starts its wait. A step that',
             '    //! waits for nothing ends at once.',
             '    void begin(Step step)',
             '    {',
             '        mStep = step;',
             '        mNext = step;',
             '        mJumped = false;',
             '        mHeld = false;',
             '        mRan = false;',
             '        progressed();',
             '        switch (step)',
             '        {']
    for step in steps:
        if step.get('hold'):
            lines += ['        case Step::{}:'.format(step['enum']),
                      '            if (mHoldOnce)',
                      '            {']
            if not step.get('keep'):
                lines.append('                mHoldOnce = false;')
            lines += ['                GLOBAL_INFO("step {}");'.format(step['name']),
                      '                hold({});'.format(step['wait']),
                      '            }',
                      '            else',
                      '            {',
                      '                complete();',
                      '            }',
                      '            break;']
            continue
        lines += ['        case Step::{}:'.format(step['enum']),
                  '            GLOBAL_INFO("step {}");'.format(step['name'])]
        if step['send']:
            if forgotten_latches(latches, step.get('role')):
                lines.append('            {}();'.format(forget_name(step.get('role'))))
            lines.append('            {}({});'.format(step['call'],
                                                  ', '.join(step['args'])))
        if collects(step, latches, iface):
            lines += ['            if ({} != 0)'.format(latches[await_key(step)]['count']),
                      '            {',
                      '                mLate.start_timer(1, static_cast<areg::DispatcherThread &>'
                      '(master_thread()),',
                      '                                  areg::TimerBase::ONE_TIME);',
                      '            }']
        elif not step['send'] and step['awaits'] and \
                await_key(step) in flag_latches(latches):
            lines += ['            if ({})'.format(latches[await_key(step)]['flag']),
                      '            {',
                      '                mLate.start_timer(1, static_cast<areg::DispatcherThread &>'
                      '(master_thread()),',
                      '                                  areg::TimerBase::ONE_TIME);',
                      '            }']
        if step['wait']:
            lines.append('            hold({});'.format(step['wait']))
        elif step['awaits'] is None:
            lines.append('            complete();')
        lines.append('            break;')
    lines += ['        case Step::Done:',
              '            mDeadline.stop_timer();',
              '            mPace.stop_timer();',
              '            quit_with(0);',
              '            break;',
              '        default:',
              '            break;',
              '        }',
              '    }',
              '',
              '    //! Ends the current step and begins the next, unless its check failed',
              '    //! the run, called stay() or called go_to(). Calling it more than',
              '    //! once for one check ends one step.',
              '    void complete()',
              '    {',
              '        mEnding = false;',
              '        if (is_quitting() || mHeld)',
              '        {',
              '            mHeld = false;',
              '            return;',
              '        }',
              '',
              ] + complete_tail(steps) + [
              '    }',
              '',
              '    //! Keeps the current step for the next arrival it awaits.',
              '    void stay()',
              '    {   mHeld = true; }',
              '',
              '    //! Ends the current step, held by stay() or not, and begins the next.',
              '    //! For a body outside the step\'s check, after it has tested mStep.',
              '    void end_step()',
              '    {   mHeld = false; complete(); }',
              '',
              ] + go_to_lines(steps) + [
              '',
              '    Step  mStep{ Step::Start };   //!< The step the scenario is on.',
              '    Step  mNext{ Step::Start };   //!< The step go_to() chose.',
              '    bool  mJumped{ false };       //!< True once go_to() chose the next step.',
              '    bool  mHeld{ false };         //!< True once stay() kept the step.',
              '    bool  mRan{ false };          //!< True once a check of this step ran.',
              '    bool  mEnding{ false };       //!< True until the running check ends its step.',
              ] + (['    Step  mAfterHold{ Step::Start };   //!< Where a go_to() through the '
                    'hold goes on.'] if held_range(steps) else []) + [
              '']
    if holds:
        lines += ['    //! Starts the wait of the current step, in milliseconds.',
                  '    void hold(uint32_t ms)',
                  '    {',
                  '        mHoldMs = ms;',
                  '        mHold.stop_timer();',
                  '        mHold.start_timer(ms, static_cast<areg::DispatcherThread &>'
                  '(master_thread()),',
                  '                          areg::TimerBase::ONE_TIME);',
                  '    }',
                  '',
                  '    areg::Timer  mHold;   //!< Ends a step that waits for a time.',
                  '    uint32_t     mHoldMs{ 0 };   //!< The wait mHold runs, 0 when none.',
                  '']
    if any(step.get('hold') for step in steps):
        lines += ['    bool  mHoldOnce{{ hold_requested() }};   //!< True until the hold step '
                  'has held, when main() was given {}.'.format(HOLD_FLAG), '']
    if latches:
        lines += late_lines(steps, iface, latches, holds)
    return lines


def late_lines(steps, iface, latches, holds=False):
    """The replay of an update or broadcast that arrived before the step awaiting it."""
    lines = ['    //! Runs the check of the current step on each arrival kept before it, in turn.',
             '    void replay_late()',
             '    {',
             '        mReplaying = true;',
             '        switch (mStep)',
             '        {']
    flags = flag_latches(latches)
    for step in steps:
        if collects(step, latches, iface) and step.get('until'):
            latch = latches[await_key(step)]
            lines += ['        case Step::{}:'.format(step['enum']),
                      '            for (uint32_t at = 0; at < {}; ++at)'.format(latch['count']),
                      '            {',
                      '                if (!({}))'.format(' && '.join(
                          '({}[at].{} == {})'.format(latch['member'], param, value)
                          for param, value in step['until_pairs'])),
                      '                {',
                      '                    continue;',
                      '                }',
                      ''] + ([
                      '                const {} late{{ {}[at] }};'.format(latch['type'],
                                                                      latch['member'])]
                         if latch['args'] else []) + [
                      '                for (uint32_t index = at + 1; index < {}; ++index)'
                      .format(latch['count']),
                      '                {',
                      '                    {0}[index - 1] = {0}[index];'.format(latch['member']),
                      '                }',
                      '                --{};'.format(latch['count']),
                      '                {}({});'.format(
                          latch.get('method') or iface.spell(*step['awaits']),
                          ', '.join('late.' + field for field, _, _ in latch['args'])),
                      '                break;',
                      '            }',
                      '            break;']
            continue
        if collects(step, latches, iface):
            latch = latches[await_key(step)]
            lines += ['        case Step::{}:'.format(step['enum']),
                      '            if ({} != 0)'.format(latch['count']),
                      '            {'] + ([
                      '                const {} late{{ {}[0] }};'.format(latch['type'],
                                                                     latch['member'])]
                         if latch['args'] else []) + [
                      '                for (uint32_t index = 1; index < {}; ++index)'
                      .format(latch['count']),
                      '                {',
                      '                    {0}[index - 1] = {0}[index];'.format(latch['member']),
                      '                }',
                      '                --{};'.format(latch['count']),
                      '                {}({});'.format(
                          latch.get('method') or iface.spell(*step['awaits']),
                          ', '.join('late.' + field for field, _, _ in latch['args'])),
                      '                if ((mStep == Step::{}) && ({} != 0))'
                      .format(step['enum'], latch['count']),
                      '                {',
                      '                    mLate.start_timer(1, static_cast<areg::DispatcherThread &>'
                      '(master_thread()),',
                      '                                      areg::TimerBase::ONE_TIME);',
                      '                }',
                      '            }',
                      '            break;']
            continue
        if step['send'] is not None or step['awaits'] is None or await_key(step) not in flags:
            continue
        kind, name = step['awaits']
        latch = latches[await_key(step)]
        flag = latch['flag']
        lines += ['        case Step::{}:'.format(step['enum']),
                  '            if ({})'.format(flag),
                  '            {',
                  '                {} = false;'.format(flag)]
        if step.get('role') and kind == 'update':
            lines += ['                areg::DataState lateState{ areg::DataState::DataIsInvalid };',
                      '                const auto lateValue = {}{}(lateState);'.format(
                          step['call_member'], step['source'].spell('attribute', name, 'get')),
                      '                if (lateState == areg::DataState::DataIsOK)',
                      '                {',
                      '                    {}(lateValue);'.format(latch['method']),
                      '                }']
        elif step.get('role'):
            lines.append('                {}({});'.format(
                latch['method'], ', '.join(member for member, _, _ in latch['args'])))
        elif kind == 'update':
            lines += ['                if (mSettling)',
                      '                {',
                      '                    {}({}, areg::DataState::DataIsOK);'.format(
                          iface.spell('attribute', name, 'on_update'), latch['args'][0][0]),
                      '                }',
                      '                else',
                      '                {',
                      '                    areg::DataState lateState{ areg::DataState::DataIsInvalid };',
                      '                    const auto lateValue = {}(lateState);'.format(
                          iface.spell('attribute', name, 'get')),
                      '                    {}(lateValue, lateState);'.format(
                          iface.spell('attribute', name, 'on_update')),
                      '                }']
        else:
            lines.append('                {}({});'.format(
                iface.spell('broadcast', name),
                ', '.join(member for member, _, _ in latch['args'])))
        lines += ['            }',
                  '            break;']
    lines += ['        default:',
              '            break;',
              '        }',
              '        mReplaying = false;',
              '    }',
              '']
    lines += settle_lines(steps, iface, latches, holds)
    sending = set(step.get('role') or '' for step in steps if step['send'])
    for role in sorted(set(key[2] if len(key) > 2 else ''
                           for key in forgotten_latches(latches)) & sending):
        sent = forgotten_latches(latches, role or None)
        lines += ['    //! Forgets every update and broadcast {} sent before a request to it.'
                  .format(role or 'the driven service'),
                  '    void {}()'.format(forget_name(role)),
                  '    {']
        lines += ['        {} = false;'.format(latch['flag']) if 'flag' in latch else
                  '        {} = 0;'.format(latch['count']) for latch in sent.values()]
        lines += ['    }',
                  '']
    lines += ['    areg::Timer  mLate;   //!< Starts replay_late() once the step has begun.',
              '    bool  mReplaying{ false };   //!< True while replay_late() runs a check.',
              '    bool  mSettling{ false };   //!< True while settle() runs.']
    for key, latch in latches.items():
        kind, name = key[:2]
        if 'queue' in latch:
            lines += ['',
                      '    //! {} {} that arrived before the step {} it.'
                      .format('A broadcast' if kind == 'broadcast' else 'An answer of', name,
                              'awaiting' if kind == 'broadcast' else 'collecting'),
                      '    struct {}'.format(latch['type']),
                      '    {']
            lines += ['        {}  {}{{}};'.format(held, field) for field, held, _ in latch['args']]
            lines += ['    };',
                      '    {}  {}[{}]{{}};   //!< Kept {}s of {}, oldest first.'
                      .format(latch['type'], latch['member'], latch['queue'],
                              'broadcast' if kind == 'broadcast' else 'answer', name),
                      '    uint32_t  {}{{ 0 }};   //!< How many {}s of {} are kept.'
                      .format(latch['count'], 'broadcast' if kind == 'broadcast' else 'answer',
                              name)]
            continue
        lines.append('    bool  {}{{ false }};   //!< True once {} {}{} arrived unchecked.'
                     .format(latch['flag'], kind, name,
                             ' of ' + key[2] if len(key) > 2 else ''))
        lines += ['    {}  {}{{}};   //!< The {} it carried.'.format(held, member, param)
                  for member, held, param in latch['args']]
    lines.append('')
    return lines


def settle_lines(steps, iface, latches, holds):
    """kept() and settle(): the checks of what arrived before the provider was lost."""
    lines = ['    //! How many arrivals are kept for that step.',
             '    uint32_t kept(Step step) const',
             '    {',
             '        switch (step)',
             '        {']
    most = 2
    for step in steps:
        if not step['awaits'] or await_key(step) not in latches:
            continue
        latch = latches[await_key(step)]
        if collects(step, latches, iface):
            lines += ['        case Step::{}:'.format(step['enum']),
                      '            return {};'.format(latch['count'])]
            most += latch['queue']
        elif not step['send'] and 'flag' in latch:
            lines += ['        case Step::{}:'.format(step['enum']),
                      '            return ({} ? 1u : 0u);'.format(latch['flag'])]
            most += 1
        else:
            continue
        most += 1
    lines += ['        default:',
              '            return 0u;',
              '        }',
              '    }',
              '',
              '    //! Runs the checks of what arrived before the provider was lost.',
              '    void settle()',
              '    {',
              '        mSettling = true;',
              '        for (uint32_t turn = 0; (turn < {}) && (is_quitting() == false); ++turn)'
              .format(most),
              '        {',
              '            const Step at{ mStep };']
    if holds:
        held = ''.join('(mStep == Step::{}) || '.format(step['enum'])
                       for step in steps if step.get('hold'))
        lines += ['            if (mHoldMs != 0)',
                  '            {',
                  '                if ({}(kept(mJumped ? mNext : static_cast<Step>('
                  'static_cast<uint32_t>(mStep) + 1)) == 0))'.format(held),
                  '                {',
                  '                    break;',
                  '                }',
                  '',
                  '                mHold.stop_timer();',
                  '                mHoldMs = 0;',
                  '                complete();',
                  '                continue;',
                  '            }',
                  '']
    lines += ['            const uint32_t before{ kept(at) };',
              '            if (before == 0)',
              '            {',
              '                break;',
              '            }',
              '',
              '            replay_late();',
              '            if ((mStep == at) && (kept(at) == before))',
              '            {',
              '                break;',
              '            }',
              '        }',
              '',
              '        mSettling = false;',
              '    }',
              '']
    return lines


def replayed(said, indent):
    """An arrival body that replay_late() does not run a second time."""
    pad = ' ' * indent
    return [pad + 'if (mReplaying == false)', pad + '{', said, pad + '}']


def consumer_class(iface, cls, steps=(), driver=None, hold=None, timers=(), reached=True,
                   shared=False):
    """The consumer component, subscribed and handling everything it subscribed to.

    With steps it also carries the driver that runs them: the requests, their order and
    the exit code are generated, and the check a step makes is a marker. The deadlines
    the driver gives up after come from the spec, so no marker asks for one. Reached and
    shared are those of give_up_lines().
    """
    import gen_docs
    driver = gen_docs.driver_of({}) if driver is None else driver
    stepped = steps_scenario(iface) or bool(steps)
    holds = any(step['wait'] for step in steps) or hold is not None
    latches = late_latches(iface, steps)
    pad = ' ' * (len(cls) + 13)
    lines = ['class {} final : public    areg::Component'.format(cls),
             '{}, protected {}ConsumerBase'.format(pad, iface.name),
             '{}, private   areg::TimerConsumer'.format(pad)]
    lines += ['{',
              'public:']
    if steps:
        lines += ['    //! The steps of the scenario, in the order design.json lists them.',
                  '    enum class Step : uint32_t',
                  '    {',
                  '        Start,']
        lines += ['        {},'.format(step['enum']) for step in with_hold(steps, hold)]
        lines += ['        Done',
                  '    };',
                  '']
    lines += ['    {}(const areg::ComponentEntry & entry, areg::ComponentThread & owner)'.format(cls),
              '        : areg::Component(entry, owner)',
              '        , {}ConsumerBase(entry.mDependencyServices[0].mRoleName, owner)'.format(iface.name),
              '        , areg::TimerConsumer()',
              '        , mDeadline(static_cast<areg::TimerConsumer &>(self()), "Deadline")']
    if stepped:
        lines.append('        , mPace(static_cast<areg::TimerConsumer &>(self()), "Pace")')
    if holds:
        lines.append('        , mHold(static_cast<areg::TimerConsumer &>(self()), "Hold")')
    if latches:
        lines.append('        , mLate(static_cast<areg::TimerConsumer &>(self()), "Late")')
    lines += timer_inits(timers)
    lines += ['    { }',
              '',
              'protected:',
              '    void startup_component(areg::ComponentThread & thread) final',
              '    {',
              '        areg::Component::startup_component(thread);',
              '        arm_deadline(cConnectSeconds);'] + timer_starts(timers) + [
              '    }',
              '',
              '    bool service_connected(areg::ServiceConnectionState status, areg::ProxyBase & proxy) final',
              '    {',
              '        bool result{ false };',
              '        if ({}ConsumerBase::service_connected(status, proxy))'.format(iface.name),
              '        {',
              '            result = true;',
              '            if (areg::is_service_connected(status))',
              '            {',
              '                mDeadline.stop_timer();',
              '                mConnected = true;']
    if iface.attributes or iface.broadcasts:
        lines.append('                // Subscriptions are made here, and again after '
                     'every reconnection.')
        for attr_name in subscribe_order(iface.attributes, steps, (None,)):
            lines.append('                {}(true);'.format(
                iface.spell('attribute', attr_name, 'notify')))
        for name, _ in iface.broadcasts:
            lines.append('                {}(true);'.format(
                iface.spell('broadcast', name, 'notify')))
        lines += ['                {} = true;'.format(fresh_flag(name))
                  for name in fresh_attributes(steps, iface)]
    # A generated application that waits forever is not one that runs as written.
    # The first request that carries a response completes a round trip, and the
    # response handler below quits, so the program starts and ends on its own.
    if steps:
        lines += ['',
                  '                // The stall watchdog counts from here; the steps begin once.',
                  '                resume_pace();',
                  '                if (mStep == Step::Start)',
                  '                {',
                  '                    begin(Step::{});'.format(steps[0]['enum']),
                  '                }']
        if holds:
            lines += ['                else if (mHoldMs != 0)',
                      '                {',
                      '                    // The wait the loss stopped starts again.',
                      '                    progressed();',
                      '                    hold(mHoldMs);',
                      '                }']
    else:
        answered_first = next((entry for entry in iface.requests
                               if entry[0] in set(n for n, _ in iface.responses)), None)
        first_request = answered_first or (iface.requests[0] if iface.requests else None)
        lines.append(marker('first_request',
                            'the first request of the scenario', 16))
        if first_request:
            name, params = first_request
            args = ', '.join(default_expr(iface, type_name) for _, type_name in params)
            lines.append(placeholder('                {}({});'
                                     .format(iface.spell('request', name), args)))
        if stepped:
            lines += ['',
                      '                // One step of the scenario per tick.',
                      '                resume_pace();']
        # Nothing answers the first request, and no attribute update arrives to end on.
        if not answered_first and (iface.requests or not iface.attributes):
            lines.append('                // placeholder(you): the scenario ends here until '
                         'a later step replaces it.')
            if stepped:
                lines.append(placeholder('                mPace.stop_timer();'))
            lines.append(placeholder('                quit_with(0);'))
    lines += ['            }',
              '            else if ((status == areg::ServiceConnectionState::Disconnected) ||',
              '                     (status == areg::ServiceConnectionState::ConnectionLost))',
              '            {',
              '                // The provider went away. The framework reconnects and',
              '                // calls this again; the reconnect deadline is the exit.']
    if stepped and latches:
        lines.append('                settle();')
    lines += ['                if (is_quitting() == false)',
              '                {',
              marker('peer_lost',
                     'what losing the provider means to this scenario', 20),
              '                    arm_deadline(cReconnectSeconds);']
    if stepped:
        lines.append('                    mPace.stop_timer();')
    if holds:
        lines.append('                    mHold.stop_timer();')
    if latches:
        lines.append('                    mLate.stop_timer();')
    lines += ['                }',
              '            }',
              '            else if ((status == areg::ServiceConnectionState::Rejected) ||',
              '                     (status == areg::ServiceConnectionState::Shutdown))',
              '            {',
              '                // Terminal states. The framework does not reconnect',
              '                // from these.',
              marker('service_refused',
                     'what a refused or shut-down service means here', 16),
              '                mDeadline.stop_timer();',
              '                GLOBAL_ERR("service is %s{}", areg::as_string(status));'
              .format(', giving up' if driver['reconnect_seconds'] else '')]
    if stepped:
        lines.append('                mPace.stop_timer();')
    if driver['reconnect_seconds']:
        lines.append('                give_up("the service refused this program or was shut down");')
    lines += ['            }',
              '        }',
              '',
              '        return result;',
              '    }',
              '']

    # One process_timer serves every timer of this component, so the timer is told
    # apart by address. A name compared to a literal is a different timer the moment
    # one is renamed.
    lines += ['    void process_timer(areg::Timer & timer) final',
              '    {',
              '        if (&timer == &mDeadline)',
              '        {',
              '            fail(mConnected ? "the provider did not come back within '
              'the reconnect deadline of {} s"'.format(driver['reconnect_seconds']),
              '                            : "no provider connected within the '
              'connect deadline of {} s");'.format(driver['connect_seconds']),
              '            return;',
              '        }',
              '']
    if holds:
        lines += ['        if (&timer == &mHold)',
                  '        {',
                  '            mHoldMs = 0;',
                  '            complete();',
                  '            return;',
                  '        }',
                  '']
    if latches:
        lines += ['        if (&timer == &mLate)',
                  '        {',
                  '            replay_late();',
                  '            return;',
                  '        }',
                  '']
    lines += timer_branches(timers, True) + ([''] if timers else [])
    if stepped:
        # The watchdog counts a pace tick before the author's code runs, so a return
        # in that code never stops it counting.
        lines += ['        if ((&timer == &mPace) && (cStallTicks != 0) && (++mIdleTicks >= cStallTicks))',
                  '        {',
                  '            {};'.format('stalled()' if steps
                                           else 'fail("the scenario stopped making '
                                                'progress")'),
                  '            return;',
                  '        }']
        if not steps:
            lines += ['', marker('next_step', 'the next request of the scenario')]
    lines += ['    }',
              '']

    first = True
    for name, params in iface.responses:
        lines.append('    void {}({}) final'.format(iface.spell('response', name),
                                                    iface.generated_params('response', name)))
        lines.append('    {')
        # A step that awaits this answer checks it, so a second marker would be empty.
        if not any(step['awaits'] == ('response', name) and not step.get('role')
                   for step in steps):
            lines.append(marker(iface.spell('response', name),
                                'what this answer means for the scenario'))
        if first and not steps:
            lines.append('        // placeholder(you): the scenario ends here until a '
                         'later step replaces it.')
            if stepped:
                lines.append(placeholder('        mPace.stop_timer();'))
            lines.append(placeholder('        quit_with(0);'))
            first = False
        lines += step_dispatch(steps, 'response', name, 8, latches.get(('response', name))) \
            or record_only(steps, 'response', name, 8)
        lines.append('    }')
        lines.append('')

    for name, _ in iface.requests:
        lines.append('    void {}({}) final'.format(
            iface.spell('request', name, 'failed'),
            iface.generated_params('request', name, 'failed').strip()))
        lines += ['    {'] + request_failed_report(name)
        if stepped:
            lines.append('        mPace.stop_timer();')
        lines += ['        give_up("request {} failed");'.format(name),
                  '    }',
                  '']

    for name, params in iface.broadcasts:
        lines.append('    void {}({}) final'.format(iface.spell('broadcast', name),
                                                    iface.generated_params('broadcast', name)))
        latch = latches.get(('broadcast', name))
        dispatch = step_dispatch(steps, 'broadcast', name, 8, latch)
        hint = 'what this broadcast means for the scenario'
        if steps:
            hint = 'what this broadcast means in every step'
        if dispatch:
            hint += '; it runs before the step_ check of the same broadcast'
        else:
            hint += unused_buffer(iface, name, params)
        if latch:
            hint += ('; one kept for a later step that awaits it runs here once, on arrival, '
                     'and later reaches only that step\'s check')
            if 'queue' in latch:
                hint += ('; the last {} are kept, one per step that awaits it, and one more '
                         'arriving drops the oldest'.format(latch['queue']))
        said = marker(iface.spell('broadcast', name), hint, 12 if latch else 8)
        lines.append('    {')
        lines += replayed(said, 8) if latch else [said]
        lines += dispatch or record_only(steps, 'broadcast', name, 8)
        lines += ['    }',
                  '']

    for attr_name, type_name in iface.attributes:
        # The base applies the parameter rule, so anything but a primitive arrives by
        # const reference. An override that disagrees is refused as not virtual.
        lines.append('    void {}({}) final'
                     .format(iface.spell('attribute', attr_name, 'on_update'),
                             iface.generated_params('attribute', attr_name,
                                                    'on_update').strip()))
        latch = latches.get(('update', attr_name))
        lines += ['    {',
                  '        if (state == areg::DataState::DataIsOK)',
                  '        {']
        dispatch = step_dispatch(steps, 'update', attr_name, 12, latch)
        hint = 'the new value is ready to use'
        if dispatch:
            hint += '; ' + UPDATE_CHECKED
        said = marker('update_' + iface.spell('attribute', attr_name, 'get'), hint,
                      16 if latch else 12)
        lines += replayed(said, 12) if latch else [said]
        # With no request, the first update the provider's initial value sends ends it.
        if not steps and not iface.requests and attr_name == iface.attributes[0][0]:
            lines.append(placeholder('            quit_with(0);'))
        lines += dispatch or record_only(steps, 'update', attr_name, 12)
        lines += ['        }',
                  '    }',
                  '']
    lines += role_methods(steps, latches)
    lines += timer_helpers(timers)
    lines += ['private:',
              '    //! This component as a reference, for a member initialiser that takes one.',
              '    inline {} & self()'.format(cls),
              '    {   return (*this); }',
              '']
    if steps:
        lines += ['    //! The worksheet section holding the check of the step the',
                  '    //! scenario is on.',
                  '    const char * step_slot()',
                  '    {',
                  '        return step_slot(mStep);',
                  '    }',
                  '',
                  '    //! The worksheet section holding the check of one step.',
                  '    const char * step_slot(Step step)',
                  '    {',
                  '        switch (step)',
                  '        {']
        lines += ['        case Step::{}:  return "step_{}";'.format(step['enum'],
                                                                    step['name'])
                  for step in with_hold(steps, hold)]
        lines += ['        default:  return "no step";',
                  '        }',
                  '    }',
                  '']
        lines += ['    //! What the step the scenario is on sent, and what it waits for.',
                  '    const char * step_detail()',
                  '    {',
                  '        switch (mStep)',
                  '        {']
        lines += ['        case Step::{}:  return "{}";'.format(step['enum'],
                                                                step_detail(step))
                  for step in with_hold(steps, hold)]
        lines += ['        default:  return "waits for nothing";',
                  '        }',
                  '    }',
                  '',
                  '    //! What kept the step the scenario is on once its check ran.',
                  '    const char * step_kept()',
                  '    {',
                  '        switch (mStep)',
                  '        {']
        lines += ['        case Step::{}:  return "{}";'.format(step['enum'], step_kept(step))
                  for step in steps if step['awaits']]
        lines += ['        default:  return ". Its check ran and kept the step.";',
                  '        }',
                  '    }',
                  '',
                  '    //! Ends the scenario when no step has advanced, naming what the',
                  '    //! step waits for and the latest messages an earlier step discarded.',
                  '    void stalled()',
                  '    {',
                  '        GLOBAL_ERR("FAIL [%s]: the scenario stopped making progress for {} s", '
                  'step_slot());'.format(driver['stall_ticks'] * STEP_INTERVAL_MS // 1000),
                  '        GLOBAL_ERR("  %s %s%s", step_slot(), step_detail(),',
                  '                   mRan ? step_kept() : ". Nothing arrived for it.");',
                  '        fail(nullptr);',
                  '    }',
                  '',
                  '    //! Marks the arrival being handled as one no step checks.',
                  '    void dropped()',
                  '    {',
                  '        mark("no step checks it, dropped");',
                  '    }',
                  '',
                  '    //! Sets what became of the arrival being handled.',
                  '    void mark(const char * done)',
                  '    {',
                  '        if (mTrailCount != 0)',
                  '        {',
                  '            mTrailDone[(mTrailCount - 1) % cTrailMost] = done;',
                  '        }',
                  '    }',
                  '',
                  '    //! Completes the trail entry of one arrival once its handler returned,',
                  '    //! and records it as what ended the step it arrived on.',
                  '    void settle(uint32_t at, Step before, const char * what, bool first)',
                  '    {',
                  '        if (mStep != before)',
                  '        {',
                  '            mEndedBy[static_cast<uint32_t>(before)] = what;',
                  '            mEndedFirst[static_cast<uint32_t>(before)] = first;',
                  '        }',
                  '',
                  '        const uint32_t slot{ at % cTrailMost };',
                  '        if ((at + cTrailMost < mTrailCount) || (mTrailDone[slot] != nullptr))',
                  '        {',
                  '            return;',
                  '        }',
                  '',
                  '        mTrailDone[slot] = is_quitting() ? "its check took it and failed"',
                  '                         : mStep != before ? "its check took it and ended the step"',
                  '                         : "its check took it and kept the step waiting";',
                  '    }',
                  '',
                  '    //! Logs what ended each step so far, then the latest arrivals and',
                  '    //! what became of each.',
                  '    void log_trail()',
                  '    {',
                  '        const uint32_t current{ static_cast<uint32_t>(mStep) };',
                  '        if (current > static_cast<uint32_t>(Step::Start) + 1)',
                  '        {',
                  '            GLOBAL_ERR("  how each step ended:");',
                  '        }',
                  '',
                  '        for (uint32_t index = static_cast<uint32_t>(Step::Start) + 1; index < current; ++ index)',
                  '        {',
                  '            if (mEndedBy[index] != nullptr)',
                  '            {',
                  '                GLOBAL_ERR("    %s: ended by %s%s", step_slot(static_cast<Step>(index)), mEndedBy[index],',
                  '                           mEndedFirst[index] ? " (the value it already had on subscribing, before any request)" : "");',
                  '            }',
                  '            else',
                  '            {',
                  '                GLOBAL_ERR("    %s: ended by its wait, or ran no check", step_slot(static_cast<Step>(index)));',
                  '            }',
                  '        }',
                  '',
                  '        const uint32_t shown{ mTrailCount < cTrailMost ? mTrailCount : cTrailMost };',
                  '        if (shown == 0)',
                  '        {',
                  '            return;',
                  '        }',
                  '',
                  '        GLOBAL_ERR("  the last %u arrivals, oldest first:", static_cast<unsigned int>(shown));',
                  '        for (uint32_t index = mTrailCount - shown; index < mTrailCount; ++ index)',
                  '        {',
                  '            const uint32_t slot{ index % cTrailMost };',
                  '            GLOBAL_ERR("    %s%s%s on %s: %s", mTrailWhat[slot],',
                  '                       mTrailFirst[slot] ? " (the value it already had on subscribing, before any request)" : "",',
                  '                       mTrailLate[slot] ? " (kept earlier, replayed)" : "",',
                  '                       mTrailStep[slot],',
                  '                       mTrailDone[slot] != nullptr ? mTrailDone[slot] : "its check was running");',
                  '        }',
                  '    }',
                  '',
                  '    //! How many of the latest arrivals the trail keeps.',
                  '    static constexpr uint32_t cTrailMost{ 8 };',
                  '    const char * mTrailWhat[cTrailMost]{};   //!< What each arrival was.',
                  '    const char * mTrailStep[cTrailMost]{};   //!< The step each arrived on.',
                  '    const char * mTrailDone[cTrailMost]{};   //!< What became of each.',
                  '    bool         mTrailFirst[cTrailMost]{};  //!< True for a value from subscribing.',
                  '    bool         mTrailLate[cTrailMost]{};   //!< True for a kept one replayed.',
                  '    uint32_t     mTrailCount{ 0 };   //!< How many arrived so far.',
                  '    const char * mEndedBy[static_cast<uint32_t>(Step::Done) + 1]{};   //!< What ended each step.',
                  '    bool         mEndedFirst[static_cast<uint32_t>(Step::Done) + 1]{};   //!< True when that was a value from subscribing.']
        lines += ['    bool         {}{{ false }};   //!< True for the value subscribing delivers.'
                  .format(fresh_flag(name)) for name in fresh_attributes(steps, iface)]
        lines += ['']
    lines += ['    //! Ends the scenario as a failure: an error log line names what went',
              '    //! wrong{}, run_failed() gets it, and the exit code is 1.'.format(
                  ' and the step, "FAIL [step_<name>]: why"' if steps else ', "FAIL: why"'),
              '    void fail(const char * why)',
              '    {']
    if steps:
        lines += ['        if (why != nullptr)',
                  '        {',
                  '            GLOBAL_ERR("FAIL [%s]: %s", step_slot(), why);',
                  '        }',
                  '',
                  '        log_trail();']
    else:
        lines.append('        GLOBAL_ERR("FAIL: %s", why);')
    lines += ['        mDeadline.stop_timer();']
    if stepped:
        lines.append('        mPace.stop_timer();')
    if holds:
        lines.append('        mHold.stop_timer();')
    if latches:
        lines.append('        mLate.stop_timer();')
    lines += ['        give_up({});'.format(
                  '(why != nullptr) ? why : "the scenario stopped making progress"'
                  if steps else 'why'),
              '    }',
              '']
    lines += give_up_lines(driver, reached, shared)
    lines += [
              '    //! Starts the deadline timer for this many seconds. 0 stops it and',
              '    //! waits for ever.',
              '    void arm_deadline(uint32_t seconds)',
              '    {',
              '        mDeadline.stop_timer();',
              '        if (seconds != 0)',
              '        {',
              '            mDeadline.start_timer(seconds * 1000,',
              '                                  static_cast<areg::DispatcherThread &>'
              '(master_thread()),',
              '                                  areg::TimerBase::ONE_TIME);',
              '        }',
              '    }',
              '',
              '    areg::Timer  mDeadline;   //!< Ends the run when no provider is there.',
              '    bool         mConnected{ false };   //!< True once the service '
              'has connected.',
              GAVE_UP,
              '']
    lines += timer_members(timers)
    lines += [
              '    //! Seconds to wait for the provider to appear. 0 waits for ever.',
              '    static constexpr uint32_t cConnectSeconds{{ {} }};'
              .format(driver['connect_seconds']),
              '    //! Seconds to wait for it to come back. 0 waits for ever.',
              '    static constexpr uint32_t cReconnectSeconds{{ {} }};'
              .format(driver['reconnect_seconds']),
              '']
    if stepped:
        lines += [
                  '    //! Restarts the stall watchdog. Each step\'s begin calls it, stay() does not:',
                  '    //! a step that stays longer than cStallTicks calls it where it advances.',
                  '    void progressed()',
                  '    {   mIdleTicks = 0; }',
                  '',
                  '    //! Starts the pace and the stall watchdog from zero while the provider',
                  '    //! is connected. A lost provider stops both.',
                  '    void resume_pace()',
                  '    {',
                  '        mPace.stop_timer();',
                  '        if (is_connected())',
                  '        {',
                  '            progressed();',
                  '            mPace.start_timer({}, static_cast<areg::DispatcherThread &>'
                  '(master_thread()),'.format(STEP_INTERVAL_MS),
                  '                              areg::TimerBase::CONTINUOUSLY);',
                  '        }',
                  '    }',
                  '',
                  '    areg::Timer  mPace;   //!< Spaces the requests of the scenario.',
                  '',
                  '    //! Ticks of no progress that end the run, one tick a second.',
                  '    //! 0 leaves the watchdog off.',
                  '    static constexpr uint32_t cStallTicks{{ {} }};'
                  .format(driver['stall_ticks']),
                  '    uint32_t                  mIdleTicks{ 0 };',
                  '']
    for raw in [raw for step in steps for raw in step.get('raws') or []]:
        lines += ['    //! The value design.json gives {}.'.format(raw['what']),
                  '    {} {}()'.format(raw['type'], raw['name']),
                  '    {',
                  '        return {};'.format(raw['expr']),
                  '    }',
                  '']
    lines += driver_lines(with_hold(steps, hold), holds, cls, iface, latches) if steps else []
    lines += ['    {}() = delete;'.format(cls),
              '    AREG_NOCOPY_NOMOVE({});'.format(cls),
              '};']
    return lines


# unload_model() destroys the components, so a value main() has to read lives in the
# application storage, which outlives them. Generating this is what stops an
# application inventing a global for its exit code: a scenario that asserts a non-zero
# exit passes falsely when nothing ever sets one.
# The project's own configuration file, which the generator writes once and every
# generated main() names in setup(). areg's build copies its own areg.init into the
# same folder on every build, so the project's file has a name of its own.
CONFIG_NAME = 'project.init'
CONFIG_TEXT = '''# The configuration of this project's programs; main() reads it in Application::setup().
# A relative path is resolved against the folder of the executable.
config::*::version          = 2.0.0
router::*::service          = mtrouter
router::*::connect          = tcpip
router::*::enable::tcpip    = true
router::*::address::tcpip   = localhost
router::*::port::tcpip      = 8181
log::*::version             = 2.0.0
log::*::enable              = true
log::*::target              = file
log::*::enable::file        = true
log::*::enable::remote      = false
log::*::enable::debug       = false
log::*::file::location      = ./logs/%appname%_%time%.log
log::*::file::append        = false
log::*::layout::message     = %d: [ %t  %p >>> ] %m%n
log::*::scope::areg_*       = NOTSET ;
log::*::scope::src_services_* = ERROR ;
log::*::scope::*            = DEBUG ;
'''
CONFIG_CMAKE = 'aregDeployConfig({{}} ../config/{})'.format(CONFIG_NAME)


def ensure_config(out):
    """Writes config/project.init beside out once, and the lines of out/CMakeLists.txt
    that copy it next to each executable. Returns the paths written."""
    written = []
    path = os.path.join(os.path.dirname(os.path.abspath(out)), 'config', CONFIG_NAME)
    if not os.path.isfile(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(CONFIG_TEXT)
        written.append(path)
    cmake = os.path.join(out, 'CMakeLists.txt')
    if os.path.isfile(cmake):
        with open(cmake, encoding='utf-8') as handle:
            text = handle.read()
        deployed = set(hit.group(1) for hit, line in
                       ((DEPLOY.match(line), line) for line in text.splitlines())
                       if hit and CONFIG_NAME in line)
        missing = [CONFIG_CMAKE.format(name) for name in executables(text.splitlines())
                   if name not in deployed]
        if missing:
            with open(cmake, 'w', encoding='utf-8') as handle:
                handle.write(text.rstrip('\n') + '\n' + '\n'.join(missing) + '\n')
            written.append(cmake)
    return written


EXIT_CODE = ['//! The configuration file this program reads, in its executable\'s folder.',
             'constexpr char const _configFile[]{{ "./config/{}" }};'.format(CONFIG_NAME),
             '',
             'constexpr char const _exitCode[]{ "exitCode" };',
             '',
             '//! True from the first call of quit_with().',
             'std::atomic<bool> _quitting{ false };',
             '',
             '//! Ends the application with this exit code, in storage that outlives',
             '//! the components. The first call\'s code stands; a later call does nothing.',
             'void quit_with(int code)',
             '{',
             '    if (_quitting.exchange(true) == false)',
             '    {',
             '        areg::Primitive value{};',
             '        value.valInt.mElement = code;',
             '        areg::Application::store_element(_exitCode, value);',
             '        areg::Application::signal_quit();',
             '    }',
             '}',
             '',
             '//! True once quit_with() has run, so a disconnect that follows is',
             '//! this process shutting down rather than a lost provider.',
             'bool is_quitting()',
             '{',
             '    return _quitting.load();',
             '}',
             '']

def main_top(program=''):
    """The log scope and the file-scope section of a main.cpp: its includes and helpers."""
    return ['GLOBAL_LOG_SCOPE({}_main, log);'.format(program or 'app'), '',
            marker('main_top' + ('_' + program if program else ''),
                   'the includes and helpers this main.cpp needs, at file scope, or one '
                   '// line', 0), '']


def main_run(body, program='', argued=False):
    """The main() lines with the section for what the program starts once its model is
    loaded and before it waits to quit. argued: this main.cpp defines has_argument()."""
    slot = 'main_run' + ('_' + program if program else '')
    with_args = body[0].startswith('int main(int argc')
    params = ('[[maybe_unused]] int argc, [[maybe_unused]] char * argv[]' if with_args
              else '')
    lines = ['//! Starts what this program runs once its model is loaded, before main() waits.',
             'static void run_program({})'.format(params),
             '{',
             marker(slot, 'what this program starts once its model is loaded, '
                    'before it waits to quit: a thread, an event loop, a reader; '
                    'quit_with(code) ends the program.{} Or one // line'.format(
                        ' An argument of your own: has_argument("--name") in any '
                        'section, set before the model loads.' if argued else ''),
                    4),
             '}',
             '']
    for line in body:
        lines.append(line)
        if '::load_model(' in line:
            lines.append('    run_program({});'.format('argc, argv' if with_args else ''))
    return lines


EXIT_MAIN = ['int main()',
             '{',
             '    areg::Application::setup(true, true, true, true, false, _configFile);',
             '    areg::Application::load_model(_modelName);',
             '    areg::Application::wait_quit(areg::WAIT_INFINITE);',
             '    areg::Application::unload_model(_modelName);',
             '    areg::Application::release();',
             '    return areg::Application::stored_element(_exitCode).valInt.mElement;',
             '}',
             '']

# The step a stepped consumer holds on once, and for how long, when it is started with
# HOLD_FLAG. The generated peer-lost scenario starts it so.
HOLD_FLAG = '--hold'
# Where the hold steps go, under the step list of a worksheet that has them.
HOLD_PLACE = ('The --hold steps follow Step::{} and stay there as others are added. When '
              'it goes, the build moves them and says where to.')
# Added when every step that awaits an update or a broadcast comes before them.
HOLD_LATE = (' No step after them awaits an update or a broadcast, so {} may stop the provider '
             'when its work is over: a loss during the work is that scenario with its "stop" '
             'after a line an earlier step prints or logs.')
# The step the --hold steps follow in the consumer classes the project has, by class name.
KEPT_HOLD = {}
HOLD_ENUM = re.compile(r'(\w+)\s*,\s*PeerLostLead\d*\s*,\s*PeerLostHold\d*\s*,')
# The hint of a step whose check the hold steps can delay.
LATE_CHECK = ('with {}, this check runs up to {} s after the arrival: a time it compares is '
              'taken in the section of the arrival')
HOLD_NAME = 'peer_lost_hold'
HOLD_MS = 1000
# The silent hold before it, so work the provider started shows before the loss.
HOLD_LEAD_NAME = 'peer_lost_lead'
HOLD_LEAD_MS = 500

HOLD_CODE = ['//! The arguments of main(), kept before the model loads.',
             'static int _argCount{ 0 };',
             'static char ** _argValues{ nullptr };',
             '',
             '//! True when main() was given this argument.',
             'bool has_argument(const char * flag)',
             '{',
             '    for (int i = 1; i < _argCount; ++i)',
             '    {',
             '        if (std::strcmp(_argValues[i], flag) == 0)',
             '        {',
             '            return true;',
             '        }',
             '    }',
             '',
             '    return false;',
             '}',
             '',
             '//! True when main() was given "{}".'.format(HOLD_FLAG),
             'bool hold_requested()',
             '{',
             '    return has_argument("{}");'.format(HOLD_FLAG),
             '}',
             '']

HOLD_MAIN = ['int main(int argc, char * argv[])',
             '{',
             '    areg::Application::setup(true, true, true, true, false, _configFile);',
             '    _argCount = argc;',
             '    _argValues = argv;',
             '    areg::Application::load_model(_modelName);'] + EXIT_MAIN[4:]

def provider_name(iface):
    """The provider component: named after the service, like its generated base."""
    return iface.name + 'Provider'


def consumer_name(iface):
    """The consumer component: named after the service, like its generated base."""
    return iface.name + 'Consumer'


def provider_registration(iface, indent, workers=()):
    pad = ' ' * indent
    cls = provider_name(iface)
    return [pad + 'BEGIN_REGISTER_THREAD("ProviderThread")',
            pad + '    BEGIN_REGISTER_COMPONENT("{}", {})'.format(cls, cls),
            pad + '        REGISTER_IMPLEMENT_SERVICE({}::ServiceName, {}::InterfaceVersion)'
            .format(iface.name, iface.name)] + \
        worker_registration(workers, pad + '        ') + \
           [pad + '    END_REGISTER_COMPONENT("{}")'.format(cls),
            pad + 'END_REGISTER_THREAD("ProviderThread")']


def class_includes(iface, machine=None):
    """The framework headers the types of these documents need."""
    wanted = set()
    hosted = [inner for inner, _, _ in machine.all_imports()] if machine else []
    for document in [iface, machine] + hosted:
        if document is None:
            continue
        groups = [document.attributes]
        for holder in (document.requests, document.responses, document.broadcasts,
                       document.actions, document.triggers):
            for _, params in holder:
                groups.append(params)
        for group in groups:
            for _, type_name in group:
                header = CLASS_HEADERS.get(CLASSES.get(type_name))
                if header:
                    wanted.add(header)
    return ['#include "{}"'.format(h) for h in sorted(wanted)]


INIT_LINE = re.compile(r'^ {8}[:,] ')
CALLED = re.compile(r'^(.*?)\b([A-Za-z_]\w*)\s*\((.*)$')


def split_class(cls, lines):
    """An inline class, as a declaration and its out-of-line definitions.

    Every member function whose body opens on its own line moves to the source,
    qualified with the class name; an inline one stays in the header.
    """
    header, source = [], []
    index = 0
    while index < len(lines):
        line = lines[index]
        opens = index + 1
        while opens < len(lines) and INIT_LINE.match(lines[opens]):
            opens += 1
        text = line.strip()
        is_function = (line.startswith('    ') and not line.startswith('     ')
                       and '(' in text and not text.endswith(';')
                       and not text.startswith('//') and not text.startswith('inline ')
                       and opens < len(lines)
                       and lines[opens].rstrip() in ('    {', '    { }'))
        if not is_function:
            if text in ('protected:', 'private:') and header and header[-1].strip():
                header.append('')
            header.append(line)
            index += 1
            continue
        header.append('    {};'.format(text))
        if text.endswith(' final'):
            text = text[:-len(' final')]
        called = CALLED.match(text)
        source.append('{}{}::{}({}'.format(called.group(1), cls, called.group(2),
                                             called.group(3)))
        source += [init[4:] for init in lines[index + 1:opens]]
        if lines[opens].rstrip() == '    { }':
            source += ['{', '}', '']
            index = opens + 1
        else:
            source.append('{')
            index = opens + 1
            while lines[index].rstrip() != '    }':
                body = lines[index]
                source.append(body[4:] if body.startswith('    ') else body)
                index += 1
            source += ['}', '']
            index += 1
        if index < len(lines) and not lines[index].strip():
            index += 1
    return header, source


def parameter_list(head):
    """A one-line definition head as (up to its "(", its parameters, from its ")"),
    or None when it takes none."""
    start, end = head.find('('), head.rfind(')')
    inner = head[start + 1:end] if 0 <= start < end else ''
    if inner.strip() in ('', 'void'):
        return None
    parts, depth, begin = [], 0, 0
    for index, char in enumerate(inner):
        if char in '<(':
            depth += 1
        elif char in '>)':
            depth -= 1
        elif char == ',' and depth == 0:
            parts.append(inner[begin:index])
            begin = index + 1
    parts.append(inner[begin:])
    return head[:start + 1], parts, head[end:]


def unused_allowed(definitions):
    """The definitions, with each parameter of one whose body holds a marker or a slot
    written filled, and that no generated line other than a placeholder reads, written
    [[maybe_unused]]."""
    lines = list(definitions)
    for index, line in enumerate(lines[:-1]):
        if not line or line[0].isspace() or lines[index + 1] != '{':
            continue
        end = index + 2
        while end < len(lines) and lines[end] != '}':
            end += 1
        body = lines[index + 2:end]
        found = parameter_list(line)
        slots = [text for text in body if MARKER.search(text) or FILLED.match(text) or
                 text.strip() == FILLED_LINE or text.strip().startswith('// end(you) ')]
        if found is None or not slots:
            continue
        code = re.sub(r'"(?:\\.|[^"\\])*"', '""',
                      '\n'.join(text for text in body if text not in slots and
                                not text.rstrip().endswith(PLACEHOLDER_TAG.strip())))
        before, parts, after = found
        marked = []
        for part in parts:
            name = re.findall(r'\w+', part)[-1]
            read = re.search(r'\b{}\b'.format(re.escape(name)), code)
            marked.append(part if read else
                          part[:len(part) - len(part.lstrip())] + UNUSED + part.lstrip())
        lines[index] = before + ','.join(marked) + after
    return lines


def component_files(cls, brief, includes, class_lines, state_slot, prelude=(),
                    state_hint='the members and helpers your rules need, defined here, '
                               'or one // line saying none is needed'):
    """The .hpp and the .cpp of one component, named after its class."""
    declaration, definitions = split_class(cls, class_lines)
    private = declaration.index('private:')
    declaration[private + 1:private + 1] = [
        '    //! The log scope of GLOBAL_INFO, GLOBAL_WARN and GLOBAL_ERR in this class.',
        '    static areg::ScopeMessage & _global_scope();',
        '',
        marker(state_slot, 'private: ' + state_hint, 4)]
    guard = cls.upper() + '_HPP'
    header = ['/**',
              ' * \\file    {}.hpp'.format(cls),
              ' * \\brief   {}'.format(brief),
              ' **/',
              '#ifndef {}'.format(guard),
              '#define {}'.format(guard),
              '',
              '#include "areg/base/areg_global.h"',
              '#include "areg/component/Component.hpp"',
              '#include "areg/component/ComponentThread.hpp"',
              '#include "areg/logging/areg_log.h"']
    header += includes + ['']
    header += list(prelude)
    header += declaration + ['', '#endif // {}'.format(guard), '']
    source = ['/**',
              ' * \\file    {}.cpp'.format(cls),
              ' * \\brief   {}'.format(brief),
              ' **/',
              '#include "{}.hpp"'.format(cls),
              '',
              '#include "areg/appbase/Application.hpp"',
              '#include "areg/logging/areg_log.h"',
              '',
              '// GLOBAL_INFO, GLOBAL_WARN and GLOBAL_ERR anywhere in this file log in this scope.',
              'GLOBAL_LOG_SCOPE({}, log);'.format(cls),
              '',
              '#if AREG_LOGGING',
              'areg::ScopeMessage & {}::_global_scope()'.format(cls),
              '{',
              '    return ::_global_scope();',
              '}',
              '#endif  // AREG_LOGGING',
              '']
    source += unused_allowed(definitions)
    return [(cls + '.hpp', '\n'.join(header)), (cls + '.cpp', '\n'.join(source))]


# A component is written as two classes. <Class>Generated, under services/ of the
# sources, holds every generated line and is written again on each generation; <Class>,
# in the program's folder, derives from it and holds one function per body.
GENERATED = 'Generated'
GENERATED_DIR = 'services'
# Prefixed to a section's name to name the function that holds its body.
HOOK = 'body_'
# Prefixed to the function that gives a step's "raw:" value, defined in the author's class.
RAW_FUNCTION = 'raw_'
SCOPE_LINE = '    static areg::ScopeMessage & _global_scope();'
SCOPE_DOC = '    //! The log scope of GLOBAL_INFO, GLOBAL_WARN and GLOBAL_ERR in this class.'
FILLED_END = re.compile(r'^\s*//\s*end\(you\)\s+([A-Za-z_]\w*)\s*$')
FRIEND_LINE = re.compile(r'^\s*friend\s+class\s+(\w+)\s*;\s*$')
SOURCE_INIT = re.compile(r'^ {4}[:,] ')
KEPT_LOCAL = re.compile(r'^\s*\[\[maybe_unused\]\]\s+(?:const\s+)?(.+?)\s+([A-Za-z_]\w*)\s*(?:\{|=)')


def generated_name(cls):
    """The class that holds the generated code of cls."""
    return cls + GENERATED


def as_base(line):
    """line with each cast of self() to a base class cast from *this."""
    return re.sub(r'(static_cast<[\w:<>, ]+ &>)\(self\(\)\)', r'\1(*this)', line)


def renamed_code(line, cls, to):
    """line with every cls outside a string literal spelt to."""
    parts = re.split(r'("(?:\\.|[^"\\])*")', line)
    return ''.join(part if index % 2 else re.sub(r'\b{}\b'.format(cls), to, part)
                   for index, part in enumerate(parts))


def marker_blocks(lines):
    """The marker blocks of lines: [(first, last, slot)], each a marker with the
    placeholders under it, or a slot written filled."""
    blocks, index = [], 0
    while index < len(lines):
        found = MARKER.search(lines[index])
        if found:
            last = index
            while last + 1 < len(lines) and lines[last + 1].rstrip().endswith(
                    PLACEHOLDER_TAG.strip()):
                last += 1
            blocks.append((index, last, found.group(1)))
            index = last + 1
            continue
        found = FILLED.match(lines[index])
        if found:
            last = index
            while last + 1 < len(lines) and not FILLED_END.match(lines[last]):
                last += 1
            blocks.append((index, last, found.group(1)))
            index = last + 1
            continue
        index += 1
    return blocks


def parameters_of(head):
    """The parameters of a definition head, as [(type, name)]."""
    found = parameter_list(head)
    if found is None:
        return []
    params = []
    for part in found[1]:
        text = re.sub(r'/\*.*?\*/', '', part.replace(UNUSED.strip(), '')).strip()
        words = re.findall(r'[\w:]+', text)
        if text.endswith(('&', '*')) or len(words) < 2 or words[-1] in ('const',):
            continue
        name = re.findall(r'\w+', text)[-1]
        params.append((text[:text.rfind(name)].strip(), name))
    return params


def kept_locals(body, at):
    """The locals a body at line at may read: those the generator declared
    [[maybe_unused]] in a block that encloses it, as [(type, name)]."""
    frames = [[]]
    for line in body[:at]:
        found = KEPT_LOCAL.match(line)
        if found:
            frames[-1].append((found.group(1).strip(), found.group(2)))
        for char in re.sub(r'"(?:\\.|[^"\\])*"', '""', line):
            if char == '{':
                frames.append([])
            elif char == '}' and len(frames) > 1:
                frames.pop()
    return [local for frame in frames for local in frame]


def parsed_definitions(lines):
    """The out-of-line definitions of a generated source, as (head lines, body lines),
    and the lines before the first one."""
    preamble, definitions, index = [], [], 0
    while index < len(lines):
        line = lines[index]
        opens = index + 1
        while opens < len(lines) and SOURCE_INIT.match(lines[opens]):
            opens += 1
        if (line and not line[0].isspace() and line[0] not in '#/{}' and '(' in line
                and opens < len(lines) and lines[opens] == '{'
                and '::_global_scope()' not in line):
            end = opens + 1
            while lines[end] != '}':
                end += 1
            definitions.append((lines[index:opens], lines[opens + 1:end]))
            index = end + 1
            while index < len(lines) and not lines[index].strip():
                index += 1
            continue
        if not definitions:
            preamble.append(line)
        index += 1
    return preamble, definitions


def signature_key(text):
    """A declaration or a definition head reduced to its name and parameter types."""
    text = text.replace(UNUSED.strip(), '')
    name = re.search(r'(~?\w+)\s*\(', text)
    params = parameter_list(text.strip().rstrip(';'))
    types = [re.sub(r'\s+', ' ', part.strip()[:part.strip().rfind(re.findall(r'\w+', part)[-1])])
             .strip() for part in (params[1] if params else [])]
    return (name.group(1) if name else text, tuple(types))


def split_component(folder, cls, header, source, root='src'):
    """The two classes of one generated component.

    folder is the component's folder under root, '' or ending in '/'. Returns the
    files, as [(path under root, text)], and the signature of the function that holds
    each body, by section name.
    """
    gen = generated_name(cls)
    gen_path = '{}/{}'.format(GENERATED_DIR, folder)
    include_gen = '#include "{}/{}{}.hpp"'.format(root, gen_path, gen)
    include_own = '#include "{}/{}{}.hpp"'.format(root, folder, cls)
    hlines = header.split('\n')
    start = next(i for i, line in enumerate(hlines) if re.match(r'class {}\b'.format(cls), line))
    opens = next(i for i in range(start, len(hlines)) if hlines[i] == '{')
    close = next(i for i in range(opens, len(hlines)) if hlines[i] == '};')
    head_blocks = marker_blocks(hlines[:start])
    body_blocks = marker_blocks(hlines[opens + 1:close])
    own_lines = [line for first, last, _ in head_blocks for line in hlines[first:last + 1]]
    state = [hlines[opens + 1 + i] for first, last, _ in body_blocks
             for i in range(first, last + 1)]
    dropped_head = set(i for first, last, _ in head_blocks for i in range(first, last + 1))
    dropped_body = set(opens + 1 + i for first, last, _ in body_blocks
                       for i in range(first, last + 1))

    preamble, definitions = parsed_definitions(source.split('\n'))
    inline_ctor = next((line for line in hlines[opens + 1:close]
                        if re.match(r'^ {{4}}(?:explicit\s+)?{}\('.format(cls), line)
                        and not line.rstrip().endswith((';', '= delete;'))), None)
    own_defs, gen_defs, hooks, signatures = [], [], [], {}
    moved = {}
    ctor_params, ctor_blocks = None, []
    for head, body in definitions:
        first = head[0]
        is_ctor = re.match(r'{0}::{0}\('.format(cls), first) is not None
        blocks = marker_blocks(body)
        if is_ctor:
            ctor_params = parameters_of(first)
            if blocks:
                last_block = blocks[-1][1]
                tail = [line for line in body[last_block + 1:] if line.strip()]
                between = [line for line in body[blocks[0][0]:last_block + 1]
                           if line.strip() and not any(b[0] <= body.index(line) <= b[1]
                                                       for b in blocks)]
                if tail or between:
                    fail('{}: the constructor runs generated code after a body'.format(cls))
                pad = body[blocks[0][0]][:len(body[blocks[0][0]]) -
                                         len(body[blocks[0][0]].lstrip())]
                ctor_blocks = ['    ' + line[len(pad):] if line.startswith(pad) else line
                               for line in body[blocks[0][0]:]]
                body = body[:blocks[0][0]]
                while body and not body[-1].strip():
                    body.pop()
            gen_defs.append((head, body))
            continue
        if re.search(r'\b{}::{}\w*\('.format(cls, RAW_FUNCTION), first):
            own_defs.append((head, body))
            moved[signature_key(first)] = first
            continue
        if not blocks:
            gen_defs.append((head, body))
            continue
        covered = set(i for b_first, b_last, _ in blocks for i in range(b_first, b_last + 1))
        if all(i in covered or not line.strip() for i, line in enumerate(body)):
            own_defs.append((head, body))
            moved[signature_key(first)] = first
            continue
        params = parameters_of(first)
        rebuilt, at = [], 0
        for b_first, b_last, slot in blocks:
            rebuilt += body[at:b_first]
            pad = body[b_first][:len(body[b_first]) - len(body[b_first].lstrip())]
            taken = params + kept_locals(body, b_first)
            name = HOOK + slot
            rebuilt.append('{}{}({});'.format(pad, name, ', '.join(n for _, n in taken)))
            declared = ', '.join('{} {}'.format(t, n) for t, n in taken)
            hooks.append((name, declared, [line[len(pad):] if line.startswith(pad) else
                                           line.lstrip() for line in body[b_first:b_last + 1]]))
            signatures[slot] = 'void {}::{}({})'.format(cls, name, declared)
            at = b_last + 1
        rebuilt += body[at:]
        gen_defs.append((head, rebuilt))

    # The generated class: every generated line, private made protected, the bodies
    # declared pure virtual.
    friends = []
    gen_header = ['/**',
                  ' * \\file    {}.hpp'.format(gen),
                  ' * \\brief   The generated code of {}, which derives from this class. '
                  'Written again on'.format(cls),
                  ' *          each generation: never edited.',
                  ' **/']
    body_lines = hlines[:start]
    index = next(i for i, line in enumerate(body_lines) if line.startswith('#ifndef'))
    gen_header += ['#ifndef {}_HPP'.format(gen.upper()), '#define {}_HPP'.format(gen.upper())]
    for i, line in enumerate(body_lines[index + 2:], index + 2):
        if i in dropped_head:
            continue
        gen_header.append(re.sub(r'^#include "(\w+\.hpp)"$',
                                 '#include "{}/{}\\1"'.format(root, folder), line))
    gen_header.append('class {};'.format(cls))
    gen_header.append('')
    for i in range(start, opens + 1):
        line = hlines[i].replace('class {} final'.format(cls), 'class {}'.format(gen), 1)
        gen_header.append(re.sub(r'\bprivate(\s+)', r'protected\1', line))
    kept_decl = []
    pending_doc = []
    for i in range(opens + 1, close):
        line = hlines[i]
        if i in dropped_body:
            continue
        if line.strip().startswith('//!'):
            pending_doc.append(line)
            continue
        friend = FRIEND_LINE.match(line)
        if friend:
            friends.append(line)
            kept_decl += pending_doc + [line, line.replace(friend.group(1),
                                                            generated_name(friend.group(1)))]
            pending_doc = []
            continue
        key = signature_key(line) if line.rstrip().endswith(';') and '(' in line else None
        if key in moved:
            if not line.rstrip().endswith(' final;') and ' override' not in line:
                kept_decl += pending_doc + ['    virtual {} = 0;'.format(
                    line.strip().rstrip(';'))]
            moved[key] = (line, pending_doc)
            pending_doc = []
            continue
        if line.strip() == 'inline {} & self()'.format(cls):
            kept_decl += pending_doc + ['    {} & self();'.format(cls)]
            pending_doc = []
            continue
        if line.strip() == '{   return (*this); }' and kept_decl and \
                kept_decl[-1].strip() == '{} & self();'.format(cls):
            continue
        line = line if line == SCOPE_LINE else renamed_code(line, cls, gen)
        line = as_base(line)
        kept_decl += pending_doc + [line.replace('private:', 'protected:')]
        pending_doc = []
    kept_decl += pending_doc
    while kept_decl and not kept_decl[-1].strip():
        kept_decl.pop()
    if hooks:
        kept_decl += ['', 'protected:',
                      '    //! The functions of {} that hold the bodies.'.format(cls)]
        kept_decl += ['    virtual void {}({}) = 0;'.format(name, declared)
                      for name, declared, _ in hooks]
    gen_header += kept_decl + ['};', '', '#endif // {}_HPP'.format(gen.upper()), '']

    gen_source = ['/**',
                  ' * \\file    {}.cpp'.format(gen),
                  ' * \\brief   The generated code of {}. Written again on each generation: '
                  'never edited.'.format(cls),
                  ' **/',
                  include_gen,
                  include_own]
    for line in preamble:
        if line.startswith('/**') or line.startswith(' *') or line.startswith(' **/') or \
                line == '#include "{}.hpp"'.format(cls):
            continue
        line = re.sub(r'^#include "(\w+\.hpp)"$', '#include "{}/{}\\1"'.format(root, folder),
                      line)
        gen_source.append(line if line.startswith('//') else renamed_code(line, cls, gen))
    while gen_source and not gen_source[-1].strip():
        gen_source.pop()
    gen_source.append('')
    if any(line.strip() == '{} & self();'.format(cls) for line in kept_decl):
        gen_source += ['{} & {}::self()'.format(cls, gen), '{',
                       '    return static_cast<{} &>(*this);'.format(cls), '}', '']
    for head, body in gen_defs:
        head = [as_base(renamed_code(line, cls, gen)) for line in head]
        gen_source += head + ['{'] + [as_base(renamed_code(line, cls, gen)) for line in body] + \
            ['}', '']

    # The class of the author: the constructor, the functions that hold a body, the state.
    if ctor_params is None and inline_ctor is not None:
        ctor_params = parameters_of(inline_ctor.strip())
    ctor = '{}({})'.format(cls, ', '.join('{} {}'.format(t, n) for t, n in ctor_params or []))
    doc_end = next(i for i, line in enumerate(hlines) if line.startswith(' **/'))
    own_header = hlines[:doc_end + 1] + [
        '#ifndef {}_HPP'.format(cls.upper()), '#define {}_HPP'.format(cls.upper()), '',
        include_gen] + own_lines + ['',
        'class {} final : public {}'.format(cls, gen), '{']
    own_header += friends
    own_header += ['public:', '    {};'.format(ctor)]
    access = []
    for key, value in moved.items():
        if isinstance(value, tuple):
            line, doc = value
            if not line.rstrip().endswith(' final;') and ' override' not in line:
                line = line.rstrip().rstrip(';') + ' final;'
            access += doc + [line]
    if access:
        own_header += ['', 'protected:'] + access
    own_header += ['', 'private:']
    own_header += ['    void {}({}) final;'.format(name, declared) for name, declared, _ in hooks]
    if hooks:
        own_header.append('')
    own_header += [SCOPE_DOC, SCOPE_LINE, ''] + state + [
        '',
        '    {}() = delete;'.format(cls),
        '    AREG_NOCOPY_NOMOVE({});'.format(cls),
        '};', '', '#endif // {}_HPP'.format(cls.upper()), '']

    own_source = list(preamble)
    while own_source and not own_source[-1].strip():
        own_source.pop()
    own_source.append('')
    own_source += ['{}::{}'.format(cls, ctor),
                   '    : {}({})'.format(gen, ', '.join(n for _, n in ctor_params or [])),
                   '{'] + ctor_blocks + ['}', '']
    for head, body in own_defs:
        own_source += head + ['{'] + body + ['}', '']
    for name, declared, body in hooks:
        params = ', '.join(UNUSED + part for part in declared.split(', ')) if declared else ''
        own_source += ['void {}::{}({})'.format(cls, name, params), '{']
        own_source += ['    ' + line if line.strip() else line for line in body] + ['}', '']
    return ([(gen_path + gen + '.hpp', '\n'.join(gen_header)),
             (gen_path + gen + '.cpp', '\n'.join(gen_source)),
             (folder + cls + '.hpp', '\n'.join(own_header)),
             (folder + cls + '.cpp', '\n'.join(own_source))], signatures)


# The function that holds each body, by (source of its component, section name), for
# the worksheet's "in:" lines.
HOOK_SIGNATURES = {}


def write_split(out, produced, manifest, force):
    """Writes produced, each component as its two classes, after removing what the last
    generation wrote and this one does not. Returns the source each component source
    compiles with, by component source."""
    root = os.path.relpath(out).replace('\\', '/')
    files, companions, signatures = split_produced(produced, root)
    HOOK_SIGNATURES.clear()
    HOOK_SIGNATURES.update(signatures)
    drop_earlier(out, files, manifest)
    generated = [name for name, _ in files if name.startswith(GENERATED_DIR + '/')]
    for name, text in files:
        write(os.path.join(out, name), text, force or name in generated,
              quiet=name in generated)
    if generated:
        print('wrote  {} generated class(es) under {}/{}/: written again on each generation, '
              'never edited'.format(len(generated) // 2, root, GENERATED_DIR))
    return companions


def with_companions(sources, companions):
    """sources, {main file: [sources]}, with each component source's generated one."""
    return dict((main, listed + [companions[name] for name in listed if name in companions])
                for main, listed in sources.items())


def split_produced(produced, root='src'):
    """The files to write for produced: each component as its two classes, every
    other file as it is. Returns the files, the generated source each component
    source compiles with, and the signature of each body's function by section."""
    texts = dict(produced)
    files, companions, signatures = [], {}, {}
    for name, text in produced:
        stem, ext = os.path.splitext(name)
        pair = texts.get(stem + '.cpp') if ext == '.hpp' else None
        if ext == '.cpp' and texts.get(stem + '.hpp', '').count(SCOPE_LINE) == 1 \
                and ('class ' + os.path.basename(stem)) in texts[stem + '.hpp']:
            continue
        if pair is None or text.count(SCOPE_LINE) != 1 or \
                ('class ' + os.path.basename(stem)) not in text:
            files.append((name, text))
            continue
        folder = name[:len(name) - len(os.path.basename(name))]
        split, found = split_component(folder, os.path.basename(stem), text, pair, root)
        files += split
        companions[stem + '.cpp'] = split[1][0]
        for slot, signature in found.items():
            signatures[(stem + '.cpp', slot)] = signature
    return files, companions, signatures


# A component ends the application through this; main() defines it, next to the
# storage it writes.
QUIT_DECLARATION = ['//! Ends the application with this exit code, in storage that outlives',
                    '//! the components. Defined next to main().',
                    'void quit_with(int code);',
                    '',
                    '//! True once quit_with() has run. Defined next to main().',
                    'bool is_quitting();',
                    '']

# The hold switch of a stepped consumer, declared beside quit_with() and defined next
# to main(), which sets it from the command line.
HOLD_DECLARATION = ['//! True when main() was given "{}". Defined next to main().'.format(HOLD_FLAG),
                    'bool hold_requested();',
                    '',
                    '//! True when main() was given this argument, from the start of every',
                    '//! component. Defined next to main().',
                    'bool has_argument(const char * flag);',
                    '']

# has_argument() alone, for the other components of the program that defines it.
ARGUMENT_DECLARATION = HOLD_DECLARATION[3:]

MAIN_INCLUDES = ['#include "areg/base/areg_global.h"',
                 '#include "areg/appbase/Application.hpp"',
                 '#include "areg/base/String.hpp"',
                 '#include "areg/component/ComponentLoader.hpp"',
                 '#include "areg/logging/areg_log.h"',
                 '',
                 '#include <atomic>']


# The task of a multiprocess application asks for its programs in separate
# folders, each with its own main(). One process keeps a flat folder: there is
# nothing to separate it from.
PROVIDER_DIR = {'ipc': 'provider/', 'local': ''}
CONSUMER_DIR = {'ipc': 'consumer/', 'local': ''}


# The hint of a header design.json "sources" names, which holds no generated class.
OWN_HEADER = 'the header\'s #include lines and declarations ('


def own_sources(specs, folders, include_root):
    """The files design.json "sources" names, as [(path under src/, text)], each one
    marker that holds its code. folders are the directories a program compiles;
    include_root is the include path of the generated headers."""
    import gen_docs
    entries = []
    for path in specs or []:
        spec, _skipped = gen_docs.load_spec(path)
        entries += [entry for entry in spec.get('sources') or [] if isinstance(entry, dict)]
    produced = []
    names = set(entry.get('file', '') for entry in entries)
    for entry in entries:
        name = entry.get('file', '')
        folder = name.rsplit('/', 1)[0] + '/' if '/' in name else ''
        if folder not in folders:
            fail('"sources" names "{}", and no program compiles src/{}. A file goes in one '
                 'of: {}'.format(name, folder or '(the top)', ', '.join(
                     'src/' + each for each in sorted(folders)) or 'src/'))
        stem, ext = os.path.splitext(os.path.basename(name))
        marker = '{}_{}'.format(stem, ext[1:])
        what = (entry.get('description') or 'a file of your own').strip().rstrip('.')
        if ext == '.cpp':
            own = os.path.splitext(name)[0] + '.hpp'
            own = own if own in names else ''
            text = ('#include "areg/logging/areg_log.h"\n{include}\n{quit}\n'
                    'GLOBAL_LOG_SCOPE({stem}, log);\n\n'
                    '// TODO(you) {marker}: the whole source ({what}) below its log scope{has}; '
                    'it logs with GLOBAL_INFO(...) and declares no scope of its own; '
                    'quit_with(code), declared above, ends this program\n').format(
                        stem=stem, marker=marker, what=what,
                        quit='\n'.join(QUIT_DECLARATION),
                        include='#include "src/{}"\n'.format(own) if own else '',
                        has=' and its own header' if own else '')
        else:
            guard = '{}_{}'.format(stem.upper(), ext[1:].upper())
            text = ('#ifndef {guard}\n#define {guard}\n\n'
                    '// TODO(you) {marker}: ' + OWN_HEADER + '{what}) inside the include '
                    'guard, which is already written; included as "src/{name}"; a header '
                    'generated from a document <Name> is "{root}/<Name>.hpp"\n\n#endif // {guard}\n').format(
                        guard=guard, marker=marker, what=what, name=name, root=include_root)
        produced.append((name, text))
    return produced


# What the scaffold's CMakeLists.txt names, and what it becomes once the
# application is written into its folders.
SCAFFOLD_MAINS = {'provider.cpp': 'provider/main.cpp',
                  'consumer.cpp': 'consumer/main.cpp'}


def app_files(iface, mode, include_root, machine=None, steps=(), driver=None, timers=(),
              workers=(), consumers=None, consumer_timers=()):
    """The whole application: one .hpp and .cpp per component, and the model with main().

    Returns a list of (file name, text). The result compiles and runs as written;
    every place a rule belongs is marked TODO(you).
    """
    provider_cls = provider_name(iface)
    consumer_cls = consumer_name(iface)
    provider_base = ['#include "{}/{}ProviderBase.hpp"'.format(include_root, iface.name)]
    if machine:
        provider_base += ['#include "{}/{}ActionHandler.hpp"'.format(include_root, machine.name),
                          '#include "{}/{}FSM.hpp"'.format(include_root, machine.name)]
        provider_base += ['#include "{}/{}ActionHandler.hpp"'.format(
            os.path.dirname(document).replace('\\', '/'), inner.name)
            for inner, document, _ in machine.all_imports()]
    consumer_base = ['#include "{}/{}ConsumerBase.hpp"'.format(include_root, iface.name)]

    provider_lines = provider_class(iface, provider_cls, machine, timers, workers,
                                    consumers if mode == 'ipc' else None)
    provider_base += ['#include "{}.hpp"'.format(worker['name']) for worker in workers]
    hold = peer_hold(steps, consumer_cls) if mode == 'ipc' else None
    consumer_lines = consumer_class(iface, consumer_cls, steps, driver, hold, consumer_timers,
                                    mode == 'ipc')
    produced = [(PROVIDER_DIR[mode] + name, text) for name, text in component_files(
        provider_cls, 'Provider of the {} service.'.format(iface.name),
        class_includes(iface, machine) + timer_includes(provider_lines)
        + consumer_includes(provider_lines) + [''] + provider_base
        + [marker('includes', INCLUDES_HINT, 0)],
        provider_lines, 'provider_state', QUIT_DECLARATION)]
    for worker in workers:
        produced += [(PROVIDER_DIR[mode] + name, text)
                     for name, text in worker_files(iface, worker, include_root)]
    produced += [(CONSUMER_DIR[mode] + name, text) for name, text in component_files(
        consumer_cls, 'Consumer of the {} service.'.format(iface.name),
        class_includes(iface) + timer_includes(consumer_lines) + [''] + consumer_base
        + [includes_marker('consumer_state', 'consumer')],
        consumer_lines, 'consumer_state',
        QUIT_DECLARATION + (HOLD_DECLARATION if hold else []),
        'the members and helpers your checks need, defined here, or one // line saying '
        'none is needed; the step the scenario is on is mStep already' if steps else
        'the members and helpers your rules need, defined here, or one // line saying '
        'none is needed, and the one saying what step the scenario is on'
        if steps_scenario(iface) else
        'the members and helpers your rules need, defined here, or one // line saying '
        'none is needed')]

    def head(file_name, brief):
        return ['/**',
                ' * \\file    {}'.format(file_name),
                ' * \\brief   {} The model and main(); the components are in their own files.'
                .format(brief),
                ' **/'] + MAIN_INCLUDES + ['']

    if mode == 'local':
        lines = head('main.cpp', 'The {} service in two threads of one process.'
                     .format(iface.name))
        lines += ['#include "{}.hpp"'.format(provider_cls),
                  '#include "{}.hpp"'.format(consumer_cls), '']
        lines += EXIT_CODE + main_top()
        lines += ['constexpr char const _modelName[]{{ "{}Model" }};'.format(iface.name),
                  '',
                  'BEGIN_MODEL(_modelName)',
                  '']
        lines += provider_registration(iface, 4, workers)
        lines += ['',
                  '    BEGIN_REGISTER_THREAD("ConsumerThread")',
                  '        BEGIN_REGISTER_COMPONENT("{}", {})'.format(consumer_cls, consumer_cls),
                  '            REGISTER_DEPENDENCY("{}")'.format(provider_cls),
                  '        END_REGISTER_COMPONENT("{}")'.format(consumer_cls),
                  '    END_REGISTER_THREAD("ConsumerThread")',
                  '',
                  'END_MODEL(_modelName)',
                  '']
        lines += main_run(EXIT_MAIN)
        return produced + [('main.cpp', '\n'.join(lines))]

    provider = head(PROVIDER_DIR[mode] + 'main.cpp',
                    'The process that provides the {} service.'.format(iface.name))
    provider += ['#include "{}.hpp"'.format(provider_cls), '']
    provider += EXIT_CODE + main_top('provider')
    provider += ['constexpr char const _modelName[]{ "ProviderModel" };',
                 '',
                 'BEGIN_MODEL(_modelName)']
    provider += provider_registration(iface, 4, workers)
    provider += ['END_MODEL(_modelName)', '']
    provider += main_run(EXIT_MAIN, 'provider')

    consumer = head(CONSUMER_DIR[mode] + 'main.cpp',
                    'The process that consumes the {} service.'.format(iface.name))
    consumer += (['#include <cstring>', ''] if hold else [])
    consumer += ['#include "{}.hpp"'.format(consumer_cls), '']
    consumer += EXIT_CODE + (HOLD_CODE if hold else []) + main_top('consumer')
    consumer += ['constexpr char const _modelName[]{ "ConsumerModel" };',
                 '',
                 '// A unique role name lets several consumer processes run at the same time.',
                 'const areg::String _consumer(areg::generate_name("{}"));'.format(consumer_cls),
                 '',
                 'BEGIN_MODEL(_modelName)',
                 '    BEGIN_REGISTER_THREAD("ConsumerThread")',
                 '        BEGIN_REGISTER_COMPONENT(_consumer, {})'.format(consumer_cls),
                 '            REGISTER_DEPENDENCY("{}")'.format(provider_cls),
                 '        END_REGISTER_COMPONENT(_consumer)',
                 '    END_REGISTER_THREAD("ConsumerThread")',
                 'END_MODEL(_modelName)',
                 '']
    consumer += main_run(HOLD_MAIN if hold else EXIT_MAIN, 'consumer', bool(hold))
    return produced + [(PROVIDER_DIR[mode] + 'main.cpp', '\n'.join(provider)),
                       (CONSUMER_DIR[mode] + 'main.cpp', '\n'.join(consumer))]


# A generated main() of the scaffold includes one of these and registers a model.
SCAFFOLD_BASE = re.compile(r'\w+(?:Provider|Consumer)Base\.hpp')


def drop_scaffold(out, produced, mode):
    """Remove the placeholder sources the application has replaced.

    A scaffold main() is removed only when the application wrote the file that
    takes its place and the placeholder names another service. A file of the
    caller's own is never touched.
    """
    written = set(name.replace('\\', '/') for name, _ in produced)
    classes = set(os.path.basename(name)[:-4] for name in written if name.endswith('.hpp'))
    dropped = []
    for old, new in SCAFFOLD_MAINS.items():
        if mode != 'ipc' or new not in written:
            continue
        path = os.path.join(out, old)
        if not os.path.isfile(path):
            continue
        with open(path, encoding='utf-8', errors='ignore') as handle:
            text = handle.read()
        # It is the scaffold's only if it holds a model of the generated shape and
        # names no component this call has just written. Anything else is the
        # caller's file and is left where it is.
        if 'BEGIN_MODEL' not in text or not SCAFFOLD_BASE.search(text):
            continue
        if any(name in text for name in classes):
            continue
        os.remove(path)
        dropped.append(os.path.join(out, old).replace('\\', '/'))
    for path in dropped:
        print('removed {} -- the placeholder the application replaced'.format(path))
    return dropped


def app_sources(produced, mode):
    """Which executable compiles which generated file, keyed by its main file."""
    components = [name for name, _ in produced
                  if name.endswith('.cpp') and not name.endswith('main.cpp')]
    if mode == 'local':
        return {'main.cpp': components}
    return {PROVIDER_DIR[mode] + 'main.cpp':
            [n for n in components if n.startswith(PROVIDER_DIR[mode])],
            CONSUMER_DIR[mode] + 'main.cpp':
            [n for n in components if n.endswith('Consumer.cpp')]}


EXECUTABLE = re.compile(r'^(\s*(?:addExecutable|macro_declare_executable)\(\s*)([^\s)]+)\s+([^\s)]+)([^)]*)(\).*)$')
DOCUMENT = re.compile(r'^\s*(addServiceInterface|addStateMachine|addDataType)\(\s*([^\s)]+)\s+([^\s)]+)\s*\)')
# A whole call on one line, so that it can be moved with its target.
DEPLOY = re.compile(r'^\s*aregDeploy(?:Config|Runtime)\(\s*([^\s)]+)[^()]*\)\s*(?:#.*)?$')


def executables(lines):
    """The targets src/CMakeLists.txt declares, in file order."""
    return [found.group(2) for found in map(EXECUTABLE.match, lines) if found]


def project_name(lines, suffixes=('provider', 'consumer')):
    """The project of src/CMakeLists.txt, or None: the <name> of its gen_<name> library,
    else read from a target named <name>_<suffix>, else its only target."""
    named = [found.group(2) for found in map(DOCUMENT.match, lines) if found]
    named += [found.group(3) for found in map(EXECUTABLE.match, lines) if found]
    stem = named[0][4:] if named and named[0].startswith('gen_') else None
    targets = executables(lines)
    if stem and (not targets
                 or any(t == stem or t.startswith(stem + '_') for t in targets)):
        return stem
    for target in targets:
        for suffix in suffixes:
            if target.endswith('_' + suffix):
                return target[:-len(suffix) - 1]
    return targets[0] if len(targets) == 1 else stem


def dead_executables(lines, project, base):
    """The targets of project whose main.cpp, relative to base, is no longer there."""
    dead = set()
    for found in map(EXECUTABLE.match, lines):
        if not found or not (found.group(2) == project
                             or found.group(2).startswith(project + '_')):
            continue
        mains = [s for s in found.group(4).split()
                 if (s == 'main.cpp' or s.endswith('/main.cpp')) and '$' not in s]
        if mains and not any(exact_file(os.path.join(base, s)) for s in mains):
            dead.add(found.group(2))
    return dead


def declare_executables(lines, wanted, replaced):
    """lines with the calls of wanted, {target: line}, where the first line of a wanted or
    replaced target stood. A replaced target that is not wanted loses its deploy lines,
    and a deploy line of a wanted target stays below it."""
    ours = set(wanted) | set(replaced)
    kept, early, at = [], [], None
    for line in lines:
        found = EXECUTABLE.match(line)
        if found and found.group(2) in ours:
            at = len(kept) if at is None else at
            continue
        deploy = DEPLOY.match(line)
        if deploy and deploy.group(1) in ours:
            if deploy.group(1) not in wanted:
                continue
            if at is None:
                early.append(line)
                continue
        kept.append(line)
    at = len(kept) if at is None else at
    kept[at:at] = list(wanted.values()) + early
    return kept


def exact_file(path):
    """True when a file of exactly this name, its case included, is there."""
    folder, name = os.path.split(path)
    return os.path.isdir(folder or '.') and name in os.listdir(folder or '.')


def drop_earlier(out, produced, manifest):
    """Removes the sources the last generation wrote and this one does not, then
    records in manifest what this one writes. manifest is a JSON list of paths under
    out; without one nothing is removed. Returns the paths removed."""
    if not manifest:
        return []
    names = [name.replace('\\', '/') for name, _ in produced]
    try:
        with open(manifest, encoding='utf-8') as handle:
            earlier = json.load(handle)
    except (OSError, ValueError):
        earlier = []
    top = os.path.normpath(out)
    dropped = []
    for name in earlier if isinstance(earlier, list) else []:
        if not isinstance(name, str) or name in names:
            continue
        path = os.path.normpath(os.path.join(out, name))
        if os.path.isabs(name) or not path.startswith(top + os.sep) or not exact_file(path):
            continue
        os.remove(path)
        dropped.append(path.replace('\\', '/'))
        folder = os.path.dirname(path)
        if folder != top and not os.listdir(folder):
            os.rmdir(folder)
    for path in dropped:
        print('removed {} -- the last generation wrote it, this design does not'
              .format(path))
    folder = os.path.dirname(manifest)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(manifest, 'w', encoding='utf-8') as handle:
        json.dump(names, handle)
    return dropped


def update_cmake(path, sources=None, documents=None, prune=None):
    """Name the generated sources and the documents in src/CMakeLists.txt.

    sources maps a main file to the files its executable also compiles; a source
    already listed stays while a file of that exact name is there, and one that is
    gone is removed: CMake refuses a missing source. documents is a list of
    (function, path relative to the project root) that must each have a line. With
    prune, a document line under
    that folder whose document is not in documents is removed.
    Returns the lines changed, or None when there is no such file.
    """
    if not os.path.isfile(path):
        return None
    with open(path, encoding='utf-8') as handle:
        lines = handle.read().splitlines()
    changed = []
    library = None
    for line in lines:
        found = DOCUMENT.match(line) or EXECUTABLE.match(line)
        if found:
            library = found.group(2) if DOCUMENT.match(line) else found.group(3)
            break
    wanted = [(fn, doc.replace('\\', '/')) for fn, doc in (documents or []) if doc]
    if prune is not None:
        folder = prune.replace('\\', '/').rstrip('/') + '/'
        keep = set(doc for _, doc in wanted)
        kept = []
        for line in lines:
            found = DOCUMENT.match(line)
            if found and found.group(3).startswith(folder) and found.group(3) not in keep:
                changed.append('removed ' + line.strip())
                continue
            kept.append(line)
        lines = kept
    present = set(found.group(3) for found in map(DOCUMENT.match, lines) if found)
    first_exe = next((i for i, line in enumerate(lines) if EXECUTABLE.match(line)), len(lines))
    insert_at = max([i + 1 for i, line in enumerate(lines) if DOCUMENT.match(line)] or [first_exe])
    for function, doc in wanted:
        if doc not in present and library:
            line = '{}({} {})'.format(function, library, doc)
            lines.insert(insert_at, line)
            insert_at += 1
            present.add(doc)
            changed.append('added ' + line)
    # The scaffold declares its executables against a flat provider.cpp and
    # consumer.cpp. The application is written into a folder per process, so the
    # name in the line is replaced before the extra sources are matched against it.
    for index, line in enumerate(lines):
        found = EXECUTABLE.match(line)
        if not found:
            continue
        listed = found.group(4).split()
        renamed = [SCAFFOLD_MAINS.get(name, name) if SCAFFOLD_MAINS.get(name) in
                   (sources or {}) else name for name in listed]
        if renamed != listed:
            lines[index] = '{}{} {} {}{}'.format(found.group(1), found.group(2),
                                                 found.group(3), ' '.join(renamed),
                                                 found.group(5))
            changed.append('{} now compiles {}'.format(found.group(2),
                                                       ' '.join(renamed)))
    for main_file, extra in (sources or {}).items():
        for index, line in enumerate(lines):
            found = EXECUTABLE.match(line)
            if not found or main_file not in found.group(4).split():
                continue
            listed = found.group(4).split()
            gone = [name for name in listed if name != main_file and name not in extra
                    and name.endswith('.cpp') and not exact_file(os.path.join(
                        os.path.dirname(path), name))]
            listed = [name for name in listed if name not in gone]
            missing = [name for name in extra if name not in listed]
            if missing or gone:
                lines[index] = '{}{} {} {}{}'.format(found.group(1), found.group(2),
                                                     found.group(3),
                                                     ' '.join(listed + missing),
                                                     found.group(5))
            if gone:
                changed.append('removed {} from {}: no such file'.format(' '.join(gone),
                                                                        found.group(2)))
            if missing:
                changed.append('listed {} in {}'.format(' '.join(missing), found.group(2)))
    project = project_name(lines) if sources and library else None
    base = os.path.dirname(path)
    dead = dead_executables(lines, project, base) if project else set()
    if dead:
        listed = set(name for found in map(EXECUTABLE.match, lines)
                     if found and found.group(2) not in dead
                     for name in found.group(4).split())
        declared = set(executables(lines)) - dead
        wanted = {}
        for main_file, extra in sources.items():
            folder = main_file.rpartition('/')[0]
            target = project + ('_' + folder if folder else '')
            if main_file not in listed and target not in declared \
                    and exact_file(os.path.join(base, main_file)):
                wanted[target] = 'addExecutable({} {} {})'.format(
                    target, library, ' '.join([main_file] + extra))
        lines = declare_executables(lines, wanted, dead)
        changed += ['removed {}: its main.cpp is gone'.format(t) for t in sorted(dead)]
        changed += ['added ' + line for line in wanted.values()]
    if changed:
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write('\n'.join(lines) + '\n')
    return changed


# What a process is expected to write, until the rule that writes it is written.
# It is a regular expression that matches nothing, so a scenario left unfilled fails
# and says which line is missing rather than passing on no evidence at all.
SCENARIO_TODO = ('TODO(you) {}: one regular expression per line, each a line this '
                 'process writes that proves a requirement')

# The scenario that proves the generated reconnect deadline: the provider is killed
# while it serves the consumer, and the consumer exits 1. Its one hole is the line
# that marks "while it serves", which only the author of the bodies knows.
PEER_LOST_SCENARIO = 'peer-lost'
# When the generated run is replaced.
PEER_LOST_OTHER = ('Send its section changed\n  only if the task names another program '
                   'or moment to lose.')
# The scenario that kills the consumers of a provider whose deadline ends it, and what it says.
CONSUMER_LOST_SCENARIO = 'consumer-lost'
CONSUMER_LOST_NOTE = ('  A "{}" scenario was added: it kills {} while {} serves it,\n'
                      '  and {} has to exit 1 within the reconnect_seconds of its "consumers" block;\n'
                      '  it needs nothing from you.')
# Printed when scenarios.json is the user's and generated runs it lacked were added to it.
KEPT_ADDED_NOTE = ('  added  {} to scenarios.json: the design asks for these runs and they need\n'
                   '  nothing from you; every scenario already there is unchanged.')


def consumer_lost_scenario(name, provider, consumers, provider_cls, timeout, reconnect,
                           router=True, others=(), hold=None):
    """The run that kills every consumer process once the provider logged its first one, or
    at hold, the step a consumer started with --hold waits on in the middle of its work.

    provider, consumers and others are process entries of the scenario; the others run
    untouched, the provider leads and has to exit 1 within reconnect seconds of the loss.
    """
    trigger = '^step {}$'.format(re.escape(hold['name'])) if hold else \
        '^{}$'.format(CONSUMER_JOINED.format(provider_cls))
    stops = [{'proc': proc_label(spec), 'after': trigger, 'signal': 'kill'} for spec in consumers]
    return {'name': name, 'timeout': timeout + reconnect, 'router': router,
            'stop': stops[0] if len(stops) == 1 else stops,
            'procs': [dict(spec) for spec in list(others) + list(consumers)] +
                     [dict(provider, **{'lead': True, 'exit': 1})]}


# The scenario that starts the driving consumer first, and its head start in seconds.
START_ORDER_SCENARIO = 'start-order'

# Printed when a stepped consumer gets no generated peer-lost scenario.
NO_PEER_LOST_NOTE = ('  No "{}" scenario was added: the driver\'s reconnect_seconds is 0, so '
                     'the generated consumer stays up and reconnects to a lost provider. A '
                     'task that has the program end on the loss sets that number, and the '
                     'scenario is generated.')
START_ORDER_DELAY = 3
START_ORDER_NOTE = ('  A "{}" scenario was added: {} starts {} s before the rest and has '
                    'to exit 0;\n  its steps are the proof, and it needs nothing from you.')

# A wait at least this long holds the lead still long enough for the runner, which
# polls every 50 ms, to kill the provider before the step after it begins.
HOLD_MS_MIN = 250


def held_step(steps):
    """The wait step a peer loss can be timed against, or None.

    It has a step after it, so the provider is still needed when it is killed, and a
    later one is preferred over the first, so the provider has already served.
    """
    held = [step for step in steps[:-1] if step['wait'] >= HOLD_MS_MIN]
    later = [step for step in held if step is not steps[0]]
    return (later or held or [None])[0]


def peer_hold(steps, cls=None):
    """The hold step the generated consumer carries, or None when it has no place.

    It stays after the step it follows in the class cls the project has, when that step
    is one of the places below.
    The earliest place is after the last step that sends before the first step awaiting
    a broadcast, the last step not counted, else the first step that awaits an answer,
    else the first that sends or awaits anything, and only when a step comes after that
    one. From there it follows a step that sends or awaits: one the next step sends after,
    so no check is late by the hold, else any; the nearest the middle of the steps, the
    earlier of two. A silent lead step of HOLD_LEAD_MS comes before it. Their names are
    ones no declared step has.
    """
    steps = list(steps)
    finished = [index for index, step in enumerate(steps[:-1])
                if step['awaits'] and step['awaits'][0] == 'broadcast'
                and not step.get('role')]
    started = [index for index in range(finished[0]) if steps[index]['send']
               and not steps[index].get('role')] if finished else []
    answered = [index for index, step in enumerate(steps)
                if step['awaits'] and step['awaits'][0] == 'response'
                and not step.get('role')]
    acting = [index for index, step in enumerate(steps) if step['awaits'] or step['send']]
    earliest = (started[-1:] or answered or acting or [None])[0]
    if earliest is None or earliest >= len(steps) - 1:
        return None
    middle = (len(steps) - 1) / 2.0
    places = [index for index in acting if earliest <= index < len(steps) - 1
              and not steps[index].get('role')] or [earliest]
    kept = [index for index in places if steps[index]['enum'] == KEPT_HOLD.get(cls)]
    after = min(kept or places,
                key=lambda index: (not steps[index + 1]['send'], abs(index - middle), index))
    taken = set(step['name'] for step in steps) | set(step['enum'] for step in steps)

    def free(base):
        name, suffix = base, 1
        while name in taken or step_enum(name) in taken:
            suffix += 1
            name = '{}{}'.format(base, suffix)
        taken.add(name)
        return name

    name, lead = free(HOLD_NAME), free(HOLD_LEAD_NAME)
    return {'name': name, 'enum': step_enum(name), 'send': None, 'call': None, 'args': [],
            'awaits': None, 'wait': HOLD_MS, 'hold': True, 'after': after,
            'lead': {'name': lead, 'enum': step_enum(lead), 'send': None, 'call': None,
                     'args': [], 'awaits': None, 'wait': HOLD_LEAD_MS, 'hold': True,
                     'keep': True}}


def with_hold(steps, hold):
    """The steps the driver runs: the declared ones, and the lead and hold after its step."""
    steps = list(steps)
    if hold is None:
        return steps
    return steps[:hold['after'] + 1] + [hold['lead'], hold] + steps[hold['after'] + 1:]
STOP_TODO = 'TODO(you) {}: a line the lead writes while the provider serves it'
STOP_HINT = ('one line "{lead}" writes in scenario "{scenario}", matched against the '
             'lines of "{lead}" only. "{target}" is killed when it appears, and the '
             'kill lands about 50 ms later: a send that is answered at once finishes '
             'sooner than that. Pick a line written after the first answer and before '
             'something that takes time. A design with steps holds the lead still by '
             'adding a {{"name": "...", "wait": 1000}} step right after the step that '
             'writes it; one without steps picks a line the lead writes while it is '
             'still being served. A regular expression, one line.')


def stop_slot(scenario):
    """The name of a scenario's stop trigger, as a marker."""
    return 'stop_{}'.format(re.sub(r'\W+', '_', scenario).strip('_'))


def proc_label(spec):
    return spec.get('name') or spec['binary']


def expect_slot(scenario, spec):
    """The name of one process's expectations in one scenario, as a marker.

    Named, so the worksheet carries these holes beside the code ones and one command
    fills both. The pair is unique: a scenario names each process once.
    """
    return 'expect_{}_{}'.format(re.sub(r'\W+', '_', scenario).strip('_'),
                                 re.sub(r'\W+', '_', proc_label(spec)).strip('_'))


def start_order(procs, lead, timeout, connect):
    """The scenario that starts the lead, a driver whose steps are the proof, before the
    other processes; None when its connect deadline would end it first."""
    if connect and connect <= START_ORDER_DELAY + 2:
        return None
    first = {'binary': lead['binary'], 'name': proc_label(lead), 'lead': True, 'exit': 0,
             'delay': START_ORDER_DELAY}
    return {'name': START_ORDER_SCENARIO, 'timeout': timeout + START_ORDER_DELAY,
            'router': True,
            'procs': [first] + [{'binary': spec['binary'], 'name': proc_label(spec)}
                                for spec in procs if spec is not lead]}


def update_scenarios(path, mode, iface, steps=(), reconnect=0, connect=0, consumer_reconnect=0):
    """Point scenarios.json at the application that was just generated.

    The binaries and the router come from the file setup_project.py wrote, because
    they are the names its CMake files declare. Everything the run has to prove is a
    named hole, and the shape around them -- the process list, the exit code, the
    keys "stdin" and "stop" -- is written here instead of read from a page.
    """
    if not os.path.exists(path):
        return
    try:
        with open(path, encoding='utf-8') as handle:
            document = json.load(handle)
        scenarios = document['scenarios']
        procs = scenarios[0]['procs']
    except (ValueError, OSError, KeyError, IndexError, TypeError):
        print('  kept   {} -- it is not the file setup_project.py wrote'.format(path))
        return

    def generated_runs(procs):
        """The runs this design proves without a line from you, each None when it does
        not apply or scenarios.json holds one of that name: (start-order, peer-lost,
        consumer-lost), and for peer-lost the step its loss starts on (True: a hole)
        and whether that step is the --hold one."""
        first = scenarios[0]
        # A driver started before its provider proves it waits for it; its steps check.
        ordered = None
        if mode == 'ipc' and len(procs) > 1 and steps \
                and not any(s.get('name') == START_ORDER_SCENARIO for s in scenarios):
            ordered = start_order(procs, procs[-1], first['timeout'], connect)
        # A consumer that loses its provider exits 1 through the generated reconnect
        # deadline. With no deadline there is no exit to check.
        lost, lost_written, lost_held = None, False, False
        if mode == 'ipc' and len(procs) > 1 and reconnect \
                and not any(s.get('name') == PEER_LOST_SCENARIO or 'stop' in s
                            for s in scenarios):
            lead = procs[-1]
            hold = peer_hold(steps, consumer_name(iface))
            held = hold or held_step(list(steps))
            trigger = '^step {}$'.format(re.escape(held['name'])) if held \
                else STOP_TODO.format(stop_slot(PEER_LOST_SCENARIO))
            leader = {'binary': lead['binary'], 'name': proc_label(lead)}
            if hold:
                leader['args'] = [HOLD_FLAG]
            leader.update({'lead': True, 'exit': 1})
            lost = {'name': PEER_LOST_SCENARIO,
                    'timeout': first['timeout'] + reconnect,
                    'router': first.get('router', True),
                    'stop': {'proc': proc_label(procs[0]), 'after': trigger, 'signal': 'kill'},
                    'procs': [{'binary': spec['binary'], 'name': proc_label(spec)}
                              for spec in procs[:-1]] + [leader]}
            lost_written = held['name'] if held else True
            lost_held = bool(hold)
        # A provider that watches its consumers exits 1 once the consumer is killed and
        # not back within its reconnect deadline.
        watched = None
        if mode == 'ipc' and len(procs) > 1 and consumer_reconnect \
                and not any(s.get('name') == CONSUMER_LOST_SCENARIO for s in scenarios):
            consumer = {'binary': procs[-1]['binary'], 'name': proc_label(procs[-1])}
            hold = peer_hold(steps, consumer_name(iface)) if steps else None
            if hold:
                consumer['args'] = [HOLD_FLAG]
            provider = {'binary': procs[0]['binary'], 'name': proc_label(procs[0])}
            watched = consumer_lost_scenario(CONSUMER_LOST_SCENARIO, provider, [consumer],
                                             provider_name(iface), first['timeout'],
                                             consumer_reconnect, first.get('router', True),
                                             hold=hold)
        return ordered, lost, lost_written, lost_held, watched

    # An expectation that is not the scaffold's was written by whoever is using this
    # tool, and is never overwritten: regenerating a source file must not discard the
    # evidence the run is checked against. A generated run it lacks is added beside it.
    if not scenarios[0].pop('scaffold', False):
        print('  kept   {} -- its expectations are yours, not the scaffold\'s'
              .format(path))
        lead = next((spec for spec in procs if spec.get('lead')), procs[-1])
        ordered, lost, lost_written, _, watched = generated_runs(
            [spec for spec in procs if spec is not lead] + [lead])
        added = [run for run in (ordered, lost if lost_written is not True else None, watched)
                 if run]
        if added:
            scenarios.extend(added)
            with open(path, 'w', encoding='utf-8') as handle:
                json.dump(document, handle, indent=2)
                handle.write('\n')
            print(KEPT_ADDED_NOTE.format(', '.join('"{}"'.format(run['name']) for run in added)))
        return
    # With steps the lead prints what each step saw, so it alone holds a hole.
    for index, spec in enumerate(procs):
        spec['expect'] = [] if steps and index < len(procs) - 1 else [SCENARIO_TODO.format(
            expect_slot(scenarios[0].get('name', 'scenario'), spec))]
        if index == len(procs) - 1:
            spec['exit'] = 0
        else:
            spec.pop('exit', None)
    # A stepped scenario spends a second per request, so the default timeout is
    # raised to cover the whole sequence.
    scenarios[0]['timeout'] = max(int(scenarios[0].get('timeout', 60)),
                                  60 + len(iface.requests) * STEP_INTERVAL_MS // 1000)

    no_lost = mode == 'ipc' and len(procs) > 1 and steps and not reconnect
    ordered, lost, lost_written, lost_held, watched = generated_runs(procs)
    scenarios.extend(run for run in (ordered, lost, watched) if run)

    with open(path, 'w', encoding='utf-8') as handle:
        json.dump(document, handle, indent=2)
        handle.write('\n')
    print('wrote  {}'.format(path))
    print('  {} process(es), router {}. Each "expect" hole is a section of the'
          .format(len(procs), 'on' if scenarios[0].get('router') else 'off'))
    print('  worksheet, one regular expression per line. A scenario-level')
    print('  "stop": {"proc": "<name>", "after": "<regex>"} takes a peer away.')
    if ordered:
        print(START_ORDER_NOTE.format(START_ORDER_SCENARIO, proc_label(procs[-1]),
                                      START_ORDER_DELAY))
    if no_lost:
        print(NO_PEER_LOST_NOTE.format(PEER_LOST_SCENARIO))
    if lost_written:
        print('  A "{}" scenario was added: {} is killed while it serves, and {} has to'
              .format(PEER_LOST_SCENARIO, proc_label(procs[0]), proc_label(procs[-1])))
        if lost_written is True:
            print('  exit 1 within reconnect_seconds. Its one hole, {}, is the line that'
                  .format(stop_slot(PEER_LOST_SCENARIO)))
            print('  starts the loss, and it is a section of the worksheet.')
        elif lost_held:
            print('  exit 1 within reconnect_seconds. The loss starts with step "{}", a'
                  .format(lost_written))
            print('  hold the consumer makes only when started with {}, as this scenario'
                  .format(HOLD_FLAG))
            print('  starts it; no step of the design is needed. {}'.format(PEER_LOST_OTHER))
        else:
            print('  exit 1 within reconnect_seconds. The loss starts with step "{}",'
                  .format(lost_written))
            print('  whose wait holds the consumer still. {}'.format(PEER_LOST_OTHER))
    if watched:
        print(CONSUMER_LOST_NOTE.format(CONSUMER_LOST_SCENARIO, proc_label(procs[-1]),
                                        proc_label(procs[0]), proc_label(procs[0])))


APP_NOTE = (
    '  These files compile and run as written. Every place a rule of your own\n'
    '  belongs is one TODO(you) line above; the model, main() and every\n'
    '  subscription are already correct and need no page. Rewriting a whole file\n'
    '  is never needed.')


def marker_sources(out):
    """Every generated source of the application, in the order a report reads them."""
    names = []
    for folder, dirs, files in os.walk(out) if os.path.isdir(out) else []:
        dirs[:] = [d for d in dirs if d not in ('services', 'build')]
        names += [os.path.join(folder, name) for name in files
                  if name.endswith(('.hpp', '.cpp'))]
    return sorted(names)


def open_markers(out):
    """How many markers the application still leaves open.

    The count is what a caller needs to say whether the next step is the worksheet or
    the build. It walks the same files --todos prints, so the two never disagree.
    """
    total = 0
    for path in marker_sources(out):
        try:
            with open(path, encoding='utf-8') as handle:
                total += sum(1 for line in handle if MARKER.search(line))
        except OSError:
            pass
    return total


def report_todos(out, mode, scenarios='scenarios.json'):
    """Every marker still left in the application and its scenarios, as the section
    that fills it.

    A name that two files carry, open or already filled, is written <File>:<name>, the
    form the filler resolves; a file name two folders share is written with its folder.
    """
    found = []
    places = {}
    for path in marker_sources(out):
        if not os.path.exists(path):
            continue
        with open(path, encoding='utf-8') as handle:
            for line in handle:
                hit = MARKER.search(line) or FILLED.search(line)
                if not hit:
                    continue
                places.setdefault(hit.group(1), set()).add(path)
                if hit.re is MARKER:
                    found.append((path, hit.group(1), hit.group(2)))
    holes = scenario_holes(scenarios)
    if not found and not holes:
        print('no TODO(you) marker is left in {} or {}'.format(out, scenarios))
        return 0
    bases = {}
    for path in marker_sources(out):
        bases.setdefault(os.path.basename(path), []).append(path)

    def address(path, name):
        if len(places[name]) == 1:
            return name
        base = os.path.basename(path)
        if len(bases[base]) > 1:
            base = os.path.relpath(path, out).replace('\\', '/')
        return '{}:{}'.format(base, name)

    current = None
    for path, name, hint in found:
        if path != current:
            print('#| ---- {}'.format(path.replace('\\', '/')))
            current = path
        print('== {}'.format(address(path, name)))
        print('#| {}'.format(hint))
        print('')
    if holes:
        print('#| ---- {}'.format(scenarios))
    for name, hint in holes:
        print('== {}'.format(name))
        print('#| {}'.format(hint))
        print('')
    target = FIX_FILE
    if os.path.exists('design.json'):
        command = TODOS_BUILD.format(python=PYTHON, build=BUILDER, file=target)
    else:
        command = TODOS_FILL.format(python=PYTHON, tool=FILLER, bodies=BODIES)
    print(TODOS_NOTE.format(total=len(found) + len(holes),
                            files=len({p for p, _, _ in found}) + (1 if holes else 0),
                            command=command))
    return 0


def main():
    if '--programs' in sys.argv[1:]:
        import gen_programs
        return gen_programs.main([arg for arg in sys.argv[1:] if arg != '--programs'])
    parser = argparse.ArgumentParser(
        description='Write the components a .siml or .fsml document needs.')
    parser.add_argument('--doc', help='the .siml or .fsml document; --todos alone needs none')
    parser.add_argument('--out', help='directory to write the sources into')
    parser.add_argument('--only', choices=['provider', 'consumer', 'both'], default='both')
    parser.add_argument('--include-root', default=None,
                        help='include path of the generated headers '
                             '(default: the document folder relative to the project)')
    parser.add_argument('--force', action='store_true', help='overwrite existing files')
    parser.add_argument('--app', action='store_true',
                        help='write the whole application -- the components, the '
                             'model and main() -- instead of a pair of skeletons. '
                             'The result compiles and runs as written')
    parser.add_argument('--machine',
                        help='with --app: the .fsml this application drives. The '
                             'provider owns the machine, implements its actions and '
                             'needs no separate host component')
    parser.add_argument('--mode', choices=['ipc', 'local'], default='ipc',
                        help='with --app: every component gets its own .hpp and .cpp; '
                             'ipc gives each process a folder with its own '
                             'main.cpp, local one '
                             'main.cpp, each holding the model and main(). Match '
                             'setup_project.py')
    parser.add_argument('--spec', action='append', default=[],
                        help='with --app: a design.json. The "steps" it declares for '
                             'this service become the consumer\'s driver')
    parser.add_argument('--scenarios', default='scenarios.json',
                        help='with --app: the scenario file to point at the '
                             'generated application. Left alone when it does not '
                             'exist')
    parser.add_argument('--todos', action='store_true',
                        help='list the TODO(you) markers still left in the '
                             'application, each as the bodies.txt section that '
                             'fills it, and write no file')
    parser.add_argument('--contract', action='store_true',
                        help='print the names the document generates and write no '
                             'file: what a caller needs from whoever wrote it')
    parser.add_argument('--carried', default=CARRIED_BODIES,
                        help='the bodies of the sources this call replaces, as sections')
    parser.add_argument('--manifest',
                        help='with --app: a JSON list of the sources the last '
                             'generation wrote; one this design no longer writes is '
                             'removed, and the list is rewritten')
    args = parser.parse_args()
    globals()['CARRIED_BODIES'] = args.carried
    if args.todos and not args.contract:
        return report_todos(args.out or 'src', args.mode, args.scenarios)
    if args.doc is None:
        parser.error('the following arguments are required: --doc')

    iface = Interface(args.doc)
    if args.doc.lower().endswith('.fsml') and not args.app:
        iface.load_imports()
    if args.contract:
        return print_contract(iface, args.doc)
    include_root = args.include_root
    if include_root is None:
        include_root = os.path.relpath(os.path.dirname(os.path.abspath(args.doc)),
                                       os.getcwd()).replace('\\', '/')
        if include_root.startswith('..') or os.path.isabs(include_root):
            fail('the document is outside the working directory, so the include path '
                 'cannot be written relative to it. Pass --include-root explicitly.')

    if args.out is None:
        args.out = 'src' if args.app else None
    if args.out is None:
        fail('--out is required: the directory to write the sources into')
    os.makedirs(args.out, exist_ok=True)

    if args.app:
        if args.doc.lower().endswith('.fsml'):
            fail('--app builds an application from a .siml service contract. Pass the '
                 '.siml as --doc, and this document as --machine.')
        machine = None
        if args.machine:
            if not args.machine.lower().endswith('.fsml'):
                fail('--machine takes the .fsml state machine document; got {}'
                     .format(args.machine))
            machine = Interface(args.machine)
            machine.load_imports()
            if not machine.actions:
                fail('the machine declares no action, so there is nothing for the '
                     'provider to implement')
            if machine.name == iface.name:
                fail('the machine and the service are both named "{}". A .fsml name '
                     'becomes a C++ namespace, so the two documents need different '
                     'names -- "{}" and "{}Service" is the usual pair.'
                     .format(iface.name, machine.name, machine.name))
            if machine.name in (provider_name(iface), consumer_name(iface)):
                fail('the machine is named "{}", which is also the name of a generated '
                     'component. A .fsml name becomes a C++ namespace; rename the '
                     'machine.'.format(machine.name))
        steps = steps_of(args.spec, iface)
        read_kept_hold(args.out)
        produced = app_files(iface, args.mode, include_root, machine, steps,
                             driver_of(args.spec, iface), timers_of(args.spec, iface),
                             workers_of(args.spec, iface), consumers_of(args.spec, iface),
                             timers_of(args.spec, iface, 'consumer'))
        folders = set((PROVIDER_DIR[args.mode], CONSUMER_DIR[args.mode]))
        produced += own_sources(args.spec, folders, include_root)
        kept = [file_name for file_name, _ in produced
                if not args.force and os.path.exists(os.path.join(args.out, file_name))]
        companions = write_split(args.out, produced, args.manifest, args.force)
        retained = produced
        # A kept file is one the new documents could not be applied to. Naming it
        # is the difference between a regeneration that reports what it did and one
        # that reports what it would have done.
        if kept:
            print('  {} file(s) kept as they are, so the new documents reached '
                  'none of them: {}'.format(len(kept), ', '.join(kept)))
            print('  --regenerate writes them again and discards what is in them.')
        drop_scaffold(args.out, produced, args.mode)
        documents = [('addServiceInterface', os.path.relpath(args.doc).replace('\\', '/'))]
        if args.machine:
            documents.append(('addStateMachine',
                              os.path.relpath(args.machine).replace('\\', '/')))
            documents += [('addStateMachine', os.path.normpath(document).replace('\\', '/'))
                          for _, document, _ in machine.all_imports()]
        sources = with_companions(app_sources(produced, args.mode), companions)
        for file_name, _ in own_sources(args.spec, folders, include_root):
            folder = file_name.rsplit('/', 1)[0] + '/' if '/' in file_name else ''
            listed = sources.setdefault(folder + 'main.cpp', [])
            if file_name.endswith('.cpp') and file_name not in listed:
                listed.append(file_name)
        changed = update_cmake(os.path.join(args.out, 'CMakeLists.txt'), sources, documents)
        for change in changed or []:
            print('  {}/CMakeLists.txt: {}'.format(args.out.replace('\\', '/'), change))
        for path in ensure_config(args.out):
            print('wrote  {}'.format(os.path.relpath(path).replace('\\', '/')))
        update_scenarios(args.scenarios, args.mode, iface, steps,
                         driver_of(args.spec, iface)['reconnect_seconds'],
                         driver_of(args.spec, iface)['connect_seconds'],
                         consumers_of(args.spec, iface)['reconnect_seconds'])
        first = first_worksheet()
        written = write_worksheet(retained, args.out, iface, args.doc,
                                  machine, args.machine, args.scenarios, steps,
                                  connect=driver_of(args.spec, iface)['connect_seconds']
                                  if args.mode == 'ipc' else 0)
        print_todos(retained, args.out, written is not None,
                    len(scenario_holes(args.scenarios)), args.scenarios, first,
                    written or ())
        if first:
            print(APP_NOTE)
        return 0

    # A state machine document produces one host component, not a pair.
    if args.doc.lower().endswith('.fsml'):
        if not iface.actions:
            fail('the machine declares no action, so there is nothing to implement')
        name = iface.name + 'Host'
        header, source = machine_files(iface, name, include_root)
        path = os.path.join(args.out, name + '.hpp')
        write(path, header, args.force)
        write(os.path.join(args.out, name + '.cpp'), source, args.force)
        print_index(path, header)
        print(HOST_NOTE.format(name=name))
        return 0

    written = []
    if args.only in ('provider', 'both'):
        name = iface.name + 'Provider'
        header, source = provider_files(iface, name, include_root)
        path = os.path.join(args.out, name + '.hpp')
        write(path, header, args.force)
        write(os.path.join(args.out, name + '.cpp'), source, args.force)
        written.append((path, header))
    if args.only in ('consumer', 'both'):
        name = iface.name + 'Consumer'
        header, source = consumer_files(iface, name, include_root)
        path = os.path.join(args.out, name + '.hpp')
        write(path, header, args.force)
        write(os.path.join(args.out, name + '.cpp'), source, args.force)
        written.append((path, header))
    for path, header in written:
        print_index(path, header)
    print(BODY_NOTE.format(os.path.basename(written[0][0]) if written else 'Yours.hpp'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
