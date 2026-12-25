#!/usr/bin/env python3
"""Check an application's sources against the AREG agent contract.

The contract is `docs/agent/api.json`, the machine-readable form of the rules
`--list` prints and `docs/agent/` states. This tool reads that file
and reports the places where a source tree breaks one of them.

It is meant for code an agent has just written, before the first build. Most of
what it finds compiles cleanly and fails only at run time, which is exactly the
class of mistake a build does not catch.

    python3 tools/agent/check_contract.py                 # check the current directory
    python3 tools/agent/check_contract.py ~/myapp         # check a project
    python3 tools/agent/check_contract.py --strict        # advisories fail too
    python3 tools/agent/check_contract.py --list          # what is checked

Exit code 0 means no error was found. On Windows the interpreter is `python`.
"""

import argparse
import bisect
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import codegen_names  # noqa: E402
import fill_markers  # noqa: E402
# A clone keeps docs/ two levels above tools/agent; an installation keeps it under
# share/areg/sdk beside tools/.
DEFAULT_API = next((path for path in (
    os.path.join(ROOT, 'docs', 'agent', 'api.json'),
    os.path.join(ROOT, os.pardir, 'share', 'areg', 'sdk', 'docs', 'agent', 'api.json'))
    if os.path.isfile(path)), os.path.join(ROOT, 'docs', 'agent', 'api.json'))

# A nested Final carrying an operation is registered in the rule catalogue the generator and the editor
# share, so it is reported under the number they report it under rather than under a
# second identity of its own. schema/rules.xml beside agent/ is the only place that number is
# decided; there is no copy of it here to fall out of step.
RULES_XML = os.path.join(os.path.dirname(HERE), 'schema', 'rules.xml')
FINAL_ENTRY_RULE = 'RULE_FINAL_ENTRY_ORDER'
STATE_NAME_RULE = 'RULE_STATE_NAME'
ERROR_BAND = 0
WARNING_BAND = 100


def rule_code(name, band, what):
    """The code a finding is reported under, from the shared catalogue.

    The catalogue is the only source of it. A checkout without the file cannot say
    what its findings mean, so it says that instead of inventing a number.
    """
    try:
        root = ET.parse(RULES_XML).getroot()
    except (ET.ParseError, OSError) as failure:
        raise SystemExit('cannot read the rule registry %s: %s\n'
                         'It is the only place a rule number is decided. Restore it '
                         'from the repository.' % (RULES_XML, failure))

    for rule in root.iter('Rule'):
        if rule.get('Name') == name:
            return str(int(rule.get('Number')) + band)

    raise SystemExit('the rule registry %s does not carry %s, so %s has no number to '
                     'be reported under' % (RULES_XML, name, what))


FINAL_ENTRY_CODE = rule_code(FINAL_ENTRY_RULE, WARNING_BAND,
                             'a nested Final operation')
STATE_NAME_CODE = rule_code(STATE_NAME_RULE, ERROR_BAND,
                            'a repeated state name')

SOURCE_EXT = ('.cpp', '.cxx', '.cc', '.hpp', '.hxx', '.hh', '.h')
# The generated base of a component, beside its sources under src/: its suffix, its
# folder, and the prefix of a function holding a body that sat in generated code.
GENERATED = 'Generated'
GENERATED_DIR = 'services'
HOOK = 'body_'

SKIP_DIRS = {'.git', '.svn', '.hg', 'build', 'out', 'generate', 'generated',
             'node_modules', '__pycache__', 'thirdparty'}

HANDLER_RE = re.compile(
    r'\b(request_\w+|response_\w+|broadcast_\w+|on_\w+_update|'
    r'request_\w+_failed|process_timer|service_connected)\s*\(')
LITERAL_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')
OVERRIDE_RE = re.compile(
    r'\b(request_\w+|response_\w+|broadcast_\w+|on_\w+_update)\s*\('
    r'[^;]*\)\s*(?:const\s*)?(?:final|override)\b')
# An out-of-line definition carries no override or final keyword: those stay in the
# header. The generated application is written this way, so a rule that needs a
# handler body finds it here or not at all.
QUALIFIED_RE = re.compile(
    r'\b\w+::(request_\w+|response_\w+|broadcast_\w+|on_\w+_update|'
    r'process_timer|service_connected)\s*\(')
GENERATED_RE = re.compile(
    r'^(request_\w+|response_\w+|broadcast_\w+|on_\w+_update)$')
RESERVED_NAMES = ('Nothing calls it: a generated base calls only the names its document '
                  'declares, spelt as docs/agent/20-service-interface.md derives them, and no '
                  'code of this project calls it either')
# A generated member being called, rather than declared. The negative lookahead
# keeps a declaration out: those are OVERRIDE_RE's, and reporting both duplicates.
CALL_RE = re.compile(
    r'(?<![\w:])(request_\w+|response_\w+|broadcast_\w+|on_\w+_update)\s*\('
    r'(?![^;]*\)\s*(?:const\s*)?(?:final|override)\b)')
# A call on another object: a machine's trigger, a helper's method. Only self()
# and this reach the members the service documents generate.
OBJECT_CALL_RE = re.compile(r'(?<!\bself\(\))(?<!\bthis)\s*(?:\.|->)\s*$')
# A model is declared with the macros or with areg::Model in plain C++.
ROLE_RE = re.compile(r'(?:BEGIN_REGISTER_COMPONENT\s*\(|\badd_component\s*<[^>]*>\s*\()\s*"([^"]+)"')
DEP_RE = re.compile(r'(?:REGISTER_DEPENDENCY|\badd_dependency_service)\s*\(\s*"([^"]+)"')
MODEL_BEGIN_RE = re.compile(r'\bBEGIN_MODEL\s*\(|\bareg::Model\s+\w+\s*[({]')
MODEL_END_RE = re.compile(r'\bEND_MODEL\s*\(')
CTOR_RE = re.compile(r'^\s*(?:explicit\s+)?(?:\w+::)?(\w+)\s*\('
                     r'[^;]*areg::ComponentEntry[^;]*\)')
BLOCKING_RE = re.compile(
    r'\b(std::this_thread::sleep_for|std::this_thread::sleep_until|'
    r'::?sleep|::?Sleep|usleep|nanosleep|lock_until|wait_quit)\s*\(|'
    r'\b\w+\s*(?:\.|->)\s*join\s*\(\s*\)|'
    r'\bwhile\s*\(\s*true\s*\)|\bfor\s*\(\s*;\s*;\s*\)')
NON_TERMINAL_RE = re.compile(r'\b(Disconnected|ConnectionLost|Failed)\b')
QUIT_RE = re.compile(r'\b(signal_quit|unload_model|release|quit_with)\s*\(')
LEGACY_CONTAINER_RE = re.compile(r'\bTE(ArrayList|HashMap|LinkedList)\b')
# The framework names that carried an NE, TE or IE prefix before areg was renamed.
# The lists live in api.json so that the contract and this checker cannot drift
# apart, and are matched exactly rather than by prefix: an application is free to
# use any coding style and may legitimately define its own NE* name.
# Populated by load_legacy(); --audit-legacy re-checks them against a framework tree.
LEGACY_NAMES = frozenset()
LEGACY_IE_NAMES = frozenset()
LEGACY_NAME_RE = re.compile(r'\b(?:NE|TE)[A-Z][A-Za-z0-9]*\b')
IE_NAME_RE = re.compile(r'\bIE[A-Z][A-Za-z0-9]*\b')


def in_consumer_connected(lines, number):
    """True when the nearest connection handler above this line is a provider's
    consumer_connected(), not a consumer's service_connected()."""
    for index in range(number, max(-1, number - 80), -1):
        if 'consumer_connected(' in lines[index]:
            return True
        if 'service_connected(' in lines[index]:
            return False
    return False


# The camelCase accessors that became snake_case, recovered from the commit that
# performed the rename:
#   git show 94d3ab57 -- 'framework/areg/base/*.hpp' 'framework/areg/component/*.hpp'
# Only names attested by that diff, or stated in AGENTS.md, are listed. A name is
# reported only when the receiver is demonstrably an areg object (see B-07 below),
# because an application is free to call getName() on a type of its own and a
# false positive on the user's own style would make this tool untrustworthy.
LEGACY_ACCESSORS = {
    'getAddress': 'address', 'getAppName': 'app_name', 'getAt': 'at',
    'getBuffer': 'buffer', 'getCapacity': 'capacity', 'getChannel': 'channel',
    'getChecksum': 'checksum', 'getConsumer': 'consumer', 'getCookie': 'cookie',
    'getCount': 'count', 'getData': 'data', 'getDay': 'day',
    'getElements': 'elements', 'getExtension': 'extension',
    'getHandle': 'handle', 'getHours': 'hours', 'getId': 'id',
    'getInstance': 'instance', 'getKey': 'key', 'getLength': 'length',
    'getList': 'list', 'getMagic': 'magic', 'getMajor': 'major',
    'getMinor': 'minor', 'getMode': 'mode', 'getMonth': 'month',
    'getName': 'name', 'getNext': 'next', 'getNow': 'now',
    'getPatch': 'patch', 'getPath': 'path', 'getPosition': 'position',
    'getPrev': 'prev', 'getPrintable': 'printable', 'getPriority': 'priority',
    'getProxy': 'proxy', 'getResource': 'resource', 'getResult': 'result',
    'getSequence': 'sequence', 'getService': 'service', 'getSize': 'size',
    'getSource': 'source', 'getSpace': 'space', 'getStart': 'start',
    'getStop': 'stop', 'getTarget': 'target', 'getThread': 'thread',
    'getTime': 'to_time', 'getTimeout': 'timeout', 'getTimer': 'timer',
    'getType': 'type', 'getValue': 'value', 'getValues': 'values',
    'getWord': 'word', 'getYear': 'year', 'isValid': 'is_valid',
}
LEGACY_CALL_RE = re.compile(r'(?:(?<![.>:])|(?<=this->))\b(\w+)\s*(?:\.|->)\s*([A-Za-z]\w*)\s*\(')
AREG_STATIC_CALL_RE = re.compile(r'\bareg::\w+::([A-Za-z]\w*)\s*\(')
# B-08. Every snake_case member name the public headers declare, loaded from
# docs/agent/members.json. Empty when the file is absent, which switches B-08 off.
FRAMEWORK_MEMBERS = frozenset()

# B-08. The aregextend and areglogger names, and the classes whose calls may name them as well.
EXTENSION_MEMBERS = frozenset()
EXTENSION_CLASSES = frozenset()
ALL_MEMBERS = frozenset()

# B-09. Every enumerator each scoped areg enumeration declares, loaded from the same
# file. Empty when the file is absent, which switches B-09 off.
FRAMEWORK_ENUMS = {}

# B-09. A qualified enumerator. A trailing "(" means a static call, which is B-07's,
# so it is excluded here.
AREG_ENUMERATOR_RE = re.compile(
    r'\bareg::([A-Za-z_]\w*)::([A-Za-z_]\w*)\b(?!\s*[(<])')

# B-08. A call on a variable, of any spelling that starts lower case. The variable has
# to be an areg one for the rule to fire, so an application's own method is never
# reported. Every framework member is snake_case, so a camelCase name is undeclared.
# A name after ".", "->" or "::" is a member of another object, except after this->.
SNAKE_CALL_RE = re.compile(r'(?:(?<![.>:])|(?<=this->))\b(\w+)\s*(?:\.|->)\s*([a-z]\w*)\s*\(')

# B-08. A declaration whose type is not an areg one. A name declared both ways in
# one file is left alone: which type it holds on a line is beyond a line reader.
OTHER_DECL_RE = re.compile(
    r'(?:^|[(,;])\s*(?:const\s+|static\s+|inline\s+)*([A-Za-z_]\w*(?:::\w+)*)\s*'
    r'(?:<[^;{}]*>)?\s*(?:const\s*)?[&*]?\s+(\w+)\s*(?=[;={,):(])')

# A variable whose declared type is an areg or an areg::ext one, the kind keeping the
# "ext::" prefix. Reused by B-01, B-07 and B-08 so that all of them fire only on
# framework objects. The type and the name are
# apart by a space, a & or *, or a closing template bracket, so a call such as
# areg::as_string(x) is never read as a declaration of direct initialisation.
AREG_DECL_RE = re.compile(
    r'\bareg::((?:ext::)?\w+)(?:\s*<[^;{}]*>)?(?:\s*const\b)?(?:\s*[&*]\s*|\s+|(?<=>))(\w+)\s*'
    r'(?=[;={,)(])')

