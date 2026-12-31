# Areg SDK Tools

The tools the SDK installs: the code generator, project setup, the build, and the tools of
agentic coding. The directory has three levels, and which level a tool sits in tells you
who runs it.

> **Areg SDK** is a multitasking application development platform for building modular, distributed, and IPC/RPC-based systems.

---

## Layout

```
tools/            what anyone building on areg runs: the generator, the
                  environment check, the project scaffolder, the rule lookup
tools/schema/     the schemas and the rule registry every document is validated by
tools/agent/      what an AI coding agent runs while it writes an application
tools/intern/     what developing areg itself needs: the example runner,
                  sanitizers, profilers, benchmarks, and the corpus checks;
                  not installed, documented in intern/README.md
```

**The rule:** a tool a project built on areg uses, by hand or through an agent, is in
`tools/`, `tools/schema/` or `tools/agent/`, and is installed; `tools/agent/` only for
agentic coding. A tool only areg's contributors and CI use -- it reads `framework/`,
`docs/agent/`, the eval bank, the examples or the CI workflows -- is in `tools/intern/`,
and is not installed: it is not for use by a project.

### Do I need Python?

**No.** Generating, building and running an Areg application needs a C++17 compiler,
CMake 3.25+ and a Java 17+ runtime -- nothing else. `explain_rule.py`, `schema_help.py`
and every tool in `tools/agent/` are Python (3.11 or newer), and every one of them is
optional.

Each task a developer might reach for Python for has a Python-free way:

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
| `schema_help.py` | Python | Answers what a `.siml`, `.fsml` or `.dtml` may contain: an element, an attribute, a type, read from `schema/*.xsd` | [2](#2-document-schemas-and-the-rule-registry) |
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

`explain_rule.py` and `schema_help.py` read `schema/`, so they live beside it. The first
turns a generator refusal into the rule that caused it and the correction; the second
answers what a document may contain. The generator itself needs no Python.

---

## `tools/agent/` -- AI agent tools

Every script here is Python, and none is needed to build or run anything. They fall
into two jobs.

**Writing an application.** The order an agent uses them in is `AGENTS.md`, section 5.

| Tool / Script | Purpose |
|---|---|
| `setup_project.py` | Creates a ready-to-build Areg project, unattended |
| `gen_docs.py` | Writes the `.dtml`, `.siml` and `.fsml` documents of a project from one `design.json`, by name, and refuses a name that was never declared |
| `gen_skeleton.py` | Writes provider and consumer components from a `.siml` or `.fsml`, and the worksheet of the code left to write |
| `fill_markers.py` | Fills the `TODO(you)` markers of the sources from one bodies file |
| `build_project.py` | Runs documents, application, worksheet, contract check, configure and build in one command, and stops at the first failure |
| `run_scenarios.py` | Runs an application and checks its output; exit 0 is one verdict |
| `api_help.py` | Answers what one framework name is, with its declarations and header, in a few lines |
| `fsml_layout.py` | Writes the `<Layout>` of a `.fsml` so the machine opens laid out |

`codegen_names.py`, `docmodel.py`, `gen_programs.py`, `interpreter.py` and
`scenario_dialect.py` are modules the tools above import; they do not run on their own.

**Checking that application code obeys the contract:**

| Tool / Script | Purpose |
|---|---|
| `check_contract.py` | Checks sources against `docs/agent/api.json`, before a build. `--audit-prohibitions` compares the two lists of rules, api.json and the checks; `--list` prints every rule; `--audit-legacy` checks the removed-name lists |

## `tools/intern/` -- tools for developing areg

Not installed, and not for use by a project built on areg: the example runner,
sanitizers, profilers, benchmarks, coverage, and the checks of the framework, the agent
corpus and the CI. Their index and manuals are in [`intern/README.md`](intern/README.md)
of the repository.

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

## 8. Summary

Building an application with the SDK:

* Use `.siml` to define services
* Prefer **CMake integration** over manual code generation
* Keep generated code in **static libraries** for modularity
* Use setup scripts to get started instantly
* Leverage **Lusan** for visual service interface design and logging
* Follow examples for real-world IPC patterns

This workflow scales from a **hello-service example** to **full distributed production systems**.
