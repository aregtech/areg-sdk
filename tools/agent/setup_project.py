#!/usr/bin/env python3
# ===========================================================================
# Creates a ready-to-build AREG project outside the SDK.
#
# The project skeleton is one of the recipes under docs/agent/recipes/, copied
# and renamed, so the code a new project starts from is the code the recipes
# already build.
#
#   python3 tools/agent/setup_project.py --name myapp --root ~/myapp --mode local
#   python3 tools/agent/setup_project.py --name myapp --root ~/myapp --mode ipc \
#           --sdk-root /opt/areg-sdk
#
# Run with no arguments on a terminal to be asked for them.
#
# Exit code 0 on success, 1 on a bad argument or a refusal to overwrite,
# 2 when a required tool is missing or the --compile build fails.
# ===========================================================================
import argparse
import json
import os
import re
import shutil
import stat
import sys
import textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen_docs  # noqa: E402
from interpreter import PYTHON  # noqa: E402


def find_agent_docs():
    """Locates the directory holding the agent documentation and its recipes.

    A clone keeps it at <root>/docs/agent, two levels above tools/agent. An
    installation keeps the same tree under share/areg/sdk/docs/agent, next to
    the tools. Returns None when the tools were copied away from both.
    """
    candidates = [os.path.join(HERE, os.pardir, os.pardir, 'docs', 'agent'),
                  os.path.join(HERE, os.pardir, os.pardir, os.pardir,
                               'share', 'areg', 'sdk', 'docs', 'agent'),
                  os.path.join(HERE, os.pardir, os.pardir, os.pardir, os.pardir,
                               'share', 'areg', 'sdk', 'docs', 'agent')]
    for candidate in candidates:
        path = os.path.normpath(candidate)
        if os.path.isdir(os.path.join(path, 'recipes')):
            return path
    return None


SDK_ROOT = os.path.dirname(os.path.dirname(HERE))
# A file only a source tree of the SDK has.
SDK_MARKER = os.path.join('conf', 'cmake', 'areg-functions.cmake')
AGENT_DOCS = find_agent_docs()
RECIPES = os.path.join(AGENT_DOCS, 'recipes') if AGENT_DOCS else ''


def installed_docs_root():
    """The directory an installation keeps AGENTS.md in, or None when this tool does not
    run from an installation."""
    if os.path.isfile(os.path.join(SDK_ROOT, SDK_MARKER)) or not AGENT_DOCS:
        return None
    return os.path.dirname(os.path.dirname(AGENT_DOCS)).replace('\\', '/')


def tools_of(sdk):
    """The directory holding tools/agent for the SDK at sdk. An installation keeps the
    tools apart from AGENTS.md, so there it is the directory this tool runs from."""
    if installed_docs_root() and not os.path.isdir(os.path.join(sdk, 'tools', 'agent')):
        return os.path.dirname(HERE).replace('\\', '/')
    return sdk + '/tools'


def moved_tools(sdk, tools):
    """The sentence that maps the pages' tool paths onto an installation, or ''."""
    if tools == sdk + '/tools':
        return ''
    return ' Where a page writes `<areg-sdk>/tools/`, the tools are in `{}/`.'.format(tools)


# The revision to fetch when --tag is not given. api.json owns it; this literal is
# the answer when api.json cannot be read, and check_corpus.py holds the two equal.
FALLBACK_TAG = 'master'


def default_tag():
    """The git ref docs/agent/api.json says a new project should fetch."""
    path = os.path.join(AGENT_DOCS, 'api.json') if AGENT_DOCS else ''
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            stated = json.load(handle).get('sdk', {}).get('fetch_ref')
    except (OSError, ValueError):
        return FALLBACK_TAG
    return stated or FALLBACK_TAG


DEFAULT_TAG = default_tag()

# Each mode names a recipe and the tokens that carry the project name in its
# CMake files. Only CMake files are rewritten; sources are left as written.
MODES = {
    'local': {
        'recipe': '01-local-single-process',
        'tokens': [('hello_local', '{name}')],
        'binaries': ['{name}'],
        'router': False,
        'expect': [['provider: hello,', 'consumer: greeted']],
    },
    'ipc': {
        'recipe': '02-ipc-two-processes',
        'tokens': [('hello_provider', '{name}_provider'),
                   ('hello_consumer', '{name}_consumer'),
                   ('hello_ipc', '{name}')],
        'binaries': ['{name}_provider', '{name}_consumer'],
        'router': True,
        'expect': [['provider: hello,'], ['consumer: greeted']],
    },
}

NAME_PATTERN = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')


def inside(path, tree):
    """True when path is tree itself or lies anywhere under it."""
    tree = os.path.realpath(tree)
    try:
        return os.path.commonpath([os.path.realpath(path), tree]) == tree
    except ValueError:
        return False


def fail(message, code=1):
    # Output already printed is flushed first: stdout is block-buffered into a
    # pipe, so without this the error reaches the reader before the lines it is
    # about.
    sys.stdout.flush()
    sys.stderr.write('error: {}\n'.format(message))
    sys.exit(code)


def check_tools(needs_git):
    """Reports the tools the created project will need to build."""
    missing = [tool for tool in (['cmake'] + (['git'] if needs_git else []))
               if shutil.which(tool) is None]
    if missing:
        fail('not found on PATH: {}'.format(', '.join(missing)), 2)


