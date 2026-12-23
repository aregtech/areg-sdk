#!/usr/bin/env python3
"""Fill every TODO(you) marker of a project from one bodies file, and rewrite a body
it has already filled.

    python3 fill_markers.py --bodies bodies.txt [--src src] [--dry-run]

gen_skeleton.py writes worksheet.txt with a section per open marker. The bodies file
repeats the "== <marker>" line of each section it fills, with the code that
replaces that marker's line under it:

    == provider_state
        uint32_t mLevel{ 0 };
    == request_fill
        set_level( level() + amount );

A line starting with "#|" is furniture of the worksheet and is dropped. Every
other line under a "==" is code and travels as written, so a comment in a body
is "//" and a line starting with "#" has to be a preprocessor directive. A
section with no code under it stays open and nothing is written for it: one pass
fills what it knows, a later pass the rest.

A section named again with code under it replaces the earlier one; the report
names each one. A repair is written to fix.txt beside the bodies file, in one
call: each of its sections with code replaces the section of that name in the
bodies file, or is added to it, and fix.txt is removed once every section applies.

A name that matches no marker, an ambiguous name and a "#" line that is no
directive are all refused before anything is written: either every section
applies or none does.
"""
import argparse
import difflib
import json
import os
import re
import sys

HEADER = re.compile(r'^==\s+([A-Za-z_]\w*(?:\.\w+)?(?::[A-Za-z_][\w-]*)?|[A-Za-z_][\w-]*)\s*$')
MARKER = re.compile(r'//\s*TODO\(you\)\s+([A-Za-z_][\w]*)\s*:\s*(.*?)\s*$')

# A filled body keeps its name. These two lines stand where the marker stood, so the
# same section of the worksheet addresses the body again after it is written.
BODY_OPEN = re.compile(r'//\s*body\(you\)\s+(?:[\w.]+:)?([A-Za-z_][\w]*)\s*$')
BODY_END = re.compile(r'//\s*end\(you\)\s+(?:[\w.]+:)?([A-Za-z_][\w]*)\s*$')


def anchored(body, pad, slot):
    """The body between the two lines that name it, by its marker name alone."""
    slot = slot.rpartition(':')[2]
    return ([pad + '// body(you) {}'.format(slot)] + list(body) +
            [pad + '// end(you) {}'.format(slot)])


# A line gen_skeleton.py wrote only so the skeleton runs before its marker is filled.
# It belongs to the marker above it, so filling that marker takes it away too. A line
# after a marker that carries no tag is real code and is left alone.
PLACEHOLDER = re.compile(r'//\s*placeholder\(you\)')

# A run that filled most of its markers does not need the rest listed in full.
SHOWN = 8

# The sections named again in the bodies file, whose later copy replaced the earlier.
REPEATED = []

# The repair file, beside the bodies file unless --fix names another.
FIX_FILE = 'fix.txt'

# A call on the owner a client forwards an arrival to.
OWNER_CALL = re.compile(r'\bmOwner\s*\.\s*([A-Za-z_]\w*)\s*\(')


def fail(message):
    # Output already printed is flushed first: stdout is block-buffered into a
    # pipe, so without this the error reaches the reader before the lines it is
    # about.
    sys.stdout.flush()
    sys.stderr.write('fill_markers: {}\n'.format(message))
    sys.exit(2)


# The worksheet's own furniture. No C++ line begins this way, so a body never loses
# one, and a note the author writes in the style of these is caught below instead.
NOTE = '#|'

# What a line of a body may be when it begins with a hash. Anything else there was
# meant as a comment, and C++ has no such comment.
DIRECTIVE = re.compile(r'^\s*#\s*(include|define|undef|if|ifdef|ifndef|elif|else|'
                       r'endif|pragma|error|warning|line)\b')


def note(line):
    """True for a line of the worksheet's own furniture, never code of a body."""
    return line.startswith(NOTE)


def unquoted(text):
    """The pattern a line holds: a JSON string literal, a trailing comma allowed, is decoded."""
    if len(text) < 2 or not text.startswith('"'):
        return text
    try:
        value = json.loads(text[:-1] if text.endswith(',') else text)
    except ValueError:
        return text
    return value if isinstance(value, str) else text


def read_lines(path):
    """The lines of a bodies file, or a refusal that says how to write it."""
    try:
        with open(path, encoding='utf-8') as handle:
            return handle.read().splitlines()
    except (IOError, OSError) as problem:
        if not os.path.exists(path):
            fail('{} does not exist. It is yours to write, in one call: a "== <marker>" '
                 'line per section of worksheet.txt, each with its code under it'
                 .format(path))
        fail('cannot read {}: {}'.format(path, problem))