RANGE_FOR_RE = re.compile(r'\bfor\s*\([^;()]*[^:]:\s*(\w+)\s*\)')
CONTAINER_ITER_RE = re.compile(r'\b(\w+)\s*(?:\.|->)\s*(?:c|r|cr)?(?:begin|end)\s*\(')
AREG_CONTAINER_DECL_RE = re.compile(
    r'\bareg::(ArrayList|HashMap|LinkedList)\s*<[^;]*>\s*(?:&\s*)?(\w+)')

# B-08. A call qualified by areg:: or by areg::<Class>::, whose name starts lower case.
# A nested namespace such as areg::ext is not in the member inventory and never matches.
AREG_QUALIFIED_CALL_RE = re.compile(r'\bareg::(?:[A-Z]\w*::)*([a-z_]\w*)\s*\(')

# P-01. The generator stamps every file it writes. A stamped file inside the
# application's own sources means the generate target has been copied out of, and
# the copy is what gets edited. The .siml and .fsml generators word the stamp
# differently, so only the part both share is matched.
GENERATED_BANNER = 'Areg SDK code generator tool'
BANNER_LINES = 20

# B-01. The printf style log macros take a C string; areg::String is a class and
# passing it for %s is undefined behaviour that prints rubbish rather than failing.
LOG_MACRO_RE = re.compile(r'\b(?:LOG|TRACE)_(?:DBG|INFO|WARN|ERR|FATAL|SCOPE)\s*\(')

# P-10. A watchdog timeout is registered per thread; it does nothing unless the
# watchdog manager runs, and the manager starts with the service manager.
WATCHDOG_MACRO_RE = re.compile(
    r'\b(BEGIN_REGISTER_THREAD_EX2?|REGISTER_WORKER_THREAD_EX2?)\s*\(')
WATCHDOG_TIMEOUT_ARG = {'BEGIN_REGISTER_THREAD_EX': 1,
                        'BEGIN_REGISTER_THREAD_EX2': 1,
                        'REGISTER_WORKER_THREAD_EX': 2,
                        'REGISTER_WORKER_THREAD_EX2': 2}
WATCHDOG_ON_RE = re.compile(r'\bstart_(?:watchdog|service)_manager\s*\(')
SETUP_RE = re.compile(r'\bApplication\s*::\s*setup\s*\(')

# P-11. The model qualifies a worker consumer name by the component's role, and the
# component is asked for that qualified name. A mismatch is silent: no worker starts.
WORKER_MACRO_RE = re.compile(r'\b(REGISTER_WORKER_THREAD(?:_EX2?)?)\s*\(')
WORKER_ENTRY_RE = re.compile(r'\bmWorkerThreads\s*\[|\bcreate_component_item_name\s*\(')

# B8. Any finding can be silenced on the offending line or the line above. A
# checker that cannot be quieted on a correct edge case gets switched off wholesale.
IGNORE_RE = re.compile(r'//\s*areg-check\s*:\s*ignore(?:\s+([A-Z]-\d\d(?:\s*,\s*[A-Z]-\d\d)*))?')

# The marker gen_skeleton.py writes and fill_markers.py fills. The spelling is the
# same in all three tools; check_corpus.py case "marker-spelling" holds them together.
TODO_MARKER_RE = re.compile(r'//\s*TODO\(you\)\s+([A-Za-z_][\w]*)\s*:\s*(.*?)\s*$')


CHECKS = [
    ('P-01', 'advice',  'a generated file among the application sources, or an '
     'unstamped source file under the generate directory'),
    ('P-02', 'error',   'a member that no service document declares'),
    ('P-03', 'error',   'REGISTER_DEPENDENCY naming no registered role'),
    ('P-04', 'error',   'a request or a subscription in a component constructor'),
    ('P-05', 'error',   'signal_quit or a teardown on a non-terminal state'),
    ('P-06', 'error',   'a sleep, a join or an unbounded loop inside a handler'),
    ('P-07', 'error',   'including a header from a private/ folder'),
    ('P-08', 'error',   'throw, try or catch'),
    ('P-09', 'error',   'two components with one role name in one model'),
    ('P-10', 'advice',  'a watchdog timeout registered while the watchdog is off'),
    ('P-11', 'advice',  'a worker consumer name answered without its role'),
    ('P-12', 'error',   'a broadcast or attribute handled but never subscribed to'),
    ('P-13', 'error',   'a response deferred without releasing the request'),
    (FINAL_ENTRY_CODE, 'advice',
     'an operation in the EntryList of a Final state nested inside another state'),
    ('P-15', 'error',   'a hand-written source file no CMakeLists.txt names'),
    ('P-16', 'error',   'a timer told apart by name() compared to a literal'),
    ('P-17', 'error',   'a TODO(you) marker the scaffold left, still unfilled'),
    ('P-18', 'error',   'an exit code lost to a quit_with() the source skipped'),
    ('P-19', 'error',   'self() passed to a base initialiser instead of *this'),
    ('P-20', 'error',   'a handler reading an attribute its provider sets only after '
     'sending the message it handles'),
    ('B-01', 'advice',  'an areg::String passed to a printf style log macro'),
    ('B-02', 'advice',  'a range-for over an areg container'),
    ('B-04', 'advice',  'a container name or header with the obsolete TE prefix'),
    ('B-05', 'advice',  'a name with the obsolete NE or TE prefix'),
    ('B-06', 'advice',  'a name with the obsolete IE prefix'),
    ('B-07', 'advice',  'a camelCase accessor on an areg object'),
    ('B-08', 'error',   'a method the framework declares nowhere'),
]


class Finding(object):
    def __init__(self, rule, severity, path, line, text):
        self.rule = rule
        self.severity = severity
        self.path = path
        self.line = line
        self.text = text

    def render(self, base):
        rel = os.path.relpath(self.path, base).replace('\\', '/')
        return '%s:%d: %s %s: %s' % (rel, self.line, self.severity.upper(),
                                     self.rule, self.text)


def folded_uses(findings, base):
    """Findings with every other P-02 line of a name whose declaration P-02 reports
    folded into that declaration's finding, by its location."""
    def name_of(finding):
        if finding.rule != 'P-02' or not finding.text.startswith('"'):
            return None
        return finding.text.split('"')[1]
    declared = {}
    for finding in findings:
        if ' is declared here, ' in finding.text:
            declared.setdefault(name_of(finding), (finding, []))
    if not declared:
        return findings
    kept = []
    for finding in findings:
        owner, uses = declared.get(name_of(finding), (None, None))
        if owner is not None and finding is not owner \
                and ' is declared here, ' not in finding.text:
            uses.append('%s:%d' % (os.path.relpath(finding.path, base).replace('\\', '/'),
                                   finding.line))
            continue
        kept.append(finding)
    for owner, uses in declared.values():
        if uses:
            owner.text += '%s The name is used at %s too.' % (
                '' if owner.text.endswith('.') else '.', ', '.join(uses))
    return kept


def strip_noise(line):
    """Remove a line comment and the contents of string literals."""
    line = re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)
    line = re.sub(r"'(?:[^'\\]|\\.)*'", "''", line)
    cut = line.find('//')
    return line[:cut] if cut >= 0 else line


def split_args(text, open_paren):
    """The top level arguments of a call whose '(' is at open_paren.

    Returns a list of stripped argument strings, or None when the parentheses do
    not close on this text -- a macro split across lines is skipped rather than
    guessed at.
    """
    depth = 0
    current = []
    args = []
    for index in range(open_paren, len(text)):
        char = text[index]
        if char in '([{':
            depth += 1
            if depth == 1:
                continue
        elif char in ')]}':
            depth -= 1
            if depth == 0:
                args.append(''.join(current).strip())
                return args
        if depth == 1 and char == ',':
            args.append(''.join(current).strip())
            current = []
        else:
            current.append(char)
    return None


def suppressed(lines, number, rule):
    """B8. True when the finding is silenced on its own line or the one above.

    `// areg-check: ignore` silences every rule on the line; naming rules after it
    silences only those. The comment on the line above applies to the line below,
    which is where a macro or a long call usually needs it.
    """
    for index in (number - 1, number - 2):
        if index < 0 or index >= len(lines):
            continue
        match = IGNORE_RE.search(lines[index])
        if match is None:
            continue
        named = match.group(1)
        if named is None:
            return True
        if rule in [part.strip() for part in named.split(',')]:
            return True
    return False


def areg_variables(lines):
    """Variables in this file whose declared type belongs to areg.

    B-01 and B-07 both report a call only on one of these, so that an application
    calling getName() on a type of its own is never touched.
    """
    names = {}
    for raw in lines:
        for kind, var in AREG_DECL_RE.findall(strip_noise(raw)):
            if var not in ('return', 'const', 'if', 'while', 'for'):
                names[var] = kind
    return names



def shadowed_variables(lines, areg_vars):
    """areg variable names that the same file also declares with another type."""
    shadowed = set()
    for raw in lines:
        for kind, var in OTHER_DECL_RE.findall(strip_noise(raw)):
            if var in areg_vars and not kind.startswith('areg'):
                shadowed.add(var)
    return shadowed


def is_build_tree(path):
    """True for a directory CMake configured, whatever --build called it.

    Only the default name is on SKIP_DIRS. A project built into another directory
    has CMake's own probe sources under it, which no CMakeLists.txt of the project
    names and which P-15 then reports.
    """
    return os.path.isfile(os.path.join(path, 'CMakeCache.txt'))


def project_root_of(path):
    """The directory of the project one file belongs to, or None.

    areg-project.json is what setup_project.py writes at the root and what
    build_project.py reads, so it names the root exactly. A project made by hand has
    none, and then the root is the outermost CMakeLists.txt in an unbroken chain above
    the file -- unbroken, so a project inside a larger repository stops at its own root
    and not at the repository's.
    """
    here = os.path.dirname(os.path.abspath(path))
    while True:
        if os.path.isfile(os.path.join(here, 'areg-project.json')):
            return here
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent

    here = os.path.dirname(os.path.abspath(path))
    while not os.path.isfile(os.path.join(here, 'CMakeLists.txt')):
        parent = os.path.dirname(here)
        if parent == here:
            return None
        here = parent
    parent = os.path.dirname(here)
    while os.path.isfile(os.path.join(parent, 'CMakeLists.txt')):
        here, parent = parent, os.path.dirname(parent)
    return here


def companion_of(path):
    """The *Generated file under src/services/ a component source derives from, or None."""
    folder, name = os.path.split(os.path.abspath(path))
    stem, ext = os.path.splitext(name)
    if ext not in ('.cpp', '.hpp') or stem.endswith(GENERATED):
        return None
    parts = folder.split(os.sep)
    if 'src' not in parts:
        return None
    at = len(parts) - 1 - parts[::-1].index('src')
    found = os.sep.join(parts[:at + 1] + [GENERATED_DIR] + parts[at + 1:] +
                        [stem + GENERATED + ext])
    return found if os.path.isfile(found) else None


def block_end(lines, opening):
    """The index of the line closing the block a "{" line at opening starts."""
    depth = 0
    for index in range(opening, len(lines)):
        depth += lines[index].count('{') - lines[index].count('}')
        if depth == 0:
            return index
    return len(lines) - 1


