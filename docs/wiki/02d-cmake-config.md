# CMake Configuration Options for Areg SDK

This guide describes the options of Areg SDK: library type, logging, examples and tests,
packages and installation. Everything else, the compiler, the processor, the C++ standard,
the build type and the output folders, is chosen the standard CMake way, and Areg follows it.

> [!IMPORTANT]
> Options are passed on the command line with `-D<name>=<value>`, or set with `set()` before
> `FetchContent_MakeAvailable(areg)`. Their defaults are in [options.cmake](../../conf/cmake/options.cmake).

---

## Table of Contents

1. [Quick Configuration Examples](#quick-configuration-examples)
2. [Options Reference](#options-reference)
3. [Standard CMake Variables](#standard-cmake-variables)
4. [Detailed Option Descriptions](#detailed-option-descriptions)
5. [Compiler and Processor](#compiler-and-processor)
6. [Status Report](#status-report)

---

## Quick Configuration Examples

**1. Default build (system compiler, Release with Make and Ninja, Debug with Visual Studio unless `--config Release`, examples and tests):**
```bash
cmake -B ./build
cmake --build ./build -j20
```
With Make and Ninja, executables and shared libraries are in `./build/bin`, static libraries in
`./build/lib`, and a build directory holds one build type, `Release` by default. A multi-config
generator (Visual Studio, the default on Windows) keeps all its configurations, builds the one
`--config` names (`Debug` if none), and each type writes `<type>/bin` and `<type>/lib`, for example
`./build/debug/bin`. Configured with `-DCMAKE_CONFIGURATION_TYPES=Release`, it holds that one type
and writes `./build/bin`.

**2. Debug build with Clang:**
```bash
cmake -B ./build -DCMAKE_CXX_COMPILER=clang++ -DCMAKE_C_COMPILER=clang -DCMAKE_BUILD_TYPE=Debug
cmake --build ./build -j20
```

**3. Release build without examples or tests:**
```bash
cmake -B ./build -DAREG_EXAMPLES=OFF -DAREG_TESTS=OFF
cmake --build ./build -j20
```

**4. Static library build:**
```bash
cmake -B ./build -DAREG_LIB_TYPE=static
cmake --build ./build -j20
```

**5. Cross-compile for 32-bit ARM:**
```bash
cmake -B ./build -DCMAKE_TOOLCHAIN_FILE=./conf/toolchains/gnu-linux-arm32.cmake
cmake --build ./build -j20
```

**6. Build and install to a custom location:**
```bash
cmake -B ./build -DCMAKE_INSTALL_PREFIX=/opt/areg
cmake --build ./build -j20
sudo cmake --install ./build
```

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Options Reference

| Option | Values | Default | Description |
|--------|--------|---------|-------------|
| [AREG_LIB_TYPE](#areg_lib_type) | `shared`, `static` | `shared`; `static` when `BUILD_SHARED_LIBS` is `OFF` | `areg` and `areglogger` library type |
| [AREG_LOGGING](#areg_logging) | `ON`, `OFF` | `ON` | Compile with logs |
| [AREG_LOG_VALUES](#areg_log_values) | `ON`, `OFF`, empty | empty: `ON` in Debug, `OFF` otherwise | Log the values of parameters and attributes |
| [AREG_EXAMPLES](#areg_examples) | `ON`, `OFF` | `ON` top level, `OFF` in another project | Build the examples |
| [AREG_TESTS](#areg_tests) | `ON`, `OFF` | `ON` top level, `OFF` in another project | Build the unit tests |
| [AREG_BENCHMARKS](#areg_benchmarks) | `ON`, `OFF` | `OFF` | Build the performance benchmarks |
| [AREG_INSTALL](#areg_install) | `ON`, `OFF` | `ON` | Create the install rules |
| [AREG_SYSTEM_SQLITE](#areg_system_sqlite) | `ON`, `OFF` | `OFF` | Use the installed SQLite3 |
| [AREG_SYSTEM_GTEST](#areg_system_gtest) | `ON`, `OFF` | `ON` | Use the installed GoogleTest |
| [AREG_NO_EXCEPTIONS](#areg_no_exceptions) | `ON`, `OFF` | `OFF` | Compile without exceptions and RTTI (GNU/Clang) |
| [AREG_GENERATE_DIR](#areg_generate_dir) | Directory path | `<build>/generate` | Root of the generated code |

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Standard CMake Variables

Areg SDK follows these variables and adds no option of its own for them:

| Variable | Areg's default as the top level project | Purpose |
|----------|---------|---------|
| `CMAKE_BUILD_TYPE` | `Release` | `Debug`, `Release`, `RelWithDebInfo`, `MinSizeRel` |
| `CMAKE_CXX_COMPILER`, `CMAKE_C_COMPILER` | System default | The compilers, by name or path |
| `CMAKE_TOOLCHAIN_FILE` | none | Another processor; ready files are in [conf/toolchains](../../conf/toolchains/) |
| `CMAKE_CXX_STANDARD` | `17` | C++17 or newer |
| `CMAKE_RUNTIME_OUTPUT_DIRECTORY` | `<build>/bin` | Executables and DLLs |
| `CMAKE_LIBRARY_OUTPUT_DIRECTORY` | `<build>/bin` | Shared libraries |
| `CMAKE_ARCHIVE_OUTPUT_DIRECTORY` | `<build>/lib` | Static libraries |
| `BUILD_SHARED_LIBS` | not set | `OFF` makes `static` the default of `AREG_LIB_TYPE` |
| `CMAKE_POSITION_INDEPENDENT_CODE` | not set | Areg's own libraries are always position independent; `addStaticLib` follows it when it is set |
| `CMAKE_INSTALL_PREFIX` | `/usr/local`, `C:/Program Files/areg-sdk` | Installation directory; `cmake --install <build> --prefix <dir>` overrides it |

**In another project** (FetchContent or `add_subdirectory`), Areg sets none of these: the
project's own values apply to Areg's targets too, and Areg's binaries go to the project's
output folders. Without `CMAKE_LIBRARY_OUTPUT_DIRECTORY`, Areg's shared libraries go to
`CMAKE_RUNTIME_OUTPUT_DIRECTORY`, beside the executables. Areg's own warning and optimization flags apply to Areg's targets only and never
reach the project.

A build in the Areg SDK root itself is refused. The configure step runs the code generator on
every `.siml` and `.fsml` document and writes `<build>/generate`; `cmake --build` compiles.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Detailed Option Descriptions

### AREG_LIB_TYPE

Library type of the `areg` framework and of the log observer API library `areglogger`. The two
always have the same type, so a process never holds two copies of the framework.

- `shared`: dynamic library (`.so`, `.dll`, `.dylib`)
- `static`: static library (`.a`, `.lib`)

**Default:** `shared`, or `static` when `BUILD_SHARED_LIBS` is defined and `OFF`.

```bash
cmake -B ./build -DAREG_LIB_TYPE=static
```

### AREG_LOGGING

Compiles the logging in. With `OFF` the `LOG_*` macros compile to nothing.
**Default:** `ON`

### AREG_LOG_VALUES

The generated code of service interfaces and state machines logs the values of parameters and
attributes. It has no effect with `AREG_LOGGING=OFF`.
**Default:** empty. A `Debug` build logs the values, every other build type does not.

```bash
# Log the values in a Release build as well
cmake -B ./build -DCMAKE_BUILD_TYPE=Release -DAREG_LOG_VALUES=ON
```

The option belongs to the project that generates the code. With an installed Areg SDK, set it in
your own project; the Areg package does not carry it. A method, event or attribute with
`LogValue="false"` in its document never logs its values, whatever the option says.

### AREG_EXAMPLES

Builds the examples in [examples](../../examples/). They need Java 17 or newer for the code
generator; without Java the configuration warns and builds no examples.
**Default:** `ON` when Areg SDK is the top level project, `OFF` in another project.

### AREG_TESTS

Builds the unit tests and the test projects in [tests](../../tests/). Java is needed as for the
examples.
**Default:** `ON` when Areg SDK is the top level project, `OFF` in another project.

### AREG_BENCHMARKS

Builds the performance benchmarks in [tests/benchmarks](../../tests/benchmarks/).
**Default:** `OFF`

### AREG_INSTALL

Creates the install rules. As the top level project, `cmake --install` installs the SDK: the
libraries, the headers, the tools, the CMake package and the documentation. In another project
only what the project's programs load at run time is installed: the shared libraries, the tools
and `config/areg.init`, beside the programs in `CMAKE_INSTALL_BINDIR`.
**Default:** `ON`

### AREG_SYSTEM_SQLITE

`ON` uses an installed SQLite3 when it is found and links; otherwise the bundled sources in
[thirdparty/sqlite3](../../thirdparty/sqlite3/) are built.
**Default:** `OFF`

### AREG_SYSTEM_GTEST

`ON` uses an installed GoogleTest when it is found and links; otherwise GoogleTest is fetched.
**Default:** `ON`

### AREG_NO_EXCEPTIONS

Compiles Areg without exceptions and RTTI, with `-fno-exceptions -fno-rtti` (GNU and Clang).
**Default:** `OFF`

### AREG_GENERATE_DIR

The root directory of the generated code. A document `src/services/Hello.siml` is generated
into `<AREG_GENERATE_DIR>/src/services/`.
**Default:** `<build>/generate`

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Compiler and Processor

| To build with | Pass |
|---|---|
| Another compiler | `-DCMAKE_CXX_COMPILER=clang++ -DCMAKE_C_COMPILER=clang` |
| Another processor on Linux or macOS | `-DCMAKE_TOOLCHAIN_FILE=./conf/toolchains/<compiler>-<os>-<processor>.cmake` |
| 32-bit or ARM64 with Visual Studio | `-A Win32` or `-A ARM64` |
| clang-cl with Visual Studio | `-T ClangCL` |
| MSVC or clang-cl with Ninja | the compiler of the developer prompt, which decides the processor |

The toolchain files cover GCC and Clang for Linux x86, x64, ARM and ARM64, Clang for macOS
x64 and ARM64, and MSVC and clang-cl for Windows x86 and x64. An installed SDK keeps them in
`share/areg/toolchains`. `tools/build.sh -c <family> -a <processor>` picks the file for you.

x86 and x64 Release builds with GNU or Clang use the portable SSE4.2 baseline (`-msse4.2`) when
the build host supports it, for the hardware CRC32C. To tune the binaries for the build machine
instead, pass `-DCMAKE_CXX_FLAGS=-march=native`; such binaries may not run on another CPU.

> [!TIP]
> To verify the architecture of a binary:
> ```bash
> file ./build/bin/mtrouter
> ```
> Example output for 32-bit:
> ```
> ./build/bin/mtrouter: ELF 32-bit LSB pie executable, Intel 80386, version 1 (GNU/Linux), ...
> ```

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Status Report

Every configure of Areg SDK ends with a status report, also when Areg is part of another project:

```
-- =======================================================================================
-- ----------------------> Areg project CMake Status Report Begin <-----------------------
-- =======================================================================================
-- Areg: >>> Areg SDK 2.0.0 ......: '/home/user/areg-sdk', top level project, build type 'Release'
-- Areg: >>> Build Environment ..: System 'Linux', 64-bit 'x86_64' processor
-- Areg: >>> CXX Compiler .......: Clang 18.1.3, C++17, '/usr/bin/clang++'
-- Areg: >>> C Compiler .........: Clang 18.1.3, '/usr/bin/clang'
-- Areg: >>> CMake Build Dir ....: '/home/user/areg-sdk/build'
-- Areg: >>> Binary Output Dir ..: '/home/user/areg-sdk/build/bin'
-- Areg: >>> Generated Files Dir : '/home/user/areg-sdk/build/generate'
-- Areg: >>> Build Modules ......: areg = 'shared', aregextend = static, areglogger = 'shared'
-- Areg: >>> Code Generator .....: Java = '/usr/bin/java', generator = '/home/user/areg-sdk/tools/codegen.jar'
-- Areg: >>> Packages Use .......: SQLite3 = bundled sources, GoogleTest = system package
-- Areg: >>> Feature Options ....: Logs = 'ON', No exceptions = 'OFF'
-- Areg: >>> Other Options ......: Examples = 'ON', Unit Tests = 'ON', Benchmarks = 'OFF'
-- Areg: >>> Installation .......: Enabled = 'ON', location = '/usr/local'
-- =======================================================================================
-- -----------------------> Areg project CMake Status Report End <------------------------
-- =======================================================================================
```

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Additional Resources

- [CMake Build Guide](./01b-cmake-build.md): step-by-step build instructions
- [CMake Integration](./02b-cmake-integrate.md): using Areg in your projects
- [CMake Functions](./02e-cmake-functions.md): `addExecutable`, `addServiceInterface`, ...
- [Installing as a Package](./01a-areg-package.md): install once, use with `find_package`
- [options.cmake](../../conf/cmake/options.cmake): the options and their defaults

For questions or issues, open a [discussion](https://github.com/aregtech/areg-sdk/discussions)
or [issue](https://github.com/aregtech/areg-sdk/issues) on GitHub.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

Copyright © 2026-2027, Aregtech (Artak Avetyan), www.areg.tech, email: info[at]areg.tech
