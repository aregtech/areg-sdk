# Integrating Areg Framework with CMake

This guide shows how a CMake project uses Areg SDK: fetched from GitHub, found as an installed
package, or built from a local copy. All three give the project the same targets and the same
CMake functions, and the project's own settings always win.

> [!TIP]
> For practical integration and cross-compilation examples, see the [Areg SDK Demo](https://github.com/aregtech/areg-sdk-demo) repository.

---

## Table of Contents

1. [Quick Start](#quick-start)
2. [Prerequisites](#prerequisites)
3. [Integration Methods](#integration-methods)
4. [Your Settings Win](#your-settings-win)
5. [Services, State Machines and Runtime Files](#services-state-machines-and-runtime-files)
6. [Cross-Compilation](#cross-compilation)
7. [Troubleshooting](#troubleshooting)

---

## Quick Start

`CMakeLists.txt`:
```cmake
cmake_minimum_required(VERSION 3.25)
project(myapp LANGUAGES C CXX)

include(FetchContent)
FetchContent_Declare(areg
    GIT_REPOSITORY https://github.com/aregtech/areg-sdk.git
    GIT_TAG "master"
    FIND_PACKAGE_ARGS CONFIG)       # an installed Areg SDK is used first
FetchContent_MakeAvailable(areg)

addExecutable(myapp main.cpp)       # links Areg, copies its DLLs and config/areg.init beside myapp
```

`main.cpp`:
```cpp
#include "areg/base/String.hpp"
#include <iostream>

int main()
{
    areg::String greeting("Hello from Areg SDK!");
    std::cout << greeting.data() << std::endl;
    return 0;
}
```

**Build and run:**
```bash
cmake -B ./build
cmake --build ./build
./build/myapp          # Windows with Visual Studio: .\build\Debug\myapp.exe
```

**Expected output:**
```
Hello from Areg SDK!
```

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Prerequisites

- **CMake 3.25+**
- **Git**, to fetch the sources
- **A C++17 compiler**: GCC, Clang, MSVC, clang-cl, MinGW or Cygwin GCC
- **Java 17+**, only to generate code from `.siml`, `.fsml` and `.dtml` documents

Supported platforms: Linux, Windows and macOS.

```bash
cmake --version    # Should be 3.25+
java -version      # Should be 17+
```

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Integration Methods

| Method | When | What the project writes |
|---|---|---|
| [Project setup tool](./02a-quick-project-setup.md) | A new project, in seconds | Nothing: the tool writes it |
| [FetchContent](#fetchcontent) | Any project | `FetchContent_Declare(areg ...)` |
| [Installed package](#installed-package) | Areg installed once, used by many projects | `find_package(areg CONFIG REQUIRED)` |
| [Local copy or submodule](#local-copy-or-git-submodule) | Areg sources kept with the project | `add_subdirectory(areg-sdk)` |

Every method gives the project:

- the targets `areg::areg`, `areg::aregextend`, `areg::areglogger`, and the tools
  `areg::mtrouter`, `areg::logcollector`, `areg::logobserver`;
- the functions `addExecutable`, `addStaticLib`, `addSharedLib`, `addServiceInterface`,
  `addStateMachine`, `addDataType`, `aregDeployConfig` and `aregDeployRuntime`
  ([reference](./02e-cmake-functions.md));
- the file `<build>/areg-sdk.paths`, which names where the SDK headers, documents and code
  generator are on this machine.

### FetchContent

```cmake
include(FetchContent)
FetchContent_Declare(areg
    GIT_REPOSITORY https://github.com/aregtech/areg-sdk.git
    GIT_TAG "master"
    GIT_SHALLOW TRUE
    FIND_PACKAGE_ARGS CONFIG)
FetchContent_MakeAvailable(areg)
```

`FIND_PACKAGE_ARGS` makes CMake use an installed Areg SDK when there is one, and fetch the
sources otherwise; leave it out to always build from the sources. A fetched Areg SDK builds
neither its examples nor its tests. The first build compiles the framework, a few minutes.

### Installed package

Install Areg SDK once ([Installing as a Package](./01a-areg-package.md)), then:

```cmake
find_package(areg CONFIG REQUIRED)
addExecutable(myapp main.cpp)
```

With a custom prefix, pass it: `cmake -B ./build -DCMAKE_PREFIX_PATH=/opt/areg`.

### Local copy or Git submodule

```bash
git submodule add https://github.com/aregtech/areg-sdk.git thirdparty/areg-sdk
```

```cmake
add_subdirectory(thirdparty/areg-sdk)
addExecutable(myapp main.cpp)
```

`FetchContent_Declare(areg SOURCE_DIR "${CMAKE_SOURCE_DIR}/thirdparty/areg-sdk")` does the same.
Update the submodule with `git submodule update --remote thirdparty/areg-sdk`.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Your Settings Win

Built inside your project, Areg takes your compiler, C++ standard (17 or newer), build type,
output folders and position-independent-code setting, and writes its libraries and tools into
your output folders. When the project names an executable folder and no library folder, Areg's
shared libraries go beside the executables. Its own warning and optimization flags stay on its
own targets, and its static libraries link into a program built with or without link-time
optimization.

```cmake
cmake_minimum_required(VERSION 3.25)
project(myapp LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/out")
set(BUILD_SHARED_LIBS OFF)              # Areg is built static
set(AREG_LOGGING OFF)                   # an Areg option, set before Areg is added

include(FetchContent)
FetchContent_Declare(areg
    GIT_REPOSITORY https://github.com/aregtech/areg-sdk.git
    GIT_TAG "master")
FetchContent_MakeAvailable(areg)
```

The `AREG_*` options are listed in [CMake Configuration](./02d-cmake-config.md). Set them
before `FetchContent_MakeAvailable` or `add_subdirectory`, or on the command line.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Services, State Machines and Runtime Files

```cmake
addServiceInterface(hello_generated src/services/HelloService.siml)
addExecutable(hello_provider hello_generated src/provider.cpp)
addExecutable(hello_consumer hello_generated src/consumer.cpp)
aregDeployConfig(hello_provider config/hello.init)
aregDeployConfig(hello_consumer config/hello.init)
```

- `addServiceInterface` and `addStateMachine` generate the code of a document into a static
  library while CMake configures. The code includes a generated header by the document's
  folder: `#include "src/services/HelloServiceStub.hpp"`.
- `addExecutable` copies the Areg shared libraries (on Windows and Cygwin) and `config/areg.init`
  beside the executable after each build.
- `aregDeployConfig` copies the project's own configuration files into `config/` beside it.
- A multi-process application needs `mtrouter` running. FetchContent builds it into the
  application's output folder; an installed package has it in `tools/areg`, the program of the
  `areg::mtrouter` target.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Cross-Compilation

Pass a toolchain file. Ready ones for GCC, Clang, MSVC and clang-cl are in
[conf/toolchains](../../conf/toolchains/), and an installed SDK keeps them in
`share/areg/toolchains`:

```bash
cmake -B ./build -DCMAKE_TOOLCHAIN_FILE=<areg-sdk>/conf/toolchains/gnu-linux-arm64.cmake
cmake --build ./build -j
```

With Visual Studio, pick the processor with `-A Win32`, `-A x64` or `-A ARM64`. See the
[CMake Build Guide](./01b-cmake-build.md#cross-compilation) for details.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Troubleshooting

### CMake cannot find the areg package

`find_package(areg)` looks in the standard install locations. For another prefix:

```bash
cmake -B ./build -DCMAKE_PREFIX_PATH=/path/to/areg/install
```

### Java not found

The code generator needs Java 17 or newer. Install it (`sudo apt install openjdk-17-jre`,
`brew install openjdk@17`, or [Adoptium](https://adoptium.net/)) and configure again. A project
without `.siml`, `.fsml` or `.dtml` documents needs no Java.

### An option is not applied

Set `AREG_*` options before `FetchContent_MakeAvailable(areg)` or `add_subdirectory()`, or pass
them on the command line. An option set after Areg was added changes nothing.

### The application does not find a DLL or `areg.init`

An executable made with `add_executable` instead of `addExecutable` gets no runtime files. Call
`aregDeployRuntime(<target>)` for it.

### FetchContent download fails

Check the network and the proxy settings (`HTTPS_PROXY`), or clone the repository yourself and
use it as a [local copy](#local-copy-or-git-submodule).

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Additional Resources

- [Quick Project Setup](./02a-quick-project-setup.md): a working project in seconds
- [CMake Functions](./02e-cmake-functions.md): `addExecutable`, `addServiceInterface`, ...
- [CMake Configuration](./02d-cmake-config.md): the `AREG_*` options
- [Installing as a Package](./01a-areg-package.md): install once, use with `find_package`
- [Areg SDK Demo](https://github.com/aregtech/areg-sdk-demo): integration examples

For questions, open a [discussion](https://github.com/aregtech/areg-sdk/discussions) or
[issue](https://github.com/aregtech/areg-sdk/issues) on GitHub.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

Copyright © 2026-2027, Aregtech (Artak Avetyan), www.areg.tech, email: info[at]areg.tech