def joined_source(path):
    """A component source and its *Generated companion as one text, as the class was
    before the generator split it: each hook call replaced by the hook's body.

    Returns (text, origin), origin[i] the (path, line) of line i + 1, or None for a
    source with no companion.
    """
    companion = companion_of(path)
    if companion is None:
        return None
    stem = os.path.splitext(os.path.basename(path))[0]
    with open(path, encoding='utf-8', errors='replace') as handle:
        own = handle.read().split('\n')
    with open(companion, encoding='utf-8', errors='replace') as handle:
        gen = [re.sub(r'\b%s%s\b' % (stem, GENERATED), stem, line)
               for line in handle.read().split('\n')]
    own_at = [(path, number + 1) for number in range(len(own))]
    gen_at = [(companion, number + 1) for number in range(len(gen))]
    if path.endswith('.hpp'):
        start = next((i for i, line in enumerate(own)
                      if re.match(r'class %s\b' % stem, line)), None)
        close = next((i for i in range(len(gen) - 1, -1, -1) if gen[i] == '};'), None)
        if start is None or close is None:
            return None
        opening = next(i for i in range(start, len(own)) if own[i].startswith('{'))
        end = block_end(own, opening)
        lines = own[:start] + gen[:close] + own[opening + 1:end] + gen[close:] + own[end + 1:]
        origin = (own_at[:start] + gen_at[:close] + own_at[opening + 1:end] +
                  gen_at[close:] + own_at[end + 1:])
        return '\n'.join(lines), origin
    bodies, kept, kept_at, index = {}, [], [], 0
    head = re.compile(r'^(?:void %s::(%s\w+)|%s::%s)\(' % (stem, HOOK, stem, stem))
    while index < len(own):
        found = head.match(own[index])
        opening = index + 1
        while found and opening < len(own) and own[opening] != '{':
            opening += 1
        if found and opening < len(own):
            end = block_end(own, opening)
            bodies[found.group(1) or stem] = list(zip(own[opening + 1:end],
                                                      own_at[opening + 1:end]))
            index = end + 1
            while index < len(own) and not own[index].strip():
                index += 1
            continue
        kept.append(own[index])
        kept_at.append(own_at[index])
        index += 1
    lines, origin = kept, kept_at
    call = re.compile(r'^( *)(%s\w+)\([^;]*\);$' % HOOK)
    index = 0
    while index < len(gen):
        found = call.match(gen[index])
        body = bodies.pop(found.group(2), None) if found else None
        if body is not None:
            pad = found.group(1)
            for text, at in body:
                lines.append(pad + text[4:] if text.strip() else '')
                origin.append(at)
            index += 1
            continue
        lines.append(gen[index])
        origin.append(gen_at[index])
        if re.match(r'^%s::%s\(' % (stem, stem), gen[index]) and stem in bodies:
            opening = next(i for i in range(index, len(gen)) if gen[i] == '{')
            end = block_end(gen, opening)
            lines += gen[index + 1:end]
            origin += gen_at[index + 1:end]
            for text, at in bodies.pop(stem):
                lines.append(text)
                origin.append(at)
            index = end
            continue
        index += 1
    for name, body in bodies.items():
        lines += ['void %s::%s()' % (stem, name), '{'] + [text for text, _ in body] + ['}']
        origin += [body[0][1] if body else (path, 1)] * 2 + [at for _, at in body] + \
            [body[-1][1] if body else (path, 1)]
    return '\n'.join(lines), origin


def collect_sources(base):
    found = []
    for path, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs
                   if d not in SKIP_DIRS and not d.startswith('.')
                   and not is_build_tree(os.path.join(path, d))]
        for name in sorted(files):
            if name.endswith(SOURCE_EXT):
                found.append(os.path.join(path, name))
    return sorted(found)


# The generate target, where it can sit relative to a project root. The walk skips
# it, so it is reached only by name.
GENERATE_DIRS = ('generate', 'generated',
                 os.path.join('build', 'generate'),
                 os.path.join('build', 'generated'))


def check_generate_target(base, findings, read):
    """P-01 inside the generate target: a source file the generator did not write.

    The target is rewritten on every build, so a file kept there is lost without a
    diagnostic. The generated files themselves are not read: nothing static tells an
    edited one from an untouched one.
    """
    for relative in GENERATE_DIRS:
        folder = os.path.join(base, relative)
        if not os.path.isdir(folder):
            continue
        for path, dirs, files in os.walk(folder):
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            for name in sorted(files):
                if not name.endswith(SOURCE_EXT):
                    continue
                full = os.path.join(path, name)
                text = read(full)
                if text is None:
                    continue
                if any(GENERATED_BANNER in line
                       for line in text.splitlines()[:BANNER_LINES]):
                    continue
                findings.append(Finding(
                    'P-01', 'advice', full, 1,
                    'this file is under the generate directory and carries no generator '
                    'banner. The next build rewrites the directory and the file is gone; '
                    'keep it with the application sources'))


# The one exit of a scaffolded application, and the call it wraps. A project
# defining the first has main() return the stored code; one calling the second
# anywhere but inside that definition returns nothing and loses it.
EXIT_DEFINITION = re.compile(r'\bvoid\s+quit_with\s*\(\s*int\b')
SIGNAL_QUIT = re.compile(r'\bApplication::signal_quit\s*\(')


def exit_bodies(sources, read):
    """The file and line range of every quit_with() definition, one per program.

    A prototype is not the definition: the header of a scaffolded project declares
    quit_with() beside the class, and each main.cpp defines it. Only a definition's own
    body may reach signal_quit().
    """
    found = []
    for path in sources:
        text = read(path)
        if text is None:
            continue
        lines = text.splitlines()
        for number, line in enumerate(lines):
            if EXIT_DEFINITION.search(line) is None or ';' in line:
                continue
            found.append((path, number, body_range(lines, number)))
    return found


# A class and the bases it derives from, and one entry of a constructor's
# initialiser list.
CLASS_BASES_RE = re.compile(r'\bclass\s+(\w+)\s*(?:final\s*)?:\s*([^{;]+)')
BASE_NAME_RE = re.compile(r'(?:public|protected|private|virtual)?\s*'
                          r'([A-Za-z_][\w:]*)')
INITIALISER_RE = re.compile(r'^\s*[,:]\s*([A-Za-z_][\w:]*)\s*\(')
SELF_CALL_RE = re.compile(r'\bself\s*\(\s*\)')


def base_classes(sources, read):
    """Every name some class in this project derives from."""
    bases = set()
    for path in sources:
        text = read(path)
        if text is None:
            continue
        for _derived, listed in CLASS_BASES_RE.findall(text):
            for name in BASE_NAME_RE.findall(listed):
                if name not in ('public', 'protected', 'private', 'virtual'):
                    bases.add(name.split('::')[-1])
    return bases


def check_base_initialisers(sources, findings, read):
    """P-19. self() in a base initialiser is a member call on an object that is
    not one yet.

    The bases are constructed before the object exists as its own type, so a
    member call made from a base initialiser is undefined behaviour and a
    sanitizer reports it. A member initialiser runs after every base, and self()
    is correct there.
    """
    bases = base_classes(sources, read)
    if not bases:
        return
    for path in sources:
        text = read(path)
        if text is None:
            continue
        for number, raw in enumerate(text.splitlines()):
            line = strip_noise(raw)
            hit = INITIALISER_RE.match(line)
            if hit is None or not SELF_CALL_RE.search(line):
                continue
            if hit.group(1).split('::')[-1] not in bases:
                continue
            findings.append(Finding(
                'P-19', 'error', path, number + 1,
                'self() is a member call, and this is a base initialiser: the '
                'object is not of its own type yet, which the standard leaves '
                'undefined and a sanitizer reports. Pass *this: '
                'static_cast<areg::Component &>(*this)'))


def check_single_exit(sources, findings, read):
    """P-18. A component that quits past quit_with() throws its exit code away.

    main() returns the code quit_with() stored, so a source calling signal_quit()
    elsewhere ends the process with nothing stored and it exits 0. A scenario
    asserting a non-zero exit then passes on a run that failed. The same call is what
    tells a consumer's own shutdown from a lost provider: nothing the framework
    reports at service_connected() separates them, measured on three public queries.

    The rule applies only where quit_with() is defined, so a program that ends itself
    directly and returns its own code is not touched.
    """
    bodies = exit_bodies(sources, read)
    if not bodies:
        return
    holder = bodies[0][0]
    for path in sources:
        text = read(path)
        if text is None:
            continue
        for number, line in enumerate(text.splitlines()):
            if SIGNAL_QUIT.search(line) is None:
                continue
            if any(path == where and first <= number <= last
                   for where, first, last in bodies):
                continue
            findings.append(Finding(
                'P-18', 'error', path, number + 1,
                'this ends the application past quit_with(), which {} defines and '
                'main() reads: the process exits 0 whatever went wrong, and a scenario '
                'asserting a non-zero exit passes on a failing run. Call '
                'quit_with(code). It is also what a consumer tests with is_quitting() '
                'to tell its own shutdown from a lost provider'
                .format(os.path.basename(holder))))


def check_open_markers(sources, findings, read):
    """P-17. A marker the scaffold left is a requirement nobody wrote.

    gen_skeleton.py writes one wherever a rule of the application belongs, and
    fill_markers.py takes each filled one out. One still in a source is a hole no
    other check reports: the project builds, the scenarios pass and the hole stays.
    """
    for path in sources:
        text = read(path)
        if text is None:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            found = TODO_MARKER_RE.search(line)
            if found is None:
                continue
            findings.append(Finding(
                'P-17', 'error', path, number,
                'marker "{}" is still open: {}. Write its body here and delete this '
                'line, or send it as the section "== {}:{}" of the bodies. '
                'Nothing else reports an unfilled marker, so a project carrying one '
                'passes every other check'
                .format(found.group(1), found.group(2).rstrip('.'),
                        os.path.basename(path), found.group(1))))


def collect_documents(base, suffix='.siml'):
    found = []
    for path, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs
                   if d not in SKIP_DIRS and not d.startswith('.')]
        for name in sorted(files):
            if name.endswith(suffix):
                found.append(os.path.join(path, name))
    return sorted(found)


# A composite reports that its nested level finished by sending itself the
# event named by OnFinal, and that event is queued. Entering the nested Final runs
# its EntryList at once, still inside the composite; the transition out of the
# composite runs later. An operation placed there therefore observes the state the
# machine is leaving, not the one it is going to.
FINAL_OPERATIONS = ('ActionCall', 'AttributeSet', 'TimerStart', 'TimerStop',
                    'EventSend')
FSML_IGNORE = 'areg-check: ignore ' + FINAL_ENTRY_CODE


def line_of(lines, name, occurrence=1):
    """The line a state name is declared on, or 1 when it cannot be found.

    occurrence picks which declaration of a repeated name is wanted, counting
    from 1 in document order.
    """
    needle = 'Name="%s"' % name
    seen = 0
    for number, line in enumerate(lines):
        if needle in line:
            seen += 1
            if seen == occurrence:
                return number + 1
    return 1


def check_state_names(doc, root, lines, findings):
    """Two states of one document sharing a name.

    Every level is flattened into one C++ enumeration, so the collision is across
    the whole document and not only within a level. A Kind="Start" marker is a
    state here, which is why a nested level that also begins at one cannot call it
    Start a second time. The code generator refuses the document for this and
    generates nothing, and it does so at cmake configure time; reporting it here
    costs a run one call instead of a configure and a rebuild.
    """
    counted = {}
    for state in root.iter('State'):
        name = state.get('Name', '')
        if not name:
            continue
        counted[name] = counted.get(name, 0) + 1
        if counted[name] == 1:
            continue
        first = line_of(lines, name)
        findings.append(Finding(
            STATE_NAME_CODE, 'error', doc, line_of(lines, name, counted[name]),
            'state "%s" repeats a name already declared on line %d. State names are '
            'unique across the whole document, not per level: every level is '
            'flattened into one enumeration. Rename this one with its level as a '
            'prefix, the way a nested marker is "WorkStart" and not "Start". '
            'Nothing has to be repointed: a transition names its target by ID'
            % (name, first)))
    return findings


def check_state_machines(machines, findings, problems):
    """A repeated state name, and an operation on a nested Final where ordering
    is not what it looks."""
    for doc in machines:
        try:
            root = ET.parse(doc).getroot()
        except (ET.ParseError, OSError) as err:
            problems.append('%s: cannot be read: %s' % (doc, err))
            continue
        try:
            with open(doc, encoding='utf-8') as handle:
                lines = handle.read().splitlines()
        except OSError:
            lines = []
        check_state_names(doc, root, lines, findings)
        # The composite each nested state sits in. A Final directly under the
        # document's own StateList has none: it ends the whole machine, there is
        # no outer transition, and its EntryList is the only place an operation
        # can go.
        owner = {}
        for holder in root.iter('State'):
            for nested in holder.findall('StateList'):
                for child in nested.findall('State'):
                    owner[id(child)] = holder
        for state in root.iter('State'):
            if state.get('Kind') != 'Final':
                continue
            # Only the composite that raises OnFinal is in question. Without it
            # nothing reports the level as finished, so there is no later
            # transition to move the operation to.
            composite = owner.get(id(state))
            if composite is None or not composite.get('OnFinal'):
                continue
            name = state.get('Name', '')
            described = ' '.join(node.text or ''
                                 for node in state.findall('Description'))
            if FSML_IGNORE in described:
                continue
            for entry in state.findall('EntryList'):
                found = [node.tag for node in entry
                         if node.tag in FINAL_OPERATIONS]
                if not found:
                    continue
                findings.append(Finding(
                    FINAL_ENTRY_CODE, 'advice', doc, line_of(lines, name),
                    'state "%s" is a nested Final and carries %s in its EntryList. '
                    'That runs while the machine is still inside "%s": the "%s" '
                    'event has not been dispatched yet. Move the operation to the '
                    'transition "%s" takes on "%s". If it is meant to run before '
                    'the level is left, say "%s" in the state Description'
                    % (name, ', '.join(sorted(set(found))),
                       composite.get('Name', ''), composite.get('OnFinal'),
                       composite.get('Name', ''), composite.get('OnFinal'),
                       FSML_IGNORE)))
    return findings


