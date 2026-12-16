#!/usr/bin/env python3
# ===========================================================================
# Runs the mechanical chain of a project on areg, in one command:
#
#   documents  ->  application  ->  worksheet  ->  contract check  ->  configure
#   ->  build
#
# None of those six steps carries a decision, and each costs a request of its
# own. This runs them in order and stops at the first failure, naming the step,
# the command it ran and what to do about it.
#
#   python3 tools/agent/build_project.py --spec design.json
#   python3 tools/agent/build_project.py --spec design.json --regenerate
#
# The application is written once. A later run keeps the sources as they are and
# only builds them, so filled-in markers are never overwritten; --regenerate asks
# for them back, and discards what is in them that bodies.txt does not carry. The
# worksheet step writes every body it does carry, so a body is changed there and
# reaches the build in the same command.
#
# Exit code 0 when every step passed, 1 otherwise.
# ===========================================================================
import argparse
import contextlib
import difflib
import glob
import hashlib
import io
import json
import os
import re
import select
import shutil
import stat
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
PYTHON = sys.executable or 'python3'

sys.path.insert(0, HERE)
import gen_docs  # noqa: E402
import fill_markers  # noqa: E402
import gen_skeleton  # noqa: E402
import run_scenarios  # noqa: E402

# Parallel compile jobs: every processor of this machine.
DEFAULT_JOBS = os.cpu_count() or 1
# Seconds standard input may stay silent before --write or --edit stops waiting for it.
INPUT_WAIT = 10

# Where a --run keeps every process's whole output, a pass included.
KEPT_OUTPUT = '{build}/scenarios/'


# The file under the build directory that records a passing --run of every scenario.
PASSED_RECORD = '.run-passed'


def passed_lines(build, only=None, again=False):
    """The lines a passing --run ends on; the last one names where the output is kept.
    Only the first full pass asks for the lines a requirement still lacks; again is a
    full pass after one already recorded."""
    if only:
        lines = ['Every step passed, scenario "{}" included.'.format(only)]
    elif again:
        lines = ['Every step passed, the scenarios included. An earlier pass asked for the '
                 'lines still missing, so the proof is final: a requirement no line above '
                 'shows is reported as not shown, one areg guarantees (runbook section 8) '
                 'as areg\'s.']
    else:
        lines = ['Every step passed, the scenarios included. A requirement of the task a run '
                 'can show is proven only by a line above: add every one no line shows, as '
                 'steps or scenarios, in one fix.txt call. One areg guarantees -- the value a '
                 'subscriber gets at once, the order of one provider\'s messages, a peer told '
                 'the other left (runbook section 8) -- is reported as areg\'s, even where '
                 'the task counts only what a run shows: add none. '
                 'This is asked once: the next pass '
                 'is final. One no run can show is reported as not shown.']
    return lines + [
        'Report from the lines printed above; each process\'s whole output is '
        '{}<scenario>/<n>-<process>.log, n its place in "procs" from 0: grep there '
        'instead of running again.'
        .format(KEPT_OUTPUT.format(build=build.replace(os.sep, '/')))]


def record_pass(root, build):
    """Records a full pass under the build directory; true when one was recorded before."""
    path = os.path.join(root, build, PASSED_RECORD)
    again = os.path.isfile(path)
    try:
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write('passed\n')
    except OSError:
        pass
    return again


# The one-call form of every change, named where a step fails.
EDIT_HOW = ('Send every section you change as fix.txt with this command, in one call: '
            '--write fix.txt <<\'AREG_EOF\'; it is folded into bodies.txt. The same '
            'here-document carries a few lines of design.json, scenarios.json or a file of '
            'your own: "== <file>", "<<<<<<< SEARCH", the lines as they are, "=======", the '
            'lines that replace them, ">>>>>>> REPLACE", several blocks and files; and a '
            'whole scenario: "== scenario <name>" and its JSON object. A design change and '
            'the sections it adds are one call.')

# What to do when a step fails. Naming the step is the whole point of a chain:
# a failure that does not say where it happened costs more than the requests saved.
ADVICE = {
    'documents': 'the spec was refused, and the message above says what to correct: fix '
                 'the spec, not the XML. ' + EDIT_HOW,
    'application': 'the documents generated, but the application could not be written '
                   'from them. The message names what the document lacks.',
    'contract': 'the sources break a rule of docs/agent/api.json. Every finding names '
                'the file, the line and the rule. ' + EDIT_HOW,
    'configure': 'CMake could not configure. The generator runs here, so a refused '
                 'document appears in this output; anything else is CMakeLists.txt.',
    'scenarios': 'the application built, but a scenario did not pass. Each failure '
                 'names the process, what it was expected to write and what it '
                 'wrote. "--only <name>" iterates on one. ' + EDIT_HOW,
    'final': 'the final pass does not allow an open marker. A passing scenario says '
             'nothing about the requirement behind one: no body was written for it. '
             'Send its section as fix.txt with this command, in one call: '
             '--write fix.txt <<\'AREG_EOF\'.',
    'build': 'the compiler refused a source. The errors are above, each with the '
             'line it is on: no second command is needed to see them. Never edit the '
             'code codegen.jar generated. A provider that is abstract means the document gained a '
             'request the application has no handler for: add the handler, or '
             '--regenerate and fill the markers again. ' + EDIT_HOW,
}


# A configure failure caused by the build directory rather than the project. CMake
# writes the generator, the platform, the toolset and its own path into the cache, and
# refuses a second one: the first shape is a different toolchain, the second a build
# directory that was moved or copied.
STALE_CACHE = re.compile(
    r'(generator|platform|toolset)[^\n]*\n?\s*does not match the .*used previously'
    r'|CMakeCache\.txt[^\n]*is different than the directory[^\n]*'
    r'where CMakeCache\.txt was created',
    re.IGNORECASE | re.DOTALL)

# What this step does about it. The cache goes, the compiled objects stay, so the
# second attempt relinks instead of compiling the framework again.
STALE_CLEARED = ('== configure: {where} carried another generator, platform or toolset '
                 'in its CMake cache. Cleared "{where}/CMakeCache.txt" and '
                 '"{where}/CMakeFiles", kept every compiled object, and configured '
                 'again. Nothing of yours changed and there is nothing to do about it.')

# Printed only once every cache has been cleared and the failure is still the same.
STALE_ADVICE = ('Clearing the CMake cache of {tried} did not settle this. Delete the '
                'whole "{build}" directory and run this again: it fetches the framework '
                'and compiles it from source, minutes per attempt.')

# Which cache the failure is about. FetchContent names the sub-build it could not
# populate, so a healthy sub-build is not cleared for a failure of the build directory.
# The word FetchContent alone is no good: ordinary configure output carries it.
SUBBUILD_BLAMED = re.compile(r'CMake step for \S+ failed|[-\w]+-subbuild',
                             re.IGNORECASE)

# How deep under the build directory a FetchContent sub-build sits: the default
# "<build>/_deps/areg-subbuild" is two down.
SUBBUILD_DEPTH = 3


def subbuild_dirs(where):
    """Every FetchContent sub-build under this build directory, nearest first.

    A sub-build keeps its own CMakeCache.txt with its own generator, and that is the
    cache a "does not match" from FetchContent is about. A project may move them with
    FETCHCONTENT_BASE_DIR, so only the directories on disk are trusted.
    """
    found = []
    for base, dirs, files in os.walk(where):
        depth = base[len(where):].count(os.sep)
        if depth >= SUBBUILD_DEPTH:
            dirs[:] = []
            continue
        # A sub-build holds no compiled object of ours, so descending into one is
        # walking the framework's build tree for nothing.
        for name in list(dirs):
            if name.endswith('-subbuild'):
                dirs.remove(name)
                if os.path.isfile(os.path.join(base, name, 'CMakeCache.txt')):
                    found.append(os.path.join(base, name))
    return sorted(found)


def clear_cache(where):
    """Removes one directory's CMake cache, keeping everything else in it."""
    gone = False
    cache = os.path.join(where, 'CMakeCache.txt')
    if os.path.isfile(cache):
        os.remove(cache)
        gone = True
    files = os.path.join(where, 'CMakeFiles')
    if os.path.isdir(files):
        shutil.rmtree(files, ignore_errors=True)
        gone = True
    return gone


def stale_healer(root, build):
    """Clears one CMake cache per call, the sub-builds before the build directory.

    The two produce the same "does not match" text and only one of them is the cause,
    so each is tried in turn rather than guessed at. The sub-builds come first: theirs
    is the cache FetchContent reports, and clearing it alone leaves the build
    directory configured and the framework compiled.
    """
    where = os.path.join(root, build)
    every = subbuild_dirs(where) + [where]
    cleared = set()

    def named(tier):
        return os.path.relpath(tier, root).replace(os.sep, '/')

    def heal(said):
        subbuilds = [tier for tier in every if tier != where]
        order = subbuilds + [where] if SUBBUILD_BLAMED.search(said) \
            else [where] + subbuilds
        for tier in order:
            if tier in cleared:
                continue
            cleared.add(tier)
            if clear_cache(tier):
                print(STALE_CLEARED.format(where=named(tier)))
                return True
        return False

    heal.tried = ', '.join('"{}"'.format(named(tier)) for tier in every)
    return heal


def fail(message):
    # Output already printed is flushed first: stdout is block-buffered into a
    # pipe, so without this the error reaches the reader before the lines it is
    # about.
    sys.stdout.flush()
    sys.stderr.write('error: {}\n'.format(message))
    sys.exit(2)


def read_input(flag):
    """Returns standard input whole, or fails when it sends nothing within INPUT_WAIT seconds."""
    if sys.stdin is None or sys.stdin.isatty():
        return ''
    peek = getattr(getattr(sys.stdin, 'buffer', None), 'peek', None)
    if peek is not None:
        waiter = threading.Thread(target=peek, daemon=True)
        waiter.start()
        waiter.join(INPUT_WAIT)
        if waiter.is_alive():
            sys.stdout.flush()
            sys.stderr.write('error: {} reads standard input and nothing came in {} s: send it '
                             'as a here-document, or drop {} to use the files as they are on '
                             'disk\n'.format(flag, INPUT_WAIT, flag))
            sys.stderr.flush()
            os._exit(2)
    return sys.stdin.read()


