#!/usr/bin/env python3
# ===========================================================================
# Verifies that every repository path named in the agent documentation exists.
# A path that does not resolve makes an agent fail its first tool call, so a
# broken reference is treated as a build error.
#
# Two kinds of reference are checked:
#   repository paths  - start with a top level entry, resolved from the root
#   relative paths    - resolved from the directory of the document naming them
#
# It also checks that every script under tools/ that runs on its own has a row in
# the README of its folder.
#
# Absolute paths are rejected: the reader's directory layout is unknown, and
# only the layout inside the SDK is fixed.
#
#   python3 tools/intern/check_agent_docs.py
#
# Exit code 0 when every reference resolves, 1 otherwise.
# ===========================================================================
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DOCS = ['AGENTS.md', 'CODEBASE.md']
DOCS += [os.path.join('docs/agent', f)
         for f in sorted(os.listdir(os.path.join(ROOT, 'docs/agent')))
         if f.endswith('.md')]
DOCS += [os.path.join('docs/agent/recipes', f)
         for f in sorted(os.listdir(os.path.join(ROOT, 'docs/agent/recipes')))
         if f.endswith('.md')]
# The benchmark pages are read by a measured run like any other page, so a path one
# of them names must resolve there too.
if os.path.isdir(os.path.join(ROOT, 'examples/ai-benchmark')):
    DOCS += [os.path.join('examples/ai-benchmark', f)
             for f in sorted(os.listdir(os.path.join(ROOT, 'examples/ai-benchmark')))
             if f.endswith('.md')]

EXTENSIONS = 'md|hpp|cpp|siml|dtml|fsml|xsd|xml|jar|sh|bat|py|cmake|txt|init|json'

# A path inside backticks: has a known extension or ends with a slash, no spaces.
PATTERN = re.compile(r'`([A-Za-z0-9_./-]+\.(?:' + EXTENSIONS + r')|[A-Za-z0-9_./-]+/)`')

# Top level entries of this repository. A reference starting with one of them is
# a path into the SDK and is resolved from the repository root.
TOP_LEVEL = {'framework', 'examples', 'docs', 'tools', 'conf', 'tests', 'thirdparty',
             'AGENTS.md', 'CODEBASE.md', 'README.md', 'CONTRIBUTING.md',
             'CMakeLists.txt'}


# examples/ is optional: it is not installed with the SDK and a clone may not
# carry it. A reference into it is checked when the directory is there and
# skipped when it is not, so a trimmed tree is not reported as broken pages.
HAS_EXAMPLES = os.path.isdir(os.path.join(ROOT, 'examples'))

skipped = 0

_listing = {}

_tracked = None


def tracked_paths():
    """The files git tracks and every folder that holds one, relative to ROOT; None without git."""
    global _tracked
    if _tracked is None:
        try:
            out = subprocess.run(['git', '-C', ROOT, 'ls-files', '-z'], capture_output=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            _tracked = set()
            return None
        _tracked = set()
        for name in out.decode('utf-8', 'replace').split('\0'):
            while name:
                _tracked.add(name)
                name = name.rpartition('/')[0]
    return _tracked or None


def resolves(path):
    """True when the path exists and every segment is spelled as it is on disk.

    os.path.exists() answers case insensitively on Windows, on macOS and on a
    mounted NTFS volume. A reference that differs only in case therefore resolves
    on the machine that wrote it and breaks on Linux, where CI reads it. Each
    segment inside the repository is compared against the directory listing, so
    the checker gives the same verdict everywhere.
    """
    if not os.path.exists(path):
        return False
    segments = []
    current = os.path.abspath(path)
    root = os.path.abspath(ROOT)
    while current != root:
        parent = os.path.dirname(current)
        if parent == current:
            return True
        segments.append((parent, os.path.basename(current)))
        current = parent
    for parent, name in segments:
        if parent not in _listing:
            try:
                _listing[parent] = set(os.listdir(parent))
            except OSError:
                return False
        if name not in _listing[parent]:
            return False
    return True


def is_ours(ref, here):
    """True when a relative reference names something this repository owns.

    A sibling document, or a path whose first segment exists next to the document
    naming it. Anything else names a file of the reader's own project, which can
    never be resolved from here.
    """
    if '/' not in ref:
        return ref.endswith('.md')
    head = ref.split('/')[0]
    if head == '..' or head == '.':
        return True
    path = os.path.join(here, head)
    rel = os.path.relpath(os.path.abspath(path), os.path.abspath(ROOT)).replace(os.sep, '/')
    tracked = tracked_paths()
    if (tracked is not None) and not rel.startswith('../'):
        # A folder on disk that git does not track, such as a build output, is not ours.
        return rel in tracked
    return resolves(path)


# Facts that are deliberately repeated so a page can end a task on its own. The
# duplication is the point; drifting copies are not. Each entry is a substring that
# must appear in every file listed, byte for byte.
CONSISTENT = [
    ('transient connection states name Failed',
     ['ConnectionLost', 'Failed'],
     ['docs/agent/00-cheatsheet.md', 'docs/agent/31-consumer.md',
      'docs/agent/51-debug.md']),
    ('terminal connection states name both',
     ['Rejected', 'Shutdown'],
     ['docs/agent/00-cheatsheet.md', 'docs/agent/31-consumer.md']),
    ('the role name rule is stated exactly',
     ['character for character'],
     ['docs/agent/32-model.md', 'docs/agent/51-debug.md']),
]


def check_planted_template():
    """The AGENTS.md that setup_project.py writes into every created project.

    It carries its own path table and is the document with the widest reach, yet it
    lives in a Python string and no other check reads it.
    """
    sys.path.insert(0, os.path.join(ROOT, 'tools', 'agent'))
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'setup_project', os.path.join(ROOT, 'tools', 'agent', 'setup_project.py'))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as error:                      # noqa: BLE001 - reported, not raised
        return ['tools/agent/setup_project.py: cannot be imported: {}'.format(error)]

    work = tempfile.mkdtemp(prefix='agent-docs-')
    try:
        module.write_agents(work, 'sample', 'local', ROOT, ['sample'])
        with open(os.path.join(work, 'AGENTS.md'), encoding='utf-8') as handle:
            text = handle.read()
    except Exception as error:                      # noqa: BLE001
        return ['tools/agent/setup_project.py: write_agents failed: {}'.format(error)]
    finally:
        shutil.rmtree(work, ignore_errors=True)

    problems = []
    for match in PATTERN.finditer(text):
        ref = match.group(1)
        if ref.startswith('docs/agent/') and not resolves(os.path.join(ROOT, ref)):
            problems.append('planted AGENTS.md: {}'.format(ref))
    if '<areg-sdk>' in text and ROOT in text:
        problems.append('planted AGENTS.md: mixes a resolved SDK path with the '
                        'unsubstituted placeholder <areg-sdk>')
    return problems


