# Release Notes

```
This document contains the release notes of Areg SDK project.
Copyright © Aregtech (Artak Avetyan), 2021-2026
Contact: info[at]areg.tech
```

## Version 2.0.0

Release date: xx.12.2026

### Breaking changes
Code written for 1.x needs changes:
- Public API renamed: snake_case methods in namespace `areg`
- New service interface format (`.siml`) and new code generator: regenerate the interface code
- New syntax of the configuration file `areg.init`
- CMake options renamed (`AREG_EXAMPLES`, `AREG_TESTS`, `AREG_LOGGING`, ...)
- CMake integration: `find_package(areg)` or `FetchContent_MakeAvailable(areg)` gives the targets and the CMake functions; there is no `areg.cmake` to include
- CMake: the compiler, the processor, the C++ standard and the output folders are the project's standard CMake settings (`AREG_COMPILER_FAMILY`, `AREG_ARCH` and `AREG_OUTPUT_DIR` are removed); a fetched Areg SDK builds into the project's output folders
- Executables have no `.elf` or `.mac` suffix on Linux and macOS
- Windows (MSVC), CMake build: Debug libraries end in `d` (`aregd.dll`, `aregd.lib`); the Debug and Release packages install side by side
- The compiler decides the target processor: `-A`, a toolchain file or `CMAKE_CXX_COMPILER`. `BIT32`, `BIT64` and `WIN64` come from the compiler; a definition that contradicts it is an error
- The installed package passes its settings through the targets: link `areg::areg`, nothing else is set in the project

### New features
- `logcollector` (console or system service) and `logobserver`, logs saved in SQLite
- [Lusan](https://github.com/aregtech/areg-sdk-tools): GUI to design service interfaces and view logs live or offline
- CMake install and `find_package(areg)`, optional system SQLite3 and GTest
- Toolchain files for GCC and Clang (Linux x86, x64, ARM, ARM64), Apple Clang and MSVC/Clang-CL; Windows ARM64 builds
- macOS and MinGW builds
- Build without exceptions (`AREG_NO_EXCEPTIONS`)
- Faster message dispatching; benchmark examples 23, 30, 31, 35 with published results
- Support for AI coding agents: `AGENTS.md`, `docs/agent/`, project setup scripts

### Bug fixes
- `mtrouter`: a slow or broken client corrupted other connections (#821); memory not released after load (#738)
- `logcollector`: one slow observer stalled all observers (#827)
- Watchdog did not recover a stuck thread (#824)
- Event queue spun instead of sleeping (#807)
- Lost connection was not restored
- CMake: `-A Win32` built with 64-bit settings; the x86 GCC toolchain file built 64-bit code; aarch64 detected as 32-bit without CMake; the native toolchain files dropped SSE4.2; the installed package config did not pass the C++ standard, named the configure-time location in the service files, and leaked compile settings into the project
- Code generator sent a trigger to the wrong submachine (#818)

### Documentation
- Wiki moved to `docs/wiki`: build, integration, logging, Lusan, benchmarks, embedded readiness

### Removed
- Makefile build

---

## Version 1.5.0

Release date: 15.06.2023

### New Features
- Build with CMake
- Compilation with CYGWIN
- Compilation with VSCode
- Service Watchdog
- Areg extended objects (Console)
- GTest integration for unit tests
- More examples

### Bugs fixes
- Application crash on exit (#96)
- Unexpected update notifications (#107)


### Documentation
- Wiki pages:
   * Clone source codes
   * Software build
   * Preprocessor define symbols
   * Compile with WSL
   * Areg Logging System
   * Areg Multitarget Router
   * Persistence Syntax

### Deprecated
- Eclipse build support

---

## Version 1.0.0

Release date: 11.11.2021

### New Features
- Areg interface-centric framework
- Build with MSVC
- Build with Makefile
- Build with Eclipse

---