def generated_names(documents, base, problems):
    """{document: codegen_names.Names} of every service document codegen.jar generates."""
    try:
        return codegen_names.names_of(documents, base)
    except codegen_names.CodegenError:
        pass
    generated = {}
    for doc in documents:
        try:
            generated.update(codegen_names.names_of([doc], base))
        except codegen_names.CodegenError as error:
            problems.append(str(error))
    return generated


def expected_members(generated):
    """Every member name the generated bases of the service documents declare."""
    names = set()
    for names_of_doc in generated.values():
        names.update(names_of_doc.members())
    return names


def has_body(lines, start):
    """True when the declaration at `start` opens a brace block, not a `;`.

    A pure declaration inside a class body ends in a semicolon. Treating it as
    a definition would make the whole rest of the class look like its body.
    """
    for index in range(start, min(start + 12, len(lines))):
        clean = strip_noise(lines[index])
        if index == start:
            head = clean
            paren = head.find('(')
            clean = head[paren:] if paren >= 0 else head
        for char in clean:
            if char == '{':
                return True
            if char == ';':
                return False
    return False


def body_range(lines, start):
    """Index of the last line of the brace block opened at or after `start`."""
    depth = 0
    seen = False
    for index in range(start, len(lines)):
        clean = strip_noise(lines[index])
        for char in clean:
            if char == '{':
                depth += 1
                seen = True
            elif char == '}':
                depth -= 1
                if seen and depth <= 0:
                    return index
        if seen and depth <= 0:
            return index
    return len(lines) - 1


# A class built on a generated base: a provider, a consumer or a client of a service.
SERVICE_BASE_RE = re.compile(r'\b\w+(?:ProviderBase|ConsumerBase|Stub|ClientBase)\b')


def serves_service(path, text, read):
    """Whether a source or the header of the same name names a generated base."""
    if SERVICE_BASE_RE.search(text):
        return True
    stem = os.path.splitext(path)[0]
    for suffix in ('.hpp', '.h'):
        if os.path.isfile(stem + suffix):
            header = read(stem + suffix)
            if header and SERVICE_BASE_RE.search(header):
                return True
    return False


def check_file(path, lines, known, findings, serves=True):
    """serves: the file or its header names a generated base, so its own members are
    the ones the service documents generate."""
    in_model = False
    model_roles = {}
    handled = set()
    areg_vars = areg_variables(lines)
    shadowed = shadowed_variables(lines, areg_vars)

    for number, raw in enumerate(lines[:BANNER_LINES]):
        if GENERATED_BANNER in raw:
            findings.append(Finding(
                'P-01', 'advice', path, number + 1,
                'this file carries the generator banner, so it is a copy of a '
                'file under the generate directory. The next build rewrites the '
                'original and the copy silently stops matching it; change the '
                'service document instead'))
            break

    for number, raw in enumerate(lines):
        line = strip_noise(raw)
        stripped = line.strip()

        if MODEL_BEGIN_RE.search(line):
            in_model = True
            model_roles = {}
        elif MODEL_END_RE.search(line):
            in_model = False

        if in_model:
            for role in ROLE_RE.findall(raw):
                if role in model_roles:
                    findings.append(Finding(
                        'P-09', 'error', path, number + 1,
                        'role name "%s" is already registered in this model at '
                        'line %d; the role name is the routing identity'
                        % (role, model_roles[role])))
                else:
                    model_roles[role] = number + 1

        if stripped.startswith('#include') and '/private/' in raw:
            if 'DebugDefs.hpp' not in raw:
                findings.append(Finding(
                    'P-07', 'error', path, number + 1,
                    'a header under private/ is not API: %s' % raw.strip()))

        if re.search(r'\b(throw|try|catch)\b', line):
            findings.append(Finding(
                'P-08', 'error', path, number + 1,
                'AREG neither throws nor catches; return bool, std::optional '
                'or an error code'))

        # An #include keeps its quotes stripped by strip_noise, so the header
        # name is read from the raw line instead. The TE prefix reaches an
        # application through the include first, which is where it is caught.
        subject = raw if stripped.startswith('#include') else line
        if LEGACY_CONTAINER_RE.search(subject):
            findings.append(Finding(
                'B-04', 'advice', path, number + 1,
                'the container is areg::ArrayList, areg::HashMap or '
                'areg::LinkedList, with no TE prefix, and the headers are '
                'ArrayList.hpp, HashMap.hpp and LinkedList.hpp'))
        else:
            for name in LEGACY_NAME_RE.findall(subject):
                if name in LEGACY_NAMES:
                    findings.append(Finding(
                        'B-05', 'advice', path, number + 1,
                        '"%s" was removed when areg was renamed and no such '
                        'file or symbol exists. Names now live in namespace '
                        'areg, types are PascalCase and methods are '
                        'snake_case; grep for the replacement rather than '
                        'recalling it. One NE namespace does survive, '
                        'NEMultitargetRouterSettings in '
                        'framework/mtrouter/app/MTRouterNames.hpp, and it is '
                        'the only one' % name))
                    break

        subject = raw if stripped.startswith('#include') else line
        for name in IE_NAME_RE.findall(subject):
            if name in LEGACY_IE_NAMES:
                findings.append(Finding(
                    'B-06', 'advice', path, number + 1,
                    '"%s" lost its IE prefix when areg was renamed; the '
                    'interface is now areg::%s. The prefix is gone from the '
                    'public API, not from the framework: two IE names survive '
                    'under component/private/, which no application may include'
                    % (name, name[2:])))
                break

        for var, method in LEGACY_CALL_RE.findall(line):
            if method in LEGACY_ACCESSORS and var in areg_vars:
                findings.append(Finding(
                    'B-07', 'advice', path, number + 1,
                    '"%s" is an areg::%s; every framework method is snake_case, '
                    'so %s() is now %s()'
                    % (var, areg_vars[var], method, LEGACY_ACCESSORS[method])))
                break
        else:
            for method in AREG_STATIC_CALL_RE.findall(line):
                if method in LEGACY_ACCESSORS:
                    findings.append(Finding(
                        'B-07', 'advice', path, number + 1,
                        'every framework method is snake_case, so %s() is now '
                        '%s()' % (method, LEGACY_ACCESSORS[method])))
                    break

        if FRAMEWORK_MEMBERS:
            for var, method in SNAKE_CALL_RE.findall(line):
                if var not in areg_vars or var in shadowed:
                    continue
                kind = areg_vars[var]
                extended = kind.startswith('ext::') or kind in EXTENSION_CLASSES
                declared = ALL_MEMBERS if extended else FRAMEWORK_MEMBERS
                if method in declared or method in LEGACY_ACCESSORS:
                    continue
                findings.append(Finding(
                    'B-08', 'error', path, number + 1,
                    '"%s" is an areg::%s and no public %s header declares '
                    '%s(); the name is remembered, not real. %s'
                    % (var, kind, 'areg, aregextend or areglogger' if extended else 'areg', method,
                       'api_help.py %s --class lists the methods that exist'
                       % kind.split('::')[-1] if extended else
                       'The methods that exist are in docs/agent/40-base-api.md')))
                break
            else:
                for method in AREG_QUALIFIED_CALL_RE.findall(line):
                    if method in ALL_MEMBERS or method in LEGACY_ACCESSORS:
                        continue
                    findings.append(Finding(
                        'B-08', 'error', path, number + 1,
                        'no public areg header declares %s(), in namespace areg or '
                        'in any class of it; the name is remembered, not real. The '
                        'names that exist are in docs/agent/40-base-api.md' % method))
                    break

        if FRAMEWORK_ENUMS:
            for enum, enumerator in AREG_ENUMERATOR_RE.findall(line):
                declared = FRAMEWORK_ENUMS.get(enum)
                if declared is None or enumerator in declared:
                    continue
                findings.append(Finding(
                    'B-09', 'error', path, number + 1,
                    'areg::%s has no enumerator "%s"; the name is remembered, '
                    'not real. It declares: %s'
                    % (enum, enumerator, ', '.join(sorted(declared)))))
                break

        if LOG_MACRO_RE.search(line) and '%s' in raw:
            for var, kind in areg_vars.items():
                if kind != 'String':
                    continue
                # Only a bare argument is wrong. A cast or a conversion call
                # spells the intent out and is how the examples pass a String.
                if re.search(r',\s*%s\s*[,)]' % re.escape(var), line):
                    findings.append(Finding(
                        'B-01', 'advice', path, number + 1,
                        '"%s" is an areg::String, not a C string; a printf style '
                        'log macro needs %s.as_string() for %%s' % (var, var)))
                    break

        if known and serves:
            match = OVERRIDE_RE.search(line) or QUALIFIED_RE.search(line)
            if match and GENERATED_RE.match(match.group(1)) \
                    and match.group(1) not in known:
                findings.append(Finding(
                    'P-02', 'error', path, number + 1,
                    '"%s" is not derivable from any .siml document in this '
                    'project; see docs/agent/20-service-interface.md'
                    % match.group(1)))
            elif match is None:
                # An invented member is as often called as overridden: a
                # broadcast the document does not declare, a response to a
                # request that is not there. The compiler catches it, but only
                # after a build, and the message names the base class rather
                # than the document that is missing the declaration.
                called = next((hit for hit in CALL_RE.finditer(line)
                               if not OBJECT_CALL_RE.search(line[:hit.start()])), None)
                if called and called.group(1) not in known:
                    word = re.search(r'(\w+)[\s*&]*$', line[:called.start()])
                    if word and word.group(1) not in CALL_PREFIX_WORDS:
                        findings.append(Finding(
                            'P-02', 'error', path, number + 1,
                            '"%s" is declared here, and no .siml document in this '
                            'project declares it. %s' % (called.group(1), RESERVED_NAMES)))
                    else:
                        findings.append(Finding(
                            'P-02', 'error', path, number + 1,
                            '"%s" is called but no .siml document in this project '
                            'declares it; see docs/agent/20-service-interface.md'
                            % called.group(1)))

        if QUIT_RE.search(line):
            guard = [strip_noise(lines[i])
                     for i in range(max(0, number - 6), number)]
            guard = [g for g in guard
                     if 'ASSERT' not in g and 'OUTPUT_' not in g
                     and re.search(r'\b(if|else|case|switch)\b|==|!=', g)]
            window = ' '.join(guard)
            if NON_TERMINAL_RE.search(window) and 'Rejected' not in window \
                    and 'Shutdown' not in window:
                findings.append(Finding(
                    'P-05', 'error', path, number + 1,
                    'Disconnected, ConnectionLost and Failed are transient: the '
                    'consumer may connect again, and consumer_connected() then '
                    'reports it; only Rejected and Shutdown are terminal'
                    if in_consumer_connected(lines, number) else
                    'Disconnected, ConnectionLost and Failed are transient and '
                    'the framework reconnects; only Rejected and Shutdown are '
                    'terminal'))

        ctor = CTOR_RE.match(line)
        if ctor and has_body(lines, number):
            end = body_range(lines, number)
            for inner in range(number, end + 1):
                body = strip_noise(lines[inner])
                bad = re.search(r'\b(request_\w+|notify_on_\w+)\s*\(', body)
                if bad and 'ConsumerBase' not in body:
                    findings.append(Finding(
                        'P-04', 'error', path, inner + 1,
                        '"%s" runs in a constructor, where nothing is connected; '
                        'send it from service_connected() or any later handler'
                        % bad.group(1)))
            handled.update(range(number, end + 1))
            continue

        if number in handled:
            continue

        handler = HANDLER_RE.search(line)
        if handler and ('final' in line or 'override' in line
                        or QUALIFIED_RE.search(line)) \
                and has_body(lines, number):
            end = body_range(lines, number)
            for inner in range(number + 1, end + 1):
                body = strip_noise(lines[inner])
                hit = BLOCKING_RE.search(body)
                if hit:
                    findings.append(Finding(
                        'P-06', 'error', path, inner + 1,
                        'blocking inside "%s" stops every component on that '
                        'dispatcher thread; use a timer or another thread'
                        % handler.group(1)))
            handled.update(range(number, end + 1))

    containers = set()
    for raw in lines:
        for _, name in AREG_CONTAINER_DECL_RE.findall(strip_noise(raw)):
            containers.add(name)
    if containers:
        for number, raw in enumerate(lines):
            line = strip_noise(raw).rstrip()
            match = RANGE_FOR_RE.search(line)
            iterated = any(var in containers for var in CONTAINER_ITER_RE.findall(line))
            if (match and match.group(1) in containers) or iterated:
                findings.append(Finding(
                    'B-02', 'advice', path, number + 1,
                    'an areg container has no begin()/end(); iterate by index '
                    'with size() and operator[]'))