# Every script that runs on its own has a row in the README of its folder:
# tools/ and tools/agent/ in tools/README.md, which is installed, and tools/intern/
# in tools/intern/README.md, which is not. A module the tools import has none.
TOOL_INDEX = [('tools/intern/', 'tools/intern/README.md'), ('tools/', 'tools/README.md')]
SCRIPT_EXTENSIONS = ('.py', '.sh', '.bat', '.ps1')
MAIN_RE = re.compile(r'''^if\s+__name__\s*==\s*['"]__main__['"]''', re.MULTILINE)


def tool_scripts():
    """The tracked scripts under tools/, or every one on disk without git."""
    tracked = tracked_paths()
    if tracked is not None:
        names = sorted(name for name in tracked if name.startswith('tools/'))
    else:
        names = []
        for top, dirs, files in os.walk(os.path.join(ROOT, 'tools')):
            dirs[:] = [d for d in dirs if d != '__pycache__']
            rel = os.path.relpath(top, ROOT).replace(os.sep, '/')
            names += ['{}/{}'.format(rel, name) for name in files]
    return [name for name in names if name.endswith(SCRIPT_EXTENSIONS)]


def runs_alone(path):
    """True for a shell script, and for a Python file with a __main__ block."""
    if not path.endswith('.py'):
        return True
    try:
        with open(os.path.join(ROOT, path), encoding='utf-8') as handle:
            return MAIN_RE.search(handle.read()) is not None
    except (OSError, UnicodeDecodeError):
        return False


def check_tool_index():
    """Names each script that runs on its own and has no row in its folder's README."""
    problems = []
    texts = {}
    count = 0
    for path in tool_scripts():
        readme = next(doc for prefix, doc in TOOL_INDEX if path.startswith(prefix))
        if readme not in texts:
            with open(os.path.join(ROOT, readme), encoding='utf-8') as handle:
                texts[readme] = handle.read()
        name = path.rsplit('/', 1)[1]
        row = re.compile(r'^\|\s*`(?:[^`|]*/)?' + re.escape(name) + r'`', re.MULTILINE)
        if not runs_alone(path):
            continue
        count += 1
        if not row.search(texts[readme]):
            problems.append('{}: no row for {}; add one to its table'.format(readme, path))
    return problems, count


failures = []
checked = 0

for doc in DOCS:
    path = os.path.join(ROOT, doc)
    with open(path, encoding='utf-8') as handle:
        text = handle.read()
    here = os.path.dirname(path)

    for match in PATTERN.finditer(text):
        ref = match.group(1)
        line = text[:match.start()].count('\n') + 1

        if ref.startswith('/') or re.match(r'^[A-Za-z]:', ref):
            failures.append('{}:{}: absolute path: {}'.format(doc, line, ref))
            continue

        head = ref.split('/')[0]
        if not HAS_EXAMPLES and 'examples/' in ref:
            skipped += 1
            continue
        if ref.startswith('.') or head not in TOP_LEVEL:
            if not is_ours(ref, here):
                continue
            checked += 1
            if not resolves(os.path.normpath(os.path.join(here, ref))):
                failures.append('{}:{}: {}'.format(doc, line, ref))
            continue

        # A path into this repository, resolved from the root. The same spelling
        # may also name a file of the reader's project; accept either.
        checked += 1
        if not (resolves(os.path.join(ROOT, ref))
                or resolves(os.path.normpath(os.path.join(here, ref)))):
            failures.append('{}:{}: {}'.format(doc, line, ref))

failures += check_planted_template()

index_problems, index_count = check_tool_index()
failures += index_problems
checked += index_count

for name, tokens, files in CONSISTENT:
    for doc in files:
        with open(os.path.join(ROOT, doc), encoding='utf-8') as handle:
            text = handle.read()
        missing = [t for t in tokens if t not in text]
        checked += 1
        if missing:
            failures.append('{}: {} -- absent: {}'.format(
                doc, name, ', '.join(missing)))

for failure in failures:
    print('missing: ' + failure)

print('{} references checked, {} missing{}'.format(
    checked, len(failures),
    ', {} into examples/ skipped: not in this tree'.format(skipped) if skipped else ''))
sys.exit(1 if failures else 0)