def ask(prompt, default):
    try:
        answer = input('{} [{}]: '.format(prompt, default)).strip()
    except EOFError:
        return default
    return answer or default


def fetch_block(sdk_root, tag, hint=None):
    """The FetchContent lines that bring in the SDK: a local copy, or the installed
    package with GitHub as the fallback."""
    if sdk_root:
        return ('FetchContent_Declare(areg SOURCE_DIR "{}")\n'
                'FetchContent_MakeAvailable(areg)'.format(sdk_root.replace('\\', '/')))
    find = 'FIND_PACKAGE_ARGS CONFIG' + (' HINTS "{}"'.format(hint) if hint else '')
    return ('FetchContent_Declare(areg\n'
            '    GIT_REPOSITORY https://github.com/aregtech/areg-sdk.git\n'
            '    GIT_TAG "{}"\n'
            '    {})\n'
            'FetchContent_MakeAvailable(areg)'.format(tag, find))


INCLUDE_ROOT = 'include_directories("${CMAKE_CURRENT_SOURCE_DIR}")'


def rewrite_top_cmake(path, name, sdk_root, tag):
    with open(path, encoding='utf-8') as handle:
        text = handle.read()

    # Built from the same source the recipe's literal is held to, so the block
    # this looks for cannot drift from the block the recipes carry.
    old = fetch_block(None, DEFAULT_TAG)
    if old not in text:
        fail('recipe CMakeLists.txt does not carry the expected FetchContent block')

    # Scaffolded from an installation, the project finds that installation first.
    hint = None
    if installed_docs_root() and not sdk_root:
        hint = os.path.normpath(os.path.join(installed_docs_root(), os.pardir, os.pardir,
                                             os.pardir)).replace('\\', '/')
    text = text.replace(old, fetch_block(sdk_root, tag, hint))

    # The project root on the include path: a header of the project is included as
    # "src/x/Name.hpp" exactly as a generated one is, from any directory of src/.
    if INCLUDE_ROOT not in text:
        text = text.replace('add_subdirectory(src)', INCLUDE_ROOT + '\nadd_subdirectory(src)', 1)

    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(text)


def substitute(path, tokens):
    with open(path, encoding='utf-8') as handle:
        text = handle.read()
    for old, new in tokens:
        text = text.replace(old, new)
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(text)


# A call written in prose, and a macro name. Both become code spans: a placeholder
# such as notify_on_broadcast_<name> is read as a tag by a Markdown renderer.
CALL_RE  = re.compile(r'\b[A-Za-z_][A-Za-z0-9_:]*(?:<[a-z]+>)?[A-Za-z0-9_]*\([^()]*\)')
MACRO_RE = re.compile(r'\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b')


def as_markdown(text):
    """Puts the code written inside a rule sentence into code spans."""
    text = CALL_RE.sub(lambda hit: '`%s`' % hit.group(0), text)
    return MACRO_RE.sub(lambda hit: '`%s`' % hit.group(0), text)


def prohibition_bullets():
    """The prohibitions of docs/agent/api.json, as bullets for the project page.

    Read at generation time rather than copied, so a project written today carries
    the list the SDK states today. Returns None when api.json cannot be read.
    """
    path = os.path.join(AGENT_DOCS, 'api.json') if AGENT_DOCS else ''
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            stated = json.load(handle).get('prohibitions', [])
    except (OSError, ValueError):
        return None
    bullets = []
    for item in stated:
        rule = ' '.join(str(item.get('rule', '')).split())
        if rule:
            bullets.append(textwrap.fill('- ' + as_markdown(imperative(rule)), 88,
                                         subsequent_indent='  '))
    return '\n'.join(bullets) if bullets else None


# This page is resident in every request of a run, so a rule costs its bytes once per
# request. The sentence that states the rule prevents the mistake; the sentences that
# explain the mechanism are what check_contract.py prints at the file and the line the
# moment the rule is broken, which is where they are worth reading.
SENTENCE_END = re.compile(r'(.+?[.!])(?:\s|$)')


def imperative(rule):
    """The sentence that states a rule, without the mechanism behind it."""
    found = SENTENCE_END.match(rule)
    return found.group(1) if found else rule


# The file each harness reads on startup, and whether it needs one at all. A
# harness that reads AGENTS.md itself is not given a second file to disagree with.
# Anything else lands on the project's AGENTS.md only if it is pointed there.
HARNESS_FILES = {
    'claude':   'CLAUDE.md',
    'gemini':   'GEMINI.md',
    'aider':    'CONVENTIONS.md',
    'cline':    '.clinerules',
    'continue': '.continuerules',
    'windsurf': '.windsurfrules',
    'cursor':   '.cursor/rules/project.mdc',
    'copilot':  '.github/copilot-instructions.md',
    'codex':    None,
    'agents':   None,
}

REDIRECT = """{fence}# {name}

This file exists only so that this harness lands in the right place. It holds no
content of its own.

**Read [`AGENTS.md`]({up}AGENTS.md) in this project's root.** It is the whole guide
for this project: what it is, how to build and run it, which page of the AREG SDK
documentation answers which question, and what never to do.

Do not search this project or the SDK before reading it.

<!-- Written by the AREG SDK setup_project.py. Edit AGENTS.md, never this file. -->
"""

