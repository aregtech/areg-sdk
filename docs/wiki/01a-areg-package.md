# Installing Areg SDK as a Package

This guide installs Areg SDK once on a machine, so that other CMake projects find it with
`find_package(areg)`.

> [!NOTE]
> **No vcpkg package yet.** A vcpkg port is in preparation and not published; `vcpkg install areg`
> does not work today. Until it is available, install Areg from source as shown below, or let
> each project fetch it with [CMake FetchContent](./02b-cmake-integrate.md#method-2-fetchcontent).

---

## Table of Contents

1. [Prerequisites](#prerequisites)
2. [Build and Install](#build-and-install)
3. [Use the Installed Package](#use-the-installed-package)
4. [Troubleshooting](#troubleshooting)
5. [See Also](#see-also)

---

## Prerequisites

- **CMake 3.20+**
- **C++17 compiler:** GCC, Clang/LLVM or MSVC
- **Java 17+:** runs the bundled code generator at build time

**Supported platforms:** Linux, macOS and Windows. **Architectures:** x86, x86_64, ARM, AArch64.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Build and Install

**Linux and macOS:**

```bash
git clone https://github.com/aregtech/areg-sdk.git
cd areg-sdk
cmake -B ./build -DAREG_EXAMPLES=OFF -DAREG_TESTS=OFF
cmake --build ./build -j
sudo cmake --install ./build
```

**Windows (MSVC),** in a terminal started as Administrator. A Debug and a Release application
need Debug and Release libraries, so both are built and installed:

```powershell
git clone https://github.com/aregtech/areg-sdk.git
cd areg-sdk
cmake -B ./build -DAREG_EXAMPLES=OFF -DAREG_TESTS=OFF
cmake --build ./build --config Release -j
cmake --build ./build --config Debug -j
cmake --install ./build --config Release
cmake --install ./build --config Debug
```

- 📦 The Debug libraries end in `d` (`aregd.dll`, `aregd.lib`) and sit beside the Release ones.
  `find_package(areg)` links the matching set: Debug for a Debug build, Release for any other.
- 🛠️ `mtrouter`, `logcollector` and `logobserver` are installed from the Release build.
- ⚠️ With only one configuration installed, a build of the other one fails to link, naming
  `areg-debug-libraries-not-installed.lib` or `areg-release-libraries-not-installed.lib`.
  Install the missing configuration.

To install into another directory, add `--prefix <dir>` to every `cmake --install` command.

Build options, default locations and cross-compilation:
[Building Areg SDK with CMake](./01b-cmake-build.md#step-6-install-optional).

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Use the Installed Package

```cmake
cmake_minimum_required(VERSION 3.20)
project(myapp)

find_package(areg CONFIG REQUIRED)

add_executable(myapp main.cpp)
target_link_libraries(myapp PRIVATE areg::areg)
```

If Areg is installed under a custom prefix, pass it when configuring:

```bash
cmake -B ./build -DCMAKE_PREFIX_PATH=/opt/areg
```

On Windows, add `<prefix>\bin` to `PATH`, so that the application finds `areg.dll` or `aregd.dll`.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Troubleshooting

### CMake Cannot Find the areg Package

`find_package(areg CONFIG REQUIRED)` fails when the install prefix is not on CMake's search
path. Pass `-DCMAKE_PREFIX_PATH=<prefix>` with the directory given to `--prefix`.

### Link Error Naming `areg-debug-libraries-not-installed.lib`

On Windows, the installed package has no Debug libraries, and the application is built in
Debug. Build and install the Debug configuration of Areg, as shown in
[Build and Install](#build-and-install). `areg-release-libraries-not-installed.lib` is the
same for a Release, RelWithDebInfo or MinSizeRel build.

### Java Not Found During the Build

The code generator needs Java 17 or newer. Install it, check `java -version`, and configure
the build again.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## See Also

- [Quick Project Setup](./02a-quick-project-setup.md): a new project in one command
- [CMake Integration](./02b-cmake-integrate.md): FetchContent and Git submodule
- [MSVC Integration](./02c-msvc-integrate.md): Visual Studio projects
- [CMake Configuration Guide](./02d-cmake-config.md)

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

Copyright © 2026, Aregtech (Artak Avetyan), www.areg.tech, email: info[at]areg.tech