def section_name(found):
    """The marker a HEADER match names: a "-" in the name is "_", as in a scenario's slots."""
    head, colon, name = found.group(1).rpartition(':')
    if not colon and '.' in name:
        return name
    return head + colon + re.sub(r'-+', '_', name)


def blocks_of(lines):
    """The lines as [[name, lines]], the header line included; the first name is None."""
    blocks = [[None, []]]
    for line in lines:
        found = None if note(line) else HEADER.match(line)
        if found:
            blocks.append([section_name(found), [line]])
        else:
            blocks[-1][1].append(line)
    return blocks


def same_marker(one, other):
    """True when two section names differ only in that one names its file and the other
    does not."""
    if not one or not other or one == other:
        return False
    first, _, bare = one.rpartition(':')
    second, _, also = other.rpartition(':')
    return bare == also and not (first and second)


def fold(lines, fixes):
    """The bodies lines with each fix section that carries code in place of the section
    of its name, or added at the end, as (lines, replaced, added)."""
    blocks = blocks_of(lines)
    replaced, added = [], []
    for name, text in blocks_of(fixes)[1:]:
        if not any(line.strip() and not note(line) for line in text[1:]):
            continue
        body = trim(list(text))
        hits = [block for block in blocks[1:] if block[0] == name]
        alike = [block for block in blocks[1:] if same_marker(block[0], name)]
        if not hits and len(alike) == 1:
            hits = alike
            if ':' not in name:
                body[0] = hits[0][1][0]
            hits[0][0] = section_name(HEADER.match(body[0]))
            name = hits[0][0]
        if hits:
            hits[0][1] = body + hits[0][1][len(trim(list(hits[0][1]))):]
            blocks = [block for block in blocks if not any(block is h for h in hits[1:])]
            replaced.append(name)
        else:
            if blocks[-1][1] and blocks[-1][1][-1].strip():
                blocks[-1][1].append('')
            blocks.append([name, body + ['']])
            added.append(name)
    return [line for _, text in blocks for line in text], replaced, added


def read_bodies(path, lines=None):
    """The worksheet as [(name, [line, ...])], in the order it names its markers."""
    if lines is None:
        lines = read_lines(path)
    sections = []
    current = None
    for number, line in enumerate(lines, 1):
        if note(line):
            continue
        found = HEADER.match(line)
        if found:
            current = (section_name(found), [], number)
            sections.append(current)
        elif current is None:
            if line.strip():
                fail('{} line {}: a body must follow a "== <marker>" line, and this '
                     'one follows nothing'.format(path, number))
        else:
            current[1].append(line)
    if not sections:
        fail('{} names no marker. A section starts with "== " and the marker name'
             .format(path))
    first = {}
    for index, (name, body, number) in enumerate(sections):
        if name not in first:
            first[name] = index
        elif any(line.strip() for line in body):
            REPEATED.append(name)
            sections[first[name]] = (name, body, sections[first[name]][2])
    sections = [entry for index, entry in enumerate(sections) if first[entry[0]] == index]
    for name, body, number in sections:
        for offset, line in enumerate(body, 1):
            if BODY_OPEN.search(line) or BODY_END.search(line):
                fail('{} line {}: section "{}" carries "{}". Those two lines are how '
                     'the filler finds this body again; it writes them itself and a '
                     'body may not. Nothing was written'
                     .format(path, number + offset, name, line.strip()[:48]))
            if line.lstrip().startswith('#') and not DIRECTIVE.match(line):
                fail('{} line {}: section "{}" carries "{}", which is neither code nor '
                     'a "{}" note of this worksheet. A comment in a body is "//"; leave '
                     'a section empty to keep its marker open. Nothing was written'
                     .format(path, number + offset, name, line.strip()[:48], NOTE))
    return [(name, trim(body)) for name, body, _ in sections]


def trim(body):
    """The body without the blank lines that only separate one section from the next."""
    while body and not body[0].strip():
        body.pop(0)
    while body and not body[-1].strip():
        body.pop()
    return body


def markers_of(root):
    """Every marker in the project: {name: [(path, index, line), ...]}."""
    found = {}
    if not os.path.isdir(root):
        fail('{} is not a directory. Pass --src if the sources are elsewhere'.format(root))
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ('services', 'build')]
        for name in sorted(files):
            if not name.endswith(('.hpp', '.cpp')):
                continue
            path = os.path.join(folder, name)
            with open(path, encoding='utf-8') as handle:
                lines = handle.read().splitlines()
            for index, line in enumerate(lines):
                hit = MARKER.search(line)
                if hit:
                    last = index
                    while last + 1 < len(lines) and PLACEHOLDER.search(lines[last + 1]):
                        last += 1
                    found.setdefault(hit.group(1), []).append(
                        (path, index, line, last - index))
    return found


