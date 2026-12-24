#!/usr/bin/env python3
# ===========================================================================
# Merges a new generation of the application sources into the sources of a
# project, which carry code the generator did not write.
#
# build_project.py uses it after a design change. A marker and the body written
# in its place count as one line, so only the code around the bodies is merged.
# The last generation is known by one short hash for each of its lines, which
# is what a project keeps of it.
# ===========================================================================
import difflib
import hashlib
import re

import fill_markers

# What stands for a marker, or for the body written in its place, while files are compared.
TOKEN = '\0body '
# The names a unit declares: a function by its name, a member by its last word.
CALLED = re.compile(r'([~\w:]+)\s*\(')
MEMBER = re.compile(r'(\w+)\s*(?:\{.*\}|\[.*\]|=.*)?\s*;')
COMMENT = re.compile(r'^\s*(//|/\*|\*)')


def collapse(text):
    """(lines, regions): text with every marker and every written body as one token line,
    and the lines each token stands for."""
    lines = text.splitlines()
    out, regions, index = [], {}, 0
    while index < len(lines):
        opened = fill_markers.BODY_OPEN.search(lines[index])
        marker = opened or fill_markers.MARKER.search(lines[index])
        last = index
        if opened:
            last = next((at for at in range(index + 1, len(lines))
                         if (fill_markers.BODY_END.search(lines[at]) or [None, None])[1]
                         == opened.group(1)), None)
        if not marker or last is None:
            out.append(lines[index])
            index += 1
            continue
        while not opened and last + 1 < len(lines) \
                and fill_markers.PLACEHOLDER.search(lines[last + 1]):
            last += 1
        token = TOKEN + marker.group(1)
        out.append(token)
        regions.setdefault(token, lines[index:last + 1])
        index = last + 1
    return out, regions


def key(line):
    """What stands for a line in a record: its hash, or its name for a marker."""
    if line.startswith(TOKEN):
        return '=' + line[len(TOKEN):]
    if not line.strip():
        return '-'
    return hashlib.sha256(line.rstrip().encode('utf-8')).hexdigest()[:8]


def keys(lines):
    return [key(line) for line in lines]


def written(region):
    """True when the lines of a marker are a body somebody wrote."""
    return bool(fill_markers.BODY_OPEN.search(region[0])) and \
        [line.strip() for line in region[1:-1]] != [fill_markers.UNTOUCHED]


def record_of(text):
    """The record of one source as it was generated: the key of each line, in order."""
    return ' '.join(keys(collapse(text)[0]))


def anchor_bodies(record, text):
    """(text, names): text with each body that was written over its marker put between the
    two lines that name it. record is the record of the source as it was generated."""
    base = record.split()
    lines, regions = collapse(text)
    at = matches(base, keys(lines))
    found = []
    for index, item in enumerate(base):
        if item[0] != '=' or TOKEN + item[1:] in regions:
            continue
        before, after = at.get(index - 1), at.get(index + 1)
        if before is None or after is None or not ''.join(lines[before + 1:after]).strip():
            continue
        if not any(TOKEN[0] in line for line in lines[before + 1:after]):
            found.append((before + 1, after, item[1:]))
    for first, end, name in reversed(found):
        code = next(line for line in lines[first:end] if line.strip())
        lines[first:end] = fill_markers.anchored(lines[first:end], fill_markers.indent_of(code),
                                                 name)
    if not found:
        return text, []
    return ('\n'.join(piece for line in lines for piece in regions.get(line, [line])) + '\n',
            [name for _, _, name in found])


def units(lines):
    """The lines grouped as whole declarations: a function with its braces, and a
    declaration with the comment above it, are one unit each."""
    found, comment, index = [], [], 0
    while index < len(lines):
        line = lines[index]
        if COMMENT.match(line):
            comment.append(line)
            index += 1
            continue
        last = index
        if '(' in line and not line.rstrip().endswith((';', '\\')) and line.strip()[:1] != '#':
            opened = next((at for at in range(index + 1, len(lines))
                           if lines[at].strip() in ('', '{') or lines[at].rstrip().endswith(';')),
                          None)
            if opened is not None and lines[opened].strip() == '{':
                pad = lines[opened][:len(lines[opened]) - len(lines[opened].lstrip())]
                last = next((at for at in range(opened + 1, len(lines))
                             if lines[at].startswith(pad + '}')), index)
        found.append('\n'.join(comment + lines[index:last + 1]))
        comment = []
        index = last + 1
    if comment:
        found.append('\n'.join(comment))
    return found


def named(unit):
    """The name a unit declares, or the unit itself."""
    code = [line for line in unit.split('\n') if not COMMENT.match(line)]
    first = code[0].strip() if code else unit
    if first[:1] in ('#', '') or TOKEN[0] in first:
        return unit
    found = CALLED.search(first) or MEMBER.search(first)
    return found.group(1) if found else unit


def same_handler(mine, new):
    """True when two units of one name differ only in the signature the document gives:
    two overrides, or two functions around the same body."""
    one, other = mine.split('\n'), new.split('\n')
    if one[-1].endswith(' final;') and other[-1].endswith(' final;'):
        return True
    return any(TOKEN[0] in line for line in one) and one[1:] == other[1:]