REDIRECT_FENCE = {
    '.cursor/rules/project.mdc':
        '---\ndescription: project entry point\nalwaysApply: true\n---\n',
    'CLAUDE.md': '@AGENTS.md\n\n',
}


# The part of a project AGENTS.md this tool owns. A rerun replaces what lies between
# the two lines and leaves everything around them as the project's authors wrote it.
AGENTS_BEGIN = '<!-- areg-sdk:begin -- written by setup_project.py; a rerun replaces this block -->'
AGENTS_END = '<!-- areg-sdk:end -->'
# The first line of the guide an earlier setup_project.py wrote, without the markers.
LEGACY_GUIDE = 'An application built on the AREG framework.'

ATTACH = """## Building with AREG

This project uses the AREG SDK at `{sdk}` for its multithreading, IPC and
service components. Before writing code that uses areg, read `{sdk}/AGENTS.md`:
it routes each task to the one page that answers it. Never search the SDK.{moved}

| I need to ... | Read |
|---|---|
| Add areg to this project's CMake build | `{sdk}/docs/wiki/02b-cmake-integrate.md` |
| Decide the services and their interfaces | `{sdk}/docs/agent/05-design.md` |
| Add or change a service, provider, consumer, event, timer, worker or state machine | `{sdk}/docs/agent/11-change-project.md` |
| The signature of one framework name | `python3 {tools}/agent/api_help.py <name>` |
| Check the code against the areg contract | `python3 {tools}/agent/check_contract.py <dir> --strict` |
| Work out why it does not work | `{sdk}/docs/agent/51-debug.md` |

What you remember about areg from training is out of date: its names were changed.
Take every name from these pages or from `api_help.py`.
On Windows the interpreter is `python` or `py`, not `python3`.
"""


def place_agents(root, text, keep_reference=None):
    """Puts text into the project AGENTS.md between the markers, without losing a line.

    A missing file is written. A file holding the markers has its block replaced, and
    a guide an earlier version of this tool wrote is replaced whole. Any other file is
    the project's own: the block is appended, unless keep_reference names a path the
    file already mentions. Returns what was done: written, updated, appended or kept.
    """
    path = os.path.join(root, 'AGENTS.md')
    block = '{}\n{}\n{}\n'.format(AGENTS_BEGIN, text.strip('\n'), AGENTS_END)
    if not os.path.isfile(path):
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(block)
        return 'written'
    with open(path, encoding='utf-8', errors='replace') as handle:
        old = handle.read()
    begin, end = old.find(AGENTS_BEGIN), old.find(AGENTS_END)
    if 0 <= begin < end:
        rest = old[end + len(AGENTS_END):].lstrip('\n')
        new, done = old[:begin] + block + rest, 'updated'
    elif LEGACY_GUIDE in '\n'.join(old.splitlines()[:4]):
        new, done = block, 'updated'
    elif keep_reference and keep_reference in old:
        return 'kept'
    else:
        new, done = old.rstrip('\n') + '\n\n' + block, 'appended'
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(new)
    return done


def import_agents_into_claude(root):
    """Adds an @AGENTS.md import to each CLAUDE.md the project already has.

    Claude Code reads AGENTS.md on its own only while no CLAUDE.md exists; a CLAUDE.md
    that imports it loads both. Nothing else in the file changes.
    """
    changed = []
    for relative, target in (('CLAUDE.md', '@AGENTS.md'),
                             ('.claude/CLAUDE.md', '@../AGENTS.md')):
        path = os.path.join(root, *relative.split('/'))
        if not os.path.isfile(path):
            continue
        with open(path, encoding='utf-8', errors='replace') as handle:
            text = handle.read()
        if re.search(r'(^|\s)' + re.escape(target) + r'(\s|$)', text):
            continue
        with open(path, 'a', encoding='utf-8') as handle:
            handle.write(('' if text.endswith('\n') or not text else '\n') + target + '\n')
        changed.append(relative)
    return changed


def attach(root, sdk, quiet):
    """Points an existing project at the SDK: AGENTS.md and nothing else of the scaffold."""
    sdk = sdk.replace('\\', '/')
    tools = tools_of(sdk)
    done = place_agents(root, ATTACH.format(sdk=sdk, tools=tools,
                                            moved=moved_tools(sdk, tools)),
                        keep_reference=sdk + '/AGENTS.md')
    print('{}: AGENTS.md {}'.format(root, {
        'written': 'written',
        'updated': 'updated: the areg block was replaced',
        'appended': 'already existed: the areg block was appended to it',
        'kept': 'already names {}/AGENTS.md: left as it is'.format(sdk)}[done]))
    for relative in import_agents_into_claude(root):
        if not quiet:
            print('  {}: @AGENTS.md import appended, so Claude Code loads AGENTS.md too'
                  .format(relative))
    print('  No file of the project was scaffolded: it keeps its own CMakeLists.txt and '
          'sources.')
    print('  Open your coding agent in {} and describe the component to add.'.format(root))
    return 0


