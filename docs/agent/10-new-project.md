# Start a new project

An AREG application lives outside the SDK repository and pulls the SDK in through
CMake. The fastest correct start is the setup script:

```bash
python3 <areg-sdk>/tools/agent/setup_project.py --name myapp --root . --mode local
python3 <areg-sdk>/tools/agent/build_project.py
./build/bin/myapp
```

The project root is the directory the session started in: scaffold into `.`, never
create a directory for the project and never `cd`. If that directory is inside the SDK
or already holds a project, stop and report it.

On Windows the same three commands are `python` instead of `python3` and
`build\bin\myapp.exe` instead of the last line. Needed before any of it: CMake 3.25+,
a Java 17+ runtime and a C++17 compiler. Without Python, copy a recipe from
`recipes/` by hand instead; they are ordinary project files.

`setup_project.py` copies one of the recipes in `recipes/`, renames it, and writes the
new project's own AGENTS.md and .gitignore.

| Option | Meaning |
|---|---|
| `--mode local` | One process; provider and consumer in two threads |
| `--mode ipc` | Two or more processes through `mtrouter`; the scaffold writes a provider, a consumer and `run.sh` |
| `--sdk-root <path>` | Build against a local SDK copy instead of fetching from GitHub |
| `--tag <tag>` | The SDK tag to fetch |
| `--force` | Scaffold into a directory that is not empty: files of the same name are overwritten, nothing is deleted |

The rest of this page describes what it writes, for when a project has to be built
by hand or an existing one has to be changed.

**What the tools write, and what you compose.** `gen_docs.py` writes every document a
design describes. Without `"programs"`, `build_project.py` builds **one** application:
one service, its provider program and its consumer program, and at most one machine --
with those it hosts -- folded into the provider. A design of several services, several
instances of one, a component that provides one service and uses another, or a third
program says in `"programs"` which program runs what (`gen_docs.py --example
programs`), and every program is generated. A provider's worker is a `"workers"` entry
of its service; any other worker is yours (`38-workers.md`);
`32-model.md` registers components; recipes `05`, `09` and `11` show the shapes.

---

## 1. Project layout

```
<project-root>/
  CMakeLists.txt            top level: finds or fetches areg
  src/
    CMakeLists.txt          declares the service interface and the executables
    services/
      HelloService.siml     the service interface
    provider/
      HelloProvider.hpp/.cpp  the providing component
      main.cpp                the providing process: its model and main()
    consumer/
      HelloConsumer.hpp/.cpp  the consuming component
      main.cpp                the consuming process: its model and main()
```

A single process application keeps `src/` flat: the components in their own files
and one `src/main.cpp` holding the one model.

---

## 2. Top level `CMakeLists.txt`

```cmake
cmake_minimum_required(VERSION 3.25)

# Release unless a build type is given.
if (NOT CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE Release CACHE STRING "The build type")
endif()

project(myproject VERSION 1.0.0 LANGUAGES C CXX)

# Every program is built into build/bin, with every generator: the generator expression
# keeps out a per-configuration folder.
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "$<1:${CMAKE_BINARY_DIR}/bin>")

# The Areg SDK: its libraries, its tools and its CMake functions.
include(FetchContent)
FetchContent_Declare(areg
    GIT_REPOSITORY https://github.com/aregtech/areg-sdk.git
    GIT_TAG "master"            # 2.0.0 and newer; do not pin 1.5.0 or earlier
    FIND_PACKAGE_ARGS CONFIG)
FetchContent_MakeAvailable(areg)

add_subdirectory(src)
```

Installed or fetched, the project gets the same targets and functions. Fetched, areg
builds neither its examples nor its tests, and puts its programs in `build/bin`.

`master` is the ref to fetch: 2.0.0 is not tagged yet and it is the only revision
whose API matches these pages. **Never pin 1.5.0 or earlier.** The 2.0.0 rename
removed the `NE`, `TE` and `IE` prefixes and moved everything public into namespace
`areg`, so an older tag compiles against none of the names written here.
`docs/agent/api.json` states the ref under `sdk`, and CI holds every recipe to it.

Configuring also writes `build/areg-sdk.paths`, which names where the SDK landed on
this machine -- `sdk_root`, `headers`, `agent_docs`, `agents_md`, `codegen` and
`schema`, one `key = path` per line. Read it instead of guessing the path; it is
correct whether areg was fetched or installed.

---

## 3. `src/CMakeLists.txt`

Two kinds of line, and a third, `aregDeployConfig`, when the project has its own
configuration file (`36-config.md`).

```cmake
addServiceInterface(gen_myproject src/services/HelloService.siml)

addExecutable(myproject_provider gen_myproject provider/main.cpp provider/HelloProvider.cpp)
addExecutable(myproject_consumer gen_myproject consumer/main.cpp consumer/HelloConsumer.cpp)
```

**Every hand-written `.cpp` is named on the line of the executable that needs it**,
and a file may be named on more than one. A source left off every line is compiled by
nothing: the build reaches the link step and reports an undefined reference to a
mangled symbol, naming neither the file nor the line that should have carried it.
Splitting a component into its own `.cpp` is what usually leaves one behind, so
`check_contract.py` reports it as P-15 before you build.

| Function | What it does |
|---|---|
| `addServiceInterface(<target> <path.siml>)` | Generates the document's code into a static library named `<target>`. |
| `addExecutable(<name> <sources, targets, resources...>)` | Declares an executable. The arguments after the name, in any order: its hand-written sources, the generated target and other libraries, resources. After each build it copies the areg libraries it loads and the default `config/areg.init` beside it. |
| `aregDeployConfig(<name> <files...>)` | Copies the project's configuration files into `config/` beside the executable after each build. A file named `areg.init` replaces the default one. |

You never call the generator by hand and never add generated files to a source list.

---

## 4. The remaining files

Write them from the task pages, in this order:

0. what the services are, if not yet decided - see `05-design.md`
1. `src/services/HelloService.siml` - see `20-service-interface.md`
2. the providing component - see `30-provider.md`
3. the consuming component - see `31-consumer.md`
4. the model and `main` in each executable - see `32-model.md`

---

## 5. Build and run

```bash
python3 <areg-sdk>/tools/agent/build_project.py
```

It configures, builds, and works the job count out itself.

Binaries are written to `<project-root>/build/bin/`, with the suffix `.exe`
on Windows and none on Linux and macOS. The framework libraries and `mtrouter`
are placed there too, so a multi process project needs nothing installed.

**Single process:** run the executable.

**Several processes:** start `mtrouter` first, then the provider, then the consumer.
Consumers may start before providers; they wait and connect.

```bash
./build/bin/mtrouter --service &      # POSIX: background it
```

```bat
start "" build\bin\mtrouter.exe
```

---

## 6. Before you move on

- [ ] The FetchContent block is present.
- [ ] Every `.siml` has an `addServiceInterface` line.
- [ ] Every executable is declared with `addExecutable` and names its
      generated target.
- [ ] Every hand-written `.cpp` is named on an `addExecutable` line.
- [ ] No generated file is listed as a source and none was edited.
- [ ] The build produced the expected binaries.
