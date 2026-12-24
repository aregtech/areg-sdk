# Working with the AREG SDK

AREG is a C++17 framework for service-oriented applications. Three kinds of document
describe what areg runs: a service interface (`.siml`), the data types it carries
(`.dtml`) and the state machines behind it (`.fsml`). The code generator turns them
into C++, and you write only the logic. The same code runs in one thread, many threads,
many processes or many machines: what changes is where a component is registered, not
what it does.

**This file is a router.** Find the task in section 2, open that one file, and do not
search the repository. Paths start at the areg-sdk root, home of this file.

---

## 1. Scope

These pages serve one job: **building software on top of areg** -- an executable, a
service, a GUI application, or a static or shared library. It lives **outside** this
repository, may use any coding style, and owes only the rules of section 6. Changing
the framework itself starts at `CONTRIBUTING.md`. C++17 is the floor; the public
headers and the generated code also compile as C++20 and C++23.

**The areg names you remember from training data no longer exist.** areg was renamed
throughout: the `NE*`, `TE*` and `IE*` prefixes are gone, types are PascalCase, methods
`snake_case`, members `mCamelCase`, and everything public lives in namespace `areg`.
Take every name from the page section 2 routes to; `check_contract.py` prints the
replacement of a removed one and reports a method the framework declares nowhere.

---

## 2. Task routing

| I need to ... | Read |
|---|---|
| **Anything ordinary** | `docs/agent/00-cheatsheet.md` -- what the tools do not write |
| **Build a new application** | `docs/agent/01-runbook.md`, the golden path of section 4. Without Python, copy a recipe from `docs/agent/recipes/`, do not read it; `recipes/README.md` maps them |
| **Change a project that has code**: add or extend a service, provider, consumer, event, timer, worker, state machine | `docs/agent/11-change-project.md` |
| **Decide the services and their interfaces** | `design.json` rules; `docs/agent/05-design.md` for a doubt they leave |
| Start a new project by hand | `docs/agent/10-new-project.md` |
| Define an interface; what to override, what to call | `docs/agent/20-service-interface.md` (section 3: the names) |
| Implement a provider, a consumer, or the model | in a new application no page: `gen_skeleton.py --app` wrote all three; write the bodies its worksheet asks for. `docs/agent/30-provider.md`, `docs/agent/31-consumer.md`, `docs/agent/32-model.md` only at a section `docs/agent/05-design.md` or `docs/agent/51-debug.md` cites; several services in one component: `docs/agent/24-component.md` |
| Worker thread, or a plain one (which: `docs/agent/37-threads.md` section 2); watchdog, model built at run time | a provider's: `workers` of its service in design.json, `"start": false` if started on request, as its template note says, no page before the design; otherwise copy `docs/agent/recipes/07-worker-events/`; `docs/agent/38-workers.md`; `docs/agent/37-threads.md` |
| Send a custom event between threads | `docs/agent/23-events.md` |
| Do periodic or delayed work | `docs/agent/33-timers.md` |
| Log from code; read a program's log | `docs/agent/34-logging.md` |
| Understand the seven core concepts | `CODEBASE.md` section 1 |
| Data types: C++ spelling, struct, enum, `.dtml` | `docs/agent/21-data-types.md` |
| Add a state machine | `docs/agent/22-state-machine.md` -- a `"machines"` block of `design.json`, never a recipe copied over a project you already have |
| **Write any C++ that uses a string or a container** | a worksheet's list, else `docs/agent/40-base-api.md` before the first line |
| The signature of one framework name | `tools/agent/api_help.py <name>` -- not a page, not a header |
| What a component knows about itself; the application, threads, timers, time, files | `docs/agent/42-runtime-api.md` |
| Integrate areg into an existing CMake project | `docs/wiki/02b-cmake-integrate.md` |
| Work out why it does not work | `docs/agent/51-debug.md` |
| Test the application, a library, or a component on its own | copy `docs/agent/recipes/12-testing/`; `docs/agent/52-testing.md` |
| A scenario key the worksheet does not name | `docs/agent/53-scenarios.md` |
| `mtrouter`, `logcollector`, `logobserver` by hand; collect logs | `docs/agent/50-running.md` |
| A console program: read a command, print a result | `docs/agent/39-console.md` |
| Read or query a `.sqlog` log database | `docs/agent/35-sqlog.md` |
| Set the router address, ports, anything in `areg.init` | `docs/agent/36-config.md` |
| See a complete working application | `docs/agent/recipes/02-ipc-two-processes/` |