def check_roles(sources, findings, read):
    """P-03.

    A role can be registered through a constant instead of a literal, so a
    dependency is reported only when its exact text appears nowhere else in the
    project. That still catches the mistake this rule exists for, a misspelling,
    without inventing failures for code that names its roles once.
    """
    roles = set()
    literals = set()
    deps = []
    for path in sources:
        text = read(path)
        if text is None:
            continue
        roles.update(ROLE_RE.findall(text))
        for number, raw in enumerate(text.splitlines()):
            found = DEP_RE.findall(raw)
            for dep in found:
                deps.append((dep, path, number + 1))
            if not found:
                literals.update(LITERAL_RE.findall(raw))
    for dep, path, number in deps:
        if dep not in roles and dep not in literals:
            findings.append(Finding(
                'P-03', 'error', path, number,
                'no component is registered under the role name "%s"; the '
                'dependency string must equal a provider role name character '
                'for character' % dep))


def check_subscriptions(sources, findings, read):
    """P-12. A consumer that handles a notification it never asked for.

    A broadcast and an attribute update reach a consumer only after it subscribes:
    notify_on_broadcast_<name>(true) or notify_on_<name>_update(true). The override
    without the subscription compiles, runs, and waits: the handler is never called
    and the application sits there with nothing to report.

    Decided across the whole project, because the override and the subscription are
    often in different files. A name is reported only when the subscribing call
    appears nowhere at all.
    """
    subscribed = set()
    overrides = []
    for path in sources:
        text = read(path)
        if text is None:
            continue
        for name in re.findall(r'\bnotify_on_(\w+)\s*\(', text):
            subscribed.add(name)
        for number, raw in enumerate(text.splitlines()):
            line = strip_noise(raw)
            match = re.search(r'\bvoid\s+(?:\w+::)?(broadcast_(\w+)|on_(\w+)_update)\s*\('
                              r'[^;]*\)\s*(?:const\s*)?(final|override)\b', line)
            if match:
                member = match.group(1)
                subscription = ('broadcast_' + match.group(2)) if match.group(2) \
                    else (match.group(3) + '_update')
                overrides.append((member, subscription, path, number + 1))

    for member, subscription, path, number in overrides:
        if subscription not in subscribed:
            findings.append(Finding(
                'P-12', 'error', path, number,
                '"%s" is overridden but nothing calls notify_on_%s(true); '
                'without the subscription the handler is never called and the '
                'application waits for a notification that is never sent'
                % (member, subscription)))


def check_deferred_responses(sources, findings, read, allow_todo=False):
    """P-13. A response answered later, with the request never released.

    A request handler holds its request until it returns. A provider that answers
    later must call unblock_current_request() inside the handler, which releases the
    request and returns the session id that prepare_response() later restores.
    Storing an id and calling prepare_response() without the release leaves the
    request busy: one client never sees it, and the second is refused with
    RequestBusy.

    Decided across the whole project, because the handler that defers and the method
    that answers are usually in different files. prepare_response() is reported only
    when unblock_current_request() appears nowhere at all -- there is no other way to
    obtain a session id, so a project that calls one and not the other is wrong.
    With allow_todo, a request handler still open leaves it undecided.
    """
    released = False
    pending = False
    deferred = []
    for path in sources:
        text = read(path)
        if text is None:
            continue
        for number, raw in enumerate(text.splitlines()):
            line = strip_noise(raw)
            if 'unblock_current_request' in line:
                released = True
            marker = TODO_MARKER_RE.search(raw)
            if marker and marker.group(1).startswith('request_'):
                pending = True
            if re.search(r'\bprepare_response\s*\(', line):
                deferred.append((path, number + 1))

    if not released and not (allow_todo and pending):
        for path, number in deferred:
            findings.append(Finding(
                'P-13', 'error', path, number,
                'prepare_response() answers a request that was deferred, but nothing '
                'calls unblock_current_request(); without the release the request stays '
                'busy and a second client is refused with RequestBusy'))
    check_late_responses(sources, findings, read)


# The keywords whose parenthesised head opens a block that is not a function.
NOT_FUNCTIONS = {'if', 'for', 'while', 'switch', 'catch', 'return', 'sizeof',
                 'decltype', 'alignof', 'static_assert'}
FUNCTION_HEAD_RE = re.compile(r'(~?\w+)\s*\(')
CLASS_HEAD_RE = re.compile(r'\b(?:class|struct)\s+(\w+)(?:\s+final)?\s*(?::[^;{}()]*)?$')
FUNCTION_TAIL_RE = re.compile(r'\)\s*(?:(?:const|noexcept|override|final|volatile)\s*)*$')
CALLED_NAME_RE = re.compile(r'\b(\w+)\s*\(')
RESPONSE_CALL_RE = re.compile(r'\bresponse_(\w+)\s*\(')
# The callbacks areg dispatches to a component, each one its own event.
DISPATCH_RE = re.compile(r'(?:process_timer|process_event|service_connected|request_\w+'
                         r'|response_\w+|broadcast_\w+|on_\w+_update)$')
DEFINITION_BEFORE_RE = re.compile(r'\bvoid\s+(?:\w+\s*::\s*)*$')


def code_text(text):
    """The text with comments and string contents removed, line breaks kept."""
    text = '\n'.join(strip_noise(line) for line in text.splitlines())
    return re.sub(r'/\*.*?\*/', lambda m: '\n' * m.group(0).count('\n'), text,
                  flags=re.DOTALL)


def function_bodies(code):
    """(name, start, end, owner) of every function body in code, end exclusive.

    A brace opens a function body when the text since the last ';', '{' or '}'
    ends with a parameter list, and a class body when it follows class or struct.
    owner is the class a body belongs to, by its qualifier or by the class body
    around it, or None. Every other brace is a block of its enclosing body.
    """
    found = []
    stack = []
    last = 0
    for index, char in enumerate(code):
        if char == '{':
            head = code[last:index]
            kind, name, owner = 'block', None, None
            match = CLASS_HEAD_RE.search(head)
            if match:
                kind, name = 'class', match.group(1)
            else:
                match = FUNCTION_HEAD_RE.search(head)
                if match and FUNCTION_TAIL_RE.search(head) \
                        and match.group(1) not in NOT_FUNCTIONS:
                    kind, name = 'function', match.group(1)
                    qualified = re.search(r'(\w+)\s*::\s*' + re.escape(name) + r'\s*\(', head)
                    if qualified:
                        owner = qualified.group(1)
                    else:
                        owner = next((entry[1] for entry in reversed(stack)
                                      if entry[0] == 'class'), None)
            stack.append((kind, name, owner, index))
            last = index + 1
        elif char == '}':
            if stack:
                kind, name, owner, start = stack.pop()
                if kind == 'function':
                    found.append((name, start, index + 1, owner))
            last = index + 1
        elif char == ';':
            last = index + 1
    return found


def check_late_responses(sources, findings, read):
    """P-13. A response sent after its request handler returned, with no release.

    A response_<name>() sent from a timer, an event or another callback answers a
    request whose handler has already returned. Unless request_<name>() released
    it with unblock_current_request(), directly or through a function it calls,
    the request stays busy and the next caller is refused with RequestBusy.
    A sender is reported only when the project's own calls reach it from such a
    callback and not from request_<name>(): a call made through generated code,
    such as a state machine action, is not followed. A sending function that
    calls prepare_response() is left to the rule above.
    """
    files = []
    bodies = {}
    owned = set()
    for path in sources:
        text = read(path)
        if text is None:
            continue
        code = code_text(text)
        spans = function_bodies(code)
        files.append((path, text, code, spans))
        for name, start, end, owner in spans:
            bodies.setdefault(name, []).append(code[start:end])
            owned.add((owner, name))

    def reached_from(names):
        seen = set(names)
        pending = list(names)
        while pending:
            for body in bodies.get(pending.pop(), []):
                for called in CALLED_NAME_RE.findall(body):
                    if called in bodies and called not in seen \
                            and not DISPATCH_RE.match(called):
                        seen.add(called)
                        pending.append(called)
        return seen

    def releases(names):
        return any('unblock_current_request' in body
                   for name in names for body in bodies.get(name, []))

    reach = {}
    reported = set()
    for path, text, code, spans in files:
        lines = text.splitlines()
        for match in RESPONSE_CALL_RE.finditer(code):
            if DEFINITION_BEFORE_RE.search(code[max(0, match.start() - 200):match.start()]):
                continue
            request = 'request_' + match.group(1)
            if request not in bodies:
                continue
            enclosing = [s for s in spans if s[1] < match.start() < s[2]]
            if not enclosing:
                continue
            sender, start, end, owner = min(enclosing, key=lambda s: s[2] - s[1])
            if 'prepare_response' in code[start:end]:
                continue
            before = code[max(0, match.start() - 40):match.start()]
            if not OBJECT_CALL_RE.search(before) \
                    and (owner, match.group(0).rstrip('( ')) in owned:
                continue
            if request not in reach:
                roots = [name for name in bodies
                         if name != request and DISPATCH_RE.match(name)]
                reach[request] = (reached_from([request]), reached_from(roots))
            inside, late = reach[request]
            if sender in inside or sender not in late or releases(inside) \
                    or (path, start, request) in reported:
                continue
            number = code.count('\n', 0, match.start()) + 1
            if suppressed(lines, number, 'P-13'):
                continue
            reported.add((path, start, request))
            findings.append(Finding(
                'P-13', 'error', path, number,
                '%s() is sent from %s(), after %s() has returned, but %s() never '
                'calls unblock_current_request(); the request stays busy and the '
                'next caller is refused with RequestBusy. In %s(): const '
                'areg::SessionID session{ unblock_current_request() }; keep it, and '
                'answer with: if (prepare_response(session)) %s(...);'
                % (match.group(0).rstrip('( '), sender, request, request, request,
                   match.group(0).rstrip('( '))))


# A call reaches this component's own members when it is bare or made through this,
# self() or the mOwner a generated client forwards to.
OWN_CALL_RE = re.compile(r'(?:\bthis\s*->|\bself\(\)\s*\.|\bmOwner\s*(?:\.|->))\s*$')
STALE_DEPTH = 4
RESET_ARG_RE = re.compile(r'\(\s*(?:0[uUlL]*|false|nullptr|(?:[\w:]+\s*)?\{\s*\})\s*\)')


def parameter_names(code, start):
    """The parameter names of the function whose body opens at start, in order."""
    close = code.rfind(')', 0, start)
    depth, index = 0, close
    while index >= 0:
        if code[index] == ')':
            depth += 1
        elif code[index] == '(':
            depth -= 1
            if depth == 0:
                break
        index -= 1
    names = []
    for param in code[index + 1:close].split(','):
        found = re.findall(r'(\w+)\s*(?:=[^,]*)?$', param.strip())
        if found and found[-1] not in ('void', 'const'):
            names.append(found[-1])
    return names


def service_messages(generated):
    """{name: services} of every send and handler name, and {getter: (setter, services)}."""
    sends, getters = {}, {}
    for document, names in generated.items():
        service = os.path.splitext(os.path.basename(document))[0]
        for kind in ('response', 'broadcast'):
            for element in names.entries(kind):
                if names.has(kind, element):
                    sends.setdefault(names.name(kind, element), set()).add(service)
        for element in names.entries('attribute'):
            if not (names.has('attribute', element, 'set')
                    and names.has('attribute', element, 'get')
                    and names.has('attribute', element, 'on_update')):
                continue
            setter = names.name('attribute', element, 'set')
            getter = names.name('attribute', element, 'get')
            sends.setdefault(setter, set()).add(service)
            sends.setdefault(names.name('attribute', element, 'on_update'),
                             set()).add(service)
            entry = getters.setdefault(getter, (setter, set()))
            entry[1].add(service)
    return sends, getters


