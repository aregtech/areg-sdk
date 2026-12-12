# Developer Guide

```
This file is part of Areg SDK
Copyright (c) 2021-2026, Aregtech (Artak Avetyan)
Contact: info[at]areg.tech
Website: https://www.areg.tech
```

This guide provides technical information for developing service-enabled applications with Areg SDK.

---

## Project Structure

| Directory | Description |
|-----------|-------------|
| [framework/areg](../framework/areg/) | Core communication engine library |
| [framework/aregextend](../framework/aregextend/) | Optional objects that extend `areg`: console, SQLite database, OS-managed services |
| [framework/areglogger](../framework/areglogger/) | Log observer library for receiving logs |
| [framework/logcollector](../framework/logcollector/) | Log collection service (console or system service) |
| [framework/logobserver](../framework/logobserver/) | Real-time log monitoring console application |
| [framework/mtrouter](../framework/mtrouter/) | Multitarget Router for IPC (console or system service) |
| [thirdparty](../thirdparty/) | Third-party dependencies |
| [examples](../examples/) | Working examples demonstrating features |
| [tests](../tests/) | Unit tests |
| [tools](../tools/) | Code generator and project scaffolding |
| [conf](../conf/) | Build configuration (CMake, MSBuild) |
| [docs](../docs/) | Documentation |
| [docs/wiki](../docs/wiki/) | Detailed wiki pages |

---

## Service Interface

A Service Interface defines the API for communication between service providers and consumers. For a complete guide on creating service interfaces, see [ServiceInterface.md](./ServiceInterface.md).

---

## Hello Service Tutorial

The [Hello Service Tutorial](./HelloService.md) demonstrates how to create service provider and consumer components that work:

- Within a single thread
- Across multiple threads in one process
- Across multiple processes on a network

---

## Building and Running Examples

### Quick Build with CMake

```bash
cmake -B ./build
cmake --build ./build -j20
```

### Quick Build with MSBuild

```bash
msbuild .
```

### Output Location

Everything of a build goes to the directory given to `cmake -B`: the CMake cache, the object
files, the generated code in `generate/`, the binaries in `bin/` and the static libraries in
`lib/`. `cmake -B build` puts the binaries in `<areg-sdk>/build/bin/` with every generator: a build
directory holds one build type, `Release` unless `-DCMAKE_BUILD_TYPE` names another, and keeps the type
it was created with. A build in the Areg SDK root itself (`cmake .`) is refused.

To hold several build types in one Visual Studio, Xcode or Ninja Multi-Config tree, pass
`-DCMAKE_CONFIGURATION_TYPES="Debug;Release"`. Each type then writes `build/<type>/bin` and
`build/<type>/lib`, for example `build/debug/bin`.

`-DCMAKE_RUNTIME_OUTPUT_DIRECTORY=<dir>` and `-DCMAKE_ARCHIVE_OUTPUT_DIRECTORY=<dir>` move the
binaries and the static libraries elsewhere. `generate/` stays in the build directory.

### Several Builds Side by Side

Keep every build in its own directory under `product/build/`, named
`<os>-<compiler>-<arch>-<bits>-<build-type>[-static]` in lowercase. All builds can then be deleted
at once with `product/`, and each one is restored by configuring and building it again:

```bash
cmake -B product/build/linux-gnu-x86-64-release  -DCMAKE_CXX_COMPILER=g++ -DCMAKE_C_COMPILER=gcc  -DCMAKE_BUILD_TYPE=Release
cmake -B product/build/linux-llvm-x86-64-release -DCMAKE_CXX_COMPILER=clang++ -DCMAKE_C_COMPILER=clang -DCMAKE_BUILD_TYPE=Release
cmake -B product/build/linux-gnu-x86-32-debug    -DCMAKE_TOOLCHAIN_FILE=conf/toolchains/gnu-linux-x86.cmake -DCMAKE_BUILD_TYPE=Debug
cmake -B product/build/linux-gnu-x86-64-release-static -DCMAKE_CXX_COMPILER=g++ -DCMAKE_C_COMPILER=gcc -DAREG_LIB_TYPE=static
cmake --build product/build/linux-llvm-x86-64-release -j
```

`sh tools/build.sh` (`tools\build.bat` on Windows) names and fills the directory itself, for
example `sh tools/build.sh -c llvm -t debug` for `product/build/linux-llvm-x86-64-debug`; `--help` lists
the options.

A binary built by one compiler can be run against a router built by another, for example
`product/build/linux-llvm-x86-64-release/bin/mtrouter` with the applications of
`product/build/linux-gnu-x86-64-release/bin/`. Never point two builds at the same output directory:
libraries of the same name replace each other.

On Windows the Visual Studio generator and Ninja behave the same way, one build type per directory:

```powershell
cmake -B product/build/windows-msvc-x86-64-debug   -DCMAKE_BUILD_TYPE=Debug
cmake -B product/build/windows-msvc-x86-64-release -DCMAKE_BUILD_TYPE=Release
```

`tools\build.bat` creates the same directories. The Visual Studio solution `areg-sdk.sln` builds into
`product/build/windows-vc143-x86-64-debug` and the like, named after the toolset instead of `msvc`, so a
solution build and a CMake build never share a directory.

### Example Types

| Type | Description | mtrouter Required |
|------|-------------|-------------------|
| Local | Multithreaded (single process) | No |
| IPC | Multiprocess (Public services) | Yes |

See the [examples README](../examples/README.md) for descriptions of each example. Some examples write logs to a `logs` subdirectory.

---

## Creating Your Own Project

### Integration Options

| Build System | Guide |
|--------------|-------|
| CMake | [Integrating with CMake](./wiki/02b-cmake-integrate.md) |
| Visual Studio | [Integrating with Visual Studio](./wiki/02c-msvc-integrate.md) |

### Reference Project

See the [Areg SDK Demo](https://github.com/aregtech/areg-sdk-demo) repository for a working integrated project.

---

## Contact

For help, training, or more information, contact us at **info[at]areg.tech**.

If you find this project useful, please star the [Areg SDK repository](https://github.com/aregtech/areg-sdk) on GitHub to support the project and help grow the community.
