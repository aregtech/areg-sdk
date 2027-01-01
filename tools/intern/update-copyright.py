#!/usr/bin/env python3
# -*- coding: ascii -*-
# ===========================================================================
#  This file is part of the Areg SDK
#  Copyright (c) 2017-2027, Aregtech (Artak Avetyan)
#  Contact: info[at]areg.tech
#  Website: https://www.areg.tech
# ===========================================================================
"""
Sets the last year of the Aregtech copyright lines in every file git tracks.

    python3 tools/intern/update-copyright.py                     # the current repository
    python3 tools/intern/update-copyright.py ../areg-sdk-tools   # another repository
    python3 tools/intern/update-copyright.py . ../lusan --year 2028
    python3 tools/intern/update-copyright.py --dry-run           # lists, writes nothing

A path names a repository or any folder in it; the whole repository is updated.
"2017-2026" becomes "2017-2027" and a single "2026" becomes "2026-2027". Every
matching line of a file is updated. A line that has only the year is updated when the
author line below it names the owner. A line of another owner, a date such as
2026-11-30, a year that is not older and the 'thirdparty' folders stay as they are.
"""

import argparse
import collections
import datetime
import os
import re
import subprocess
import sys

# A folder with this name is skipped at any depth.
EXCLUDED = 'thirdparty'

# A copyright line has one of the marks, the owner and a year.
MARK = re.compile(rb'copyright|\(c\)|\xa9', re.I)
OWNER = re.compile(rb'aregtech', re.I)

# A copyright line with nothing but the year, and the author line that names its owner.
YEAR_ONLY = re.compile(rb'^\W*copyright\s*\(c\)\s*[\d \t-]+$', re.I)
AUTHOR = re.compile(rb'@author\s+Artak Avetyan', re.I)
AUTHOR_WITHIN = 3

# A year or a range of years, but not a part of a date or of a longer number.
YEARS = re.compile(rb'(?<![\d-])((?:19|20)\d\d)'
                   rb'(?:([ \t]*(?:-|\xe2\x80\x93)[ \t]*)((?:19|20)\d\d))?(?!\d|-\d)')

UTF16_MARKS = (b'\xff\xfe', b'\xfe\xff')


def git(folder, *args):
    """The output of a git command, or None if it failed."""
    done = subprocess.run(['git', '-C', folder, *args], stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL)
    return done.stdout if done.returncode == 0 else None


def repository_root(path):
    """The root of the repository that holds the path, or None."""
    root = git(path, 'rev-parse', '--show-toplevel') if os.path.isdir(path) else None
    return os.path.normpath(os.fsdecode(root.strip())) if root else None


def tracked_files(root):
    """The regular files git tracks, without symbolic links and submodules."""
    for entry in (git(root, 'ls-files', '-s', '-z') or b'').split(b'\0'):
        if entry.startswith(b'100'):
            path = os.fsdecode(entry.split(b'\t', 1)[1])
            if EXCLUDED not in path.split('/')[:-1]:
                yield path


def is_owned(lines, index):
    """True if the line is a copyright line of the owner."""
    line = lines[index]
    if not MARK.search(line):
        return False
    if OWNER.search(line):
        return True
    return bool(YEAR_ONLY.match(line.rstrip())) and any(
        AUTHOR.search(below) for below in lines[index + 1:index + 1 + AUTHOR_WITHIN])


def update_line(line, year):
    """The line with its last year set, or the same line if the year is not older."""
    found = list(YEARS.finditer(line))
    if not found:
        return line
    first, dash, end = found[-1].groups()
    if int(end or first) >= year:
        return line
    years = first + (dash or b'-') + str(year).encode('ascii')
    return line[:found[-1].start()] + years + line[found[-1].end():]


def update_repository(root, year, dry_run):
    """Updates one repository. Returns False if a file could not be updated."""
    files = 0
    shapes = collections.Counter()
    skipped = []
    for path in tracked_files(root):
        full = os.path.join(root, path)
        if not os.path.isfile(full):
            continue
        try:
            with open(full, 'rb') as source:
                data = source.read()
            if data.startswith(UTF16_MARKS):
                if OWNER.search(data.replace(b'\0', b'')):
                    skipped.append(path + ': UTF-16, update it by hand')
                continue
            if b'\0' in data or not MARK.search(data):
                continue
            before = data.split(b'\n')
            after = [update_line(line, year) if is_owned(before, index) else line
                     for index, line in enumerate(before)]
            if after == before:
                continue
            if not dry_run:
                with open(full, 'wb') as target:
                    target.write(b'\n'.join(after))
        except OSError as error:
            skipped.append('{}: {}'.format(path, error.strerror))
            continue
        files += 1
        shapes.update(new.strip() for old, new in zip(before, after) if old != new)

    print(root)
    if dry_run:
        for shape, count in shapes.most_common():
            print('  {:5}  {}'.format(count, ascii(shape.decode('utf-8', 'replace'))[1:-1]))
    for reason in skipped:
        print('  skipped ' + reason)
    print('  {} {} line(s) in {} file(s) to {}'.format(
        'would update' if dry_run else 'updated', sum(shapes.values()), files, year))
    return not skipped


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('paths', nargs='*', default=['.'], metavar='PATH',
                        help='repository to update, the current one by default')
    parser.add_argument('--year', type=int, default=datetime.date.today().year,
                        help='last year to set, the current year by default')
    parser.add_argument('--dry-run', action='store_true',
                        help='list the new lines and write nothing')
    args = parser.parse_args()
    if not 2000 <= args.year <= 2099:
        parser.error('the year must be between 2000 and 2099')

    roots = []
    for path in args.paths:
        root = repository_root(path)
        if root is None:
            parser.error('not a folder of a git repository: ' + path)
        if root not in roots:
            roots.append(root)
    results = [update_repository(root, args.year, args.dry_run) for root in roots]
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.exit(main())