LOOP_HEAD = re.compile(r'\b(for|while)\s*\(|\bdo\s*\{')


def closing(text, at, opening, closer):
    """The index after the bracket that closes the one at index at, or len(text)."""
    depth = 0
    for index in range(at, len(text)):
        if text[index] == opening:
            depth += 1
        elif text[index] == closer:
            depth -= 1
            if depth == 0:
                return index + 1
    return len(text)


def in_later_loop(body, first, second):
    """Whether the token at second is inside a loop that starts after the token at first.

    Braced and unbraced loop bodies count.
    """
    for head in LOOP_HEAD.finditer(body, first, second):
        if head.group(1):
            start = closing(body, body.index('(', head.start()), '(', ')')
        else:
            start = head.end() - 1
        rest = body[start:]
        skipped = len(rest) - len(rest.lstrip())
        if rest[skipped:skipped + 1] == '{':
            end = closing(body, start + skipped, '{', '}')
        else:
            end = body.find(';', start)
            end = len(body) if end < 0 else end + 1
        if start <= second < end:
            return True
    return False


def other_branch(text):
    """Whether the end of text is in an else branch of an if whose other branch holds its start.

    text runs from one token of a body to a later one. Braced and unbraced branches count.
    """
    depth = low = paren = ends = 0
    in_else = False
    index = 0
    while index < len(text):
        char = text[index]
        if char == '(':
            paren += 1
        elif char == ')':
            paren -= 1
            if paren < 0:
                paren, ends = 0, 2
        elif char == '{':
            depth += 1
        elif char == '}':
            depth -= 1
            if depth < low:
                low, ends, in_else = depth, 0, False
            elif depth == low:
                ends, in_else = ends + 1, False
        elif char == ';' and paren == 0 and depth == low:
            ends, in_else = ends + 1, False
        elif char == 'e' and depth == low and text.startswith('else', index) \
                and not (index and (text[index - 1].isalnum() or text[index - 1] == '_')) \
                and not (text[index + 4:index + 5].isalnum() or text[index + 4:index + 5] == '_'):
            if ends <= 1:
                ends, in_else = 0, True
            index += 4
            continue
        index += 1
    return in_else


def user_lines(text, code):
    """A test of a position in code: whether its line lies inside a written body, or
    None when the text holds no written body, so all of it is the user's. A body still
    as the generator filled it is not a written one."""
    regions, opened = [], None
    lines = text.splitlines()
    for number, line in enumerate(lines, 1):
        if fill_markers.BODY_OPEN.search(line):
            opened = number
        elif opened is not None and fill_markers.BODY_END.search(line):
            if any(inner.strip() != fill_markers.UNTOUCHED for inner in lines[opened:number - 1]):
                regions.append((opened, number))
            opened = None
    if not regions:
        return None
    breaks = [index for index, char in enumerate(code) if char == '\n']

    def inside(at):
        number = bisect.bisect_left(breaks, at) + 1
        return any(first < number < last for first, last in regions)
    return inside


def check_stale_reads(generated, sources, findings, read):
    """P-20. A handler reading an attribute that the provider sets after sending its message.

    A provider's messages reach a consumer in the order sent, and a consumer's getter
    returns what has arrived so far. A handler of a response, a broadcast or an
    update that reads another attribute of the same service therefore reads the value
    from before every set_ the provider calls after sending that message. Reported
    where a function sends the message and later, on the same path, sets the
    attribute with no set_ of it before, and a handler of the message reads it.
    Calls to the project's own functions are followed on both sides, and a member an
    update handler assigns counts as that attribute. A constructor is not a sender, a
    set_ to a literal 0, false or {} is not the message a handler acts on, and two
    attributes whose update handlers each read the other are not reported. A set_ in a
    loop that starts after the message sets a series of values, none of them one a
    handler of that message can wait for, and is not reported either. Nor is a set_
    followed on the same path by the same message again: that one carries the value.
    In a file that holds written bodies, only a read inside one of them counts.
    """
    sends, getters = service_messages(generated)
    if not sends or not getters:
        return
    setter_of = {setter: getter for getter, (setter, _) in getters.items()}
    update_of = {'on_%s_update' % getter: getter for getter in getters
                 if 'on_%s_update' % getter in sends}

    spans_of = []
    by_owner = {}
    by_name = {}
    heads = {}
    for path in sources:
        text = read(path)
        if text is None:
            continue
        code = code_text(text)
        spans = function_bodies(code)
        spans_of.append((path, text, code, spans))
        user = user_lines(text, code)
        for name, start, end, owner in spans:
            body = (code[start + 1:end - 1], owner, start + 1, user)
            by_owner.setdefault((owner, name), []).append(body)
            by_name.setdefault(name, []).append(body)
            heads.setdefault((owner, name), []).append(parameter_names(code, start))

    def callees(owner, name):
        return by_owner.get((owner, name)) or by_name.get(name, [])

    # A member an update handler assigns its value to holds that attribute, so reading
    # it is reading the getter.
    copies = {}
    for (owner, name), found in by_owner.items():
        getter = next((update_of[update] for update in update_of
                       if name == update or name.endswith('_' + update)), None)
        if getter is None:
            continue
        for (body, _owner, _base, _user), params in zip(found, heads.get((owner, name), [])):
            values = [param for param in params[:1]] + [re.escape(getter) + r'\s*\(']
            for member in re.findall(r'\b(m[A-Z]\w*)\s*=\s*(?:%s)\b' % '|'.join(values),
                                     body):
                copies.setdefault(member, getter)

    def tokens(body, user=None):
        """(position, blocks, kind, name) of the sends, reads, calls and exits of a body.

        blocks is the tuple of the blocks open at the token, each (position, head). The
        name of a read is (getter, what it spelled). With user, a read at a position it
        rejects is left out.
        """
        found = []

        def blocks_at(at):
            open_blocks = [(0, '')]
            for index, char in enumerate(body[:at]):
                if char == '{':
                    head = body[:index].rstrip()
                    cut = max(head.rfind(';'), head.rfind('{'), head.rfind('}'))
                    open_blocks.append((index, head[cut + 1:].strip()))
                elif char == '}' and len(open_blocks) > 1:
                    open_blocks.pop()
            return tuple(open_blocks)
        for match in re.finditer(r'\b(return|break|continue|goto)\b', body):
            found.append((match.start(), blocks_at(match.start()), 'exit', match.group(1)))
        for call in CALLED_NAME_RE.finditer(body):
            called, at = call.group(1), call.start()
            if DEFINITION_BEFORE_RE.search(body[max(0, at - 60):at]):
                continue
            before = body[max(0, at - 40):at]
            mine = not OBJECT_CALL_RE.search(before) or OWN_CALL_RE.search(before)
            if called in getters and re.match(r'\(\s*\w+\s*\)', body[call.end() - 1:]):
                if user and not user(at):
                    continue
                kind, called = 'read', (called, called + '()')
            elif not mine:
                continue
            elif called in sends and called not in update_of:
                kind = 'reset' if called.startswith('set_') \
                    and RESET_ARG_RE.match(body[call.end() - 1:]) else 'send'
            elif not DISPATCH_RE.match(called) and called in by_name:
                kind = 'call'
            else:
                continue
            found.append((at, blocks_at(at), kind, called))
        if copies:
            for match in re.finditer(r'\b(%s)\b(?!\s*=(?!=))' % '|'.join(map(re.escape, copies)),
                                     body):
                if user and not user(match.start()):
                    continue
                found.append((match.start(), blocks_at(match.start()), 'read',
                              (copies[match.group(1)], match.group(1))))
        found.sort(key=lambda item: item[0])
        return found

    summaries = {}

    def summary(owner, name, depth=0, seen=frozenset()):
        """(sends, reads, acts) a function may make on any path, its callees included.

        reads maps each getter read to the first spelling of that read.
        """
        key = (owner, name)
        if key in summaries:
            return summaries[key]
        sent, readings, acts = set(), {}, set()
        if depth <= STALE_DEPTH and key not in seen:
            for body, body_owner, base, user in callees(owner, name):
                at_user = (lambda at, base=base, user=user: user(base + at)) if user else None
                for _at, _blocks, kind, called in tokens(body, at_user):
                    if kind in ('send', 'reset'):
                        sent.add(called)
                        if kind == 'send':
                            acts.add(called)
                    elif kind == 'read':
                        readings.setdefault(*called)
                    elif kind == 'call':
                        more = summary(body_owner, called, depth + 1, seen | {key})
                        sent |= more[0]
                        for getter, spelled in more[1].items():
                            readings.setdefault(getter, spelled)
                        acts |= more[2]
            if depth == 0:
                summaries[key] = (sent, readings, acts)
        return sent, readings, acts

    def handled(name):
        """The message a function handles, by its name or the suffix a forward adds."""
        for message in sends:
            if not message.startswith('set_') \
                    and (name == message or name.endswith('_' + message)):
                return message
        return None

    def reaches(body, first, second, exits):
        """Whether the token second runs after first on one path through body."""
        first_blocks = first[1]
        for at, blocks, _kind, _name in exits:
            if first[0] < at < second[0] and blocks == first_blocks[:len(blocks)]:
                return False
        return not other_branch(body[first[0]:second[0]])

    readers = {}
    for path, text, code, spans in spans_of:
        for name, start, end, owner in spans:
            message = handled(name)
            if message is None:
                continue
            readings = summary(owner, name)[1]
            for getter in sorted(readings):
                if getter != update_of.get(message):
                    readers.setdefault(message, {}).setdefault(getter, (name, readings[getter]))

    def sent_by(token, owner, acting=False):
        """What a token may send; acting leaves out a set_ to a literal 0, false or {}."""
        if token[2] == 'send' or (token[2] == 'reset' and not acting):
            return {token[3]}
        if token[2] == 'call':
            return summary(owner, token[3])[2 if acting else 0]
        return set()

    reported = set()
    for path, text, code, spans in spans_of:
        lines = text.splitlines()
        for name, start, end, owner in spans:
            if name == owner or name.startswith('~'):
                continue
            body = code[start + 1:end - 1]
            found = tokens(body)
            exits = [token for token in found if token[2] == 'exit']
            flow = [token for token in found if token[2] in ('send', 'reset', 'call')]
            for index, token in enumerate(flow):
                for message in sorted(sent_by(token, owner, acting=True)):
                    key = message if not message.startswith('set_') \
                        else 'on_%s_update' % setter_of.get(message, '')
                    if key not in readers:
                        continue
                    before = set()
                    for earlier in flow[:index]:
                        before |= sent_by(earlier, owner)
                    for place, later_token in enumerate(flow[index + 1:], index + 2):
                        if not reaches(body, token, later_token, exits) \
                                or in_later_loop(body, token[0], later_token[0]):
                            continue
                        if any(message in sent_by(again, owner, acting=True)
                               and reaches(body, later_token, again, exits)
                               for again in flow[place:]):
                            continue
                        for later in sorted(sent_by(later_token, owner)):
                            getter = setter_of.get(later)
                            if getter is None or later in before or later == message \
                                    or getter not in readers[key] \
                                    or not (sends[key] & getters[getter][1]):
                                continue
                            if key in update_of and update_of[key] in \
                                    readers.get('on_%s_update' % getter, {}):
                                continue
                            number = code.count('\n', 0, start + 1 + token[0]) + 1
                            if (path, number, key, getter) in reported \
                                    or suppressed(lines, number, 'P-20'):
                                continue
                            reported.add((path, number, key, getter))
                            handler, spelled = readers[key][getter]
                            what = '%s()' % getter if spelled == getter + '()' else \
                                '%s, which on_%s_update() fills from %s(),' % (
                                    spelled, getter, getter)
                            findings.append(Finding(
                                'P-20', 'error', path, number,
                                '%s() sends %s() and only later %s(), and %s() reads '
                                '%s when that %s arrives: a handler sees only what '
                                'arrived before its own message, so it reads the value '
                                'from before this %s(). Call %s() before %s(), or make '
                                'that check in on_%s_update itself'
                                % (name, message, later, handler, what,
                                   'update' if key.startswith('on_') else 'message',
                                   later, later, message, getter)))


# P-15. addExecutable takes the source files after the target name. A
# hand-written .cpp left out of every one of them compiles nowhere, so the symbols
# it defines are missing at link time, in a diagnostic that names a mangled
# constructor and not the file. The runbook runs this checker before cmake.
CMAKE_LISTS = 'CMakeLists.txt'
CMAKE_SOURCE_EXT = ('.cpp', '.cxx', '.cc')