def bodies_of(root):
    """Every body already written between its anchors: {name: [(path, index, line,
    span), ...]}, in the shape markers_of() returns, so one is replaced like the other.

    span is the number of lines after the opening anchor that the body occupies, the
    closing anchor included, which is what the writer skips.
    """
    found = {}
    if not os.path.isdir(root):
        return found
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ('services', 'build')]
        for name in sorted(files):
            if not name.endswith(('.hpp', '.cpp')):
                continue
            path = os.path.join(folder, name)
            with open(path, encoding='utf-8') as handle:
                lines = handle.read().splitlines()
            open_at = {}
            for index, line in enumerate(lines):
                hit = BODY_OPEN.search(line)
                if hit:
                    open_at[hit.group(1)] = (index, line)
                    continue
                hit = BODY_END.search(line)
                if hit and hit.group(1) in open_at:
                    start, text = open_at.pop(hit.group(1))
                    found.setdefault(hit.group(1), []).append(
                        (path, start, text, index - start))
    return found


def expectations_of(path):
    """The holes of a scenario file, as ({name: (scenario, process)}, open).

    A hole is a process's "expect" list, or a scenario's "stop" trigger, whose
    process is None.

    The first names every process a section may write to, whether its hole is still
    open or was filled by an earlier pass: the name of one is the scenario's and the
    process's, so it stays the same once the hole itself is gone. The second is the
    subset still carrying a hole, which is what is left to do.

    These are not lines of a source file. The body of such a section is a list of
    regular expressions, written into the JSON as one, so no comma and no quote of
    the file's own syntax is ever the author's to get right.
    """
    import gen_skeleton
    found, still_open = {}, set()
    if not os.path.exists(path):
        return found, still_open
    try:
        with open(path, encoding='utf-8') as handle:
            document = json.load(handle)
        scenarios = document['scenarios']
    except (ValueError, OSError, KeyError, TypeError):
        return found, still_open
    for outer, scenario in enumerate(scenarios):
        label = scenario.get('name', 'scenario')
        for inner, spec in enumerate(scenario.get('procs', [])):
            for entry in spec.get('expect', []):
                hit = MARKER.search('// ' + entry)
                if hit:
                    found[hit.group(1)] = (outer, inner)
                    still_open.add(hit.group(1))
            if isinstance(spec, dict) and (spec.get('name') or spec.get('binary')):
                found.setdefault(gen_skeleton.expect_slot(label, spec), (outer, inner))
        stop = scenario.get('stop')
        if isinstance(stop, dict) and isinstance(stop.get('after'), str):
            hit = MARKER.search('// ' + stop['after'])
            if hit:
                found[hit.group(1)] = (outer, None)
                still_open.add(hit.group(1))
            found.setdefault(gen_skeleton.stop_slot(label), (outer, None))
    return found, still_open


def write_expectations(path, filled):
    """Put each section's regular expressions in the process or the stop they belong to."""
    with open(path, encoding='utf-8') as handle:
        document = json.load(handle)
    for (outer, inner), body in filled.items():
        if inner is None:
            document['scenarios'][outer]['stop']['after'] = body[0]
        else:
            document['scenarios'][outer]['procs'][inner]['expect'] = body
    with open(path, 'w', encoding='utf-8', newline='\n') as handle:
        json.dump(document, handle, indent=2)
        handle.write('\n')


STACK_OUTPUT = re.compile(r'\b(?:GLOBAL|LOG)_[A-Z]+\s*\(|\bprintf\s*\(|\bputs\s*\(|\bcout\b')
STACK_BRANCH = re.compile(r'\b(?:if|else|case|switch|fail|stay|return|go_to)\b|\?')
STACK_STRING = re.compile(r'"((?:[^"\\\n]|\\.)*)"')
STACK_LEAST = 4


def all_expectations(path, filled):
    """Every regular expression the scenario file holds once this pass has written."""
    patterns = []
    try:
        with open(path, encoding='utf-8') as handle:
            scenarios = json.load(handle)['scenarios']
    except (ValueError, OSError, KeyError, TypeError):
        return patterns
    for outer, scenario in enumerate(scenarios):
        for inner, spec in enumerate(scenario.get('procs', [])):
            for text in filled.get((outer, inner), spec.get('expect', [])):
                try:
                    patterns.append(re.compile(text))
                except (re.error, TypeError):
                    pass
    return patterns