def write_redirects(root, name, harnesses):
    """The pointer file each named harness reads, aimed at the project AGENTS.md.

    A project scaffolded for an unknown agent has to work for any of them. The
    harnesses that read AGENTS.md themselves are skipped, so nothing is written
    that could drift from it.
    """
    written = []
    for harness in harnesses:
        relative = HARNESS_FILES.get(harness)
        if not relative:
            continue
        path = os.path.join(root, *relative.split('/'))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(REDIRECT.format(
                fence=REDIRECT_FENCE.get(relative, ''), name=name,
                up='../' * relative.count('/')))
        written.append(relative)
    return written


def write_agents(root, name, mode, sdk_root, binaries):
    """The project's own AGENTS.md: what an agent working here loads first."""
    sdk = sdk_root or installed_docs_root() or 'build/_deps/areg-src'
    tools = tools_of(sdk)
    # The SDK lands somewhere different for a clone, a fetch and an installed
    # package, so the project is told how to ask rather than given one answer.
    where = ('`build/areg-sdk.paths` names where the SDK is on this machine, one '
             '`key = path` per line: `sdk_root`, `headers`, `agent_docs`, '
             '`agents_md`, `codegen` and `schema`. CMake writes it while it '
             'configures, so '
             'run `cmake -B build` first if it is not there; if it is still absent '
             'after that, ask for the SDK path and pass it as '
             '`-DAREG_SDK_ROOT=<path>`. The commands below assume `{}`.{}'
             .format(sdk if tools == sdk + '/tools' else tools, moved_tools(sdk, tools)))
    never = prohibition_bullets()
    if never is None:
        never = ('- `python3 {}/agent/check_contract.py --list` prints the full list; '
                 'api.json could not be read when this project was created.'.format(tools))
    if MODES[mode]['router']:
        manual = ('\n`./run.sh`, and `run.bat` on Windows, start the same processes '
                  'outside a scenario\nwhen one has to be watched live. They are the '
                  'only hand launchers this project\nhas; the check above stays the '
                  'route that decides whether it works.\n')
    else:
        manual = ('\n`./build/bin/{}` alone starts this project outside a scenario '
                  'when it has to be\nwatched live; the check above stays the route '
                  'that decides whether it works.\n'.format(binaries[0]))

    text = """# {name}

An application built on the AREG framework. AREG generates the communication code
from a service contract; this project implements only the service logic.

## What must be installed

CMake 3.25 or newer, a Java 17 or newer runtime (it runs the code generator), and a
C++17 or newer compiler: GCC, Clang, MSVC or MinGW. Tested on Linux and other POSIX,
macOS, Windows and Cygwin. Python 3 is not needed to build or run this project, only
for the SDK helper scripts listed below.

## Build and run

`design.json` is where the design goes, and every document of this project is generated
from it. `python3 {tools}/agent/gen_docs.py --template design.json` writes it with every
key present and empty, unless it holds a design already. Fill its values and keep its
keys, then:

```bash
python3 {tools}/agent/build_project.py --spec design.json
python3 {tools}/agent/build_project.py --run
```

The same on Windows, where the interpreter is `python` or `py`:

```bat
python {tools}/agent/build_project.py --spec design.json
python {tools}/agent/build_project.py --run
```

The first call builds, and checks the design before anything else: a refused design
stops it within seconds. `--run` rebuilds whatever changed and then runs every scenario in
`scenarios.json`: it starts each process in the order that project needs, waits for
the lines the scenario expects and stops every process it started. These two commands
are the whole route, on both systems, and nothing else here starts a process.

**`--run` exiting 0 is what done means**, and the lines it prints are the evidence to
report. Every requirement a run can show belongs in `scenarios.json`, the peer
going away as a scenario-level `"stop"`. Never start the processes by hand with `&`,
`sleep`, `pkill` or `ps`.
{manual}
Executables are written to `build/bin/`, with the suffix `.exe` on Windows and none
elsewhere.

## Layout

```
src/services/         the documents; the generator reads them at configure time
src/<Name>.hpp/.cpp   one component each, named after its class, in its process's folder
src/provider/main.cpp the model and main() of a process; each process gets a folder
                      (provider/, consumer/, or the names of "programs"); local is flat
areg-project.json     names the design files; build_project.py reads it when no
                      --spec is given, so an edited design still reaches the build
areg-generated.json   what the generator wrote last; the build merges a design change by
                      it. Commit it, never edit it
CMakeLists.txt        finds or fetches the AREG SDK
src/CMakeLists.txt    names the documents and each executable's sources
```

## Where the framework documentation is

{where} Read one page for the task, not the whole set:

| I need to ... | Read |
|---|---|
| **Build this application, start to finish** | `docs/agent/01-runbook.md` - every command in order, if you are not already following it |
| **Anything ordinary** | `docs/agent/00-cheatsheet.md` - what the tools do not write |
| Decide the services and their interfaces | the rules in `design.json`; `docs/agent/05-design.md` for a doubt they leave |
| **Change it**: a service, provider, consumer, event, timer, worker, state machine | `docs/agent/11-change-project.md` |
| What a document generates: what to override, what to call | `docs/agent/20-service-interface.md` section 3 |
| Declare a structure, enum or container | `docs/agent/21-data-types.md` |
| Behaviour that depends on what happened before | `docs/agent/22-state-machine.md` (a `.fsml`) |
| `areg::String` and the containers | the worksheet's list, else `docs/agent/40-base-api.md` before the first line |
| The signature of one framework name | `python3 {tools}/agent/api_help.py <name>` -- never a page, never a header |
| Implement a provider, a consumer, or the model | nothing: `gen_skeleton.py --app` wrote all three. Open `docs/agent/30-provider.md`, `docs/agent/31-consumer.md` or `docs/agent/32-model.md` only at a numbered section `51-debug.md` or `05-design.md` names; several services in one component: `docs/agent/24-component.md` |
| Periodic or delayed work | `timers` in `design.json`, for a provider, a consumer or a worker; in a class of your own: `docs/agent/33-timers.md` |
| A custom event between threads | `docs/agent/23-events.md` |
| Worker threads; watchdogs, a run-time model | a provider's worker: `workers` of its service in `design.json`; otherwise `docs/agent/38-workers.md`; `docs/agent/37-threads.md` |
| The application, components, time, files | `docs/agent/42-runtime-api.md` |
| Log from application code | `docs/agent/34-logging.md` |
| `mtrouter`, `logcollector`, `logobserver` by hand | `docs/agent/50-running.md` |
| A console program: read a command, print a result | `docs/agent/39-console.md` |
| Start the pieces in the right order | nothing: `run_scenarios.py` does it and `--app` wrote `scenarios.json`. `--only` is for iterating on a failure, never for confirming a pass. `docs/agent/53-scenarios.md` for `router`, `lead` and `stop`/`after`/`signal` |
| Write a test | `docs/agent/52-testing.md` |
| Work out why it does not work | `docs/agent/51-debug.md` |
| **Anything this table does not cover** | `AGENTS.md` section 2 in the SDK -- it routes the full set. Never search the SDK by hand |

## Tools

The two commands above are the whole path; `docs/agent/01-runbook.md` sections 3 to 7
carry them step by step and nothing else has to be run by hand. These answer a
question those two cannot, and **reaching for one before you have that question costs
a turn**:

| Ask | Only when |
|---|---|
| `python3 {tools}/agent/gen_skeleton.py --doc <document> --contract` | you need the name a document generates -- a method, or a type a signature is written in. `--todos` lists the markers still open |
| `python3 {tools}/agent/api_help.py <name>` | you need the signature of a **framework** name. Never grep the SDK for one |
| `python3 {tools}/explain_rule.py <number> --at <Element>/@<Attribute>` | `gen_docs.py` refused a document and its `fix:` line was not enough |
| `python3 {tools}/schema_help.py <name> --document fsml` | `gen_docs.py` refused a document over a name. Nothing before that: you write `design.json`, and the generator writes every element name in it |

All take `--help`. On Windows the interpreter is `python` or `py`, not `python3`.

## Never

Each line closes a class of wrong code, not a style preference.
`check_contract.py .` reports the ones the sources of this project can show; the
generated code under `build/` it does not read.

{never}
""".format(name=name, manual=manual, where=where, sdk=sdk, tools=tools, never=never)

    return place_agents(root, text)