def write_input(root, target, text):
    """Writes text, read from standard input, to target, a path inside the project root."""
    path = os.path.abspath(target if os.path.isabs(target) else os.path.join(root, target))
    try:
        inside = os.path.commonpath([os.path.normcase(path), os.path.normcase(root)]) \
            == os.path.normcase(root)
    except ValueError:
        inside = False
    if not inside:
        fail('--write {}: the file is outside the project root {}'.format(target, root))
    if not text.strip():
        name = os.path.relpath(path, root).replace(os.sep, '/')
        if os.path.isfile(path):
            with open(path, encoding='utf-8') as handle:
                lines = handle.read().count('\n')
            print('== write: standard input is empty, so {} is used as it is on disk, '
                  '{} line(s)'.format(name, lines))
            return
        fail('--write {}: nothing on standard input and no such file. Pass the text as a '
             "here-document: --write {} <<'AREG_EOF' ... AREG_EOF".format(target, target))
    if not text.endswith('\n'):
        text += '\n'
    parent = os.path.dirname(path)
    if not os.path.isdir(parent):
        fail('--write {}: no such directory {}'.format(target, parent))
    with open(path, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(text)
    print('== write: {}, {} line(s)'.format(os.path.relpath(path, root).replace(os.sep, '/'),
                                            text.count('\n')))


# The lines of an --edit: a file, then blocks of the lines as they are and the lines
# that replace them.
EDIT_FILE = re.compile(r'^==\s+(\S.*?)\s*$')
EDIT_OPEN = re.compile(r'^<{7}(\s.*)?$')
EDIT_SPLIT = re.compile(r'^={7}\s*$')
EDIT_CLOSE = re.compile(r'^>{7}(\s.*)?$')
EDIT_SHAPE = ('"== <file>", "<<<<<<< SEARCH", the lines as they are, "=======", the lines '
              'that replace them, ">>>>>>> REPLACE"')

# A body lives in bodies.txt; a source holding one of these lines is written from it.
GENERATED_SOURCE = re.compile(r'//\s*(TODO|body)\(you\)\s')
WRITTEN_FROM_BODIES = 'it is written from bodies.txt'


def opens_block(lines, index):
    """True when the first non-empty line after lines[index] opens a block."""
    after = next((line for line in lines[index + 1:] if line.strip()), '')
    return bool(EDIT_OPEN.match(after))


def unclaimed_input():
    """Standard input already waiting when no option reads it, else ''."""
    if sys.stdin is None or sys.stdin.isatty():
        return ''
    try:
        handle = sys.stdin.fileno()
        mode = os.fstat(handle).st_mode
    except (OSError, ValueError):
        return ''
    if stat.S_ISREG(mode):
        waiting = os.fstat(handle).st_size > 0
    elif os.name == 'nt':
        waiting = pipe_bytes(handle) > 0
    else:
        try:
            waiting = bool(select.select([handle], [], [], 0.2)[0])
        except (OSError, ValueError):
            waiting = False
    return sys.stdin.read() if waiting else ''


def pipe_bytes(handle):
    """The bytes waiting in a Windows pipe, 0 when it is no pipe or cannot be asked."""
    try:
        import ctypes
        import msvcrt
        available = ctypes.c_ulong(0)
        if ctypes.windll.kernel32.PeekNamedPipe(msvcrt.get_osfhandle(handle), None, 0, None,
                                                ctypes.byref(available), None):
            return available.value
    except (ImportError, OSError, AttributeError, ValueError):
        pass
    return 0


def edit_blocks(text):
    """True when text starts as an --edit does: a "== <file>" line and a block after it."""
    lines = text.splitlines()
    first = next((index for index, line in enumerate(lines) if line.strip()), None)
    return first is not None and bool(EDIT_FILE.match(lines[first])) \
        and opens_block(lines, first)


def parse_edits(text, root=None):
    """Returns the blocks of an --edit as [(file, line, old lines, new lines)].

    A "== <section>" line outside a block, with no block after it, starts sections:
    they and their code, up to the next "== <file>" of a block, are one fix.txt block
    with no search lines. A "== fix.txt" line with no block after it starts them too.
    """
    edits, target, state, start = [], None, None, 0
    old, new = [], []
    lines = text.splitlines()
    for number, line in enumerate(lines, 1):
        if state == 'sections':
            if EDIT_FILE.match(line) and opens_block(lines, number - 1):
                edits.append((fill_markers.FIX_FILE, start, [], new))
                state = None
            else:
                new.append(line)
                continue
        if state is None:
            named = EDIT_FILE.match(line)
            if named and not opens_block(lines, number - 1) and (
                    named.group(1) == fill_markers.FIX_FILE or root is None
                    or not os.path.isfile(os.path.join(root, named.group(1)))):
                state, start, old = 'sections', number, []
                new = [] if named.group(1) == fill_markers.FIX_FILE else [line]
                continue
            if named:
                target = named.group(1)
            elif EDIT_OPEN.match(line):
                if target is None:
                    fail('--edit line {}: a block before any "== <file>" line. Each block is '
                         '{}'.format(number, EDIT_SHAPE))
                state, start, old, new = 'old', number, [], []
            elif line.strip():
                fail('--edit line {}: "{}" is outside a block. Each block is {}'
                     .format(number, line.strip()[:60], EDIT_SHAPE))
        elif state == 'old':
            if EDIT_SPLIT.match(line):
                state = 'new'
            elif EDIT_OPEN.match(line) or EDIT_CLOSE.match(line):
                fail('--edit line {}: the block of line {} has no "=======" line before '
                     'this one'.format(number, start))
            else:
                old.append(line)
        elif EDIT_CLOSE.match(line):
            edits.append((target, start, old, new))
            state = None
        elif EDIT_OPEN.match(line) or EDIT_SPLIT.match(line):
            fail('--edit line {}: the block of line {} has no ">>>>>>> REPLACE" line '
                 'before this one'.format(number, start))
        else:
            new.append(line)
    if state == 'sections':
        edits.append((fill_markers.FIX_FILE, start, [], new))
    elif state is not None:
        fail('--edit: the block of line {} has no ">>>>>>> REPLACE" line'.format(start))
    edits = [edit for edit in edits if edit[0] != fill_markers.FIX_FILE or edit[2]
             or any(line.strip() for line in edit[3])]
    if not edits:
        fail('--edit: standard input holds no block. Each block is {}'.format(EDIT_SHAPE))
    return edits


def split_file_edits(root, text):
    """Splits the "== <project file>" search/replace blocks out of a --write text.

    Returns (edit text, the rest). A block starts at a "== <name>" line naming an existing
    project file whose next non-empty line opens a block, and ends after its last block.
    """
    lines = text.split('\n')

    def opens_edit(index):
        named = EDIT_FILE.match(lines[index])
        if not named or not os.path.isfile(os.path.join(root, named.group(1))):
            return False
        after = next((line for line in lines[index + 1:] if line.strip()), '')
        return bool(EDIT_OPEN.match(after))

    edits, rest, index, inside = [], [], 0, False
    while index < len(lines):
        line = lines[index]
        if not inside and opens_edit(index):
            inside, state = True, None
        if not inside:
            rest.append(line)
            index += 1
            continue
        edits.append(line)
        if state is None and EDIT_OPEN.match(line):
            state = 'open'
        elif state == 'open' and EDIT_CLOSE.match(line):
            state = None
            after = next((i for i in range(index + 1, len(lines)) if lines[i].strip()), None)
            if after is None or not (EDIT_OPEN.match(lines[after]) or opens_edit(after)):
                inside = False
        index += 1
    return '\n'.join(edits), '\n'.join(rest)


def apply_file_blocks(root, target, text, made, appendable, refused=None):
    """Applies the "== <project file>" blocks of a bodies or fix text and returns the
    rest, the sections alone. Given a refused list, blocks that do not apply are added to
    it instead of ending the call, and the sections are still returned."""
    edits, rest = split_file_edits(root, text)
    if not edits.strip():
        return text
    # A fix text is folded into the bodies file after its blocks applied, so only a
    # bodies text, which replaces that file whole, refuses a block on it.
    closed = appendable if os.path.basename(target) == os.path.basename(appendable[-1]) \
        else (os.path.basename(target),)
    if any(EDIT_FILE.match(line) and os.path.basename(
            EDIT_FILE.match(line).group(1)) in closed
           for line in edits.split('\n')):
        fail('--write {}: its sections are written as they are, so a block '
             'cannot edit {} itself{}'.format(
                 target, ' or '.join(closed),
                 '; a block on {} goes in --write {}'.format(appendable[-1], appendable[0])
                 if len(closed) > 1 else ''))
    # The sections of a bodies text replace the bodies file after the blocks applied.
    kept = os.path.basename(target) != os.path.basename(appendable[-1]) or not rest.strip()
    found = apply_edits(root, edits, made, appendable, refuse=refused is None,
                        redirect=kept)
    if refused is not None:
        refused += found
    return rest


def edit_refusal(root, target, path, generated_dirs):
    """Why a file may not be edited, or None."""
    rel = os.path.relpath(path, root).replace(os.sep, '/')
    try:
        inside = os.path.commonpath([os.path.normcase(path), os.path.normcase(root)]) \
            == os.path.normcase(root)
    except ValueError:
        inside = False
    if not inside:
        return 'the file is outside the project root {}'.format(root)
    if not os.path.isfile(path) and rel != fill_markers.FIX_FILE:
        return 'no such file. --write writes a whole file; a file of your own is an entry ' \
               'of design.json "sources"'
    if rel == 'worksheet.txt':
        return 'the generator rewrites it on every generation: change design.json or bodies.txt'
    for where, what in generated_dirs:
        if rel.startswith(where.rstrip('/') + '/'):
            return 'it is generated from {}: change that instead'.format(what)
    if body_names(path) is not None:
        return WRITTEN_FROM_BODIES
    return None


def body_names(path):
    """The section names of the bodies a source file is written from, or None when
    no body or marker of bodies.txt is in it."""
    if not path.endswith(('.cpp', '.hpp', '.h')) or not os.path.isfile(path):
        return None
    with open(path, encoding='utf-8', errors='replace') as handle:
        text = handle.read()
    if not GENERATED_SOURCE.search(text):
        return None
    names = []
    for line in text.split('\n'):
        found = fill_markers.BODY_OPEN.search(line) or fill_markers.MARKER.search(line)
        if found and found.group(1) not in names:
            names.append(found.group(1))
    return names


def section_above(text, at):
    """The "== <section>" name of a bodies text that holds the character at, or None."""
    for line in reversed(text[:at].split('\n')):
        found = fill_markers.HEADER.match(line)
        if found:
            return found.group(1)
    return None


def body_columns(text, old, new):
    """old and new moved left to the column the bodies text holds those lines at, which
    is left of the source file when a body is written from column one."""
    stripped = [line.strip() for line in old]
    first = next((index for index, line in enumerate(stripped) if line), None)
    lines = text.split('\n')
    starts = [index for index in range(len(lines) - len(old) + 1)
              if [line.strip() for line in lines[index:index + len(old)]] == stripped]
    if first is None or len(starts) != 1:
        return old, new
    have, got = old[first], lines[starts[0] + first]
    cut = (len(have) - len(have.lstrip())) - (len(got) - len(got.lstrip()))
    if cut <= 0:
        return old, new
    move = [line[min(cut, len(line) - len(line.lstrip())):] for line in old + new]
    return move[:len(old)], move[len(old):]


def bodies_refusal(bodies, names, why):
    """The refusal of a block for a source written from bodies, naming its sections."""
    return 'it is written from {}, its sections {}; {}. A whole section goes in fix.txt' \
        .format(bodies, ', '.join('"== {}"'.format(name) for name in names) or 'none', why)


def json_compact(text):
    """The text without the whitespace outside JSON strings, and for each character
    kept, its index in the text."""
    kept, where, quoted, escaped = [], [], False, False
    for index, char in enumerate(text):
        if quoted:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char.isspace():
            continue
        kept.append(char)
        where.append(index)
    return ''.join(kept), where


def replace_json(text, old, new):
    """Replaces old once, compared without the whitespace outside strings, or None."""
    compact, where = json_compact(text)
    wanted = json_compact('\n'.join(old))[0]
    if not wanted or compact.count(wanted) != 1:
        return None
    start = compact.index(wanted)
    first, last = where[start], where[start + len(wanted) - 1] + 1
    return text[:first] + '\n'.join(new).strip() + text[last:]


JSON_NAME = re.compile(r'"name"\s*:\s*"([^"]*)"')


def json_owner(lines, index):
    """The "name" of the nearest JSON object above line index that holds it, or None."""
    depth = len(lines[index]) - len(lines[index].lstrip())
    for line in reversed(lines[:index]):
        found = JSON_NAME.search(line)
        if found and len(line) - len(line.lstrip()) < depth:
            return found.group(1)
    return None


def many_places(count, lines, at, json_file):
    """The refusal of search lines found count times, at those line indexes."""
    places = []
    for index in at[:6]:
        owner = json_owner(lines, index) if json_file else None
        places.append('{}{}'.format(index + 1, ' in "{}"'.format(owner) if owner else ''))
    named = json_file and any(' in ' in place for place in places)
    return ('its search lines appear {} times (line {}): add a line around them that only '
            'one place has{}'.format(count, ', '.join(places),
                                     ', such as the "name" line of the one to change'
                                     if named else ''))


def replace_once(text, old, new, json_file=False):
    """Returns (text, note) with old replaced by new, or (None, why). In a JSON file the
    lines also match with the whitespace outside strings ignored."""
    if not any(line.strip() for line in old):
        return None, 'its search lines are empty. --write writes a whole file'
    found = text.count('\n'.join(old))
    if found == 1:
        return text.replace('\n'.join(old), '\n'.join(new), 1), ''
    lines = text.split('\n')
    if found > 1:
        wanted, at, start = '\n'.join(old), [], text.find('\n'.join(old))
        while start >= 0:
            at.append(text.count('\n', 0, start))
            start = text.find(wanted, start + 1)
        return None, many_places(found, lines, at, json_file)
    size = len(old)
    stripped = [line.strip() for line in old]
    starts = [index for index in range(len(lines) - size + 1)
              if [line.strip() for line in lines[index:index + size]] == stripped]
    if len(starts) == 1:
        index = starts[0]
        return '\n'.join(lines[:index] + new + lines[index + size:]), \
            ' (matched ignoring spaces at the ends of lines)'
    if len(starts) > 1:
        return None, many_places(len(starts), lines, starts, json_file)
    if json_file:
        result = replace_json(text, old, new)
        if result is not None:
            return result, ' (matched ignoring the layout of the JSON)'
    if new and any(line.strip() for line in new) and text.count('\n'.join(new)) == 1:
        return None, ('its search lines are not in the file and its replacement is: it was '
                      'applied before, so leave this block out')
    best, at = 0, -1
    for index in range(len(lines)):
        run = 0
        while run < size and index + run < len(lines) \
                and lines[index + run].strip() == stripped[run]:
            run += 1
        if run > best:
            best, at = run, index
    if best == 0:
        return None, 'its first search line "{}" is in no line of the file'.format(
            old[0].strip()[:80])
    return None, ('from line {}, the file matches its first {} search line(s); line {} '
                  'differs: the file has "{}", the block "{}"'
                  .format(at + 1, best, at + best + 1,
                          lines[at + best].strip()[:80] if at + best < len(lines) else '',
                          stripped[best][:80]))


def section_names(lines):
    """The "== <section>" names of lines that begin with one, or [] otherwise."""
    first = next((line.strip() for line in lines if line.strip()), '')
    if not first.startswith('== '):
        return []
    return [line.strip()[3:].strip() for line in lines if line.strip().startswith('== ')]


# A whole scenario of scenarios.json, given by its name and its JSON object.
SCENARIO_LINE = re.compile(r'^==\s+scenario\s+(\S+)\s*$')


def split_scenarios(text):
    """Splits the "== scenario <name>" objects out of a text.

    Returns ([(name, line, JSON text)], the rest). An object runs to the next "==" line.
    """
    found, rest, current, block = [], [], None, None
    for number, line in enumerate(text.split('\n'), 1):
        hit = SCENARIO_LINE.match(line)
        if hit and block is not None:
            fail('"== scenario {}" of line {} is inside the block of line {}: a scenario is '
                 'no line of a file but a section of its own. End the block with ">>>>>>> '
                 'REPLACE" before it and give "== scenario <name>" and its JSON object after '
                 'the blocks. Nothing was written'.format(hit.group(1), number, block))
        if EDIT_OPEN.match(line):
            block = number
        elif EDIT_CLOSE.match(line):
            block = None
        if hit:
            current = [hit.group(1), number, []]
            found.append(current)
            continue
        if current is not None and EDIT_FILE.match(line):
            current = None
        (current[2] if current is not None else rest).append(line)
    return [(name, line, '\n'.join(body)) for name, line, body in found], '\n'.join(rest)


def apply_scenarios(root, found, bodies):
    """Adds each scenario of found to scenarios.json, or replaces the one of its name,
    or refuses them all and writes nothing."""
    if not found:
        return
    path = os.path.join(root, 'scenarios.json')
    try:
        with open(path, encoding='utf-8') as handle:
            document = json.load(handle)
        listed = document['scenarios']
    except (OSError, ValueError, KeyError, TypeError):
        fail('"== scenario": {} is not a scenario file this tool can add to'.format(path))
    given = []
    for name, line, text in found:
        try:
            scenario = json.loads(text)
        except ValueError as error:
            fail('"== scenario {}" of line {}: its object is not JSON: {}. Nothing was '
                 'written'.format(name, line, error))
        if not isinstance(scenario, dict) or not isinstance(scenario.get('procs'), list):
            fail('"== scenario {}" of line {}: its object needs a "procs" list. Nothing was '
                 'written'.format(name, line))
        if scenario.setdefault('name', name) != name:
            print('   note  "== scenario {}" of line {}: its object said "{}"; the "==" line '
                  'names it'.format(name, line, scenario['name']))
            scenario['name'] = name
        given.append(scenario)
    held = held_lists(path)
    for scenario in given:
        at = next((index for index, old in enumerate(listed)
                   if isinstance(old, dict) and old.get('name') == scenario['name']), None)
        if at is None:
            listed.append(scenario)
        else:
            listed[at] = scenario
        print('== scenario: "{}" {} in scenarios.json'.format(
            scenario['name'], 'added' if at is None else 'replaced'))
    with open(path, 'w', encoding='utf-8', newline='\n') as handle:
        json.dump(document, handle, indent=2)
        handle.write('\n')
    carry_lists(root, path, held, bodies)


# A section line of bodies.txt or fix.txt, which no JSON file holds.
SECTION_LINE = re.compile(r'^==\s+[\w.:]+\s*$')

# The project files a search block is looked up in when the file it names lacks it.
SEARCHED_INPUTS = ('design.json', 'scenarios.json')


def held_elsewhere(root, name, old, appendable):
    """The one other project input that holds the search lines old, or None."""
    others = [other for other in SEARCHED_INPUTS + tuple(appendable[-1:])
              if other != name and other != fill_markers.FIX_FILE]
    found = []
    for other in others:
        path = os.path.join(root, other)
        if not os.path.isfile(path):
            continue
        with open(path, encoding='utf-8') as handle:
            text = handle.read().replace('\r\n', '\n')
        if replace_once(text, old, old, other.endswith('.json'))[0] is not None:
            found.append(other)
    return found[0] if len(found) == 1 else None


def read_text(path):
    """The text of a file with LF line ends, or '' when it cannot be read."""
    try:
        with open(path, encoding='utf-8', newline='') as handle:
            return handle.read().replace('\r\n', '\n')
    except (OSError, ValueError):
        return ''


def json_problem(text):
    """Why text is not JSON, quoting the line around the error, or None when it is."""
    try:
        json.loads(text)
    except ValueError as problem:
        if not isinstance(problem, json.JSONDecodeError):
            return str(problem)
        before = problem.doc[:problem.pos].split('\n')[-1][-60:]
        after = problem.doc[problem.pos:problem.pos + 20].split('\n')[0]
        return '{}, in: {}{}'.format(problem, before, after)
    return None


def apply_edits(root, text, generated_dirs, appendable=None, refuse=True, redirect=True):
    """Applies every --edit block, or refuses them all and writes nothing. A block with
    no search lines adds its lines to the end of a file in appendable. With refuse
    false, the refusals are returned instead of ending the call; [] when all applied.
    With redirect, a block for a source written from the bodies file is applied to the
    bodies file instead."""
    appendable = (fill_markers.FIX_FILE, 'bodies.txt') if appendable is None else appendable
    edits = parse_edits(text, root)
    files, order, refused, notes = {}, [], [], []
    redirected, starts = {}, {}

    def load(path, name):
        """The entry of one file: its text, whether it is CRLF, blocks applied, name."""
        if path not in files:
            raw = ''
            if os.path.isfile(path):
                with open(path, encoding='utf-8', newline='') as handle:
                    raw = handle.read()
            files[path] = [raw.replace('\r\n', '\n'), '\r\n' in raw, 0, name]
            order.append(path)
        return files[path]

    def append(entry, lines):
        body = entry[0] if not entry[0] or entry[0].endswith('\n') else entry[0] + '\n'
        entry[0] = body + '\n'.join(lines) + '\n'
        entry[2] += 1

    for target, start, old, new in edits:
        path = os.path.abspath(target if os.path.isabs(target) else os.path.join(root, target))
        name = os.path.relpath(path, root).replace(os.sep, '/')
        if path not in files and path not in redirected:
            why = edit_refusal(root, target, path, generated_dirs)
            names = body_names(path) if why == WRITTEN_FROM_BODIES else None
            if names is not None and redirect:
                redirected[path] = names
            elif why:
                if names is not None:
                    why = bodies_refusal(appendable[-1], names, 'this call writes {} whole, '
                                         'so change the section there'.format(appendable[-1]))
                refused.append('block of line {}, {}: {}'.format(start, target, why))
                files[path] = None
                continue
        if path in redirected:
            bodies = appendable[-1]
            kept = load(os.path.join(root, bodies), bodies)
            moved, how = replace_once(kept[0], *body_columns(kept[0], old, new))
            if moved is None:
                refused.append('block of line {}, {}: {}'.format(
                    start, name, bodies_refusal(bodies, redirected[path],
                                                'the block was searched there: ' + how)))
                continue
            section = section_above(moved, len(os.path.commonprefix([kept[0], moved])))
            kept[0] = moved
            kept[2] += 1
            notes.append('block of line {}: {} is written from {}, so its search was applied '
                         'to {}{}'.format(start, name, bodies, bodies,
                                          ' section "== {}"'.format(section) if section else ''))
            continue
        entry = load(path, name)
        if entry is None:
            continue
        if not any(line.strip() for line in old) and name in appendable:
            append(entry, new)
            continue
        section = next((line.strip() for line in new if SECTION_LINE.match(line)), None)
        if name.endswith('.json') and section:
            refused.append('block of line {}, {}: its replacement holds "{}", a section '
                           'line, not JSON: end the block with ">>>>>>> REPLACE" before it, '
                           'and the sections follow the blocks'.format(start, name, section))
            continue
        result, why = replace_once(entry[0], old, new, name.endswith('.json'))
        if result is None and name != fill_markers.FIX_FILE:
            elsewhere = held_elsewhere(root, name, old, appendable)
            if elsewhere:
                why += '; these lines are in {}: name that file'.format(elsewhere)
        if result is None and name == fill_markers.FIX_FILE:
            # fix.txt is folded into the bodies and removed by every run, so a search
            # of it is meant for the bodies it went into.
            bodies = appendable[-1]
            kept = load(os.path.join(root, bodies), bodies)
            moved, _ = replace_once(kept[0], old, new)
            if moved is not None:
                kept[0] = moved
                kept[2] += 1
                notes.append('block of line {}: fix.txt is folded into {} by every run, so '
                             'its search was applied to {}'.format(start, bodies, bodies))
                continue
            if section_names(old) and section_names(new) \
                    and set(section_names(old)) <= set(section_names(new)):
                append(entry, new)
                notes.append('block of line {}: fix.txt is folded into {} by every run; its '
                             'replacement is whole sections, sent as fix.txt as they are'
                             .format(start, bodies))
                continue
            why += ('. fix.txt is folded into {} and removed by every run: whole sections go '
                    'in a block with no search lines, and lines inside a body are searched '
                    'in {}'.format(bodies, bodies))
        if result is None:
            refused.append('block of line {}, {}: {}'.format(start, name, why))
            continue
        entry[0] = result
        entry[2] += 1
        starts.setdefault(path, []).append(start)
        if why:
            notes.append('block of line {}{}'.format(start, why))
    for path, lines in starts.items():
        broken = json_problem(files[path][0]) if files[path][3].endswith('.json') else None
        if broken and not json_problem(read_text(path)):
            refused.append('block(s) of line {}, {}: the file they leave is not JSON: {}'
                           .format(', '.join(map(str, lines)), files[path][3], broken))
    if refused:
        if not refuse:
            return refused
        fail('--edit applied nothing, every file is as it was:\n  ' + '\n  '.join(refused))
    scenarios = os.path.join(root, 'scenarios.json')
    held = held_lists(scenarios) if scenarios in order else {}
    for path in order:
        content, crlf, count, name = files[path]
        if not count:
            continue
        with open(path, 'w', encoding='utf-8', newline='\r\n' if crlf else '\n') as handle:
            handle.write(content)
        print('== edit: {}, {} block(s)'.format(name, count))
    for note in notes:
        print('   ' + note)
    if held:
        carry_lists(root, scenarios, held, appendable[-1])
    return []


def held_lists(scenarios):
    """Every expect list and stop line of a scenario file, by the section that fills it."""
    places, _ = fill_markers.expectations_of(scenarios)
    lists = {}
    for name, place in places.items():
        try:
            lists[name] = fill_markers.held_expectations(scenarios, place)
        except (KeyError, IndexError, TypeError, ValueError):
            continue
    return lists


def carry_lists(root, scenarios, before, bodies):
    """Writes each list an edit of the scenario file changed into its section of bodies,
    which the filler writes back into the scenario file."""
    path = os.path.join(root, bodies)
    if not os.path.isfile(path):
        return
    with open(path, encoding='utf-8', newline='') as handle:
        raw = handle.read()
    lines = raw.replace('\r\n', '\n').split('\n')
    owned = {name for name, _ in fill_markers.blocks_of(lines)[1:]}
    after = held_lists(scenarios)
    fixes = []
    for name in sorted(after):
        if name in owned and name in before and after[name] != before[name]:
            fixes += ['== ' + name] + [str(entry) for entry in after[name]] + ['']
    if not fixes:
        return
    folded, replaced, _ = fill_markers.fold(lines, fixes)
    with open(path, 'w', encoding='utf-8', newline='\r\n' if '\r\n' in raw else '\n') as handle:
        handle.write('\n'.join(folded))
    print('   scenarios.json: {} is filled from {}, so the edit is written there too'
          .format(', '.join(replaced), bodies))


def show(lines, tail):
    """Prints the last `tail` lines, or all of them when tail is None.

    The start index is clamped: a negative one counts from the end, which showed a
    log of 15 lines asked for 16 as its last line alone, and said nothing about the
    14 it dropped.
    """
    tail = len(lines) if tail is None else tail
    for line in lines[max(0, len(lines) - tail):]:
        print('   ' + line)
    if len(lines) > tail:
        print('   ... {} earlier line(s) not shown'.format(len(lines) - tail))


NOTES_SHOWN = '.notes-shown'
NOTE_LINE = re.compile(r'^(\s*)(?:note  |table )(\S+)')
# The design notes that ask for a change to design.json, and those this call printed.
CHANGE_NOTE = re.compile(r'is only ever set from its own value|'
                         r'Each of these triggers forwards a request')
CHANGES_ASKED = []
# What a rewritten worksheet changed against the one it replaced.
WORKSHEET_CHANGES = []
# The same changes as one line naming each changed section and its line.
WORKSHEET_POINTER = []
# The most characters one call prints with the worksheet changes written out whole.
OUTPUT_BUDGET = 18000
# The most characters a failing call prints: a harness keeps the first and last 5,000 of a
# failing command.
FAILED_BUDGET = 9500
# The most characters of the failure itself, which has to fall in the kept tail.
FAILED_TAIL = 4800
# The characters a failing step prints besides its log and advice: the FAILED line and
# the lines explain() adds.
FAILED_RESERVE = 400
# The line that stands for a passing scenarios step a failing final check follows.
SCENARIOS_HELD = ('   Every scenario passed; their lines are printed once the final check '
                  'passes too.')


class Counted:
    """A stream that counts the characters written to it."""

    def __init__(self, stream):
        self.stream = stream
        self.written = 0

    def write(self, text):
        self.written += len(text)
        return self.stream.write(text)

    def __getattr__(self, name):
        return getattr(self.stream, name)


def held_stream(extra=0):
    """A stream that keeps what a step prints, counted as following what this call has
    printed so far and `extra` characters more."""
    held = Counted(io.StringIO())
    held.written = getattr(sys.stdout, 'written', 0) + extra
    return held


def scenario_budget():
    """The most characters run_scenarios.py prints when a scenario fails: the whole call
    within FAILED_BUDGET when what it printed before leaves the room, else the failure,
    the FAILED line and the advice within FAILED_TAIL. Each line is printed 3 characters
    in, so a tenth is left for that."""
    pointer = sum(len(line) + 1 for line in WORKSHEET_POINTER)
    room = max(FAILED_TAIL, FAILED_BUDGET - getattr(sys.stdout, 'written', 0) - pointer)
    return (room - len(ADVICE['scenarios']) - FAILED_RESERVE) * 10 // 11


def verdicts_only(text):
    """A passing scenarios step by its command, verdict and summary lines."""
    kept = [line for line in text.splitlines()
            if line.startswith('== ') or run_scenarios.VERDICT_LINE.match(line.strip())
            or run_scenarios.SUMMARY_LINE.match(line.strip())]
    return '\n'.join(kept + [SCENARIOS_HELD]) + '\n'


def shown_changes(budget=OUTPUT_BUDGET, extra=0):
    """The worksheet changes, or their one-line list when printing them whole, with
    `extra` characters still to come, takes the output of this call past `budget`."""
    size = sum(len(line) + 1 for line in WORKSHEET_CHANGES)
    if WORKSHEET_POINTER and getattr(sys.stdout, 'written', 0) + extra + size > budget:
        return WORKSHEET_POINTER
    return WORKSHEET_CHANGES


def collapse_notes(lines, record):
    """The lines with every design note an earlier call printed replaced by one count.

    A note is its "note" or "table" line and the more indented lines under it. The
    digests of the notes printed are kept in `record` for the next call.
    """
    try:
        with open(record, encoding='utf-8') as handle:
            shown = set(handle.read().split())
    except OSError:
        shown = set()
    kept, printed, index, collapsed, where = [], [], 0, 0, None
    while index < len(lines):
        head = NOTE_LINE.match(lines[index])
        if not head:
            kept.append(lines[index])
            index += 1
            continue
        end = index + 1
        while end < len(lines) and lines[end].strip() and \
                len(lines[end]) - len(lines[end].lstrip()) > len(head.group(1)):
            end += 1
        block = '\n'.join(lines[index:end])
        digest = hashlib.sha256(block.encode('utf-8')).hexdigest()[:16]
        printed.append(digest)
        if digest in shown:
            if where is None:
                where = (len(kept), head.group(1))
                kept.append('')
            collapsed += 1
        else:
            kept.extend(lines[index:end])
            if CHANGE_NOTE.search(block) and block not in CHANGES_ASKED:
                CHANGES_ASKED.append(block)
        index = end
    if where is not None:
        kept[where[0]] = '{}note  {} design note(s) unchanged since the last call, not ' \
            'repeated; gen_docs.py --review --spec design.json prints every one' \
            .format(where[1], collapsed)
    try:
        os.makedirs(os.path.dirname(record), exist_ok=True)
        with open(record, 'w', encoding='utf-8') as handle:
            handle.write('\n'.join(printed) + '\n')
    except OSError:
        pass
    return kept


# What a failure is worth printing: the line that names the defect. A build log ends
# with the summary of the tool that gave up, so its last lines carry no diagnostic.
DIAGNOSTIC = re.compile(
    r'(^|[\s:])(error|fatal error|undefined reference|undefined symbol'
    r'|multiple definition)\b'
    r'|^Traceback \(most recent call last\)'
    r'|^\s*error\[\d+/|^\w*(Error|Exception):|error C\d{4}|LNK\d{4}',
    re.IGNORECASE)

# A line that follows a diagnostic and belongs to it: the offending source, the caret,
# a candidate, a note, a traceback frame.
FOLLOWS = re.compile(r'^\s|^\s*\d+\s*\||note:|candidate|required from|in expansion of')

# What a step that passed still has to hand over: a rule the generator reported without
# refusing the document, and a warning a compiler did not stop for. The summary counts
# ("0 errors, 1 warning") are not these, so they are not matched here.
WARNED = re.compile(r'(^|[\s:])warning\[\d+/[A-Z_]+\]:'
                    r'|(^|[\s:])warning:'
                    r'|(^|[\s:])warning C\d{4}:'
                    r'|^CMake Warning', re.IGNORECASE)

# How many warning lines a step that passed prints. A build of a whole tree can hold
# more than a reader needs.
WARNED_BUDGET = 12

# A line a tool prints when it gives up, which names no defect.
GIVING_UP = re.compile(r'\*\*\*|^(g?make|ninja|cmake)(\[\d+\])?:|^Error\s*$'
                       r'|recipe for target|Stop\.$', re.IGNORECASE)


def picked(lines, pattern, budget, context=6, skip=None):
    """The lines matching `pattern`, or None if none do.

    Each match brings the lines under it that belong to it -- the source line, the
    caret, the candidates -- so one finding arrives whole. Matches are taken from
    the first, because a later one is usually a consequence of the first. A finding
    already kept word for word, a header's error in each source including it, is
    kept once. A gap between two matches is one None entry.
    """
    hits = [i for i, line in enumerate(lines)
            if pattern.search(line) and not (skip and skip.search(line))]
    if not hits:
        return None
    kept, last, seen = [], -1, set()
    for i in hits:
        if len(kept) >= budget:
            break
        end = i + 1
        while (end < len(lines) and end - i <= context and FOLLOWS.search(lines[end])
               and not pattern.search(lines[end])):
            end += 1
        finding = tuple(lines[i:end])
        if finding in seen:
            continue
        seen.add(finding)
        start = max(i, last + 1)
        if start > last + 1 and last >= 0:
            kept.append(None)
        kept.extend(lines[start:end])
        last = end - 1
    return kept[:budget]


def diagnostics(lines, budget, context=6):
    """The lines of a log that name a defect, or None if it names none."""
    return picked(lines, DIAGNOSTIC, budget, context, skip=GIVING_UP)


def show_failure(lines, tail):
    """Prints what a failed step said about the defect, and how much was left out.

    With tail None the whole log is printed.
    """
    if tail is None:
        show(lines, tail)
        return
    found = diagnostics(lines, tail)
    if found is None:
        show(lines, tail)
        return
    for line in found:
        print('   ...' if line is None else '   ' + line)
    shown = sum(1 for line in found if line is not None)
    if shown < len(lines):
        print('   ... {} of {} log line(s) shown: the ones naming an error. '
              'The whole log is the same command without this one.'
              .format(shown, len(lines)))


def show_passed(lines, tail):
    """Prints the tail of a step that passed, and first any warning above it.

    The tail is a line count and nothing anchors it to a diagnostic, so a warning the
    step did not fail on is otherwise delivered in part or not at all.
    """
    if tail is None:
        show(lines, tail)
        return
    start = max(0, len(lines) - tail)
    above = picked(lines[:start], WARNED, WARNED_BUDGET, context=4) if start else None
    if above:
        print('   ... {} earlier line(s) naming a warning this step did not stop for:'
              .format(sum(1 for line in above if line is not None)))
        for line in above:
            print('   ...' if line is None else '   ' + line)
    show(lines, tail)


def run(step, command, cwd, kept=2, failed_kept=40, notes=None, build=None, heal=None,
        explain=None, advise=None):
    """One step of the chain, and whether it passed.

    A step that passed prints its last `kept` lines and nothing more: a build log
    that reaches the conversation is re-sent with every later request. A step that
    failed prints the lines of its log that name an error, up to `failed_kept` of
    them, and what to do about it. With `notes`, the design notes printed by an
    earlier call are replaced by one line that counts them. With `build`, a failure
    whose cause is a stale CMake cache in that directory says how to clear it; with
    `heal`, that cache is cleared here and the step runs once more instead. With
    `explain`, a failure also prints the lines it returns for the failed output. With
    `advise`, a text it returns for the failed output replaces the step's advice.
    """
    print('== {}: {}'.format(step, ' '.join(command)))
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    lines = ((result.stdout or '') + (result.stderr or '')).splitlines()
    if result.returncode != 0:
        said = '\n'.join(lines)
        if heal and STALE_CACHE.search(said) and heal(said):
            return run(step, command, cwd, kept, failed_kept, notes, build, heal, explain,
                       advise)

        def failure(tail):
            """The text of the failure, with at most `tail` log lines naming an error."""
            text = io.StringIO()
            with contextlib.redirect_stdout(text):
                show_failure(lines, tail)
                for line in explain(lines) if explain else []:
                    print('   ' + line)
                print('')
                print('FAILED at step "{}", exit {}.'.format(step, result.returncode))
                advice = (advise(lines) if advise else None) or ADVICE.get(step, '')
                if advice:
                    print(advice.format(tools=os.path.dirname(HERE)))
                if build and STALE_CACHE.search(said):
                    print(STALE_ADVICE.format(build=build.replace(os.sep, '/'),
                                              tried=getattr(heal, 'tried', '"{}"'.format(build))))
            return text.getvalue()

        block = failure(failed_kept)
        changes = shown_changes(FAILED_BUDGET, len(block))
        written = getattr(sys.stdout, 'written', 0) + sum(len(line) + 1 for line in changes)
        tail = failed_kept
        while (tail is not None and tail > 8 and len(block) > FAILED_TAIL
               and written + len(block) > FAILED_BUDGET):
            tail = max(8, tail * 2 // 3)
            block = failure(tail)
        for line in changes:
            print(line)
        sys.stdout.write(block)
        return False
    if notes:
        lines = collapse_notes(lines, notes)
    show_passed(lines, kept)
    return True


def build_config(root, build):
    """The configuration a build compiles, and whether the generator holds several.

    A multi-config generator lists CMAKE_CONFIGURATION_TYPES in its cache and is told
    Release; a single-config one compiles CMAKE_BUILD_TYPE, which the project's CMake
    sets to Release when it is empty.
    """
    try:
        with open(os.path.join(root, build, 'CMakeCache.txt'), encoding='utf-8',
                  errors='replace') as handle:
            cache = handle.read()
    except OSError:
        return 'Release', False
    if re.search(r'^CMAKE_CONFIGURATION_TYPES:', cache, re.MULTILINE):
        return 'Release', True
    found = re.search(r'^CMAKE_BUILD_TYPE:\w+=(.*)$', cache, re.MULTILINE)
    return (found.group(1).strip() if found else '') or 'Release', False


# The line a scenario driver prints for a request whose response never arrived.
UNANSWERED = re.compile(r'sent request_(\w+)\(.*\) and awaits response \w+.*\. '
                        r'Nothing arrived for it\.')


def unanswered_triggers(lines, specs):
    """For each request a scenario got no answer to, where a machine trigger of the
    same name is taken, and which of its transitions run no "do"."""
    requests = []
    for line in lines:
        found = UNANSWERED.search(line)
        if found and found.group(1) not in requests:
            requests.append(found.group(1))
    said = []
    if not requests:
        return said
    for spec in specs:
        for machine in gen_docs.listed(gen_docs.load_spec(spec)[0], 'machines'):
            coverage = dict(gen_docs.trigger_coverage(machine))
            for request in requests:
                if request not in coverage:
                    continue
                name = machine.get('name', '?')
                missing = gen_docs.states_without(machine, request)
                where = ', '.join(missing) or 'no state of {} is one'.format(name)
                if any(label.endswith('+') for label in missing):
                    where += ' (+ with every state inside it)'
                said.append('request_{0} reaches machine {1} only when its body calls '
                            'the trigger {0}(). In a state with no transition on "{0}", '
                            'inside none that has one, the trigger takes nothing, returns '
                            'false and sends no answer: {2}.'.format(request, name, where))
                said.append('The states that take it answer only through an action that '
                            'calls response_{}: {} (* the initial state, + also while '
                            'inside it).'.format(request, ', '.join(coverage[request])
                                                 or 'none'))
                bare = gen_docs.moves_without_do(machine, request)
                if bare:
                    said.append('Transitions on "{}" that run no "do": {}.'
                                .format(request, ', '.join(bare)))
    return said


# A source location in a checker or compiler line: file:line, or MSVC's file(line).
LOCATION = re.compile(r'((?:[A-Za-z]:)?[^\s:()"\']+\.(?:cpp|hpp|h|cxx|cc|hh|hxx))'
                      r'(?::(\d+)|\((\d+))')
ERROR_LINE = re.compile(r'\berror\b', re.IGNORECASE)

# Sections listed after a failure, at most.
SECTIONS_SHOWN = 12


# A name the compiler does not know: GCC, Clang, MSVC.
UNDECLARED = (re.compile(r"error: ['\u2018`](\w+)['\u2019`] was not declared in this scope"),
              re.compile(r"error: use of undeclared identifier '(\w+)'"),
              re.compile(r"error C2065: '(\w+)': undeclared identifier"))


def raw_values(node):
    """Every "raw:" value of a design, at any depth."""
    if isinstance(node, dict):
        return [text for value in node.values() for text in raw_values(value)]
    if isinstance(node, list):
        return [text for value in node for text in raw_values(value)]
    return [node[4:]] if isinstance(node, str) and node.startswith('raw:') else []


def raw_member_advice(lines, specs, bodied):
    """The advice for a build whose only compiler errors are names a "raw:" value of the
    design uses and no body declares yet, or None for any other failure."""
    names = []
    for line in lines:
        if not (LOCATION.search(line) and ERROR_LINE.search(line)):
            continue
        found = [pattern.search(line) for pattern in UNDECLARED]
        found = [match.group(1) for match in found if match]
        if not found:
            return None
        if found[0] not in names:
            names.append(found[0])
    raw = set()
    for spec in specs:
        try:
            with open(spec, encoding='utf-8') as handle:
                values = raw_values(json.load(handle))
        except (OSError, ValueError):
            continue
        for value in values:
            raw.update(re.findall(r'[A-Za-z_]\w*', value))
    if not names or any(name not in raw for name in names):
        return None
    said = ('{} {} named by a "raw:" value of the design and declared by no body: the '
            '*_state section of the class that runs it declares {}.'
            .format(', '.join(names), 'is' if len(names) == 1 else 'are',
                    'it' if len(names) == 1 else 'them'))
    if not bodied:
        return (said + ' This build fails only until the bodies are written: read '
                'worksheet.txt and send them, that section included, as the bodies call.')
    return said + ' ' + EDIT_HOW


def body_sections(root, bodies, lines):
    """The section of bodies that holds each error line inside a filled body, as the
    lines that list them, or nothing when no error line is inside one."""
    src = os.path.realpath(os.path.join(root, 'src'))
    sources = app_sources(src)
    owners = {}
    spans = {}
    for rel, path in sources.items():
        try:
            with open(path, encoding='utf-8') as handle:
                text = handle.read().splitlines()
        except OSError:
            continue
        found, name, first = [], None, 0
        for number, line in enumerate(text, 1):
            opened = fill_markers.BODY_OPEN.search(line)
            marker = opened or fill_markers.MARKER.search(line)
            if marker:
                owners.setdefault(marker.group(1), set()).add(rel)
            if opened:
                name, first = opened.group(1), number
            elif name and fill_markers.BODY_END.search(line):
                found.append((first, number, name))
                name = None
        spans[rel] = found
    hits = {}
    for line in lines:
        if not ERROR_LINE.search(line):
            continue
        for match in LOCATION.finditer(line):
            path = match.group(1)
            if not os.path.isabs(path):
                path = os.path.join(root, path)
            try:
                rel = os.path.relpath(os.path.realpath(path), src).replace(os.sep, '/')
            except ValueError:
                continue
            number = int(match.group(2) or match.group(3))
            for first, last, name in spans.get(rel, ()):
                if first < number < last:
                    if len(owners.get(name, ())) > 1:
                        name = '{}:{}'.format(os.path.basename(rel), name)
                    where = hits.setdefault(name, {}).setdefault(os.path.basename(rel), [])
                    if number not in where:
                        where.append(number)
                    break
    if not hits:
        return []
    said = ['The error lines inside a body, by the {} section that holds it; a section '
            'sent as {} replaces that body:'.format(os.path.basename(bodies),
                                                    fill_markers.FIX_FILE)]
    for name, where in list(hits.items())[:SECTIONS_SHOWN]:
        said.append('  == {}   ({})'.format(name, '; '.join(
            '{}:{}'.format(base, ', '.join(str(number) for number in numbers))
            for base, numbers in where.items())))
    if len(hits) > SECTIONS_SHOWN:
        said.append('  ... and {} more section(s)'.format(len(hits) - SECTIONS_SHOWN))
    return said


# What update_cmake prints when it takes a document's line out.
PRUNED = re.compile(r'^removed\s+\w+\(\s*\S+\s+(\S+?)\s*\)')


def documents_of(specs, outdir):
    """The .siml, the .fsml and the .dtml the specs name, as paths under outdir, and
    the .fsml each machine hosts, as its "submachines" spell them."""
    interfaces, machines, shared_types, hosted = [], [], [], []
    documents = [gen_docs.load_spec(spec)[0] for spec in specs]
    gen_docs.settle_submachines([entry for document in documents
                                 for entry in gen_docs.listed(document, 'machines')])
    designed = set(entry.get('name') for document in documents
                   for entry in document.get('machines') or [])
    for document in documents:
        for entry in document.get('interfaces') or []:
            interfaces.append(os.path.join(outdir, entry['name'] + '.siml'))
        for entry in document.get('machines') or []:
            machines.append(os.path.join(outdir, entry['name'] + '.fsml'))
            for inner in entry.get('submachines') or []:
                if not isinstance(inner, dict):
                    continue
                path = inner.get('path')
                if not path and inner.get('name') in designed:
                    path = os.path.join(outdir, inner['name'] + '.fsml')
                if isinstance(path, str):
                    hosted.append(os.path.normpath(path))
        shared = document.get('datatypes') or {}
        if shared.get('name') and (shared.get('declare') or shared.get('includes')):
            shared_types.append(os.path.join(outdir, shared['name'] + '.dtml'))
    return interfaces, machines, shared_types, list(dict.fromkeys(hosted))


# The shape of a "programs" block, printed where a design of several services meets it.
PROGRAMS_SHAPE = '''  "programs": [
    {"name": "server", "components": [{"provides": "StockService"},
                                      {"provides": "PaymentService"}]},
    {"name": "desk", "components": [{"provides": "OrderService",
                                     "uses": ["StockService", "PaymentService"]}]},
    {"name": "client", "components": [{"drives": "OrderService"}]}]
  A program is an executable. A component provides one service, drives the scenario
  (the "steps" of that service), or watches one; "roles": ["a", "b"] on a provider runs
  named instances of it, and "role" or {"service": ..., "role"/"roles": ...} in "uses"
  picks the instance a consumer talks to. "uses" gives any component a client member of
  each used provider, with every answer, update and broadcast a worksheet section.'''


def programs_of(specs):
    """The "programs" block of the specs, or an empty list.

    A block is always used: its program, component and role names are the directories,
    executables and roles of the application.
    """
    found = []
    for spec in specs:
        found += gen_docs.load_spec(spec)[0].get('programs') or []
    return found


def programs_present(root, programs):
    """0 when no program has its main.cpp yet, 2 when every one has, 1 otherwise."""
    present = [os.path.isfile(os.path.join(root, 'src', program.get('name', ''), 'main.cpp'))
               for program in programs if isinstance(program, dict)]
    return 2 if present and all(present) else (1 if any(present) else 0)


def built_machines(machines, hosted):
    """The machines an application can drive: a hosted one runs inside its host."""
    return [path for path in machines if os.path.normpath(path) not in hosted]


def drop_placeholders(root, changed, wanted):
    """Remove a document whose CMake line was just pruned.

    Nothing builds it any more, so it is the scaffold's placeholder and only invites
    a read. The file is removed only when this call removed its line and no spec
    names it, so a document of the caller's own is never touched.
    """
    keep = set(os.path.normcase(os.path.normpath(path)) for path in wanted)
    dropped = []
    for entry in changed or []:
        found = PRUNED.match(entry)
        if not found:
            continue
        relative = found.group(1)
        if os.path.normcase(os.path.normpath(relative)) in keep:
            continue
        path = os.path.join(root, relative)
        if not os.path.isfile(path):
            continue
        os.remove(path)
        dropped.append(relative.replace('\\', '/'))
    return dropped


def mode_of(root, given):
    """ipc or local: what the project was scaffolded as.

    Taken from the generated "smoke" scenario of scenarios.json, which names one
    process for a local project and two for an ipc one, so the mode is never asked
    for twice. A scenario of the author's own may stand before it.
    """
    if given:
        return given
    try:
        with open(os.path.join(root, 'scenarios.json'), encoding='utf-8') as handle:
            scenarios = json.load(handle)['scenarios']
        procs = next((s for s in scenarios if s.get('name') == 'smoke'), scenarios[0])['procs']
        return 'local' if len(procs) < 2 else 'ipc'
    except (ValueError, OSError, KeyError, IndexError, TypeError):
        return 'ipc'


def app_present(root, document):
    """How much of the application of this document src/ already holds: 0, 1 or 2.

    Counted by the generated base headers the sources include, wherever they are
    and whatever they are called, so a project that renamed or split its files is
    still recognised. A scaffold's sources name another service and count 0.
    """
    stem = os.path.basename(document).rsplit('.', 1)[0]
    wanted = {'{}ProviderBase.hpp'.format(stem), '{}ConsumerBase.hpp'.format(stem)}
    found = set()
    source_root = os.path.join(root, 'src')
    generated = os.path.join(source_root, gen_skeleton.GENERATED_DIR)
    for folder, dirs, files in os.walk(source_root):
        dirs[:] = [d for d in dirs if d != 'build']
        for name in files:
            if not name.endswith(('.cpp', '.hpp', '.h', '.cc', '.cxx')):
                continue
            if (folder + os.sep).startswith(generated + os.sep) and \
                    not name.endswith(gen_skeleton.GENERATED + '.hpp'):
                continue
            with open(os.path.join(folder, name), encoding='utf-8', errors='ignore') as handle:
                text = handle.read()
            found |= set(header for header in wanted if header in text)
    return len(found)


APP_STAMP = '.app-design'
# The sources the last generation wrote, a JSON list of paths under src/.
APP_FILES = '.app-files'


def design_digest(specs):
    """One digest of every spec's content, in order."""
    digest = hashlib.sha256()
    for spec in specs:
        with open(spec, 'rb') as handle:
            digest.update(handle.read())
    return digest.hexdigest()


def sources_digest(root):
    """One digest of every application source under src/, by path and content."""
    digest = hashlib.sha256()
    source_root = os.path.join(root, 'src')
    for folder, dirs, files in os.walk(source_root):
        dirs[:] = sorted(d for d in dirs if d not in ('services', 'build'))
        for name in sorted(files):
            if name.endswith(('.cpp', '.hpp', '.h', '.cc', '.cxx')):
                path = os.path.join(folder, name)
                digest.update(os.path.relpath(path, source_root).encode('utf-8'))
                with open(path, 'rb') as handle:
                    digest.update(handle.read())
    return digest.hexdigest()


def read_stamp(root, build):
    """The design digest and the sources digest of the last generation, or None."""
    try:
        with open(os.path.join(root, build, APP_STAMP), encoding='utf-8') as handle:
            lines = handle.read().split()
    except OSError:
        return None, None
    return (lines[0] if lines else None), (lines[1] if len(lines) > 1 else None)


def app_untouched(root, build):
    """True when src/ is exactly what the last generation wrote."""
    _design, sources = read_stamp(root, build)
    return sources is not None and sources == sources_digest(root)


def app_older_than(root, build, specs):
    """True when the design changed after src/ was last generated from it.

    The digest written by the last generation answers it. A build directory without
    one falls back to the times: a spec newer than every application source.
    """
    if not specs:
        return False
    design, _sources = read_stamp(root, build)
    if design is not None:
        return design != design_digest(specs)
    newest = 0.0
    for folder, dirs, files in os.walk(os.path.join(root, 'src')):
        dirs[:] = [d for d in dirs if d not in ('services', 'build')]
        for name in files:
            if name.endswith(('.cpp', '.hpp', '.h', '.cc', '.cxx')):
                newest = max(newest, os.path.getmtime(os.path.join(folder, name)))
    return newest > 0 and max(os.path.getmtime(spec) for spec in specs) > newest


# The sources as the last generation wrote them, before any body, and the sections of
# bodies.txt the last fill applied. Together they tell a body edited in a source from
# one edited in bodies.txt.
PRISTINE = 'pristine'
APPLIED = '.bodies-applied.json'


def app_sources(base):
    """Every application source under base, by path relative to it."""
    found = {}
    for folder, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in ('services', 'build'))
        for name in sorted(files):
            if name.endswith(('.cpp', '.hpp', '.h')):
                path = os.path.join(folder, name)
                found[os.path.relpath(path, base).replace(os.sep, '/')] = path
    return found


def keep_pristine(root, build):
    """Copies src/ as just generated, so a later call can find the bodies in it."""
    target = os.path.join(root, build, PRISTINE)
    shutil.rmtree(target, ignore_errors=True)
    for rel, path in app_sources(os.path.join(root, 'src')).items():
        os.makedirs(os.path.dirname(os.path.join(target, rel)), exist_ok=True)
        shutil.copyfile(path, os.path.join(target, rel))


def keep_applied(root, build, bodies):
    """Records the sections of bodies.txt a fill has just applied."""
    path = os.path.join(root, bodies)
    sections = fill_markers.read_bodies(path) if worksheet_has_code(path) else []
    os.makedirs(os.path.join(root, build), exist_ok=True)
    with open(os.path.join(root, build, APPLIED), 'w', encoding='utf-8') as handle:
        json.dump({name: body for name, body in sections}, handle)


def dedent(lines):
    """The lines without their common indentation and trailing spaces."""
    lines = [line.rstrip() for line in lines]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    pads = [len(line) - len(line.lstrip()) for line in lines if line]
    cut = min(pads) if pads else 0
    return [line[cut:] for line in lines]


def source_bodies(pristine, current):
    """{marker: (body lines, first, end, pad)} found in current where pristine holds the
    marker, first and end bounding an unanchored body in current (None when anchored),
    pad the marker's indentation; and the count of lines changed, removed or added
    outside every body found, blank lines not counted. A body the generator wrote filled counts as a marker, and is found only
    once it differs from what the generator wrote."""
    lines = current.splitlines()
    plain = pristine.splitlines()
    mapped = {}
    matcher = difflib.SequenceMatcher(None, plain, lines, autojunk=False)
    for tag, i1, i2, j1, _j2 in matcher.get_opcodes():
        if tag == 'equal':
            for offset in range(i2 - i1):
                mapped[i1 + offset] = j1 + offset
    bodies, inside, covered = {}, set(), set()
    for index, line in enumerate(plain):
        hit = fill_markers.MARKER.search(line) or fill_markers.BODY_OPEN.search(line)
        if not hit:
            continue
        last = index
        written = bool(fill_markers.BODY_OPEN.search(line))
        if written:
            last = next((end for end in range(index + 1, len(plain))
                         if fill_markers.BODY_END.search(plain[end])), index)
        while last + 1 < len(plain) and fill_markers.PLACEHOLDER.search(plain[last + 1]):
            last += 1
        inside.update(range(index, last + 1))
        before, after = mapped.get(index - 1), mapped.get(last + 1)
        if before is None or after is None or after <= before:
            continue
        body = lines[before + 1:after]
        span = None
        if body and fill_markers.BODY_OPEN.search(body[0]) \
                and fill_markers.BODY_END.search(body[-1]):
            body = body[1:-1]
        elif any(fill_markers.MARKER.search(text) for text in body):
            continue
        else:
            span = (before + 1, after)
        if written and dedent(body) == dedent(plain[index + 1:last]):
            continue
        bodies[hit.group(1)] = (dedent(body), span, fill_markers.indent_of(line))
        covered.update(range(before + 1, after))
    kept = set(mapped.values())
    edited = sum(1 for index in range(len(plain))
                 if index not in mapped and index not in inside) + \
        sum(1 for index, text in enumerate(lines)
            if index not in kept and index not in covered and text.strip())
    return bodies, edited


def write_section(path, name, body):
    """Replaces the body of one bodies.txt section, or appends the section."""
    lines = fill_markers.read_lines(path) if os.path.isfile(path) else []
    start = next((index for index, line in enumerate(lines)
                  if fill_markers.HEADER.match(line)
                  and fill_markers.section_name(fill_markers.HEADER.match(line)) == name),
                 None)
    if start is None:
        lines += ['== {}'.format(name)] + body
    else:
        end = next((index for index in range(start + 1, len(lines))
                    if fill_markers.HEADER.match(lines[index])), len(lines))
        lines[start + 1:end] = body + ([''] if end < len(lines) else [])
    with open(path, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write('\n'.join(lines) + '\n')


def spelled(sections, rel, marker, name):
    """The key sections holds the body of marker in rel under: name, or the "<file>:marker"
    spelling fill_markers.py also takes for it."""
    if name in sections:
        return name
    for key in sections:
        wanted, _, bare = key.rpartition(':')
        if bare == marker and wanted and ('/' + rel).endswith('/' + wanted):
            return key
    return name


def read_back(root, build, bodies, regenerate=False):
    """Takes every body written or edited in a source into bodies.txt.

    A source body differing from the last generation and the last fill is taken when
    its bodies.txt section did not change since that fill; both changed is refused,
    unless regenerate, where bodies.txt is kept. Returns True when src/ then differs from the last generation in bodies alone.
    """
    base = os.path.join(root, build, PRISTINE)
    if not os.path.isdir(base):
        return False
    try:
        with open(os.path.join(root, build, APPLIED), encoding='utf-8') as handle:
            applied = json.load(handle)
    except (OSError, ValueError):
        applied = {}
    path = os.path.join(root, bodies)
    written = dict(fill_markers.read_bodies(path)) if worksheet_has_code(path) else {}
    pristine = app_sources(base)
    current = app_sources(os.path.join(root, 'src'))
    owners = {}
    for rel, where in pristine.items():
        with open(where, encoding='utf-8') as handle:
            for name in set(hit.group(1) for hit in
                            (fill_markers.MARKER.search(line) or
                             fill_markers.BODY_OPEN.search(line) for line in handle)
                            if hit):
                owners.setdefault(name, []).append(rel)
    clean, taken, both = True, [], []
    for rel, where in sorted(pristine.items()):
        if rel not in current:
            clean = False
            continue
        with open(where, encoding='utf-8') as handle:
            old = handle.read()
        with open(current[rel], encoding='utf-8') as handle:
            new = handle.read()
        if old == new:
            continue
        found, edited = source_bodies(old, new)
        clean = clean and edited == 0
        anchors = []
        for marker, (body, span, pad) in sorted(found.items()):
            name = marker if len(owners.get(marker, ())) < 2 else \
                '{}:{}'.format(os.path.basename(rel), marker)
            name = spelled(written, rel, marker, name)
            section = written.get(name)
            last = applied.get(spelled(applied, rel, marker, name))
            if section is not None and dedent(section) == body:
                if span:
                    anchors.append((span, pad, marker))
                continue
            if last is not None and dedent(last) == body:
                continue
            if section is not None and (last is None or dedent(section) != dedent(last)):
                if not regenerate:
                    both.append('{} ({})'.format(name, rel))
                continue
            write_section(path, name, body)
            taken.append(name)
            if span:
                anchors.append((span, pad, marker))
        if anchors:
            lines = new.splitlines()
            for (first, end), pad, marker in sorted(anchors, reverse=True):
                lines[first:end] = fill_markers.anchored(lines[first:end], pad, marker)
            with open(current[rel], 'w', encoding='utf-8', newline='\n') as handle:
                handle.write('\n'.join(lines) + '\n')
    if both:
        fail('{} changed both in its source and in {} since the last build, so neither '
             'is taken. Keep one: --regenerate keeps the {} section, or delete that '
             'section and the source body is taken.'
             .format(', '.join(both), bodies, bodies))
    if taken:
        print('== bodies: {} body(ies) written in the sources are now sections of {}: '
              '{}'.format(len(taken), bodies, ', '.join(taken)))
    return clean and len(current) == len(pristine)


# The project's own record of which files describe it. Without it a later call
# has no way to know what --spec the first one was given, so it rebuilds the
# application of the previous design and verifies the previous contract.
MANIFEST = 'areg-project.json'


def closing_lines(root, bodies, specs):
    """What to do next, after a build that did not run the scenarios.

    Which call comes next depends on whether a body has been written yet. Naming
    --run while every marker is still open sends the reader to a command that builds
    the same empty bodies again, and the worksheet it has to read first is never
    named: one measured run spent a request working that out for itself.
    """
    same = '  python3 {} {}'.format(
        os.path.join(HERE, 'build_project.py'),
        ' '.join('--spec ' + spec for spec in specs)).replace('  ', ' ')
    changes = shown_changes()
    still_open = gen_skeleton.open_markers(os.path.join(root, 'src'))
    if not still_open:
        return ['Every step passed.'] + changes + [
                'Next, and after every fix, the same command with --run:',
                'it applies the worksheet, builds, runs the scenarios and the final check:',
                '{} --run'.format(same)]
    if worksheet_has_code(os.path.join(root, bodies)):
        names = []
        for path in gen_skeleton.marker_sources(os.path.join(root, 'src')):
            try:
                with open(path, encoding='utf-8') as handle:
                    names += [hit.group(1) for hit in map(gen_skeleton.MARKER.search, handle)
                              if hit]
            except OSError:
                pass
        return ['Every step passed. {} has no body yet for {} marker(s): {}.'
                .format(bodies, still_open, ', '.join(names))] + changes + [
                'Send those sections from {}, and any section you change, as {}; '
                'it is folded into {}. Write, apply, build and run in one call:'
                .format(gen_skeleton.WORKSHEET, fill_markers.FIX_FILE, bodies),
                "{} --write {} --run <<'AREG_EOF'".format(same, fill_markers.FIX_FILE)]
    length = ''
    try:
        with open(os.path.join(root, gen_skeleton.WORKSHEET), encoding='utf-8') as handle:
            length = ' ({} lines)'.format(sum(1 for _ in handle))
    except OSError:
        pass
    holes = len(gen_skeleton.scenario_holes(os.path.join(root, 'scenarios.json')))
    first = ['Every step passed. {} marker(s) are open, so the application does nothing '
             'yet.'.format(still_open + holes)] + changes
    if CHANGES_ASKED:
        first.append('{} design note(s) ask for a change to design.json:'
                     .format(len(CHANGES_ASKED)))
        for block in CHANGES_ASKED:
            first += ['  ' + line.strip() for line in block.splitlines()]
        first.append('If you take one, change design.json and run this command again before '
                     'reading {}: it is rewritten then.'.format(gen_skeleton.WORKSHEET))
    shown = len(changes) > 1
    return first + [
            '{}: {}write every section {} lists into {}, apply it, '
            'build and run the scenarios in one call:'
            .format('Otherwise' if CHANGES_ASKED else 'Next',
                    '' if shown else 'read {}{}{}, then '.format(
                        gen_skeleton.WORKSHEET, length,
                        ', or only what changed' if changes else ''),
                    gen_skeleton.WORKSHEET if shown else 'it', bodies),
            "{} --write {} --run <<'AREG_EOF'".format(same, bodies)]


# The counts in the worksheet notes that move with every marker added or removed.
WORKSHEET_COUNT = re.compile(r'\d+ requests (?:instead|here)')


def worksheet_sections(path):
    """Each section of a worksheet by name as (first line, lines compared, their line
    numbers, the lines as written), the notes before the first section under '', or
    None without a worksheet."""
    try:
        with open(path, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
    except (IOError, OSError):
        return None
    sections, name, where = {'': [1, [], [], []]}, '', ''
    for number, line in enumerate(lines, 1):
        if line.startswith('== '):
            name = line[3:].strip()
            sections[name] = [number, [], [], [line]]
            continue
        if line.startswith('#| ---- '):
            where = line[8:].strip()
            name = 'the notes of ' + where
            sections[name] = [number, [], [], []]
            continue
        if line.startswith('#| ' + gen_skeleton.FILLED_HEAD):
            name = 'the filled list of ' + where
            sections[name] = [number, [], [], []]
        sections[name][1].append(WORKSHEET_COUNT.sub('', line))
        sections[name][2].append(number)
        sections[name][3].append(line)
    for name, entry in sections.items():
        while name and entry[1] and not entry[1][-1].strip():
            entry[1].pop()
    return sections


# The most lines of a rewritten worksheet printed in place of a pointer to them.
WORKSHEET_CHANGE_LINES = 150
# The file under the build directory that holds what a rewritten worksheet changed.
WORKSHEET_CHANGES_FILE = 'worksheet-changes.txt'


def worksheet_changes(before, after, kept=(), pointer=False, written=None):
    """The lines saying what a rewritten worksheet changed, with the changed text when
    it is short and pointer is false, or none. A section in kept is still filled, so its
    absence is no removal. written is (path, lines) of the file holding the changed
    text, which the pointer names."""
    if before is None or after is None:
        return []
    changed, texts = worksheet_diff(before, after, kept)
    if not changed:
        return ['{} is rewritten and reads as before: a reading of it before this change '
                'still holds.'.format(gen_skeleton.WORKSHEET)]
    if not pointer and sum(len(text) for text in texts) <= WORKSHEET_CHANGE_LINES:
        lines = ['{} is rewritten. Against the one before, only these are new or changed, '
                 'and they follow as written; the rest reads as before, so {} is not read '
                 'again:'.format(gen_skeleton.WORKSHEET, gen_skeleton.WORKSHEET)]
        for text in texts:
            lines += text
        return lines + ['-- end of the changes.']
    line = ('{} is rewritten. Against the one before, only these are new or changed: {}. '
            'A reading of it before this change needs only those.'
            .format(gen_skeleton.WORKSHEET, ', '.join(changed)))
    if written:
        line += (' They are written out as they stand in {} ({} lines): read that file '
                 'whole, in one call, instead of {}.'
                 .format(written[0], written[1], gen_skeleton.WORKSHEET))
    return [line]


def write_worksheet_changes(path, before, after, kept=()):
    """Writes what a rewritten worksheet changed to path, as worksheet_changes() prints
    it whole, and returns its line count; with no change it removes path and returns 0."""
    changed, texts = ([], []) if before is None or after is None \
        else worksheet_diff(before, after, kept)
    if not changed:
        if os.path.isfile(path):
            os.remove(path)
        return 0
    lines = ['#| What {} changed in the last design change, each part as it stands there.'
             .format(gen_skeleton.WORKSHEET)]
    for text in texts:
        lines += text
    lines.append('-- end of the changes.')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write('\n'.join(lines) + '\n')
    return len(lines)


def worksheet_diff(before, after, kept=()):
    """What a rewritten worksheet changed: a name for each change, and the lines of each
    as the new worksheet holds them. A section in kept is still filled, so its absence
    is no removal."""
    changed, texts = [], []
    numbers = after[''][2]
    matcher = difflib.SequenceMatcher(None, before[''][1], after[''][1], autojunk=False)
    for tag, old_first, old_last, first, last in matcher.get_opcodes():
        if tag in ('replace', 'insert'):
            start, end = numbers[first], numbers[last - 1]
            changed.append('line {}'.format(start) if start == end
                           else 'lines {}-{}'.format(start, end))
            texts.append(['-- {} of the notes before the first section:'.format(changed[-1])]
                         + after[''][3][first:last])
        elif tag == 'delete':
            changed.append('{} line(s) of the notes after line {} removed'
                           .format(old_last - old_first, numbers[first - 1] if first else 0))
            texts.append(['-- ' + changed[-1]])
    for name in after:
        if name and after[name][1] != (before.get(name) or [0, None])[1]:
            changed.append('{} (line {})'.format(name, after[name][0]))
            texts.append(after[name][3])
    gone = [name for name in before if name and ' ' not in name and name not in after
            and name not in kept]
    if gone:
        changed.append('removed: {}'.format(', '.join(gone)))
        texts.append(['-- removed, so no body is written for them: {}'.format(', '.join(gone))])
    return changed, texts


def worksheet_has_code(path):
    """True when the worksheet names a section and carries a line of code under one."""
    try:
        with open(path, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
    except (IOError, OSError):
        return False
    named = False
    for line in lines:
        if line.startswith('#|'):
            continue
        if line.startswith('== '):
            named = True
        elif named and line.strip():
            return True
    return False


def read_manifest(root):
    """The spec paths this project was last built from, as absolute paths."""
    path = os.path.join(root, MANIFEST)
    try:
        with open(path, encoding='utf-8') as handle:
            named = json.load(handle).get('spec') or []
    except (OSError, ValueError):
        return []
    return [spec if os.path.isabs(spec) else os.path.join(root, spec)
            for spec in named]


def write_manifest(root, specs):
    """Records the spec paths, relative to the project when they are inside it; every
    other key the file holds is kept."""
    named = []
    for spec in specs:
        inside = os.path.relpath(spec, root)
        named.append(spec if inside.startswith(os.pardir) else inside.replace(os.sep, '/'))
    try:
        with open(os.path.join(root, MANIFEST), encoding='utf-8') as handle:
            manifest = json.load(handle)
    except (OSError, ValueError):
        manifest = {}
    manifest = manifest if isinstance(manifest, dict) else {}
    manifest['spec'] = named
    with open(os.path.join(root, MANIFEST), 'w', encoding='utf-8') as handle:
        json.dump(manifest, handle, indent=2)
        handle.write('\n')


def main():
    sys.stdout = Counted(sys.stdout)
    parser = argparse.ArgumentParser(
        description='Generate the documents and the application, then configure and '
                    'build the project.')
    parser.add_argument('--spec', action='append', default=[],
                        help='a gen_docs.py JSON description; pass it once per file')
    parser.add_argument('--root', default='.', help='the project root (default: here)')
    parser.add_argument('--outdir', default=os.path.join('src', 'services'),
                        help='where the documents are written')
    parser.add_argument('--doc', help='the .siml the application is built from '
                                      '(default: the first the specs name)')
    parser.add_argument('--machine', help='the .fsml the provider owns, or its machine '
                                          'name (default: the one the specs name that '
                                          'no other machine hosts)')
    parser.add_argument('--mode', choices=['ipc', 'local'],
                        help='default: read from scenarios.json')
    parser.add_argument('--build', default='build', help='the build directory')
    parser.add_argument('--bodies', default='bodies.txt',
                        help='the bodies applied before the build (default: '
                             'bodies.txt)')
    parser.add_argument('--no-fill', action='store_true',
                        help='do not apply the bodies before the build')
    parser.add_argument('--jobs', type=int, default=DEFAULT_JOBS,
                        help='parallel compile jobs (default: {})'
                             .format(DEFAULT_JOBS))
    parser.add_argument('--run', action='store_true',
                        help='run the scenarios once the build passed, in this '
                             'same call')
    parser.add_argument('--only', metavar='NAME',
                        help='run only the named scenario; implies --run')
    parser.add_argument('--verbose', action='store_true',
                        help='print every line each process wrote; implies --run')
    parser.add_argument('--regenerate', action='store_true',
                        help='write the application again, discarding what is in it')
    parser.add_argument('--no-check', action='store_true',
                        help='skip the contract check')
    parser.add_argument('--write', metavar='FILE', action='append', default=[],
                        help='write standard input to this project file first, then '
                             'run as usual: design.json, bodies.txt or fix.txt and '
                             'its build in one call; input that starts with "== <file>" '
                             'and a block is applied as --edit. Once per call')
    parser.add_argument('--edit', action='store_true',
                        help='read search/replace blocks from standard input and apply '
                             'them first: "== <file>", "<<<<<<< SEARCH", the lines as '
                             'they are, "=======", the new lines, ">>>>>>> REPLACE". '
                             'Several blocks and files per call; one that does not match '
                             'exactly once applies none')
    args = parser.parse_args()
    if args.only or args.verbose:
        args.run = True

    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        fail('no such directory: {}'.format(args.root))
    if len(args.write) > 1:
        fail('--write takes one file per call: standard input holds one file')
    if args.edit and args.write:
        fail('--edit and --write both read standard input: pass --write fix.txt alone, '
             'with the "== <section>" lines and the "== <file>" blocks in one here-document')
    made = [(args.outdir.replace(os.sep, '/'), 'design.json')] \
        if args.spec or read_manifest(root) else []
    made.append((args.build.replace(os.sep, '/'), 'the build'))
    appendable = (fill_markers.FIX_FILE, args.bodies.replace(os.sep, '/'))
    stray = '' if args.edit or args.write else unclaimed_input()
    if stray.strip():
        if not edit_blocks(stray):
            fail('standard input holds {} line(s), and no --write or --edit says where it '
                 'goes: nothing is applied. Send it again with --write <file>, or with --edit '
                 'for search/replace blocks'.format(len(stray.splitlines())))
        print('== edit: standard input is search/replace blocks, applied as --edit')
    if args.edit or stray.strip():
        found, text = split_scenarios(stray if stray.strip() else read_input('--edit'))
        apply_scenarios(root, found, appendable[-1])
        if text.strip() or not found:
            apply_edits(root, text, made, appendable)
    for target in args.write:
        text = read_input('--write')
        refused = []
        if os.path.basename(target) in appendable:
            found, text = split_scenarios(text)
            apply_scenarios(root, found, appendable[-1])
            text = apply_file_blocks(root, target, text, made, appendable, refused)
        elif edit_blocks(text):
            print('== write: the input is search/replace blocks, applied as --edit; {} is not '
                  'replaced'.format(target))
            found, text = split_scenarios(text)
            apply_scenarios(root, found, appendable[-1])
            if text.strip() or not found:
                apply_edits(root, text, made, appendable)
            text = ''
        if text.strip():
            write_input(root, target, text)
        if refused:
            fail('--write {}: {}its "== <file>" blocks applied nothing, every file they name '
                 'is as it was:\n  {}\nSend only those blocks again, corrected: --edit, or '
                 '--write {} with the blocks alone, which keeps the sections there now'
                 .format(target, 'its sections are written; ' if text.strip() else '',
                         '\n  '.join(refused), target))
    for target in appendable:
        path = os.path.join(root, target)
        if args.no_fill or not os.path.isfile(path):
            continue
        with open(path, encoding='utf-8') as handle:
            text = handle.read()
        found, rest = split_scenarios(text)
        apply_scenarios(root, found, appendable[-1])
        rest = apply_file_blocks(root, target, rest, made, appendable)
        if rest != text:
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(rest if rest.endswith('\n') else rest + '\n')
            print('== write: the "== <file>" blocks of {} are applied and taken out of it'
                  .format(target))
    mode = mode_of(root, args.mode)

    # Every input path is resolved once, against the project root, and that one
    # path is what each step uses. The steps do not share a working directory:
    # gen_docs.py runs as a subprocess in the root and documents_of() reads the
    # same files in whichever directory this tool was called from.
    specs = [spec if os.path.isabs(spec) else os.path.join(root, spec)
             for spec in args.spec]
    missing = [spec for spec in specs if not os.path.isfile(spec)]
    if missing:
        fail('no such spec: {}. A relative --spec is resolved against --root {}'
             .format(', '.join(missing), root))
    if specs:
        write_manifest(root, specs)
    else:
        specs = [spec for spec in read_manifest(root) if os.path.isfile(spec)]
        if specs:
            print('== design: {} names {}, so the documents are written from it '
                  'again.'.format(MANIFEST,
                                  ', '.join(os.path.basename(s) for s in specs)))

    if specs:
        command = [PYTHON, os.path.join(HERE, 'gen_docs.py'), '--outdir', args.outdir,
                   '--force', '--chained']
        for spec in specs:
            command += ['--spec', spec]
        if not run('documents', command, root, kept=len(specs) * 8 + 8,
                   notes=os.path.join(root, args.build, NOTES_SHOWN)):
            return 1

    if specs and args.doc is None and not documents_of(specs, args.outdir)[0]:
        print('== application: the design declares no service, so there is no application '
              'to build. Its documents are written: a machine runs in the provider of a '
              'service, or inside a machine that hosts it.')
        return 0

    programs = programs_of(specs) if specs and args.doc is None else []
    document = args.doc
    machine = args.machine
    if machine and not machine.lower().endswith('.fsml'):
        machine = os.path.join(args.outdir, machine + '.fsml')
    if specs and (document is None or machine is None) and not programs:
        interfaces, machines, _shared, hosted = documents_of(specs, args.outdir)
        machines = built_machines(machines, hosted)
        # The application this tool writes is one service and at most one machine.
        # Picking the first of several silently builds a part of the project and
        # calls it the project, so several are named and refused here instead.
        for what, found, option in (('service', interfaces, '--doc'),
                                    ('state machine', machines, '--machine')):
            if len(found) > 1 and (args.doc if option == '--doc' else args.machine) is None:
                fail('this project describes {} {}s: {}. Say which program runs '
                     'which of them with a "programs" block in design.json, and this '
                     'command writes every program; gen_docs.py --example programs '
                     'prints a whole one:\n{}'
                     .format(len(found), what,
                             ', '.join(os.path.basename(f) for f in found),
                             PROGRAMS_SHAPE))
        document = document or (interfaces[0] if interfaces else None)
        machine = machine or (machines[0] if machines else None)
    if document is None:
        found = sorted(glob.glob(os.path.join(root, args.outdir, '*.siml')))
        document = os.path.relpath(found[0], root) if found else None
    if document is None:
        fail('no .siml document: pass --spec, or --doc')

    # The documents the spec describes are the ones the project builds, so the CMake
    # lines follow the spec: a new document gains its line and a dropped one loses it.
    if specs:
        interfaces, machines, shared_types, hosted = documents_of(specs, args.outdir)
        machines = list(dict.fromkeys([os.path.normpath(path) for path in machines]
                                      + hosted))
        wanted = [('addServiceInterface', path) for path in interfaces] + \
                 [('addStateMachine', path) for path in machines]
        changed = gen_skeleton.update_cmake(
            os.path.join(root, 'src', 'CMakeLists.txt'),
            documents=[(fn, os.path.normpath(p).replace('\\', '/')) for fn, p in wanted],
            prune=os.path.normpath(args.outdir).replace('\\', '/'))
        for change in changed or []:
            print('   src/CMakeLists.txt: {}'.format(change))
        for path in drop_placeholders(root, changed,
                                      interfaces + machines + shared_types):
            print('   removed {} -- the placeholder document the spec replaced'
                  .format(path))

    if not args.no_fill and read_back(root, args.build, args.bodies, args.regenerate):
        design, _sources = read_stamp(root, args.build)
        if design is not None:
            with open(os.path.join(root, args.build, APP_STAMP), 'w',
                      encoding='utf-8') as handle:
                handle.write(design + '\n' + sources_digest(root) + '\n')
    present = programs_present(root, programs) if programs else app_present(root, document)
    stale = present == 2 and app_older_than(root, args.build, specs)
    untouched = stale and app_untouched(root, args.build)
    if untouched and not args.regenerate:
        print('== application: {} changed and src/ holds only generated code and '
              'bodies.txt, so it is written again.'.format(', '.join(os.path.basename(s) for s in specs)))
    if args.regenerate or present == 0 or untouched:
        if programs:
            command = [PYTHON, os.path.join(HERE, 'gen_skeleton.py'), '--programs',
                       '--services', args.outdir, '--force']
        else:
            command = [PYTHON, os.path.join(HERE, 'gen_skeleton.py'), '--doc', document,
                       '--app', '--mode', mode, '--force']
        if machine and not programs:
            command += ['--machine', machine]
        for spec in specs:
            command += ['--spec', spec]
        command += ['--manifest', os.path.join(args.build, APP_FILES)]
        before = worksheet_sections(os.path.join(root, gen_skeleton.WORKSHEET))
        if not run('application', command, root, kept=200):
            return 1
        after = worksheet_sections(os.path.join(root, gen_skeleton.WORKSHEET))
        filled = fill_markers.expectations_of(os.path.join(root, 'scenarios.json'))[0]
        held = '{}/{}'.format(args.build.replace(os.sep, '/').rstrip('/'),
                              WORKSHEET_CHANGES_FILE)
        count = write_worksheet_changes(os.path.join(root, held), before, after, filled)
        written = (held, count) if count else None
        WORKSHEET_CHANGES[:] = worksheet_changes(before, after, filled, written=written)
        WORKSHEET_POINTER[:] = worksheet_changes(before, after, filled, pointer=True,
                                                 written=written)
        keep_pristine(root, args.build)
        if specs:
            os.makedirs(os.path.join(root, args.build), exist_ok=True)
            with open(os.path.join(root, args.build, APP_STAMP), 'w',
                      encoding='utf-8') as handle:
                handle.write(design_digest(specs) + '\n' + sources_digest(root) + '\n')
    elif present == 1:
        print('== application: src/ holds only part of the application of {}, so it is '
              'kept as it is.'.format(os.path.basename(document)))
        print('   --regenerate writes the whole application again and discards what is '
              'in it.')
    elif stale:
        print('== application: kept src/ as it is, but {} changed after src/ was generated from it.'
              .format(', '.join(os.path.basename(spec) for spec in specs)))
        print('   A request, action or step added since has no marker in it, and one')
        print('   removed still has. --regenerate writes src/ again from the design and')
        print('   bodies.txt puts every body back; code outside the markers is not kept.')
    else:
        print('== application: kept src/ as it is. --regenerate writes it again.')

    # bodies.txt is the source of the bodies, so it is applied on every call: a
    # section changed since the last one is written, and a --regenerate that reset the
    # sources gets every body back. Filling the same body twice writes the same file.
    worksheet = os.path.join(root, args.bodies)
    fix = os.path.join(os.path.dirname(worksheet), fill_markers.FIX_FILE)
    if not args.no_fill and (worksheet_has_code(worksheet) or os.path.exists(fix)):
        # src/ that holds only generated code and bodies.txt stays regenerable: the stamp
        # takes the filled sources, and a later design change writes src/ again by itself.
        filled_only = app_untouched(root, args.build)
        if not run('worksheet',
                   [PYTHON, os.path.join(HERE, 'fill_markers.py'),
                    '--bodies', args.bodies],
                   root, kept=3):
            return 1
        keep_applied(root, args.build, args.bodies)
        if filled_only:
            design, _sources = read_stamp(root, args.build)
            with open(os.path.join(root, args.build, APP_STAMP), 'w',
                      encoding='utf-8') as handle:
                handle.write(design + '\n' + sources_digest(root) + '\n')

    # The scaffold pass allows an open marker: the generated files are promised to
    # compile and run as written, and a marker is where a body goes. The final pass
    # after the scenarios does not.
    if not args.no_check:
        if not run('contract',
                   [PYTHON, os.path.join(HERE, 'check_contract.py'), '.', '--strict',
                    '--allow-todo'],
                   root, kept=1, explain=lambda lines: body_sections(root, args.bodies, lines)):
            return 1

    # The first build compiles the framework itself, which is minutes rather than
    # seconds.
    if not os.path.isdir(os.path.join(root, args.build)):
        print('== the first build compiles the framework too, so it takes minutes.')
        print('   A timeout here is the command timeout, not a failure of the build:')
        print('   every step is incremental, so running this again continues from')
        print('   where it stopped. Nothing is lost and nothing is done twice. If the')
        print('   call was moved to the background, wait for it and start no second one.')
    if not run('configure', ['cmake', '-B', args.build], root, kept=3,
               build=args.build, heal=stale_healer(root, args.build)):
        return 1
    config, several = build_config(root, args.build)
    print('   builds {}'.format(config))
    if not run('build',
               ['cmake', '--build', args.build, '-j', str(args.jobs)]
               + (['--config', config] if several else []), root, kept=3,
               explain=lambda lines: body_sections(root, args.bodies, lines),
               advise=lambda lines: raw_member_advice(
                   lines, specs, os.path.isfile(os.path.join(root, args.bodies)))):
        return 1

    print('')
    print('generated headers: {}/generate/{}/ -- already on the include path.'
          .format(args.build, args.outdir.replace(os.sep, '/')))
    print('   Include one by the path it mirrors, for example #include "{}/X.hpp".'
          .format(args.outdir.replace(os.sep, '/')))
    print('   Nothing else is written there and none of it is yours to edit.')

    if args.run:
        print('')
        # run_scenarios.py refuses a build older than the newest source, because a
        # run of the previous program reads as a logic fault. That guard is for a
        # hand-run after an edit. Here the build above has just succeeded in this
        # same command, so there is nothing older to refuse: a source whose time
        # moved without its content moving -- a checkout, a copy, a regeneration --
        # leaves the compiler with nothing to relink and the binary with its old
        # time, and the guard would then refuse the build it was given, every time,
        # with no command able to clear it.
        # A passing run prints whole: the report is written from it. A failing one fits
        # scenario_budget(), and a passing one is held until the final check has run.
        scenarios = [PYTHON, os.path.join(HERE, 'run_scenarios.py'),
                     '--build', os.path.join(args.build, 'bin'), '--stale-ok',
                     '--keep', os.path.join(args.build, 'scenarios')]
        if args.only:
            scenarios += ['--only', args.only]
        if args.verbose:
            scenarios.append('--verbose')
        else:
            scenarios += ['--budget', str(scenario_budget())]
        held = held_stream()
        with contextlib.redirect_stdout(held):
            passed = run('scenarios', scenarios, root, kept=None, failed_kept=None,
                         explain=lambda lines: unanswered_triggers(lines, specs))
        said = held.stream.getvalue()
        if passed and not args.no_check:
            brief = verdicts_only(said)
            checked = held_stream(len(brief) + 1)
            with contextlib.redirect_stdout(checked):
                print('')
                passed = run('final',
                             [PYTHON, os.path.join(HERE, 'check_contract.py'), '.',
                              '--strict'],
                             root, kept=1,
                             explain=lambda lines: body_sections(root, args.bodies, lines))
            said = (said if passed else brief) + checked.stream.getvalue()
        if not passed:
            sys.stdout.write(said)
            return 1
        again = False if args.only else record_pass(root, args.build)
        verdict = [''] + passed_lines(args.build, args.only, again)
        for line in shown_changes(extra=len(said) + sum(len(line) + 1 for line in verdict)):
            print(line)
        sys.stdout.write(said)
        for line in verdict:
            print(line)
        return 0

    print('')
    for line in closing_lines(root, args.bodies, args.spec):
        print(line)
    return 0


if __name__ == '__main__':
    sys.exit(main())