def stacked_lines(sections, patterns):
    """[(section, count)] of sections, startup and main() aside, that log STACK_LEAST or
    more expected lines as fixed text one after another, with no branch or check between."""
    found = []
    for name, body in sections:
        if re.match(r'(?:main_|startup|initial_values|expect_)', name.rpartition(':')[2]):
            continue
        run, most = set(), 0
        code = '\n'.join(line.split('//')[0] for line in body)
        for statement in re.split(r'[;{}]', code):
            text = STACK_STRING.search(statement)
            hits = [index for index, pattern in enumerate(patterns)
                    if text and '%' not in text.group(1) and pattern.search(text.group(1))]
            if hits and STACK_OUTPUT.search(statement) and not STACK_BRANCH.search(statement):
                run.add(hits[0])
                most = max(most, len(run))
            elif statement.strip():
                run = set()
        if most >= STACK_LEAST:
            found.append((name, most))
    return found


def held_expectations(path, place):
    """The regular expressions a process or a stop holds now, as a list."""
    with open(path, encoding='utf-8') as handle:
        scenario = json.load(handle)['scenarios'][place[0]]
    if place[1] is None:
        return [scenario['stop']['after']]
    return scenario['procs'][place[1]].get('expect', [])


def repair_line(name, where):
    """How the section line a refusal names is renamed or removed, for the file it is in."""
    if os.path.basename(where) == FIX_FILE:
        return (' {} is kept until every section applies: its "== {}" line is renamed or '
                'removed by a "== {}" search/replace block, sent with --edit --run.'
                .format(FIX_FILE, name, FIX_FILE))
    return (' Its "== {}" line is renamed or removed by a "== {}" search/replace block, sent '
            'with the sections of {}.'.format(name, os.path.basename(where), FIX_FILE))


def inside(mark, body):
    """True when a marker place lies between the anchors of a written body place."""
    return mark[0] == body[0] and body[1] < mark[1] < body[1] + body[3]


def resolve(name, markers, where, expectations=()):
    """The one marker or written body this section names, or a refusal that says how
    to say it. expectations are the scenario sections a near name may have meant."""
    wanted, _, bare = name.rpartition(':')
    places = markers.get(bare or name)
    if not places and '.' in name and ':' not in name:
        fail('{} names "{}", a file: it holds only "== <section>" lines, each followed by '
             'its code. A "== <file>" line names a file of the project and a "<<<<<<< '
             'SEARCH" block follows it'.format(where, name))
    if not places:
        near = difflib.get_close_matches(bare or name,
                                         sorted(set(markers) | set(expectations)), 3, 0.6)
        fail('{} names "{}", which is neither an open marker of this project nor a '
             'body it has written -- it is spelt differently, or the source it '
             'belonged to was regenerated.{}{}'
             .format(where, name,
                     ' Did you mean: {}?'.format(', '.join(near)) if near else
                     ' gen_skeleton.py --todos lists every marker left.',
                     repair_line(name, where)))
    if wanted:
        places = [p for p in places
                  if os.path.basename(p[0]) == wanted or
                  p[0].replace(os.sep, '/').endswith('/' + wanted)]
        if not places:
            carried = sorted(other for other, held in markers.items()
                             if any(os.path.basename(p[0]) == wanted or
                                    p[0].replace(os.sep, '/').endswith('/' + wanted)
                                    for p in held))
            fail('{} names "{}", and no {} carries a marker "{}".{}{}'
                 .format(where, name, wanted, bare,
                         ' {} carries: {}.'.format(wanted, ', '.join(carried)) if carried
                         else ' No file of that name carries a marker.',
                         repair_line(name, where)))
    if len(places) > 1:
        paths = [p[0] for p in places]
        twice = sorted(set(path for path in paths if paths.count(path) > 1))
        if twice:
            fail('{} names "{}", which {} carries {} times, at lines {}: a marker or a body '
                 'of one name is in a file once. Delete each copy but one in that file, '
                 'then send the section again'
                 .format(where, name, os.path.relpath(twice[0]).replace(os.sep, '/'),
                         paths.count(twice[0]),
                         ', '.join(str(p[1] + 1) for p in places if p[0] == twice[0])))
        shown = [os.path.basename(p[0]) for p in places]
        if len(set(shown)) < len(shown):
            fail('{} names "{}", which {} files of one name carry: {}. {}'
                 .format(where, name, len(places),
                         ', '.join(os.path.relpath(p[0]).replace(os.sep, '/')
                                   for p in places), unbuilt_note(places)))
        fail('{} names "{}", which {} files carry: {}. Name one as '
             '"<file>:{}"'.format(where, name, len(places), ', '.join(shown),
                                  bare or name))
    return places[0]