def collect_cmake(base):
    """Every CMakeLists.txt of the project, as one string, or None when there is none."""
    found = []
    for path, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs
                   if d not in SKIP_DIRS and not d.startswith('.')]
        if CMAKE_LISTS in files:
            found.append(os.path.join(path, CMAKE_LISTS))
    return sorted(found)


def check_sources_declared(base, sources, findings, read):
    """P-15: a hand-written source file no executable lists.

    Only the names are compared. A source is declared wherever its file name appears
    in a CMakeLists.txt of the project, which accepts a name reached through a
    variable and reports the file that is named nowhere at all.
    """
    listings = collect_cmake(base)
    if not listings:
        return
    declared = ''
    for path in listings:
        text = read(path)
        if text is not None:
            declared += text
    if not declared:
        return
    for path in sources:
        name = os.path.basename(path)
        if not name.endswith(CMAKE_SOURCE_EXT):
            continue
        if name in declared:
            continue
        findings.append(Finding(
            'P-15', 'error', path, 1,
            '%s is not named in any CMakeLists.txt of this project, so nothing '
            'compiles it; add it to the addExecutable that needs it'
            % name))


def check_timer_dispatch(sources, findings, read):
    """P-16. A timer dispatched by the name it was constructed with.

    Timer's constructor stores areg::generate_name(timerName), which appends a
    nanosecond stamp, so name() returns "<prefix>:{...}" and never equals the
    string the timer was built with. Every branch is skipped, process_timer does
    nothing, and the application waits. Timers are told apart by address.
    """
    literal = re.compile(r'\.name\s*\(\s*\)\s*[=!]=\s*(?:"|String\s*\()'
                         r'|(?:"[^"]*"|String\s*\([^)]*\))\s*[=!]=\s*\w+\.name\s*\(\s*\)')
    for path in sources:
        text = read(path)
        if text is None:
            continue
        params = set(re.findall(r'\bprocess_timer\s*\(\s*(?:const\s+)?'
                                r'(?:areg::)?Timer\s*&\s*(\w+)', text))
        if not params:
            continue
        for number, raw in enumerate(text.splitlines()):
            line = strip_noise(raw)
            if not literal.search(line):
                continue
            for name in params:
                if re.search(r'\b%s\s*\.name\s*\(' % re.escape(name), line):
                    findings.append(Finding(
                        'P-16', 'error', path, number + 1,
                        'the timer name is generated from the string the timer was '
                        'constructed with, so "%s.name()" never equals a literal and '
                        'this branch is never taken; compare the address, '
                        '"&%s == &mYourTimer", or a name it holds, '
                        '"%s.name() == mYourTimer.name()"' % (name, name, name)))
                    break


def check_threads(sources, findings, read):
    """P-10 and P-11, both of which need the whole project to decide.

    P-10. A watchdog timeout is a per thread number in the model. It is enforced
    only while the watchdog manager runs. Application::setup() starts it with the
    service manager (startServicing, second argument, true by default), or alone
    when startWatchdog, the fifth argument, is true. A timeout registered while
    every setup() passes startServicing false and no startWatchdog is a guard that
    never fires, which reads in the model as though the thread is protected.

    P-11. The model stores a REGISTER_WORKER_THREAD consumer name as
    "<role>:<name>" (areg::create_component_item_name), and worker_thread_consumer()
    is asked for that name; one it does not answer starts no worker thread, silently.
    A project answers it only through ComponentEntry::mWorkerThreads or
    create_component_item_name(); without either, every registration is reported.

    The plan asked P-11 to catch an event sent to a thread name that no thread
    answers to. That is not detectable: send_event takes a DispatcherThread
    reference, never a name, so the mistake cannot be written. This is the
    adjacent defect that can.
    """
    timeouts = []
    watchdog_on = False
    setup_seen = False
    consumers = []
    from_entry = False

    for path in sources:
        text = read(path)
        if text is None:
            continue
        lines = text.splitlines()
        for number, raw in enumerate(lines):
            line = strip_noise(raw)

            if WATCHDOG_ON_RE.search(line):
                watchdog_on = True
            setup = SETUP_RE.search(line)
            if setup:
                setup_seen = True
                args = split_args(line, line.index('(', setup.end() - 1)) or []
                servicing = len(args) < 2 or args[1].strip() != 'false'
                if servicing or (len(args) >= 5 and args[4].strip() == 'true'):
                    watchdog_on = True

            match = WATCHDOG_MACRO_RE.search(line)
            if match:
                args = split_args(line, match.end() - 1)
                index = WATCHDOG_TIMEOUT_ARG[match.group(1)]
                if args and len(args) > index:
                    value = args[index]
                    if value not in ('0', 'areg::WATCHDOG_IGNORE',
                                     'WATCHDOG_IGNORE', 'NECommon::WATCHDOG_IGNORE'):
                        timeouts.append((value, path, number + 1))

            worker = WORKER_MACRO_RE.search(raw)
            if worker:
                # The name is read from the raw line, before strip_noise() blanks its
                # strings, so the report can show it.
                args = split_args(raw, worker.end() - 1)
                if args and len(args) >= 2:
                    name = args[1].strip()
                    if len(name) > 1 and name.startswith('"') and name.endswith('"'):
                        name = name[1:-1]
                    consumers.append((name, path, number + 1))
            if WORKER_ENTRY_RE.search(line):
                from_entry = True

    if timeouts and setup_seen and not watchdog_on:
        value, path, number = timeouts[0]
        findings.append(Finding(
            'P-10', 'advice', path, number,
            'a watchdog timeout of %s is registered but the watchdog manager '
            'never starts: setup() starts no service manager and is not asked for '
            'the watchdog. Pass true as its fifth argument, startWatchdog, or '
            'register the thread with no timeout' % value))

    for name, path, number in consumers:
        if not from_entry:
            findings.append(Finding(
                'P-11', 'advice', path, number,
                'the model qualifies the worker consumer name %s by the role, so '
                'worker_thread_consumer() is asked for "<role>:%s", and nothing in the '
                'project answers that name: no worker thread starts. Construct the '
                'consumer with entry.mWorkerThreads[i].mConsumerName, or '
                'areg::create_component_item_name(role, name)' % (name, name.strip('"'))))


# P-02. A generated member called by its bare document name: open_valve(...) where
# the base declares request_open_valve(...). The compiler reports it only after a
# build, and names neither the document nor the prefix.
BARE_CALL_RE = re.compile(r'(?<![\w:.>~#])([a-z_][a-z0-9_]*)\s*\(')
NOT_A_CALL = frozenset(('if', 'for', 'while', 'switch', 'return', 'sizeof', 'catch',
                        'alignof', 'decltype', 'typeid', 'noexcept', 'defined',
                        'static_cast', 'const_cast', 'dynamic_cast', 'reinterpret_cast'))
# Words that may stand before a call without making the line a declaration.
CALL_PREFIX_WORDS = frozenset(('return', 'else', 'case', 'do', 'throw', 'new', 'delete',
                               'co_return', 'co_yield', 'not', 'and', 'or'))
def generated_calls(generated):
    """Each document method by its bare name: (member, required args, all args)."""
    calls = {}
    for names in generated.values():
        for kind in ('request', 'response', 'broadcast'):
            for base in names.entries(kind):
                if not names.has(kind, base):
                    continue
                params = codegen_names.split_params(names.raw_params(kind, base))
                required = len([param for param in params if '=' not in param])
                calls.setdefault(base, []).append((names.name(kind, base), required,
                                                   len(params)))
    return calls


def generated_members(generated):
    """Every member name the generated bases declare, spelled as they declare it.

    An attribute accessor carries no request_, response_ or broadcast_ prefix, so a
    request whose name collides with one -- a request set_level beside an attribute
    Level -- makes the accessor look like a method that dropped its prefix.
    """
    return expected_members(generated)


def declared_anywhere(texts, name):
    """Whether any source declares or defines a function or a macro of this name."""
    pattern = re.compile(r'(?:\b(\w+)[\s*&]+|::|#\s*define\s+)%s\s*\(' % re.escape(name))
    for text in texts:
        for match in pattern.finditer(text):
            if match.group(1) is None or match.group(1) not in CALL_PREFIX_WORDS:
                return True
    return False


def own_helpers(sources, read, known):
    """The names of generated shape the project both declares and calls itself: helpers of
    its own, which no generated base declares or calls."""
    texts = [code_text(text) for text in map(read, sources) if text is not None]
    called = set()
    for text in texts:
        for hit in CALL_RE.finditer(text):
            name = hit.group(1)
            if name in known or name in called:
                continue
            before = text[max(0, hit.start() - 120):hit.start()]
            word = re.search(r'(\w+)[\s*&]*$', before)
            if OBJECT_CALL_RE.search(before) or word is None \
                    or word.group(1) in CALL_PREFIX_WORDS:
                called.add(name)
    return set(name for name in called if declared_anywhere(texts, name))


def check_bare_calls(documents, sources, findings, read):
    """P-02 for a call that dropped its request_, response_ or broadcast_ prefix.

    Reported only when the argument count fits the document method, and when neither
    the project nor the framework declares the bare name.
    """
    calls = generated_calls(documents)
    if not calls:
        return
    members = generated_members(documents)
    texts = {}
    for path in sources:
        text = read(path)
        if text is not None:
            texts[path] = '\n'.join(strip_noise(line) for line in text.splitlines())
    undeclared = {}
    for path, text in sorted(texts.items()):
        for number, line in enumerate(text.splitlines()):
            if line.lstrip().startswith('#'):
                continue
            for match in BARE_CALL_RE.finditer(line):
                name = match.group(1)
                if name not in calls or name in NOT_A_CALL or name in ALL_MEMBERS:
                    continue
                if name in members:
                    continue
                word = re.search(r'(\w+)\s*$', line[:match.start()])
                if word and word.group(1) not in CALL_PREFIX_WORDS:
                    continue
                args = split_args(line, match.end() - 1)
                if args is None:
                    continue
                count = len([arg for arg in args if arg])
                fits = [member for member, required, total in calls[name]
                        if required <= count <= total]
                if not fits:
                    continue
                if name not in undeclared:
                    undeclared[name] = not declared_anywhere(texts.values(), name)
                if undeclared[name]:
                    findings.append(Finding(
                        'P-02', 'error', path, number + 1,
                        '"%s()" is declared nowhere in this project; the generated base '
                        'spells it %s(). See docs/agent/20-service-interface.md'
                        % (name, '() or '.join(fits))))


def read_text(path, problems):
    for encoding in ('utf-8', 'latin-1'):
        try:
            with open(path, 'r', encoding=encoding) as handle:
                return handle.read()
        except UnicodeDecodeError:
            continue
        except OSError as err:
            problems.append('%s: cannot be read: %s' % (path, err))
            return None
    problems.append('%s: cannot be decoded' % path)
    return None


def load_members(api_path):
    """Read the member inventory that sits beside api.json. B-08 needs it.

    Returns an error string when the file exists and cannot supply the list.
    A missing file is not an error: an installed SDK may not ship it, and B-08
    simply does not fire.
    """
    global FRAMEWORK_MEMBERS, FRAMEWORK_ENUMS
    global EXTENSION_MEMBERS, EXTENSION_CLASSES, ALL_MEMBERS
    path = os.path.join(os.path.dirname(os.path.abspath(api_path)), 'members.json')
    if not os.path.isfile(path):
        return None
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            document = json.load(handle)
    except (OSError, ValueError) as problem:
        return 'cannot read %s: %s' % (path, problem)
    members = document.get('members') or []
    if not members:
        return '%s carries no member list' % path
    FRAMEWORK_MEMBERS = frozenset(members)
    extension = document.get('extension') or {}
    EXTENSION_MEMBERS = frozenset(extension.get('members') or [])
    EXTENSION_CLASSES = frozenset(extension.get('classes') or [])
    ALL_MEMBERS = FRAMEWORK_MEMBERS | EXTENSION_MEMBERS
    enums = {}
    for source in (document.get('enumerations') or {},
                   extension.get('enumerations') or {}):
        for name, values in source.items():
            enums.setdefault(name, set()).update(values)
    FRAMEWORK_ENUMS = dict((name, frozenset(values)) for name, values in enums.items())
    return None