def both_added(ours, theirs, clashes, unknown=False):
    """The units of theirs that ours lacks, after ours. One declaring a name that ours
    declares differently is left out and added to clashes; with unknown, no generation to
    compare with, a handler takes the signature of theirs instead."""
    mine = units(ours)
    if unknown:
        later = dict((named(unit), unit) for unit in units(theirs) if named(unit) != unit)
        mine = [later[named(unit)] if same_handler(unit, later.get(named(unit), ''))
                else unit for unit in mine]
        ours = [line for unit in mine for line in unit.split('\n')]
    held = set(mine)
    names = set(named(unit) for unit in mine)
    added = []
    for unit in units(theirs):
        if unit.strip() and unit in held:
            continue
        if unit.strip() and named(unit) != unit and named(unit) in names:
            clashes.append(unit)
            continue
        added.append(unit)
    if not any(unit.strip() for unit in added):
        added = []
    return list(ours) + [line for unit in added for line in unit.split('\n')]


def matches(base, other):
    """{index in base: index in other} of the entries that are equal, in order."""
    found = {}
    for block in difflib.SequenceMatcher(None, base, other, autojunk=False).get_matching_blocks():
        for offset in range(block.size):
            found[block.a + offset] = block.b + offset
    return found


def beside(was, mine, new):
    """mine and new as one, when one of them only added lines before or after was and
    the other changed was; None when both changed was, or both declare one name."""
    for grown, other in ((mine, new), (new, mine)):
        if len(grown) <= len(was):
            continue
        if keys(grown[:len(was)]) == was:
            extra, joined = grown[len(was):], other + grown[len(was):]
        elif keys(grown[-len(was):]) == was:
            extra, joined = grown[:-len(was)], grown[:-len(was)] + other
        else:
            continue
        names = set(named(unit) for unit in units(extra) if unit.strip())
        if not names & set(named(unit) for unit in units(other)):
            return joined
    return None


def not_yet_held(base, ours, theirs):
    """theirs without the declarations that ours has already and base did not, as after
    the merge of two branches that each generated them."""
    known, held = ' {} '.format(' '.join(base)), set(units(ours))
    left = []
    for unit in units(theirs):
        lines = unit.split('\n')
        if unit in held and named(unit) != unit \
                and ' {} '.format(' '.join(keys(lines))) not in known:
            continue
        left += lines
    return left


def three_way(base, ours, theirs, clashes):
    """ours with the changes theirs makes to base, the keys of the last generation. Where
    both changed the same lines ours stays, and what theirs has there is added to clashes."""
    in_ours, in_theirs = matches(base, keys(ours)), matches(base, keys(theirs))
    common = [at for at in range(len(base)) if at in in_ours and at in in_theirs]
    out, b, o, t = [], 0, 0, 0
    for at in common + [None]:
        ends = (len(base), len(ours), len(theirs)) if at is None \
            else (at, in_ours[at], in_theirs[at])
        was, mine, new = base[b:ends[0]], ours[o:ends[1]], theirs[t:ends[2]]
        if keys(mine) == was:
            out += new
        elif keys(new) == was or keys(new) == keys(mine):
            out += mine
        elif not was:
            out += both_added(mine, new, clashes)
        elif beside(was, mine, new) is not None:
            out += beside(was, mine, new)
        else:
            out += mine
            clashes.append('\n'.join(new) if new else
                           'nothing: the design no longer has what these lines were:\n' +
                           '\n'.join(mine))
        if at is not None:
            out.append(ours[ends[1]])
            b, o, t = at + 1, ends[1] + 1, ends[2] + 1
    return out


def merge(record, ours, theirs):
    """(text, clashes): ours with what the new generation theirs changed, and the pieces
    of theirs that could not go in. record is the record of the generation ours was made
    from, or None when it is not known: then nothing of ours is removed. A body somebody
    wrote stays as it is."""
    mine, my_regions = collapse(ours)
    new, new_regions = collapse(theirs)
    clashes = []
    if record is not None:
        base = record.split()
        merged = three_way(base, mine, not_yet_held(base, mine, new), clashes)
    else:
        mine, new = units(mine), units(new)
        merged = []
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
                None, mine, new, autojunk=False).get_opcodes():
            if tag == 'equal':
                merged += mine[i1:i2]
            else:
                merged += both_added([line for unit in mine[i1:i2] for line in unit.split('\n')],
                                     [line for unit in new[j1:j2] for line in unit.split('\n')],
                                     clashes, unknown=True)
        merged = [line for unit in merged for line in unit.split('\n')]
    regions = dict(my_regions)
    regions.update((token, region) for token, region in new_regions.items()
                   if token not in my_regions or not written(my_regions[token]))

    def spelt(lines):
        return [text for line in lines for text in regions.get(line, [line])]

    return ('\n'.join(spelt(merged)) + '\n',
            ['\n'.join(spelt(piece.split('\n'))) for piece in clashes])
