# Areg SDK Tools

Everything the SDK ships to generate code, build, measure, debug and verify. The
directory has three levels, and which level a tool sits in tells you who runs it.

> **Areg SDK** is a multitasking application development platform for building modular, distributed, and IPC/RPC-based systems.

---

## Layout

```
tools/            what anyone building on areg runs: the generator, the
                  environment check, the project scaffolder, the rule lookup
tools/schema/     the schemas and the rule registry every document is validated by
tools/agent/      what an AI coding agent runs while it writes an application
tools/intern/     what developing areg itself needs: the example runner,
                  sanitizers, profilers, benchmarks, and the corpus checks
```

**The rule:** a tool a project built on areg uses, by hand or through an agent, is in
`tools/`, `tools/schema/` or `tools/agent/`, and is installed; `tools/agent/` only for
agentic coding. A tool only areg's contributors and CI use -- it reads `framework/`,
`docs/agent/`, the eval bank, the examples or the CI workflows -- is in `tools/intern/`,
and is not installed: it is not for use by a project.

### Do I need Python?

**No.** Generating, building and running an Areg application needs a C++17 compiler,
CMake 3.25+ and a Java 17+ runtime -- nothing else. Every tool in `tools/agent/` is
Python (3.11 or newer), and every one of them is optional.

The two places a developer might reach for Python have a Python-free equivalent:

| Task | Without Python | With Python |
|---|---|---|
| create a project | `setup-project.sh` / `.bat` / `.ps1` | `agent/setup_project.py`, which also writes the agent files |
| generate from a document | `codegenerate.sh` / `.bat`, or `addServiceInterface()` in CMake | -- |
| install the build tools | `setup-environment.sh` / `.bat` / `.ps1` | -- |
| check the environment | `check-env.sh` / `.bat` | -- |

---

## `tools/` -- developer tools