def load_legacy(api_path):
    """Read the removed-name lists out of api.json into the module globals.

    Returns an error string when the file cannot supply them, otherwise None.
    """
    global LEGACY_NAMES, LEGACY_IE_NAMES
    try:
        with open(api_path, 'r', encoding='utf-8') as handle:
            contract = json.load(handle)
    except (OSError, ValueError) as problem:
        return 'cannot read %s: %s' % (api_path, problem)
    legacy = contract.get('legacy_names', {})
    removed = legacy.get('removed', [])
    removed_ie = legacy.get('removed_ie', [])
    if not removed or not removed_ie:
        return '%s carries no legacy_names.removed / removed_ie list' % api_path
    LEGACY_NAMES = frozenset(removed)
    LEGACY_IE_NAMES = frozenset(removed_ie)
    return None


def audit_legacy(framework_dir):
    """Report names the contract calls removed that a framework tree still declares.

    Also reports a surviving NE, TE or IE name that the contract does not
    mention, which is how the lists are kept honest as the framework changes.
    """
    declared = {}
    name = r'((?:NE|TE|IE)[A-Z][A-Za-z0-9]*)'
    forms = (
        re.compile(r'^\s*(?:template\s*<[^>]*>\s*)?(?:class|struct|namespace)\s+'
                   r'(?:[A-Z_]+_API\s+)?' + name + r'\b'),
        re.compile(r'^\s*using\s+' + name + r'\s*='),
        re.compile(r'^\s*typedef\b.*\b' + name + r'\s*;'),
    )
    for folder, folders, files in os.walk(framework_dir):
        folders[:] = [d for d in folders if d not in SKIP_DIRS]
        for entry in files:
            if not entry.endswith(SOURCE_EXT):
                continue
            path = os.path.join(folder, entry)
            try:
                with open(path, 'r', encoding='utf-8', errors='replace') as handle:
                    lines = handle.read().splitlines()
            except OSError:
                continue
            for line in lines:
                stripped = line.lstrip()
                if stripped.startswith(('*', '//', '/*')):
                    continue
                for form in forms:
                    found = form.match(line)
                    if found:
                        declared.setdefault(found.group(1), path)
    listed = LEGACY_NAMES | LEGACY_IE_NAMES
    resurrected = sorted(name for name in declared if name in listed)
    unlisted = sorted(name for name in declared if name not in listed)
    for gone in resurrected:
        print('error: "%s" is listed as removed but is declared in %s'
              % (gone, declared[gone]))
    for survivor in unlisted:
        print('note: "%s" is declared in %s and is not on any removed list'
              % (survivor, declared[survivor]))
    if not resurrected:
        print('%d removed names checked, none declared in %s'
              % (len(listed), framework_dir))
    return 1 if resurrected else 0


# Words that carry no meaning for the comparison below. "never" and "must" open
# almost every rule and would make any two of them look alike.
AUDIT_NOISE = {'a', 'an', 'the', 'and', 'or', 'of', 'to', 'in', 'on', 'is', 'it',
               'its', 'that', 'this', 'with', 'from', 'for', 'not', 'no', 'be',
               'by', 'as', 'at', 'into', 'when', 'then', 'than', 'they', 'their',
               'them', 'only', 'does', 'do', 'will', 'which', 'while', 'was',
               'are', 'has', 'have', 'had', 'but', 'one', 'never', 'must',
               'every', 'any', 'all', 'can', 'so', 'you', 'your'}


def audit_words(text):
    """The words of a rule that carry its meaning."""
    words = re.findall(r'[A-Za-z][A-Za-z0-9]*', text.lower())
    return {word for word in words if len(word) >= 4 and word not in AUDIT_NOISE}


AUDIT_SPREAD = 4    #!< a word more entries than this use says nothing about pairing


def audit_weights(texts):
    """How much each word says about which two entries are the same rule.

    "application", "role" and "handler" are spread over the list and make any two
    rules look alike. A word that two entries share and the rest do not use is what
    says those two are the same rule written twice.
    """
    counted = {}
    for text in texts:
        for word in audit_words(text):
            counted[word] = counted.get(word, 0) + 1
    return {word: 1.0 / (count - 1)
            for word, count in counted.items() if 2 <= count <= AUDIT_SPREAD}


def audit_overlap(left, right, weight):
    """What two rules share that the rest of the list does not."""
    return sum(weight.get(word, 0.0)
               for word in audit_words(left) & audit_words(right))


def audit_pairing(stated, written, what, problems, labels=None):
    """Reports a rule whose text is closer to another entry than to its own.

    Comparing the ids only proves that both lists have thirteen rows. A bullet
    rewritten to say something else, or a row inserted so every pairing after it
    shifts by one, keeps the ids and the count intact. The pairing is what says the
    two lists still describe the same thirteen mistakes in the same order.
    """
    weight = audit_weights([sentence for _identifier, sentence in stated] + written)
    for rule, text in zip(stated, written):
        identifier, sentence = rule
        if not text:
            continue
        scores = [audit_overlap(sentence, other, weight) for other in written]
        mine = audit_overlap(sentence, text, weight)
        best = max(scores)
        if mine <= 0.0:
            problems.append('%s and its %s have no wording of their own in common: '
                            '"%s" against "%s"'
                            % (identifier, what, sentence[:60], text[:60]))
        elif mine < best:
            closer = [labels[position] if labels else '#%d' % (position + 1)
                      for position, score in enumerate(scores) if score == best]
            problems.append(
                '%s reads closer to the %s of %s than to its own; the lists are out '
                'of step' % (identifier, what, ', '.join(closer)))


def audit_prohibitions(api_path):
    """Do the three lists of prohibitions agree.

    A prohibition is written down twice: as an entry in api.json and as a rule in
    CHECKS. --list prints them as one, which is only true while the two agree, and
    the same hand writes both. The ids are compared exactly, and the wording as well:
    each rule has to read more like the summary standing in its own position than
    like any other.
    """
    problems = []
    try:
        with open(api_path, 'r', encoding='utf-8') as handle:
            contract = json.load(handle)
    except (OSError, ValueError) as failure:
        print('cannot read %s: %s' % (api_path, failure), file=sys.stderr)
        return 2

    prohibitions = contract.get('prohibitions', [])
    stated = [item.get('id') for item in prohibitions]
    # Everything that is not a base API note. One of them is reported under the number
    # the shared rule catalogue gives it rather than under a P- id of its own, so the
    # prefix is no longer what tells the two groups apart.
    checked = [rule for rule, _severity, _summary in CHECKS
               if not rule.startswith('B-')]

    for rule in sorted(set(stated) - set(checked)):
        problems.append('%s is in api.json and no check implements it' % rule)
    for rule in sorted(set(checked) - set(stated)):
        problems.append('%s is implemented and api.json does not state it' % rule)

    named = [(item.get('id'), item.get('rule', '')) for item in prohibitions]
    summaries = {rule: summary for rule, _severity, summary in CHECKS}

    # What api.json says a rule detects, against what the check that implements it
    # is described as finding. This is where P-01 stated one thing and did another.
    detects = [(item.get('id'), item.get('detect')) for item in prohibitions
               if item.get('detect') and summaries.get(item.get('id'))]
    if detects:
        audit_pairing(detects, [summaries[identifier] for identifier, _ in detects],
                      'CHECKS summary', problems,
                      labels=[identifier for identifier, _ in detects])

    for problem in problems:
        print('error: ' + problem)
    print('%d prohibition(s) in api.json, %d implemented' % (len(stated), len(checked)))
    return 1 if problems else 0


def main():
    parser = argparse.ArgumentParser(
        description='Check application sources against docs/agent/api.json.')
    parser.add_argument('path', nargs='?', default='.',
                        help='the project directory, or one file in it, to check '
                             '(default: .)')
    parser.add_argument('--api', default=DEFAULT_API,
                        help='path to api.json (default: the SDK copy)')
    parser.add_argument('--strict', action='store_true',
                        help='let an advisory fail as well')
    parser.add_argument('--allow-todo', action='store_true',
                        help='do not report P-17, the unfilled TODO(you) '
                             'markers the scaffold writes. For a check that runs '
                             'before the bodies are filled')
    parser.add_argument('--list', action='store_true',
                        help='print what is checked and exit')
    parser.add_argument('--audit-legacy', metavar='FRAMEWORK',
                        help='check the removed-name lists against a framework tree')
    parser.add_argument('--audit-prohibitions', action='store_true',
                        help='check api.json and CHECKS agree')
    args = parser.parse_args()

    if args.audit_prohibitions:
        return audit_prohibitions(args.api)

    failure = load_members(args.api)
    if failure:
        print('error: %s' % failure)
        return 2
    failure = load_legacy(args.api)
    if failure is not None:
        print(failure, file=sys.stderr)
        return 2

    if args.audit_legacy:
        return audit_legacy(args.audit_legacy)

    if args.list:
        try:
            with open(args.api, 'r', encoding='utf-8') as handle:
                contract = json.load(handle)
        except (OSError, ValueError):
            contract = {}
        stated = {}
        for item in contract.get('prohibitions', []):
            stated[item.get('id')] = item.get('rule', '')
        for item in contract.get('base_api_notes', []):
            stated[item.get('id')] = item.get('rule', '')
        for rule, severity, summary in CHECKS:
            print('%-5s %-7s %s' % (rule, severity, summary))
            if stated.get(rule):
                print('%12s%s' % ('', stated[rule]))
        return 0

    base = os.path.abspath(args.path)
    # A file is checked inside its project, not on its own: roles, declared sources,
    # the generate target and the single exit are answered by the whole tree, and a
    # file read alone reports every one of them as broken. The project is analysed
    # whole and only this file's findings are printed.
    only = None
    if os.path.isfile(base):
        only, base = base, project_root_of(base)
        if base is None:
            print('%s is in no project: no CMakeLists.txt in it or above it'
                  % only, file=sys.stderr)
            return 2
    if not os.path.isdir(base):
        print('not a directory: %s' % base, file=sys.stderr)
        return 2

    if not os.path.isfile(args.api):
        print('contract not found: %s' % args.api, file=sys.stderr)
        return 2

    problems = []
    documents = collect_documents(base)
    machines = collect_documents(base, '.fsml')
    generated = generated_names(documents, base, problems)
    known = expected_members(generated)
    sources = collect_sources(base)
    if not sources:
        print('no C++ source found under %s' % base, file=sys.stderr)
        return 2

    findings = []
    cache = {}
    origins = {}
    companions = set()
    for path in sources:
        joined = joined_source(path)
        if joined is not None:
            cache[path], origins[path] = joined
            companions.add(os.path.abspath(companion_of(path)))
    counted = len(sources)
    sources = [path for path in sources if os.path.abspath(path) not in companions]

    def read(path):
        if path not in cache:
            cache[path] = read_text(path, problems)
        return cache[path]

    if known:
        known = known | own_helpers(sources, read, known)
    for path in sources:
        text = read(path)
        if text is None:
            continue
        check_file(path, text.splitlines(), known, findings,
                   serves_service(path, text, read))
    check_roles(sources, findings, read)
    check_threads(sources, findings, read)
    check_sources_declared(base, sources, findings, read)
    check_subscriptions(sources, findings, read)
    check_deferred_responses(sources, findings, read, args.allow_todo)
    check_bare_calls(generated, sources, findings, read)
    check_stale_reads(generated, sources, findings, read)
    check_timer_dispatch(sources, findings, read)
    check_generate_target(base, findings, read)
    check_state_machines(machines, findings, problems)
    check_single_exit(sources, findings, read)
    check_base_initialisers(sources, findings, read)
    if not args.allow_todo:
        check_open_markers(sources, findings, read)

    findings = [f for f in findings
                if not suppressed(read(f.path).splitlines() if read(f.path) else [],
                                  f.line, f.rule)]

    for finding in findings:
        origin = origins.get(finding.path)
        if origin and 0 < finding.line <= len(origin):
            finding.path, finding.line = origin[finding.line - 1]

    for note in problems:
        print('note: %s' % note)

    findings.sort(key=lambda f: (f.path, f.line, f.rule))
    findings = folded_uses(findings, base)
    if only is not None:
        findings = [f for f in findings
                    if os.path.abspath(f.path) == only]
    for finding in findings:
        print(finding.render(base))

    errors = [f for f in findings if f.severity == 'error']
    advice = [f for f in findings if f.severity == 'advice']
    print('%d file(s) and %d document(s) checked%s, %d error(s), %d advisory(ies)'
          % (counted, len(documents) + len(machines),
             '' if only is None else ', reporting %s only'
             % os.path.relpath(only, base).replace(os.sep, '/'),
             len(errors), len(advice)))
    if not documents:
        print('note: no .siml document found, so P-02 was not checked')

    if errors or (args.strict and advice):
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