`docs/wiki/` is written for people and is large: open a page there only when a row
above names it. A path that does not resolve is a defect to report, not a reason to
search.

---

## 3. What must be installed

CMake 3.25+, a Java 17+ runtime for `tools/codegen.jar` (the code generator), and a
C++17 compiler -- GCC, Clang, MSVC or MinGW, on Linux and other POSIX, macOS, Windows
or Cygwin. Python 3.11+ is needed only for the tools of section 5, never to build or run
an application. `tools/check-env.sh` (`.bat`) checks all of it without an interpreter
and exits non-zero on a missing one.

---

## 4. Golden path

**Follow `docs/agent/01-runbook.md` from its first line** rather than composing a
chain from the tools below: scaffold, `design.json`, one command that writes the
documents and the application and builds them, a worksheet for every body, and a
scenario that proves it.

A document the generator refuses writes nothing and exits 1, so the defect is in the
document, never in the build. Its `fix:` line answers it, else
`tools/explain_rule.py <number> --at <Element>/@<Attribute>` (the rule, its fix, the
values accepted), a spelling `tools/schema_help.py <name>`; never read
`tools/schema/*.xsd`.

**On Windows**, every page here means `python x.py` for `python3 x.py`,
`build\bin\n.exe` for `./build/bin/n`, and `start "" prog` for `prog --service &`
(no `--service`: on Windows it means the Service Control Manager and fails from a
command line). Nothing else differs. A build command written by hand uses `-j8`, never
`$(nproc)`, which macOS does not have.

---

## 5. Tools

All are Python 3 in `tools/agent/`, with `--help`; run them instead of writing what they
produce. The runbook issues `setup_project.py`, `gen_docs.py`, `gen_skeleton.py` (the
application and `worksheet.txt`), `fill_markers.py` (`bodies.txt` into the markers),
`build_project.py` and `run_scenarios.py`, each where it is needed. Two you call
yourself: `check_contract.py` (section 6), and `api_help.py`, what one framework name
is and the header carrying it -- never grep a header for it.

In `tools/` itself: `explain_rule.py` and `schema_help.py` (section 4: **no use before a
refusal**, and one reached for early costs a turn), `check-env.sh` and
`codegenerate.sh` (`.bat`). **Nothing else under `tools/` is yours**: it checks this
repository's own corpus.

---

## 6. Rules

**Never edit generated code: what `tools/codegen.jar` writes from a `.siml`, `.dtml` or
`.fsml`** into the generate directory (`build/generate/`, or the one `AREG_GENERATE_DIR`
names). Every build rewrites it: change the document it came from. The files the agent
tools scaffold in `src/` are not generated code: they are yours.

Every other rule is a mistake that compiles cleanly and fails later, and
`tools/agent/check_contract.py` reports each at its file and line with its fix, from the
sources and documents you write. `build_project.py` runs it before the build and as its
last step; on a hand path run `check_contract.py . --strict` before you build.
`check_contract.py --list` prints every rule, and without Python they are the
`"prohibitions"` of `docs/agent/api.json`.

---

## 7. Definition of done

Done is behaviour observed, not code that looks correct:

- It builds, and `check_contract.py . --strict` reports nothing, an unfilled
  `TODO(you)` marker included. Silence a false positive with `// areg-check: ignore`,
  or the same words in a `.fsml` state's `<Description>`.
- Each requirement a run can show was shown by a check that compared it: a scenario
  (`docs/agent/53-scenarios.md`) for programs, a test program that links it and
  registers its components for a library, and for a GUI application its components,
  tested without the window (`docs/agent/52-testing.md`). One that no run can show is
  implemented and named as not shown.

On the golden path, `build_project.py --run` passing is the first, and the second for
each requirement a line it printed shows.