def write_scenarios(root, mode, binaries):
    """The scenario that proves the project works, for tools/agent/run_scenarios.py."""
    expectations = MODES[mode]['expect']
    procs = []
    for index, binary in enumerate(binaries):
        spec = {'binary': binary, 'expect': expectations[index]}
        # Only the last process ends by itself; the others are stopped with it.
        if index == len(binaries) - 1:
            spec['exit'] = 0
        procs.append(spec)

    # The expectations below are the recipe's own and stop meaning anything the moment
    # the documents are replaced. The marker says so, and gen_skeleton.py --app
    # replaces them once and clears it. Without it the tool cannot tell a scaffolded
    # expectation from one that was written by hand, and would overwrite both.
    document = {'scenarios': [{'name': 'smoke',
                               'timeout': 60,
                               'router': MODES[mode]['router'],
                               'scaffold': True,
                               'procs': procs}]}
    with open(os.path.join(root, 'scenarios.json'), 'w', encoding='utf-8') as handle:
        json.dump(document, handle, indent=2)
        handle.write('\n')


def write_manifest(root, features=None):
    """The project's record of the files that describe it, for build_project.py.

    A later call given no --spec reads it, so the documents and the application
    are written from the design as it stands rather than left as they were. The
    features the template was written with are kept there for gen_docs.py.
    """
    manifest = {'spec': ['design.json']}
    if features is not None:
        manifest['features'] = features
    with open(os.path.join(root, 'areg-project.json'), 'w', encoding='utf-8') as handle:
        json.dump(manifest, handle, indent=2)
        handle.write('\n')


def write_gitignore(root):
    with open(os.path.join(root, '.gitignore'), 'w', encoding='utf-8') as handle:
        handle.write('build/\nbuild-*/\nproduct/\n*.sqlog\n*.log\n')