def refuse_ambiguous(names, markers, where):
    """Refuses the section names that markers of several files carry, all in one message,
    when there is more than one of them; resolve() words a single one."""
    found = []
    for name in names:
        shown = [os.path.basename(place[0]) for place in markers.get(name) or []]
        if len(shown) > 1 and len(set(shown)) == len(shown):
            found.append('"{}" ({})'.format(name, ', '.join(shown)))
    if len(found) > 1:
        fail('{} names {} sections that several files carry: {}. Name each as '
             '"<file>:<section>"'.format(where, len(found), '; '.join(found)))


def without_empty_repeats(sections, places):
    """(sections, the names left out): of two sections that fill one place, the one that
    holds only comments is left out when the other holds code."""
    held = {}
    for (name, body), place in zip(sections, places):
        if place is not None:
            held.setdefault(place, []).append(
                (name, any(text.split('//')[0].strip() for text in body)))
    left = set()
    for entries in held.values():
        if len(entries) > 1 and sum(1 for _, code in entries if code) == 1:
            left.update(name for name, code in entries if not code)
    return [entry for entry in sections if entry[0] not in left], sorted(left)


def unbuilt_note(places):
    """Which directories of same-named sources src/CMakeLists.txt does not build."""
    try:
        with open(os.path.join('src', 'CMakeLists.txt'), encoding='utf-8') as handle:
            cmake = handle.read()
    except OSError:
        cmake = ''
    folders = sorted(set(os.path.relpath(os.path.dirname(p[0])).replace(os.sep, '/')
                         for p in places))
    stale = [f for f in folders
             if cmake and not re.search(r'[\s(]{}/'.format(re.escape(f.split('/')[-1])), cmake)]
    if stale:
        return ('src/CMakeLists.txt builds none of {}: it is left from an application '
                'generated before, and deleting it leaves one'.format(', '.join(stale)))
    return 'Only one of these directories belongs to the application'


def owner_calls_after(lines, index, extra):
    """The owner calls the generated code makes after the marker at `index`, up to the
    end of its function, other bodies left out: {method: {statement without spaces}}."""
    calls = {}
    inside = False
    for line in lines[index + 1 + extra:]:
        if line.startswith('}'):
            break
        if BODY_OPEN.search(line) or BODY_END.search(line):
            inside = bool(BODY_OPEN.search(line))
            continue
        if inside:
            continue
        code = line.split('//')[0]
        for method in OWNER_CALL.findall(code):
            calls.setdefault(method, set()).add(''.join(code.split()))
    return calls


def without_trailing_call(body, after):
    """(method, the body without it) when the body's last statement is exactly a call
    the generated code makes after it, outside every brace of the body; else None."""
    code = [(number, text.split('//')[0].strip()) for number, text in enumerate(body)]
    code = [(number, text) for number, text in code if text]
    if not code:
        return None
    number, last = code[-1]
    methods = OWNER_CALL.findall(last)
    if len(methods) != 1 or ''.join(last.split()) not in after.get(methods[0], ()):
        return None
    if sum(text.count('{') - text.count('}') for _, text in code[:-1]) != 0:
        return None
    if any(methods[0] in OWNER_CALL.findall(text) for _, text in code[:-1]):
        return None
    kept = body[:number] + body[number + 1:]
    if not any(text.split('//')[0].strip() or '//' in text for text in kept):
        kept = ['// mOwner.{}() follows this body'.format(methods[0])]
    return methods[0], trim(kept)


def generated_after(lines, index, extra):
    """The code lines the generated code runs after the marker at `index`, up to the end
    of the marker's block, whitespace folded; other bodies and preprocessor lines left out."""
    pad = len(indent_of(lines[index]))
    tail = []
    inside = False
    for line in lines[index + 1 + extra:]:
        if BODY_OPEN.search(line) or BODY_END.search(line):
            inside = bool(BODY_OPEN.search(line))
            continue
        code = line.split('//')[0].strip()
        if inside or not code or DIRECTIVE.match(code):
            continue
        if len(indent_of(line)) < pad:
            break
        tail.append(' '.join(code.split()))
    return tail


# A line declaring a local object: a type, a name, then its initialiser or ";".
DECLARATION = re.compile(r'^(?:const\s+)?(?!(?:return|delete|throw|goto|case|else|new)\b)'
                         r'[A-Za-z_][\w:]*(?:<[^;]*>)?[\s*&]+[A-Za-z_]\w*\s*[({=;]')

# A string literal. A copied mark() that only relabels a trail entry still repeats it.
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')


def unlabelled(text):
    """The line with the text of a mark() call blanked; any other line as it is."""
    return LITERAL.sub('""', text) if text.startswith('mark(') else text


