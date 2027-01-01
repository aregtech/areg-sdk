# Areg SDK CMake Functions Reference

The CMake functions a project uses to build with Areg: declare executables and libraries, turn
Service Interface, State Machine and Data Type documents into code, and place the runtime files
beside each executable. They are defined in
[areg-functions.cmake](../../conf/cmake/areg-functions.cmake).

> [!IMPORTANT]
> A project includes nothing. `find_package(areg)` or `FetchContent_MakeAvailable(areg)`
> loads the targets and the functions together. See the
> [CMake Integration Guide](./02b-cmake-integrate.md).

---

## Table of Contents

1. [Quick Reference](#quick-reference)
2. [What Every Function Does the Same Way](#what-every-function-does-the-same-way)
3. [Targets and Libraries](#targets-and-libraries)
4. [Code Generation](#code-generation)
5. [Runtime Files](#runtime-files)
6. [Plain CMake Instead of the Functions](#plain-cmake-instead-of-the-functions)

---

## Quick Reference

| Function | What it does |
|---|---|
| `addExecutable(<name> <items>...)` | An executable linking Areg. Copies the Areg shared libraries and `config/areg.init` beside it after each build. |
| `addStaticLib(<name> <items>...)` | A static library linking Areg. |
| `addSharedLib(<name> <items>...)` | A shared library linking Areg. |
| `addServiceInterface(<lib> <file.siml>)` | Generates the code of a Service Interface into the static library `<lib>`. |
| `addStateMachine(<lib> <file.fsml>)` | Generates the code of a State Machine into the static library `<lib>`. |
| `addDataType(<lib> <file.dtml>)` | Generates the code of a Data Type document into the static library `<lib>`. |
| `aregDeployConfig(<target> <files>...)` | Copies the project's configuration files into `config/` beside the executable after each build. |
| `aregDeployRuntime(<target>)` | What `addExecutable` does after each build, for an executable made with `add_executable`. |

A typical `CMakeLists.txt` of an application:

```cmake
addServiceInterface(hello_generated src/services/HelloService.siml)
addExecutable(hello_provider hello_generated src/provider/main.cpp src/provider/HelloProvider.cpp)
addExecutable(hello_consumer hello_generated src/consumer/main.cpp src/consumer/HelloConsumer.cpp)
aregDeployConfig(hello_provider config/hello.init)
aregDeployConfig(hello_consumer config/hello.init)
```

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## What Every Function Does the Same Way

- **The project's settings win.** The functions add no compiler or linker option. A target gets
  the project's own settings (`CMAKE_CXX_STANDARD`, `CMAKE_RUNTIME_OUTPUT_DIRECTORY`,
  `CMAKE_POSITION_INDEPENDENT_CODE`, ...) and the usage requirements of `areg::areg`: C++17 or
  newer, the include path, and the definitions that select the shared or the static Areg library.
- **Arguments in any order.** After the name, every argument is a source file, a `.rc` resource
  or a library. A CMake target or an existing library file is linked; any other file is compiled.
  A library target must be declared before the target that links it, otherwise the
  configuration stops and names it.
- **Relative paths** are relative to the directory of the `CMakeLists.txt` that calls the function.
- **The calling directory is on the include path** of the target, so a header next to the
  `CMakeLists.txt` is included by its plain name.
- **Every target links `areg::aregextend`**, which brings `areg::areg`.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Targets and Libraries

### addExecutable

```cmake
addExecutable(<name> <sources, resources and libraries>...)
```

Creates the executable `<name>`, links Areg and the given libraries `PRIVATE`, and calls
[`aregDeployRuntime`](#aregdeployruntime) for it.

```cmake
addExecutable(hello hello_generated src/main.cpp src/HelloService.cpp)
```

### addStaticLib and addSharedLib

```cmake
addStaticLib(<name> <sources, resources and libraries>...)
addSharedLib(<name> <sources, resources and libraries>...)
```

Create a static or a shared library. Areg and the given libraries are linked `PUBLIC`, so a
target that links the library gets them too. A static library is built position independent,
unless the project sets `CMAKE_POSITION_INDEPENDENT_CODE`. Exporting the symbols of a shared
library is the library's own business.

```cmake
addStaticLib(hello_common src/common/Utility.cpp)
addExecutable(hello hello_common src/main.cpp)
```

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Code Generation

The code generator (`codegen.jar`, Java 17 or newer) turns a document into C++ sources and
adds them to a library. It runs while CMake configures, and again when a document changes.

```cmake
addServiceInterface(<lib> <document.siml>)
addStateMachine(<lib> <document.fsml>)
addDataType(<lib> <document.dtml>)
```

- The document path is relative to `PROJECT_SOURCE_DIR`.
- `<lib>` is created as a static library if it does not exist; several documents may go into
  one library.
- The generated files go to `<AREG_GENERATE_DIR>/<the document's folder>`, where
  `AREG_GENERATE_DIR` is `<build>/generate` unless the project sets it. Code includes a generated
  header by the document's folder, for example `#include "src/services/HelloServiceStub.hpp"`.
- A document imported by a State Machine, or a Data Type document included by another document,
  needs no call of its own: it is generated together with the document that uses it.
- The headers of the declaring directory are on the include path of `<lib>`, for a document
  that includes a project header.

The `Ex` variants take the source root and, optionally, the library type and an export keyword:

```cmake
addServiceInterfaceEx(<lib> <source-root> <document.siml> [static|shared] [<export-keyword>])
addStateMachineEx    (<lib> <source-root> <document.fsml> [static|shared] [<export-keyword>])
addDataTypeEx        (<lib> <source-root> <document.dtml> [static|shared] [<export-keyword>])
```

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Runtime Files

An Areg executable reads `config/areg.init` from its own directory. On Windows and Cygwin it
also needs the Areg DLLs next to it. Both are copied after each build, only when they differ.

### aregDeployRuntime

```cmake
aregDeployRuntime(<target>)
```

Copies the shared libraries the executable loads (on Windows and Cygwin) and the default
`config/areg.init` of the SDK beside it. The default never replaces a configuration file of the
project or a file edited by hand; it only replaces an earlier copy of the default.
`addExecutable` calls it; call it yourself for an executable made with `add_executable`.

### aregDeployConfig

```cmake
aregDeployConfig(<target> <files>...)
```

Copies the given files into `config/` beside the executable. A file named `areg.init` replaces
the default one. Call it for every executable that reads the files; executables built into one
folder share its `config/`.

```cmake
aregDeployConfig(hello_provider ../config/areg.init)
```

`mtrouter` and `logcollector` deploy their service scripts the same way.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Plain CMake Instead of the Functions

The functions are a convenience. Plain CMake works as well:

```cmake
add_executable(hello src/main.cpp)
target_link_libraries(hello PRIVATE areg::areg)     # or areg::aregextend, areg::areglogger
aregDeployRuntime(hello)                            # the DLLs and config/areg.init beside it
```

| Target | What it is |
|---|---|
| `areg::areg` | The framework library, shared or static |
| `areg::aregextend` | The static extension library (console, system service, utilities) |
| `areg::areglogger` | The log observer library and the `.sqlog` log database, for an application that receives or reads logs |
| `areg::mtrouter`, `areg::logcollector`, `areg::logobserver` | The tools, as executables |

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Additional Resources

- [CMake Integration](./02b-cmake-integrate.md): using Areg in a project
- [CMake Configuration](./02d-cmake-config.md): the `AREG_*` options
- [CMake Build Guide](./01b-cmake-build.md): building the Areg SDK
- [areg-functions.cmake](../../conf/cmake/areg-functions.cmake): the source
- [Areg SDK Examples](../../examples/README.md)

For questions, open a [discussion](https://github.com/aregtech/areg-sdk/discussions) or
[issue](https://github.com/aregtech/areg-sdk/issues) on GitHub.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

Copyright © 2026-2027, Aregtech (Artak Avetyan), www.areg.tech, email: info[at]areg.tech