def write_run_bat(root, name, binaries):
    """The same start order for Windows, where console mode needs its own window."""
    path = os.path.join(root, 'run.bat')
    start = ('for /f %%p in (\'powershell -NoProfile -Command '
             '"(Start-Process -FilePath \'%BIN%\\{}.exe\' -PassThru).Id"\') '
             'do set {}=%%p')
    lines = ['@echo off',
             'rem Starts the router and the applications in the order they need, and',
             'rem stops the ones it started once the consumer ends.',
             'setlocal',
             'set BIN=build\\bin',
             'rem The router runs in console mode, in a window of its own: --service is',
             'rem the Service Control Manager and returns at once from a command line.',
             'rem It gets its own settings with the router port of config\\project.init.',
             'set PORT=8181',
             'for /f "tokens=2 delims==" %%p in (\'findstr /l /b /c:"router::*::port::tcpip" '
             'config\\project.init 2^>nul\') do set /a PORT=%%p',
             'powershell -NoProfile -Command "(Get-Content \'%BIN%\\config\\areg.init\') -replace '
             '\'^(router::\\*::port::tcpip\\s*=\\s*)\\d+\', (\'${1}\' + \'%PORT%\') | '
             'Set-Content -Encoding ascii \'%BIN%\\mtrouter.init\'"',
             'for /f %%p in (\'powershell -NoProfile -Command '
             '"(Start-Process -FilePath \'%BIN%\\mtrouter.exe\' -ArgumentList '
             '\'--load=.\\mtrouter.init\' -WorkingDirectory \'%BIN%\' -PassThru).Id"\') '
             'do set ROUTER=%%p',
             'rem Waits for the router to listen.',
             'for /l %%i in (1,1,20) do (',
             '    netstat -an | findstr /r /c:":%PORT% .*LISTENING" >nul && goto ready',
             '    timeout /t 1 /nobreak >nul',
             ')',
             ':ready',
             start.format(binaries[0], 'PROVIDER'),
             'timeout /t 1 /nobreak >nul',
             '"%BIN%\\{}.exe"'.format(binaries[1]),
             'set RC=%errorlevel%',
             'taskkill /pid %PROVIDER% /t /f >nul 2>&1',
             'taskkill /pid %ROUTER% /t /f >nul 2>&1',
             'exit /b %RC%']
    with open(path, 'w', encoding='utf-8', newline='\r\n') as handle:
        handle.write('\n'.join(lines) + '\n')