| Tool / Script | Needs | Purpose | Section |
|---|---|---|---|
| `codegen.jar` | Java | Generates C++ service code from `.siml`, `.fsml` and `.dtml` | [1](#1-designing-and-generating-service-code-from-siml) |
| `codegenerate.sh` | Java | Ready-made generator invocation for Linux/macOS | [1](#1-designing-and-generating-service-code-from-siml) |
| `codegenerate.bat` | Java | Ready-made generator invocation for Windows | [1](#1-designing-and-generating-service-code-from-siml) |
| `schema/*.xsd` | -- | Grammars of the service, state machine and data type documents | [2](#2-document-schemas-and-the-rule-registry) |
| `schema/rules.xml` | -- | The registry of validation rule numbers, shared with Lusan | [2](#2-document-schemas-and-the-rule-registry) |
| `explain_rule.py` | Python | Explains a generator validation finding, by number or `--search` | [2](#2-document-schemas-and-the-rule-registry) |
| `setup-environment.sh` | -- | Installs the compiler, CMake, Java, Git and optional tools from a menu; Linux and macOS | [5](#5-project-setup-scripts-quick-start) |
| `setup-environment.ps1` | -- | The same on Windows, with winget | [5](#5-project-setup-scripts-quick-start) |
| `setup-environment.bat` | -- | Runs `setup-environment.ps1` | [5](#5-project-setup-scripts-quick-start) |
| `check-env.sh` | -- | Reports whether CMake, Java and a compiler are present | [5](#5-project-setup-scripts-quick-start) |
| `check-env.bat` | -- | The same check on Windows | [5](#5-project-setup-scripts-quick-start) |
| `setup-project.sh` | -- | Creates a ready-to-build project; no interpreter | [5](#5-project-setup-scripts-quick-start) |
| `setup-project.ps1` | -- | The same on Windows, in PowerShell 5.1 or 7 | [5](#5-project-setup-scripts-quick-start) |
| `setup-project.bat` | -- | Runs `setup-project.ps1` | [5](#5-project-setup-scripts-quick-start) |
| `build.sh` | CMake | Configures and builds one configuration in its own directory; Linux, macOS, Cygwin, MSYS2 | [6](#6-building-the-generated-project) |
| `build.ps1` | CMake | The same on Windows: MSVC, clang-cl, MinGW | [6](#6-building-the-generated-project) |
| `build.bat` | CMake | Runs `build.ps1` | [6](#6-building-the-generated-project) |

`explain_rule.py` reads `schema/rules.xml`, so it lives beside it. It is the one
Python script here a developer is likely to want: it turns a generator refusal into
the rule that caused it and the correction. The generator itself needs no Python.

---

## `tools/agent/` -- AI agent tools

Every script here is Python, and none is needed to build or run anything. They fall
into two jobs.

**Scaffolding an agent uses while writing an application:**

| Tool / Script | Purpose |
|---|---|
| `setup_project.py` | Creates a ready-to-build Areg project, unattended |
| `gen_skeleton.py` | Writes provider and consumer components from a `.siml` or `.fsml` |
| `fsml_layout.py` | Writes the `<Layout>` of a `.fsml` so the machine opens laid out |
| `run_scenarios.py` | Runs an application and checks its output; exit 0 is one verdict |

**Checking that application code obeys the contract:**

| Tool / Script | Purpose |
|---|---|
| `check_contract.py` | Checks sources against `docs/agent/api.json`, before a build. `--audit-prohibitions` compares the two lists of rules, api.json and the checks; `--list` prints every rule; `--audit-legacy` checks the removed-name lists |

## `tools/intern/` -- tools for developing areg

Not installed, and not for use by a project built on areg. They answer questions
about this repository: whether the framework, the agent corpus and the CI still hold.

**The framework:**

| Tool / Script | Needs | Purpose | Section |
|---|---|---|---|
| `sanitize.sh` | -- | Builds and runs a target under a sanitizer or a profiler | [8](#8-sanitizers-and-profilers) |
| `sanitizer/*.supp` | -- | Suppression files for LeakSanitizer and ThreadSanitizer | [8](#8-sanitizers-and-profilers) |
| `run-all-examples.py` | Python | Runs the built examples as pass/fail scenarios | [9](#9-running-the-examples-as-a-test-suite) |
| `run-all-examples.sh` | Python | Wrapper around the driver for Linux/macOS | [9](#9-running-the-examples-as-a-test-suite) |
| `run-all-examples.bat` | Python | Wrapper around the driver for Windows | [9](#9-running-the-examples-as-a-test-suite) |
| `areg_benchmarks.py` | Python | Turns the console output of the benchmarks into numbers | [10](#10-measuring-throughput-and-latency) |
| `run-benchmarks.py` | Python | Runs the benchmark examples 23, 30, 31 and 35 unattended from the `bin/` directory and summarizes their result files | [examples](../examples/README.md#running-the-benchmarks-with-a-script) |
| `release-benchmarks.py` | Python, CMake, a C++ compiler, Java | Checks the machine against the measurement rules, builds the benchmark binaries, runs every published scenario through `run-benchmarks.py` and packs the results into one ZIP file. `--check` only checks; `--short` proves the setup | [rules](../docs/wiki/08g-benchmark-measurement-rules.md) |
| `report-ctest.py` | Python | Republishes failed ctest cases as build server annotations | [9](#9-running-the-examples-as-a-test-suite) |
| `hunt-crash.py` | Python, gdb or lldb | Runs a program under a debugger again and again until it dies of a fatal signal, then saves the stacks of every thread. Linux, macOS and Cygwin | -- |
| `collect-warnings.py` | Python, `gh` | Collects the compiler and linker warnings of every GitHub Actions job of one commit into one Markdown and JSON report, one entry per warning with the jobs that printed it. Works for any repository; `--log` reads a local build log instead | -- |
| `check-ascii.py` | Python | Checks the encoding of the text files, finds unwanted control characters | [11](#11-source-hygiene-check-asciipy) |
| `footprint.py` | Python | Reports the flash size of the artefacts and the RAM of the running processes | [12](#12-flash-and-ram-footprint) |
| `check_invariants.py` | Python | Seeds a defect per framework invariant, rebuilds, and asks whether the test suite notices. `--dry-run` is one second; `--restore` undoes a seed a killed run left | -- |
| `check_inline_virtuals.py` | Python | Fails when a header defines a virtual method of a non-template class inline; such a method can leave a client of the shared library unable to link (bug 418) | -- |

**The agent corpus.** The rules these check against are `../../docs/ai-readiness.md`.

| Tool / Script | Purpose |
|---|---|
| `check_corpus.py` | Asks every rule the agent corpus rests on and prints a finding per rule that does not hold; `--strict` fails on a warning too |
| `check_agent_docs.py` | Verifies every path the agent documentation names resolves |
| `check_symbols.py` | Checks every `areg::` name, framework macro and `Header.hpp:line` citation in the agent pages against `framework/` |
| `check_commands.py` | Verifies every command the documentation gives resolves, and runs the read-only ones. `--deep` also runs the ones that need a project, in throw-away ones it scaffolds |
| `run_evals.py` | Grades an application against an evaluation bank task; `--self-check` grades the reference recipes |
| `evals/tasks.json` | The bank: build tasks and repair tasks, each bound to a rule id |
| `check_recipes.py` | Generates, builds and runs every recipe under `docs/agent/recipes/` |
| `check_mutations.py` | Breaks a good recipe the way the eval bank says, and asserts the documented diagnostic still fires |
| `check_observability.py` | Runs two processes through `mtrouter` and `logcollector`, then queries the `.sqlog` database |
| `check_doc_config.py` | Runs the configuration block `docs/agent/00-cheatsheet.md` gives, and asserts it logs what the page promises |
| `service_ports.py` | Shared helper: the router and collector ports, and waiting on them |
| `service_start_check.py` | Starts a service many times, every start must listen (`repeat`), or watches the starts of another tool (`watch`); a start that does not listen leaves a memory dump and the stacks of every thread |
| `setup_agent_redirect.py` | Writes the local, untracked redirect a coding agent looks for |
| `setup_agent_memory.py` | Writes the local memory files an agent keeps between sessions |

### Running them

Every one takes `--help`. From the repository root:

```bash
python3 tools/intern/check_agent_docs.py            # seconds, no build needed
python3 tools/intern/check_symbols.py
python3 tools/agent/check_contract.py <project> --strict
python3 tools/intern/check_mutations.py --static
python3 tools/intern/check_corpus.py --verbose

cmake -B build && cmake --build build -j
python3 tools/intern/check_recipes.py --lib build/bin
python3 tools/intern/check_observability.py --lib build/bin
```

The first group needs no compiler. The second builds every recipe, so it takes
minutes rather than seconds. `.github/workflows/agent-docs.yml` runs all of them.

---

## 1. Designing and Generating Service Code from `.siml`

The **Areg Code Generator** converts a Service Interface Definition (`.siml`) into C++ source files for Areg components.

> [!TIP]
> For designing and testing your service interfaces visually, you can use the **Lusan project**. Lusan helps you create, validate, and log `.siml` service definitions, making development faster and less error-prone.  
> Lusan Project Repository: [https://github.com/aregtech/areg-sdk-tools](https://github.com/aregtech/areg-sdk-tools)

### Step 1: Create a `.siml` File

A `.siml` file defines your service interface: data types, data attributes, requests, responses, and broadcasts.  
Place it in your project, e.g.:

```
<project-root>/src/services/HelloService.siml
```

---

### Step 2: Run the Code Generator

From a terminal:

```bash
java -jar <areg-sdk-root>/tools/codegen.jar \
    --root=<project-root>                   \
    --doc=<relative-path-to-siml>           \
    --target=<relative-path-to-output>
```

#### Parameters

| Parameter                   | Description                                                                     |
| --------------------------- | ------------------------------------------------------------------------------- |
| `<areg-sdk-root>`           | Root directory of the Areg SDK source                                           |
| `<project-root>`            | Root directory of your application. **Absolute**                                |
| `<path-to-document>`        | Path to the `.siml`, `.fsml` or `.dtml` document. Absolute, or relative to `--root` |
| `<path-to-output>`          | The generate root, one folder for all generated code. Absolute, or relative to `--root` |

Inside the generate root, each document gets the folder its own path names. A document at
`src/services/HelloService.siml` with `--target=generated` is written to `generated/src/services`,
with the public headers there and the matching sources in a `private` subfolder. The generate root
is what belongs on the compiler's include path.

#### Example

```bash
java -jar ~/areg-sdk/tools/codegen.jar   \
    --root=/home/dev/my_project          \
    --doc=src/services/HelloService.siml \
    --target=generated
```

This writes the generated headers and sources into `/home/dev/my_project/generated/src/services`.

> [!TIP]
> A document that **includes** another one is generated together with it. Name the `.siml` or the
> `.fsml` and the `.dtml` it includes comes with it, into the folder that `.dtml`'s own path names --
> so two service interfaces sharing one data type document produce a single copy of it.

Ready-made templates for both platforms are in this directory: `codegenerate.sh` and
`codegenerate.bat`. Copy one into your project, set `AREG_SDK_ROOT` and `DOCUMENT`, and run it.

---

## 2. Document Schemas and the Rule Registry

`tools/schema/` holds the definitions that the code generator and **Lusan** both read, so that
the two agree on what a document may contain and on how a mistake in it is reported.

| File | Contents |
|------|----------|
| `siml.xsd` | Grammar of a service interface document (`.siml`) |
| `fsml.xsd` | Grammar of a state machine document (`.fsml`) |
| `dtml.xsd` | Grammar of a data type document (`.dtml`) |
| `datatype.xml` | The predefined data types every document may use without declaring them |
| `rules.xml` | The registry of validation rule numbers |

### Validating a document before generating

Any XML validator accepts these schemas, which is the quickest way to find a malformed document
without running the generator:

```bash
xmllint --noout --schema tools/schema/siml.xsd src/services/HelloService.siml
```

Editors that support XML catalogs can be pointed at the same files to get completion and
validation while a document is written. Lusan does this for you.

### `rules.xml`

A validation rule is identified by its **number together with the severity band** it is reported
in: an error keeps the bare number, a warning adds 100, information adds 200. So `4`, `104` and
`204` are three unrelated rules, and a number taken in one band is still free in another.

Lusan generates its rule constants from this file and the code generator generates its own, and
each build compares what it generated against what is checked in. A rule is therefore added by
adding a row here first. Removing a row fails a build instead of quietly dropping a check.

---

## 3. Using `.siml` Files in CMake (Recommended)

Instead of running the generator manually, Areg recommends **using CMake integration**.

### Add Service Interface in `CMakeLists.txt`

```cmake
addServiceInterface(gen_my_project src/services/HelloService.siml)
```

The path is relative to `${PROJECT_SOURCE_DIR}`; an absolute one works too.

This:

* Runs the code generator automatically
* Produces a **static library** (`gen_my_project`)
* Ensures consistency and reproducibility across builds

### State Machines and Data Types

The `.fsml` and `.dtml` documents have the same call shapes:

```cmake
addStateMachine(gen_my_project src/fsm/TrafficLight.fsml)
addDataType(gen_my_project     src/common/SharedTypes.dtml)
```

> [!IMPORTANT]
> A `.dtml` that a `.siml` or a `.fsml` **includes** must not be listed separately: the generator
> produces it together with the document that includes it. Call `addDataType` only for a data type
> document that nothing includes.

Each of the three has an `Ex` form taking an explicit source root, for sources that do not live under
`${PROJECT_SOURCE_DIR}`:

```cmake
addServiceInterfaceEx(gen_my_project "/home/dev/shared" "services/HelloService.siml")
```

---

### Link Generated Code to Your Executable

```cmake
addExecutable(
    my_project
    gen_my_project
    src/main.cpp
)
```

The executable automatically links against Areg and the generated service code.

📌 **Reference:** See `conf/cmake/areg-functions.cmake` for full details on `addServiceInterface()` and related functions.

---

## 4. Best Practices for Generated Code

### ✔ Use Static Libraries

Always place generated service code into one or more **dedicated static libraries**.
This ensures code modularity, reuse, and consistency across processes.

Example:

```
gen_services (static library)
├── HelloServiceConsumerBase.cpp
├── HelloServiceProviderBase.cpp
├── HelloServiceEvents.cpp
├── HelloServiceProxy.cpp
└── HelloService.cpp
```

### ✔ Share Between Processes

If your system has multiple processes:

* Create one or more static libraries for the generated code
* Link these libraries into applications by need
* Guarantees consistent RPC interfaces across IPC boundaries

---

## 5. Project Setup Scripts (Quick Start)

Before the first project, `setup-environment.sh` (`setup-environment.bat` on Windows)
installs the build tools from a menu; `--dry-run` prints its commands only. `check-env.sh`
(`.bat`) checks the result.

Three tools create the same ready-to-build project. Each copies a recipe from
`docs/agent/recipes/` and renames it after the project, so a new project starts from code
the recipes already build and run. `check_corpus.py` fails if the three drift apart.

| Script | Needs | Also writes |
| --- | --- | --- |
| `setup-project.sh` (Linux/macOS) | a POSIX shell | -- |
| `setup-project.ps1` (Windows) | PowerShell 5.1 or 7; `setup-project.bat` runs it | -- |
| `agent/setup_project.py` | Python 3 | `AGENTS.md`, `design.json` and `scenarios.json`; in a directory that already holds a project, only its `AGENTS.md` |

```bash
sh tools/setup-project.sh --name myapp --root ~/myapp --mode local
tools\setup-project.bat --name myapp --root C:\dev\myapp --mode ipc --sdk-root C:\dev\areg-sdk
python3 tools/agent/setup_project.py --name myapp --root ~/myapp --mode ipc --sdk-root /opt/areg-sdk
```

| Option | Meaning |
|---|---|
| `--name` | Project name, a C identifier |
| `--mode local` | One process, provider and consumer in two threads |
| `--mode ipc` | Two or more processes through `mtrouter`; the scaffold writes a provider and a consumer, `run.sh` and `run.bat` |
| `--root` | Directory to create; defaults to `./<name>` |
| `--sdk-root` | Build against a local SDK copy instead of fetching from GitHub |
| `--tag` | The SDK tag to fetch |
| `--force` | Scaffold into a directory that is not empty; nothing is deleted |
| `--no-agents`, `--harness`, `--no-harness`, `--quiet` | `setup_project.py` only: which agent files to write. `AGENTS.md` alone by default; `--harness NAME` or `--harness all` adds the startup file of a harness that does not read `AGENTS.md` |

On a terminal, a missing name, mode or directory is asked for.

### Why Python for agentic coding

Python is not needed to build or run an Areg application. It is needed for agentic
coding: the tools an agent works with are the Python scripts in `agent/`. They turn one
`design.json` into the service documents, the C++ skeleton, the model and the test
scenarios, check the contract before the build, and run the application to prove it.
Without them an agent writes all of that by hand, which costs more requests, more tokens
and more build-and-fix cycles. Details: [`AGENTS.md`](../AGENTS.md).

---

## 6. Building the Generated Project

After project creation:

```bash
cd <project-root>
cmake -B build
cmake --build build
```

This produces a **fully functional Areg RPC example**.

`build.sh` (Linux, macOS, Cygwin, MSYS2) and `build.bat` / `build.ps1` (Windows) do the
same in one command, for the Areg SDK or for any project that uses it. Each configuration
gets its own directory, `<source>/product/build/<os>-<compiler>-<arch>-<bits>-<type>[-static]`,
for example `linux-gnu-x86-64-release` or `windows-msvc-x86-64-debug`, so several builds live side by
side:

```bash
sh tools/build.sh                                 # host compiler, release
sh tools/build.sh -c llvm -t debug --test         # clang, debug, then ctest
sh tools/build.sh -a aarch64 -s -- -DAREG_TESTS=OFF
tools\build.bat -c llvm -t debug               # clang-cl with Visual Studio
```

| Option | Meaning |
|---|---|
| `-c`, `--compiler` | `gnu`, `llvm`, `cygwin`, `mingw` (`build.sh`); `msvc`, `llvm`, `mingw` (`build.ps1`). Default: the host compiler |
| `-t`, `--type` | `release` (default), `debug`, `relwithdebinfo`, `minsizerel` |
| `-a`, `--arch` | `x86`, `x64`, `arm`, `aarch64`; default the host processor |
| `-s`, `--static` | areg as a static library |
| `-S`, `--source` / `-B`, `--build-dir` | the project (default: the current directory, else this SDK) and the build directory |
| `-G`, `--generator` | `build.ps1` only. Default Visual Studio; Ninja with MSVC needs a Developer PowerShell |
| `-j`, `--jobs` | parallel jobs; default all cores |
| `--target NAME` | build only this target; repeatable |
| `--test`, `--install`, `--clean`, `--configure-only`, `-n`/`--dry-run` | run ctest, install, clean first, configure only, print the commands |
| `-- <args>` | the rest goes to the CMake configure step, for example `-DAREG_EXAMPLES=OFF` |

The exit code is 0 when done, 1 for a bad argument, 2 for a missing tool, 3 when the
configure, the build, the tests or the install failed.

The agent tools (`build_project.py`, `run_scenarios.py`, `check_contract.py`) read
`<project-root>/build/bin`, the layout `cmake -B build` gives. For a project they
work on, run the script from the project root with `-B build`.

---

## 7. Examples and Advanced Usage

* **One process or several**: generated by the setup scripts, `--mode local` or `--mode ipc`
* **More shapes**: `docs/agent/recipes/` and the `examples/` folder in the Areg SDK root
* **Custom build flows**: Inspect `conf/cmake/` for advanced control

---

## 8. Sanitizers and Profilers

`sanitize.sh` builds the SDK in an **isolated, throw-away build tree** (`build-asan/`,
`build-tsan/`, `build-perf/`) and runs a target under a compiler sanitizer or a
profiler. It never edits the build-system files and never touches your normal
`build/` tree — every flag is passed on the CMake command line only.

> Sanitizers ship **inside** GCC/Clang, so nothing extra needs to be installed.
> Profilers (`perf`, `heaptrack`, `valgrind`) are optional system tools; the
> script detects a missing one and prints the exact `apt-get` line.

### Prerequisites and environment setup

`sanitize.sh` **does not install anything**. It only verifies that a tool is
present and, if not, prints the exact install command and stops. You install the
prerequisites once, up front. There is no separate "setup" step beyond this — the
script configures and builds an isolated CMake tree itself.

**1. Compiler with sanitizer runtimes (required).** The sanitizers are part of the
compiler toolchain, not a separate download:

| Toolchain | What provides the sanitizers | Install on Debian/Ubuntu | Install on Fedora/RHEL |
|-----------|------------------------------|--------------------------|------------------------|
| GCC (`--compiler gnu`, default) | `libasan`, `libubsan`, `libtsan` runtimes shipped with `g++` | `sudo apt-get install g++` (runtimes included) | `sudo dnf install gcc-c++ libasan libubsan libtsan` |
| Clang (`--compiler llvm`) | `compiler-rt` shipped with `clang` | `sudo apt-get install clang` | `sudo dnf install clang compiler-rt` |

Verify the runtime is actually available before the first run:

```bash
g++     -print-file-name=libasan.so      # prints a real path, not just "libasan.so"
g++     -print-file-name=libtsan.so      # TSan runtime
clang++ -print-file-name=libclang_rt.asan-x86_64.so   # for --compiler llvm
```

If a command echoes the bare file name, the runtime package is missing — install it
from the table above.

**2. CMake 3.25+ (required)** — the same version the SDK already needs. No extra
build dependency is introduced by the script.

**3. Profilers (optional, only for the `perf` / `heaptrack` / `callgrind` modes).**
These are real system packages; install only the one you intend to use:

| Mode | Tool | Debian/Ubuntu package |
|------|------|-----------------------|
| `perf` | `perf` | `sudo apt-get install linux-tools-common linux-tools-$(uname -r)` |
| `heaptrack` | `heaptrack` | `sudo apt-get install heaptrack` |
| `callgrind` | `valgrind` | `sudo apt-get install valgrind` |

> `perf` usually also needs `linux-tools-$(uname -r)` (the kernel-matched package),
> and `kernel.perf_event_paranoid` low enough to record:
> `sudo sysctl kernel.perf_event_paranoid=1`. Under WSL2 `perf` requires a kernel
> built with perf support.

**4. ThreadSanitizer needs a compatible address-space layout.** See the dedicated
note below — `sanitize.sh tsan` handles it automatically with `setarch -R` (provided
by `util-linux`, already present on any normal Linux). No root required.

**5. WSL2 / `/mnt/c` (drvfs) caveat.** Building the SDK on a Windows-mounted drive
works, but the large (>150 MB) instrumented `libareg.a` can intermittently fail its
**first** link with `file format not recognized` — a drvfs write-visibility race, not
a real corruption. Re-run the same `sanitize.sh` command (or build on a native Linux
filesystem such as `~/`) and it links cleanly.

### Usage

```bash
tools/intern/sanitize.sh <mode> [options] [-- <args forwarded to the binary>]
```

| Mode         | What it catches / does                                                      |
|--------------|-----------------------------------------------------------------------------|
| `asan`       | **AddressSanitizer + LeakSanitizer + UBSan** — use-after-free/scope, heap/stack overflow, leaks, undefined behavior. *Primary memory tool.* |
| `tsan`       | **ThreadSanitizer** — data races and lock-order inversions (separate build; cannot be combined with `asan`). |
| `ubsan`      | UndefinedBehaviorSanitizer only — cheap, no ASan slowdown.                  |
| `build-only` | Configure + build the instrumented target without running.                 |
| `perf`       | `perf stat -d -d` on an optimized (`RelWithDebInfo`) build — IPC/CPU profiling. |
| `heaptrack`  | Allocation profiling: peak RSS and allocation hot spots — the memory-retention lens. |
| `callgrind`  | `valgrind --tool=callgrind` instruction/call-graph profile.                 |

| Option            | Default            | Meaning                                          |
|-------------------|--------------------|--------------------------------------------------|
| `--compiler`      | `gnu`              | `gnu` (g++) or `llvm` (clang++).                 |
| `--target`        | `areg-unit-tests`  | CMake target to build. `--run ctest` builds every target instead. |
| `--run`           | `auto`             | `ctest`, an explicit binary path, `auto`, or `none`. |
| `--lib`           | `static`           | `static` (most robust for ASan) or `shared`, for `areg` and `areglogger`. |
| `--examples`      | off                | Also build the `examples/` tree.                 |
| `--jobs N`        | `nproc`            | Parallel build jobs.                             |
| `--keep`          | off                | Reuse the existing build dir (skip reconfigure). |

### Examples

```bash
# Run the whole unit-test suite under ASan/LSan/UBSan:
tools/intern/sanitize.sh asan --run ctest

# Hunt data races across the test suite:
tools/intern/sanitize.sh tsan --run ctest

# Memory + concurrency check of a live IPC client (needs mtrouter running):
tools/intern/sanitize.sh asan --target 23_pubclient --examples -- <client args>

# Allocation / peak-RSS profile of the router under load:
tools/intern/sanitize.sh heaptrack --target mtrouter --examples -- -e
```

### Latency-focused profiling tips

For the sub-millisecond IPC dispatch work, the highest-value `perf` views are:

```bash
perf stat -d -d   <bin>          # IPC, cache-miss and branch-miss rates
perf c2c record   <bin>          # cache-line contention / false sharing (MPSC queues, refcounts)
perf record -e cache-misses <bin>; perf report
perf sched record <bin>; perf sched latency   # scheduler wake-up latency
```

`perf c2c` is especially relevant here: it pinpoints cache lines bounced
between cores — the classic cost in lock-free queues and intrusive refcounts.

### Note: ThreadSanitizer and ASLR

On modern kernels (Ubuntu 24.04 / WSL2 default `vm.mmap_rnd_bits=32`) TSan
aborts at startup with `FATAL: ThreadSanitizer: unexpected memory mapping`
because the high-entropy address layout does not fit its shadow memory.
`sanitize.sh tsan` works around this automatically by running the target under
`setarch -R` (disables ASLR for that process — no root needed). If you run a
TSan binary by hand and hit this, either prefix it with `setarch "$(uname -m)" -R`
or lower the entropy once with `sudo sysctl vm.mmap_rnd_bits=28`.

---

## 9. Running the Examples as a Test Suite

The unit tests cover the framework in isolation. The examples cover it as it is actually used:
several processes started together, a message router between them, and a result that depends on
all of them behaving. `run-all-examples.py` runs them as **scenarios** -- the processes that
belong together are started together, the driving process is given a deadline, and a scenario
passes only if every process ends the way it is supposed to end.

```bash
tools/intern/run-all-examples.sh                     # Linux, macOS
tools\intern\run-all-examples.bat                    # Windows
python3 tools/intern/run-all-examples.py --list      # what would run, without running it
```

Both wrappers pass every argument through to the driver.

Without `--bin-dir` the driver searches the `bin` of every CMake build tree in the
repository root, `product/` and `product/build/`, keeps only the directories
holding binaries the current platform can start, and takes the most recently built one.

| Option | Default | Meaning |
|--------|---------|---------|
| `--tier smoke\|ipc\|all\|perf\|coverage` | `all` | `smoke` is single process only, `ipc` needs the router; `coverage` is `all` plus the router CLI/console and small-count log scenarios (the coverage run) |
| `--bin-dir DIR` | `$AREG_BIN_DIR` | The build to test. Always pass it on a build server |
| `--only NAME[,NAME...]` | all | Run only the named scenarios |
| `--repeat N` | `1` | Run the selection N times and report every failure |
| `--timeout SEC` | `120` | Per-scenario deadline |
| `--perf` | off | Append the benchmarks and print the measured rates |
| `--no-pty` | off | Capture into a log file instead of a terminal |
| `--junit FILE` | none | Write the results as a JUnit report |
| `--out-dir DIR` | derived | Where the captured output is written |

Exit code 0 means every scenario passed.

```bash
# A single flaky scenario, twenty times, to see how often it really fails:
tools/intern/run-all-examples.sh --only 12_svcmulti --repeat 20

# Everything, against an explicitly chosen build:
tools/intern/run-all-examples.sh --bin-dir build/bin
```

> [!IMPORTANT]
> The `ipc` and `all` tiers start and stop the message router themselves. Do not leave your own
> `mtrouter` running while the suite runs: the examples would connect to yours instead, and the
> run would measure and prove nothing.

### Router CLI and console coverage

The `coverage` tier runs `all` plus these scenarios and the `35_log*_cov` log scenarios. Its router scenarios do not use a router already running on the machine.
Each console scenario loads a private temporary configuration with logging disabled,
loopback networking, an OS-selected port and zero pool pairs. Input is driven by observed
output, not sleeps; passing console scenarios send `-q` and require exit code 0.
Temporary configurations are removed after the process stops. The ordinary `all` tier
does not include these scenarios.

```powershell
python tools\intern\run-all-examples.py --tier coverage --bin-dir build\bin
python tools\intern\run-all-examples.py --only mtrouter_console_commands --bin-dir build\bin --repeat 20
```

| Scenario | Assertions |
|---|---|
| `mtrouter_help` | Usage text and advertised console/load/threads/quit options; exit code 1, as implemented by both platform entry points |
| `mtrouter_invalid_option` | An unknown option displays usage and exits with code 1 |
| `mtrouter_save_unsupported` | `--save` is not a router option: usage, exit code 1, no destination file created |
| `mtrouter_console_commands` | Zero initial byte/message rates, no connected instances, zero per-client pairs, help, malformed-command diagnostics, command-line-only guidance, silent/verbose acknowledgments, pause/restart acknowledgments and normal quit |

The private input configuration must remain unchanged in every scenario.
The normal console scenario checks the silent/verbose acknowledgments, not suppression of later redraws.

Command-line help is plain text on stdout: it is printed before any console screen exists,
so it stays in the terminal after the process exits. The interactive help is drawn on the
console screen.

`mtrouter_silent_rows_stay_clear` checks, after the silent acknowledgment, that the four
statistic rows remain absent over a 30-second observation window, then quits normally.

The app-linked unit suites are `RouterApplicationTest.*` and
`RouterApplicationRateTest.*` in `tests/units/RouterApplicationTest.cpp`. They use
the final application's public base interfaces, not private-access overrides.
Their isolated children cover metadata and option aliases, private configuration
invariants, public status output, malformed commands and interactive help, all
reachable option formatter strings through private file logging, real client
instance rows, exact wire-byte/message totals and displayed rates, silent/verbose
state, and shared/pool pause/restart/quit cleanup. POSIX console output uses a
sized PTY and reconstructs the cursor-addressed rows; Windows uses
the console's redirected-stream path. Synchronization uses output,
dispatcher events, futures and thread joins, not sleeps.
`RouterApplicationRateTest.live_enabled_changes_are_thread_safe` changes the mute
state while another thread accumulates, and
`RouterApplicationTest.thread_pair_display_matches_pool_configuration_and_pause_restart`
reads the pool size while the service thread starts it. A normal run cannot show a race
in either: they prove thread safety under TSan.

```powershell
areg-unit-tests.exe --gtest_filter="RouterApplicationTest.*:RouterApplicationRateTest.*"
```

### `report-ctest.py`

The job log of a build server needs a credential to read; its annotations do not. After a failed
`ctest` run this reads the JUnit report (or `Testing/Temporary/LastTest.log` when there is none)
and republishes the cases that did not pass as annotations, so a red matrix entry is readable in
a browser.

```bash
python3 tools/intern/report-ctest.py <ctest build directory> [--title ctest]
```

It never fails the job: a missing file, an unreadable file and a file without a single failure
are all reported and none of them is an error. `.github/workflows/cmake.yml` calls it.

---

## 10. Measuring Throughput and Latency

Examples 23, 30 and 31 are the benchmarks of the SDK:

| Example | Measures |
|---------|----------|
| `23_pubdatarate` | Peak network send rate and peak block rate, while the channel count is ramped up |
| `30_publatency` | One way trip and round trip time between **two processes**, through the message router |
| `31_loclatency` | The same trips inside **one process**: provider and consumer in one thread, then in two |

The difference between the two topologies of example 31 is the price of one thread wake-up; the
difference to example 30 is the price of leaving the process.

### `areg_benchmarks.py`

A module, not a script. The benchmarks print into a full screen console that repaints itself in
place, so the captured output is a stream of ANSI escapes with the same lines rewritten hundreds
of times. This turns that stream into a table of numbers. `run-all-examples.py --perf` imports
it; there is nothing to run by hand.

---

## 11. Source Hygiene: `check-ascii.py`

Two different checks live in this one tool. Both exit 0 when nothing was found and 1 when
something was, so either can be used as a gate.

### The encoding rule

Every text file of the SDK is one of these:

| Encoding | Files |
|---|---|
| ASCII | everything not named below |
| UTF-8 | documents (`.md`, `.txt`) and the character data of `ASCII_WAIVED`, no byte order mark |
| UTF-8 with a byte order mark | a C or C++ source that holds non ASCII text: the mark is mandatory |
| ASCII with a byte order mark | the project files Visual Studio writes (`BOM_ALLOWED`): the mark is accepted |

UTF-16, UTF-32 and bytes that are not UTF-8 are never accepted.

```bash
python3 tools/intern/check-ascii.py                     # the whole repository
python3 tools/intern/check-ascii.py framework examples  # only these paths
python3 tools/intern/check-ascii.py --staged            # only what git has staged
python3 tools/intern/check-ascii.py --fix-encoding      # rewrites the files that break it
```

The summary lists how many files have each encoding. `--fix-encoding` converts UTF-16 and UTF-32,
and removes or adds the byte order mark. A non ASCII byte in an ASCII file stays for a person.

The reason is the compilers, not taste. A source file without a byte order mark is read in the
**code page of the machine that compiles it**. The same UTF-8 dash is therefore one thing on your
machine and something else on a build server or on a user's machine in another locale -- silently,
with no diagnostic, and inside a string literal that difference reaches the output of the program.
Visual Studio saves a resource script as UTF-16, and clang cannot read that: the rule catches it
before a clang-cl build fails.

Files whose content is character data are waived from ASCII, because there the non ASCII bytes are
the subject and not a defect: the string classes, the character tables and the string tests. The
list is `ASCII_WAIVED` at the top of the script, matched against the path and the file name:

```
*String*.*
framework/areg/base/TableDefs.hpp
tests/units/*Encod*Test*.cpp
```

### The byte hunt

`--find` reports every occurrence of the byte values given, whatever they are, and ignores the
waiver list -- a control character is unwanted in a character test as much as anywhere else.

```bash
python3 tools/intern/check-ascii.py --find control      # every C0 control but TAB, LF, CR, plus DEL
python3 tools/intern/check-ascii.py --find 0x08         # one value
python3 tools/intern/check-ascii.py --find 0x01-0x12    # a range
python3 tools/intern/check-ascii.py --find 0x08,0x1B,0x7F
python3 tools/intern/check-ascii.py --find control --docs   # documents searched too
```

Values are hexadecimal. `control` and `non-ascii` are accepted as names.

This exists for the control characters that arrive through a text pipeline rather than through a
keyboard. `\brief` written into a context that expands escape sequences becomes byte `0x08`
followed by `rief`; the file still compiles, the comment still looks right in most editors, and
Doxygen silently drops the command. The report prints the offending line with every unprintable
byte written out, which makes the damage obvious:

```
framework/areg/base/Sample.hpp:2:4: 0x08 (BS)
     * <0x08>rief   Does the thing.
```

### As a pre-commit hook

`--staged` checks only what is about to be committed, which is the fast path -- a full walk of the
repository is dominated by the file system, not by the check.

```bash
cat > .git/hooks/pre-commit <<'EOF'
#!/bin/sh
python3 tools/intern/check-ascii.py --staged --quiet || exit 1
python3 tools/intern/check-ascii.py --staged --quiet --find control || exit 1
EOF
chmod +x .git/hooks/pre-commit
```

---

## 12. Flash and RAM Footprint

`footprint.py` answers what an areg deployment costs a device. It **builds nothing**: it reads a
build directory that already exists, so the same script serves a native build, a cross build and a
CI job that only wants the sizes.

```bash
python3 tools/intern/footprint.py                                  # flash and RAM, reads build/bin
python3 tools/intern/footprint.py --flash-only                     # sizes only, starts no process
python3 tools/intern/footprint.py --size-tool arm-linux-gnueabihf-size --flash-only
python3 tools/intern/footprint.py --hold 10 --clients 1,10,100 --json footprint.json
```

| Option | Default | Meaning |
|--------|---------|---------|
| `--build-dir DIR` | `build` | The build directory to read |
| `--bin-dir DIR` | `<build>/bin` | Where the binaries are |
| `--lib-dir DIR` | `<build>/lib` | Where the static libraries are |
| `--out-dir DIR` | `<build>/footprint` | Where the captured console output is written |
| `--size-tool NAME` | `size` | The `size` utility of the toolchain |
| `--flash-only` | off | Read the sizes, start no process |
| `--ram-only` | off | Run the scenarios, read no size |
| `--clients LIST` | `1,10` | Router client counts to measure |
| `--hold SEC` | `5.0` | How long each state is sampled |
| `--shape STR` | `-w=128 -h=128 -l=1 -t=25` | The block shape the provider streams |
| `--channels N` | `8` | Channels the provider streams |
| `--port N` | `8181` | The router port |
| `--json FILE` | -- | Write the same numbers as data |

**Flash** is the Berkeley `text`, `data` and `bss` of each artefact plus its size on disk. What a
node stores is `libareg` plus its own application; a node that also routes adds `mtrouter`.

**RAM** is `VmRSS`, `VmHWM`, `RssAnon` and the thread count from `/proc/<pid>/status`, sampled
every 50 ms, reported as the peak of the run. `VmHWM` is the figure a device has to hold. The
scenarios are a one-process application, the router alone and with clients attached, and a
provider and consumer through the router, idle and streaming. Each router row prints how many
connections were really open when it was taken, read from `/proc/net/tcp`, so the per-connection
slope is measured rather than assumed.

RAM needs `/proc`, so it is Linux only and the tool says so on other systems. It is **not**
measured under `qemu-user`: the emulator's own memory would be in the figure. A cross build
reports flash only, and arm RAM figures come from an arm runner or a real board.

The tool enforces that itself. It reads the architecture out of the ELF header of the artefacts
it is measuring, and when that is not the architecture of the host, it reports flash and refuses
RAM:

```
  target         arm (32-bit)
  host           Linux x86_64
RAM -- not measured: the binaries are arm and this host is x86_64
```

Cross-compiling for arm needs the toolchain's own `size`, since the host one cannot read a
foreign object:

```bash
python3 tools/intern/footprint.py --build-dir ./build-arm64 --size-tool aarch64-linux-gnu-size --flash-only
python3 tools/intern/footprint.py --build-dir ./build-arm32 --size-tool arm-linux-gnueabihf-size --flash-only
```

The configuration in `<bin-dir>/config/areg.init` decides what is measured. `net::*::tcpip::pairs`
is the key with the largest effect: the pool threads are allocated in full at start, whatever the
client count.

Every run prints its provenance first -- commit, whether the tree is modified, build type,
compiler and version, the **target** architecture and the **host** that read it, and the
`AREG_LOGGING` and `AREG_NO_EXCEPTIONS` switches -- so a number copied out of the
output says what produced it. `target` comes from the binaries, never from the host, so a cross
build cannot be published under the host's architecture.

---

## 13. Summary

Building an application with the SDK:

* Use `.siml` to define services
* Prefer **CMake integration** over manual code generation
* Keep generated code in **static libraries** for modularity
* Use setup scripts to get started instantly
* Leverage **Lusan** for visual service interface design and logging
* Follow examples for real-world IPC patterns

Working on the SDK itself:

* `run-all-examples.sh` after every build -- it covers what the unit tests cannot
* `sanitize.sh asan` before trusting a change that touches memory or lifetime
* `check-ascii.py --staged` from a pre-commit hook, both checks

This workflow scales from a **hello-service example** to **full distributed production systems**.