def repeated_tail(body, tail):
    """How the body repeats the first generated lines after its marker: (body without
    them, count) when it ends with one or more of them, a mark() label aside; (None,
    count) when it holds two or more of them elsewhere, or the first one elsewhere when
    it declares a local; (body, 0) when it does not repeat them."""
    code = [(number, ' '.join(text.split('//')[0].split())) for number, text in enumerate(body)]
    code = [(number, text) for number, text in code if text]
    texts = [text for _, text in code]
    plain = [unlabelled(text) for text in texts]
    shape = [unlabelled(text) for text in tail]
    for count in range(min(len(tail), len(texts)), 0, -1):
        if plain[len(plain) - count:] == shape[:count]:
            kept = trim(body[:code[len(code) - count][0]])
            return (kept if kept else ['//']), count
    for count in range(len(tail), 1, -1):
        if any(texts[at:at + count] == tail[:count] for at in range(len(texts) - count + 1)):
            return None, count
    if tail and DECLARATION.match(tail[0]) and tail[0] in texts:
        return None, 1
    return body, 0


def indent_of(line):
    return line[:len(line) - len(line.lstrip())]


def place(body, line):
    """The body as it will stand in the file, under the marker's own indentation.

    A body written from column one is shifted right to where the marker stood, so
    the code keeps the shape it was written in. One already indented is taken as it
    is: the author has placed it.
    """
    if not body:
        return []
    if body[0][:1].isspace():
        return list(body)
    pad = indent_of(line)
    return [pad + text if text.strip() else text for text in body]


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--bodies', required=True,
                        help='the file naming each marker and the code that fills it')
    parser.add_argument('--src', default='src',
                        help='the directory holding the sources (default: src)')
    parser.add_argument('--scenarios', default='scenarios.json',
                        help='the scenario file whose named "expect" holes this also '
                             'fills (default: scenarios.json)')
    parser.add_argument('--fix', default=None,
                        help='the repair file folded into --bodies once every section '
                             'applies, then removed (default: {} beside --bodies)'
                             .format(FIX_FILE))
    parser.add_argument('--dry-run', action='store_true',
                        help='report what would change and write nothing')
    args = parser.parse_args()

    fix = args.fix or os.path.join(os.path.dirname(args.bodies), FIX_FILE)
    folded = None
    fixed = set()
    if os.path.exists(fix):
        fixes = read_lines(fix)
        read_bodies(fix, fixes)
        del REPEATED[:]
        present = read_lines(args.bodies) if os.path.exists(args.bodies) else []
        folded = fold(present, fixes)
        fixed = set(folded[1] + folded[2])
        sections = read_bodies(args.bodies, folded[0])
    else:
        sections = read_bodies(args.bodies)
    # A section with no code under it is a marker this pass is not filling. Writing
    # it would take the marker and its placeholder away and leave a hole in the file.
    blank = [name for name, body in sections if not body]
    sections = [(name, body) for name, body in sections if body]
    if not sections:
        fail('{} carries no code: every section under a "== <marker>" line is empty, '
             'so there is nothing to fill'.format(args.bodies))
    markers = markers_of(args.src)
    written = bodies_of(args.src)
    # A marker and a body already written are addressed the same way, so a section
    # applied once can be applied again after the body it wrote has been run.
    addressable = dict((name, list(places)) for name, places in markers.items())
    for name, places in written.items():
        held = addressable.setdefault(name, [])
        held[:] = [mark for mark in held if not any(inside(mark, body) for body in places)]
        held.extend(places)
    expectations, open_expect = expectations_of(args.scenarios)
    clash = sorted(set(addressable) & set(expectations))
    if clash:
        fail('"{}" names both a marker of {} and an expectation of {}. Rename the '
             'expectation'.format(clash[0], args.src, args.scenarios))
    if not (addressable or expectations):
        fail('no TODO(you) marker and no body(you) body is left in {}, and no named '
             'expectation in {}. There is nothing to fill'
             .format(args.src, args.scenarios))

    # Resolve every section before writing any file, so a refusal leaves the tree
    # exactly as it was rather than half filled.
    def source(name):
        return fix if name in fixed else args.bodies

    for where in (args.bodies, fix):
        refuse_ambiguous([name for name, _ in sections
                          if name not in expectations and source(name) == where],
                         addressable, where)
    sections, left_out = without_empty_repeats(
        sections, [None if name in expectations else
                   resolve(name, addressable, source(name), expectations)[:2]
                   for name, _ in sections])
    if left_out:
        print('  {} section(s) hold only comments and fill a marker another section fills '
              'with code; they are left out: {}'.format(len(left_out), ', '.join(left_out)))
    planned = []
    claimed = {}
    sources = {}
    texts = {}
    doubled = []
    copied = []
    trailed = []
    forwarded = []
    quoted = []
    trimmed = {}
    expected = {}
    replaced = []
    changed = []
    dropped = 0
    for name, body in sections:
        if name in expectations:
            lines = [text.strip() for text in body if text.strip()]
            expected[expectations[name]] = [unquoted(text) for text in lines]
            if expected[expectations[name]] != lines:
                trimmed[name] = expected[expectations[name]]
                quoted.append(name)
            if expected[expectations[name]] == ['[]'] and expectations[name][1] is not None:
                expected[expectations[name]] = []
            if expectations[name][1] is None and len(expected[expectations[name]]) != 1:
                fail('{}: section "{}" is the line that triggers a stop, so it takes '
                     'exactly one regular expression, not {}. Nothing was written'
                     .format(args.bodies, name, len(expected[expectations[name]])))
            if name not in open_expect:
                replaced.append(name)
                if expected[expectations[name]] != held_expectations(
                        args.scenarios, expectations[name]):
                    changed.append(name)
            continue
        path, index, line, extra = resolve(name, addressable, source(name), expectations)
        if (path, index) in claimed:
            fail('{} fills the same marker twice, as "{}" and as "{}"'
                 .format(args.bodies, claimed[(path, index)], name))
        claimed[(path, index)] = name
        if path.endswith('.cpp') and path not in sources:
            with open(path, encoding='utf-8') as handle:
                sources[path] = handle.read().splitlines()
        after = (owner_calls_after(sources[path], index, extra) if path in sources
                 else {})
        shorter = without_trailing_call(body, after)
        if shorter is not None:
            forwarded.append('"{}" ends with mOwner.{}()'.format(name, shorter[0]))
            body = shorter[1]
            trimmed[name] = body
        twice = sorted(set(OWNER_CALL.findall('\n'.join(text.split('//')[0]
                                                        for text in body))) & set(after))
        if twice:
            doubled.append('"{}" calls mOwner.{}()'.format(name, twice[0]))
        if path not in texts:
            with open(path, encoding='utf-8') as handle:
                texts[path] = handle.read().splitlines()
        tail = generated_after(texts[path], index, extra)
        kept, count = repeated_tail(body, tail)
        if kept is None:
            copied.append('"{}" holds {} line(s) the generated code runs after it, from "{}"'
                          .format(name, count, tail[0]))
        elif count:
            trailed.append('"{}" ends with {} line(s) from "{}"'.format(name, count, tail[0]))
            body = kept
            trimmed[name] = body
        again = any(where[:2] == (path, index)
                    for where in written.get(name.rpartition(':')[2], ()))
        if again:
            replaced.append(name)
        else:
            dropped += extra
        planned.append((path, index, extra, name,
                        anchored(place(body, line), indent_of(line), name)))

    if doubled:
        fail('{}: {}. The generated code makes that call right after the body, so '
             'every arrival would reach the owner twice. Leave the call out: the body '
             'holds only what the arrival means to the owner. Nothing was written'
             .format(args.bodies, '; '.join(doubled)))
    if copied:
        fail('{}: {}. The generated code runs those lines right after the body, so they '
             'would run twice. Leave them out: the body holds only what is particular to '
             'it, or one // line. Nothing was written'.format(args.bodies, '; '.join(copied)))
    stacked = stacked_lines(sections, all_expectations(args.scenarios, expected))
    if stacked:
        fail('{}: section "{}" logs {} lines of scenarios.json\'s expectations one after '
             'another, with nothing compared between them. A line proves its requirement '
             'only when the check that compared it prints it: give each its own step '
             '(design.json "steps") or its own check, and print it after that check. '
             'Nothing was written'.format(args.bodies, stacked[0][0], stacked[0][1]))
    if trailed:
        print('  {} body(ies) end with the lines the generated code runs right after the '
              'body; they are left out of each, in the source and in the bodies file, so '
              'they run once: {}'
              .format(len(trailed), '; '.join(trailed)))
    if forwarded:
        print('  {} body(ies) end with the mOwner call the generated code makes right '
              'after the body; that last line is left out of each, in the source and in '
              'the bodies file, so every arrival '
              'reaches the owner once: {}'.format(len(forwarded), '; '.join(forwarded)))

    if quoted:
        print('  {} held JSON strings; a line of an expect_ section is the pattern itself, '
              'so each is unquoted, in scenarios.json and in the bodies file'
              .format(', '.join(quoted)))

    if expected and not args.dry_run:
        write_expectations(args.scenarios, expected)
    if expected:
        print('{} {}: {} scenario hole(s) written'
              .format('would fill' if args.dry_run else 'filled',
                      args.scenarios.replace(os.sep, '/'), len(expected)))

    edits = {}
    for path, index, extra, name, body in planned:
        edits.setdefault(path, {})[index] = (extra, body, name)

    for path in sorted(edits):
        with open(path, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        out = []
        skip = 0
        # Where each body ended up, so the file does not have to be opened to see it.
        landed = []
        for index, line in enumerate(lines):
            if skip:
                skip -= 1
            elif index in edits[path]:
                extra, body, name = edits[path][index]
                landed.append((len(out) + 1, name, len(body)))
                if name in replaced and lines[index:index + 1 + extra] != body:
                    changed.append(name)
                out.extend(body)
                skip = extra
            else:
                out.append(line)
        if not args.dry_run:
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write('\n'.join(out) + '\n')
        again = sum(1 for _, _, name in edits[path].values() if name in replaced)
        print('{} {}: {}'
              .format('would fill' if args.dry_run else 'filled',
                      path.replace(os.sep, '/'),
                      ', '.join(part for part in
                                ('{} marker(s) filled'.format(len(edits[path]) - again)
                                 if len(edits[path]) - again else '',
                                 '{} body(ies) rewritten'.format(again) if again else '')
                                if part)))
        for number, name, count in landed:
            print('  {:<28} line {:<5} {} line(s)'.format(name, number, count))

    # A body shortened above is kept shortened in the bodies file too, so the file and
    # the source hold the same body.
    if trimmed:
        patch = [line for name, body in trimmed.items() for line in ['== ' + name] + body + ['']]
        if folded is not None:
            folded = (fold(folded[0], patch)[0], folded[1], folded[2])
        elif not args.dry_run:
            lines = fold(read_lines(args.bodies), patch)[0]
            with open(args.bodies, 'w', encoding='utf-8') as handle:
                handle.write('\n'.join(lines).rstrip('\n') + '\n')

    if folded is not None:
        if not args.dry_run:
            with open(args.bodies, 'w', encoding='utf-8') as handle:
                handle.write('\n'.join(folded[0]).rstrip('\n') + '\n')
            os.remove(fix)
        print('{} {} into {}: {}'.format(
            'would fold' if args.dry_run else 'folded', fix.replace(os.sep, '/'),
            args.bodies.replace(os.sep, '/'),
            '; '.join(part for part in (
                'replaced {}'.format(', '.join(folded[1])) if folded[1] else '',
                'added {}'.format(', '.join(folded[2])) if folded[2] else '') if part)
            or 'no section with code'))
        unread = [name for name, text in blocks_of(fixes)[1:] if name.startswith('expect_')
                  and not any(line.strip() and not note(line) for line in text[1:])]
        if unread:
            print('{} kept as it was: a section with no line changes nothing; the one '
                  'line [] makes it expect nothing'.format(', '.join(unread)))

    filled = set(claimed)
    left = [(name, mark[0]) for name, places in sorted(markers.items()) for mark in places
            if (mark[0], mark[1]) not in filled and not any(
                inside(mark, body) and (body[0], body[1]) in filled
                for body in written.get(name, []))]
    left += [(name, args.scenarios) for name in sorted(open_expect)
             if expectations[name] not in expected]
    print('{} of {} marker(s) filled{}{}'
          .format(len(planned) + len(expected) - len(replaced),
                  len(planned) + len(expected) - len(replaced) + len(left),
                  ', {} body(ies) rewritten, {}'.format(
                      len(replaced), '{} changed: {}'.format(
                          len(changed), ', '.join(sorted(changed)[:SHOWN]) +
                          (' and {} more'.format(len(changed) - SHOWN)
                           if len(changed) > SHOWN else ''))
                      if changed else 'none changed') if replaced else '',
                  ', {} placeholder line(s) dropped with them'.format(dropped)
                  if dropped else ''))
    if REPEATED:
        print('  named again, the later section used: {}'
              .format(', '.join(sorted(set(REPEATED)))))
    if args.dry_run:
        for name, path in left[:SHOWN]:
            print('  still open: {} in {}'.format(name, path.replace(os.sep, '/')))
        if len(left) > SHOWN:
            print('  and {} more'.format(len(left) - SHOWN))
        return 0
    if not left:
        print('  every marker of this project is filled. {} keeps every body: a section '
              'written to {} rewrites it on the next run'
              .format(args.bodies.replace(os.sep, '/'), FIX_FILE))
        return 0
    named = set(name for name, _ in sections) | set(blank)
    orphans = [entry for entry in left if entry[0] not in named]
    for name, path in orphans[:SHOWN]:
        print('  no section for: {} in {}'.format(name, path.replace(os.sep, '/')))
    if len(orphans) > SHOWN:
        print('  and {} more; gen_skeleton.py --todos lists them'
              .format(len(orphans) - SHOWN))
    print('  {} marker(s) still open; {} carries a section for {} of them'
          .format(len(left), args.bodies.replace(os.sep, '/'), len(left) - len(orphans)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