def write_run_script(root, name, binaries):
    """A start order for a multi-process project: router first, provider, consumer."""
    path = os.path.join(root, 'run.sh')
    lines = ['#!/usr/bin/env bash',
             '# Starts the router and the applications in the order they need.',
             'set -eu',
             'BIN=./build/bin',
             '# Every process this script starts in the background. The consumer runs',
             '# in the foreground and ends on its own; the router and the provider do',
             '# not, so a script that leaves either behind adds one orphan per run.',
             '# An orphan holds this script\'s stdout open, and "./run.sh | tail" then',
             '# never ends: the output looks like a hung application.',
             'STARTED=""',
             'stop() { [ -n "$STARTED" ] && kill $STARTED 2>/dev/null || true; }',
             'trap stop EXIT INT TERM',
             '# --service is the unattended mode; the console default draws a live',
             '# status display that only makes sense on a terminal.',
             '# It gets its own settings with the router port of config/project.init.',
             'KEY="router::\\*::port::tcpip[[:space:]]*=[[:space:]]*"',
             'PORT=$(sed -nE "s/^$KEY([0-9]+).*/\\1/p" config/project.init 2>/dev/null || true)',
             'PORT=${PORT:-8181}',
             'sed -E "s/^($KEY)[0-9]+/\\1$PORT/" "$BIN/config/areg.init" > build/mtrouter.init',
             '"$BIN/mtrouter" --service --load="$PWD/build/mtrouter.init" &',
             'STARTED="$!"',
             '# Wait for the router to accept a connection. Only one process can hold',
             '# the port, so this also catches one that was already running.',
             'for _ in $(seq 1 100); do',
             '    (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null && break',
             '    sleep 0.1',
             'done']
    lines += ['"$BIN/{}" &'.format(binaries[0]),
              'STARTED="$STARTED $!"',
              'sleep 1',
              '"$BIN/{}"'.format(binaries[1])]
    with open(path, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write('\n'.join(lines) + '\n')
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def attach_existing(root, args):
    """attach() for the directory named by --root, after the checks a scaffold makes."""
    root = os.path.abspath(root)
    if args.no_agents:
        fail('{} already holds a project, and --no-agents leaves nothing to write'
             .format(root))
    sdk = os.path.abspath(args.sdk_root) if args.sdk_root else \
        (installed_docs_root() or SDK_ROOT)
    if not os.path.isfile(os.path.join(sdk, 'AGENTS.md')):
        fail('no AGENTS.md under the SDK {}; pass --sdk-root'.format(sdk))
    for tree in (sdk, SDK_ROOT):
        if inside(root, tree):
            fail('{} is inside the SDK {}'.format(root, tree))
    return attach(root, sdk, args.quiet)


def existing_project(root):
    """True for a directory holding files, none of them a scaffold of this tool.

    Hidden entries do not count: an agent or an editor started in an empty directory
    leaves its own state there, and that directory is still new. Nor does design.json,
    the input of the generator, written before the scaffold.
    """
    if not os.path.isdir(root):
        return False
    names = [n for n in os.listdir(root) if not n.startswith('.') and n != 'design.json']
    return bool(names) and not os.path.isfile(os.path.join(root, 'areg-project.json'))


def main():
    parser = argparse.ArgumentParser(
        description='Create a ready-to-build AREG project.')
    parser.add_argument('--name', help='project name; a C identifier')
    parser.add_argument('--root', help='directory to create, outside the SDK; defaults to '
                                       './<name>. A directory that already holds a project '
                                       'is not scaffolded: its AGENTS.md is pointed at the SDK')
    parser.add_argument('--mode', choices=sorted(MODES), default=None,
                        help='where the components run. local: one process. ipc: two or '
                             'more processes connected through mtrouter; the scaffold writes '
                             'a provider and a consumer program.')
    parser.add_argument('--sdk-root', default=None,
                        help='use this local SDK copy instead of fetching from GitHub')
    parser.add_argument('--tag', default=None,
                        help='SDK git tag to fetch (default: {})'.format(DEFAULT_TAG))
    parser.add_argument('--features', metavar='LIST', default=None,
                        help='the optional blocks design.json holds, comma-separated: '
                             'machine, timers, workers, steps. Left out, it holds every one')
    parser.add_argument('--force', action='store_true',
                        help='scaffold into a directory that is not empty. Writes '
                             'the scaffolded files over any of the same name and '
                             'leaves every other file alone; nothing is deleted')
    parser.add_argument('--no-agents', action='store_true',
                        help='do not write AGENTS.md into the project')
    parser.add_argument('--harness', action='append', default=None,
                        metavar='NAME',
                        help='also write this harness startup file, pointing at the '
                             'project AGENTS.md, for a harness that does not read '
                             'AGENTS.md itself. Repeatable; "all" writes every one. '
                             'Default: none. Known: ' + ', '.join(sorted(HARNESS_FILES)))
    parser.add_argument('--no-harness', action='store_true',
                        help='write no harness startup file; the default')
    parser.add_argument('--quiet', action='store_true',
                        help='do not list the harness files written')
    parser.add_argument('--compile', action='store_true',
                        help='also configure and compile the scaffold in build/, the '
                             'framework included, so the first build_project.py call '
                             'compiles only the application. Takes minutes')
    args = parser.parse_args()
    features = None if args.features is None else gen_docs.features_of(args.features)

    interactive = sys.stdin.isatty()
    name = args.name
    mode = args.mode
    root = args.root

    # A directory holding files that no scaffold wrote is a project of its own: it is
    # pointed at the SDK and nothing of it is replaced.
    if root and existing_project(root) and not args.force:
        return attach_existing(root, args)

    if name is None:
        if not interactive:
            fail('--name is required when there is no terminal to ask on')
        name = ask('Project name', 'areg_hello')
    if mode is None:
        mode = ask('Mode (local, ipc)', 'local') if interactive else 'local'
    if mode not in MODES:
        fail('unknown mode: {}'.format(mode))
    if root is None:
        root = ask('Project directory', './' + name) if interactive else './' + name

    if existing_project(root) and not args.force:
        return attach_existing(root, args)
    if not NAME_PATTERN.match(name):
        fail('project name "{}" is not a C identifier; it becomes a CMake target'.format(name))

    sdk_root = os.path.abspath(args.sdk_root) if args.sdk_root else None
    if sdk_root and not os.path.isfile(os.path.join(sdk_root, SDK_MARKER)):
        fail('no {} under --sdk-root {}'.format(SDK_MARKER, sdk_root))

    check_tools(needs_git=sdk_root is None)

    root = os.path.abspath(root)
    for sdk in (sdk_root, SDK_ROOT):
        if sdk and os.path.isfile(os.path.join(sdk, SDK_MARKER)) and inside(root, sdk):
            fail('{} is inside the SDK {}. A project is created outside it: run this '
                 'from\n  the project directory with --root .'.format(root, sdk))
    if os.path.isfile(os.path.join(root, 'areg-project.json')) and not args.force:
        fail('{} already holds a project this tool scaffolded.\n'
             '  Pass --force to scaffold into it again. --force writes only the '
             'files this tool\n'
             '  scaffolds -- CMakeLists.txt, src/, scenarios.json, run.sh, '
             '.gitignore -- over any\n'
             '  file of the same name; AGENTS.md keeps every line outside its areg '
             'block. Every\n  other file in the directory is left alone, '
             'and nothing is deleted. Use a different --root to keep the '
             'existing files untouched.'.format(root))

    if not RECIPES:
        fail('agent documentation not found next to {}. Expected it at '
             '../docs/agent (a clone) or ../../share/areg/sdk/docs/agent '
             '(an installation).'.format(HERE))

    recipe = os.path.join(RECIPES, MODES[mode]['recipe'])
    if not os.path.isdir(recipe):
        fail('recipe not found: {}'.format(recipe))

    shutil.copytree(recipe, root, dirs_exist_ok=True)

    tokens = [(old, new.format(name=name)) for old, new in MODES[mode]['tokens']]
    for cmake in (os.path.join(root, 'CMakeLists.txt'),
                  os.path.join(root, 'src', 'CMakeLists.txt')):
        substitute(cmake, tokens)
    rewrite_top_cmake(os.path.join(root, 'CMakeLists.txt'), name, sdk_root,
                      args.tag or DEFAULT_TAG)

    binaries = [b.format(name=name) for b in MODES[mode]['binaries']]
    if not args.no_agents:
        write_agents(root, name, mode, sdk_root, binaries)
        for relative in import_agents_into_claude(root):
            if not args.quiet:
                print('  {}: @AGENTS.md import appended'.format(relative))
        harnesses = [] if args.no_harness else (args.harness or [])
        if 'all' in harnesses:
            harnesses = sorted(HARNESS_FILES)
        unknown = [h for h in harnesses if h not in HARNESS_FILES]
        if unknown:
            fail('unknown harness: {}. Known: {}'
                 .format(', '.join(unknown), ', '.join(sorted(HARNESS_FILES))))
        for relative in write_redirects(root, name, harnesses):
            if not args.quiet:
                print('  {} -> AGENTS.md'.format(relative))
    write_gitignore(root)
    write_scenarios(root, mode, binaries)
    designed = os.path.exists(os.path.join(root, 'design.json'))
    write_manifest(root, None if designed else features)
    if MODES[mode]['router']:
        write_run_script(root, name, binaries)
        write_run_bat(root, name, binaries)

    tools = HERE.replace('\\', '/')
    print('created {} ({} mode)'.format(root, mode))
    if not sdk_root and not args.tag and os.path.isfile(os.path.join(SDK_ROOT, SDK_MARKER)):
        print('  The first build fetches areg "{}" from GitHub, not the SDK this tool runs from.'
              .format(DEFAULT_TAG))
        print('  To build against this SDK, offline, run this command again with --force')
        print('  --sdk-root {}'.format(SDK_ROOT.replace('\\', '/')))
    print('  The sources under src/ are a placeholder: build_project.py replaces them with')
    print('  the application of your own design.json, and writes src/CMakeLists.txt.')
    if designed:
        print('  design.json already carries a design, so it was left as it is.')
    else:
        print('  No design.json yet: gen_docs.py --template - prints every key of a design{},'
              .format('' if features is None else ' with ' + (', '.join(features)
                                                               or 'no optional block')))
        print('  empty. AGENTS.md restates the runbook, and the worksheet carries what')
        print('  scenarios.json needs. Fill the template, then write and build it in one call:')
    print('  {} {}/build_project.py --spec design.json{}'.format(
        PYTHON, tools, '' if designed else ' --write design.json'))
    if args.compile:
        print('    builds the application: this call compiles the framework, below.')
    else:
        print('    that first call compiles the framework too: give it a command timeout')
        print('    of 10 minutes (600000 ms). Every later call takes seconds.')
    print('  {} {}/build_project.py --spec design.json --run'.format(PYTHON, tools))
    print('    once the bodies are filled: builds and runs every scenario in one call.')
    print_scenarios(root, mode)
    if args.compile and not compile_scaffold(root):
        return 2
    return 0


# What a --compile build that failed means: no design is applied yet.
COMPILE_FAILED = ('the scaffold is written, but its own sources did not build, so the '
                  'cause is the compiler, CMake or the SDK, not a design: none is applied '
                  'yet. Report it with the lines above.')


def compile_scaffold(root, build='build'):
    """Configures and compiles the scaffold, the framework included; True when it built."""
    import build_project

    def advise(_lines):
        return COMPILE_FAILED

    print('')
    if not build_project.run('configure', ['cmake', '-B', build], root, kept=1,
                             build=build, heal=build_project.stale_healer(root, build),
                             advise=advise):
        return False
    config, several = build_project.build_config(root, build)
    if not build_project.run('build',
                             ['cmake', '--build', build, '-j',
                              str(build_project.DEFAULT_JOBS)]
                             + (['--config', config] if several else []),
                             root, kept=1, advise=advise):
        return False
    print('')
    print('the framework is compiled: build_project.py compiles only the application.')
    return True


def print_scenarios(root, mode):
    """The scenarios this scaffold wrote, by name, with the processes each starts.

    A scenario is added by editing this file, and the names and process labels the
    edit has to match are in it. Printing them here is what a run otherwise spends a
    request reading back, every time, right before the edit.
    """
    try:
        with open(os.path.join(root, 'scenarios.json'), encoding='utf-8') as handle:
            scenarios = json.load(handle)['scenarios']
    except (OSError, ValueError, KeyError, TypeError):
        return
    if not scenarios:
        return
    print('  scenarios.json already carries {}; a new one is "== scenario <name>" and its '
          'JSON object, in a build_project.py call:'
          .format('one scenario' if len(scenarios) == 1
                  else '{} scenarios'.format(len(scenarios))))
    for scenario in scenarios:
        labels = [spec.get('name') or spec.get('binary', '?')
                  for spec in scenario.get('procs') or []]
        if scenario.get('scaffold'):
            print('    "{}": the placeholder programs {}; build_project.py writes it again with '
                  'the programs of design.json, so it is neither read nor edited'
                  .format(scenario.get('name', '?'), ', '.join(labels) or 'none'))
            continue
        print('    "{}": {} -- the last one leads and ends it'
              .format(scenario.get('name', '?'), ', '.join(labels) or 'no process'))
    if mode == 'ipc':
        print('    build_project.py adds "peer-lost" (its provider killed at a hold step it adds itself) for a '
              'consumer with steps and a reconnect_seconds deadline, for a consumer with '
              'steps "start-order" (it starts first), and for an '
              'interface whose "consumers" block has a reconnect_seconds "consumer-lost" (its consumers '
              'killed): do not write them, and open no page for them; a '
              '"== scenario <name>" worksheet section replaces one.')
    else:
        print('    a peer going away is a scenario of its own, with "stop"; '
              'docs/agent/53-scenarios.md has its keys.')


if __name__ == '__main__':
    sys.exit(main())
