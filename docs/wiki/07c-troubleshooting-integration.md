# Integration Troubleshooting

This guide provides solutions for common issues encountered when integrating the Areg SDK into projects, ensuring a smooth and successful build process.

---

## Table of Contents

1. [Issue 1: Values of `AREG_XXX` Variables are Ignored](#issue-1-values-of-areg_xxx-variables-are-ignored)
2. [Issue 2: Error Message `Relocations in generic ELF (EM: 62)`](#issue-2-error-message-relocations-in-generic-elf-em-62)
3. [Issue 3: Error Message `File wrong format`](#issue-3-error-message-file-wrong-format)
4. [Summary](#summary)

---

## Issue 1: Values of `AREG_XXX` Variables are Ignored

### Problem Description

An `AREG_*` option, such as `AREG_LIB_TYPE` or `AREG_LOGGING`, has no effect on the build.

**Root Cause**: the option was set after Areg SDK was added to the project, or a value cached
by an earlier configure is used.

### Solution 1: Set the Option Before Areg SDK Is Added

```cmake
cmake_minimum_required(VERSION 3.25)
project(MyProject LANGUAGES C CXX)

set(AREG_LIB_TYPE static)       # before FetchContent_MakeAvailable or add_subdirectory
set(AREG_LOGGING OFF)

include(FetchContent)
FetchContent_Declare(areg
    GIT_REPOSITORY https://github.com/aregtech/areg-sdk.git
    GIT_TAG "master")
FetchContent_MakeAvailable(areg)
```

### Solution 2: Pass the Option on the Command Line

```bash
cmake -B ./build -DAREG_LIB_TYPE=static -DAREG_LOGGING=OFF
```

A value on the command line also replaces a cached one. To start from a clean cache, configure
into a new build directory or run `cmake --fresh -B ./build`.

> [!NOTE]
> The compiler, the processor, the C++ standard and the output folders are not `AREG_*` options.
> Choose them the standard CMake way (`CMAKE_CXX_COMPILER`, a toolchain file, `-A`,
> `CMAKE_CXX_STANDARD`, `CMAKE_RUNTIME_OUTPUT_DIRECTORY`); Areg follows the project's values.
> Set both `CMAKE_C_COMPILER` and `CMAKE_CXX_COMPILER`: Areg compiles C sources too (SQLite3).

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Issue 2: Error Message `Relocations in generic ELF (EM: 62)`

### Problem Description

When cross-compiling, you might encounter the error:

```
error: Relocations in generic ELF (EM: 62)
```

**Example Context:**
```
/usr/bin/ld: build/sqlite3.o: error: Relocations in generic ELF (EM: 62)
/usr/bin/ld: build/sqlite3.o: error adding symbols: file format not recognized
```

### Root Cause

This issue typically arises when source files are compiled using **mismatched compilers** or for **different target platforms**. Common scenarios:

- The `sqlite3` library is compiled with `gcc` (native x86_64)
- The rest of the project is compiled with `arm-linux-gnueabihf-g++` (ARM target)
- Linker attempts to link x86_64 object files with ARM binaries

### Diagnosing the Issue

Every configure prints the Areg status report. Its `CXX Compiler`, `C Compiler` and
`Build Environment` lines show the compilers, their versions and the target processor:

```
-- Areg: >>> Build Environment ..: System 'Linux', 32-bit 'arm' processor
-- Areg: >>> CXX Compiler .......: GNU 13.2.0, C++17, '/usr/bin/arm-linux-gnueabihf-g++'
-- Areg: >>> C Compiler .........: GNU 13.2.0, '/usr/bin/arm-linux-gnueabihf-gcc'
```

Both compilers must target the same processor.

### Solution 1: Clear the CMake Cache

Residual settings in the CMake cache can cause this issue, especially when switching from a native build to cross-compiling.

**Steps:**

1. **Clear the Cache**:
   ```bash
   rm -rf ./build/CMakeCache.txt ./build/CMakeFiles
   ```

2. **Clean Build Directory** (alternative):
   ```bash
   rm -rf build/
   mkdir build
   ```

3. **Reconfigure and Build**:
   ```bash
   cmake -B build \
     -DCMAKE_CXX_COMPILER=arm-linux-gnueabihf-g++ \
     -DCMAKE_C_COMPILER=arm-linux-gnueabihf-gcc
   
   cmake --build build -j
   ```

### Solution 2: Explicitly Specify C and C++ Compilers

Ensure both the C and C++ compilers are explicitly specified for the target platform. Pass these compilers directly via the command line:

```bash
cmake -B ./build/gnu-arm32 \
  -DCMAKE_CXX_COMPILER=arm-linux-gnueabihf-g++ \
  -DCMAKE_C_COMPILER=arm-linux-gnueabihf-gcc \
  -DCMAKE_BUILD_TYPE=Release

cmake --build ./build/gnu-arm32 -j
```

This ensures consistency across all source files, preventing mismatched binaries.

**Verify Compiler Usage:**

```bash
# Check which compilers are being used
cmake -B build -DCMAKE_VERBOSE_MAKEFILE=ON
```

### Solution 3: Use Prebuilt Toolchain-Compatible Libraries

If rebuilding third-party dependencies like `sqlite3` is not feasible, use prebuilt versions compatible with your target platform and toolchain.

**Using vcpkg:**

1. **Install vcpkg** (if not already installed):
   ```bash
   git clone https://github.com/Microsoft/vcpkg.git
   cd vcpkg
   ./bootstrap-vcpkg.sh
   ```

2. **Install SQLite3 for target platform**:
   ```bash
   ./vcpkg install sqlite3:arm-linux
   ```

3. **Configure project to use prebuilt packages**:
   ```bash
   cmake -B ./build \
     -DAREG_SYSTEM_SQLITE:BOOL=ON \
     -DCMAKE_TOOLCHAIN_FILE=/path/to/vcpkg/scripts/buildsystems/vcpkg.cmake \
     -DVCPKG_TARGET_TRIPLET=arm-linux \
     -DCMAKE_CXX_COMPILER=arm-linux-gnueabihf-g++
   
   cmake --build ./build -j
   ```

**Using Conan:**

```bash
conan install . --build=missing --settings arch=armv7 --settings os=Linux
cmake -B build -DAREG_SYSTEM_SQLITE:BOOL=ON
cmake --build build -j
```

### Solution 4: Cross-Compilation Toolchain File

Define a cross-compilation environment using a dedicated CMake toolchain file. This provides a consistent environment and minimizes errors.

**Example Toolchain File (`toolchain-arm.cmake`):**

```cmake
# Specify target system
set(CMAKE_SYSTEM_NAME Linux)
set(CMAKE_SYSTEM_PROCESSOR arm)

# Specify compilers
set(CMAKE_C_COMPILER arm-linux-gnueabihf-gcc)
set(CMAKE_C_COMPILER_TARGET arm-linux-gnueabihf)
set(CMAKE_CXX_COMPILER arm-linux-gnueabihf-g++)
set(CMAKE_CXX_COMPILER_TARGET arm-linux-gnueabihf)

# Specify sysroot (adjust path to your environment)
set(CMAKE_FIND_ROOT_PATH /usr/arm-linux-gnueabihf)

# Search paths configuration
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)

# Specify library architecture
set(CMAKE_LIBRARY_ARCHITECTURE arm-linux-gnueabihf)
```

**Using the Toolchain File:**

```bash
cmake -B ./build/gnu-arm32 \
  -DCMAKE_TOOLCHAIN_FILE=toolchain-arm.cmake

cmake --build ./build/gnu-arm32 -j
```

> [!TIP]
> **Example Toolchain Files Available**:
> - Working examples: [`toolchains`](../../conf/toolchains/) directory
> - More examples: [`areg-sdk-demo`](https://github.com/aregtech/areg-sdk-demo) repository

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Issue 3: Error Message `File wrong format`

### Problem Description

This error occurs when `find_package()` or `find_library()` successfully locates a library, but the library is incompatible with the target platform.

**Example Error:**
```
error: /usr/lib/x86_64-linux-gnu/libsqlite3.so: file format not recognized; treating as linker script
```

**Common Scenario**: Build target is set for the `i386` processor architecture, but the located library is built for `x86_64`.

### Root Cause

CMake's library search mechanisms (`find_package()`, `find_library()`) can locate libraries that are incompatible with the target architecture when:

- System has multiple library versions for different architectures
- `CMAKE_LIBRARY_ARCHITECTURE` is not set correctly
- Library search paths include incompatible architectures
- Cross-compilation environment is not properly configured

### Solution 1: Set the Correct Compiler Target

Ensure that the `CMAKE_CXX_COMPILER_TARGET` and `CMAKE_C_COMPILER_TARGET` variables match the desired processor architecture:

```bash
cmake -B build \
  -DCMAKE_CXX_COMPILER_TARGET=i386-linux-gnu \
  -DCMAKE_C_COMPILER_TARGET=i386-linux-gnu \
  <source-dir>
```

**Common Target Triplets:**
- `i386-linux-gnu` - 32-bit x86
- `x86_64-linux-gnu` - 64-bit x86
- `arm-linux-gnueabihf` - ARM 32-bit hard-float
- `aarch64-linux-gnu` - ARM 64-bit

### Solution 2: Control Library Search Order

Restrict the library search scope using the `NO_DEFAULT_PATH` option in `find_package()` or `find_library()` to ensure only compatible libraries are located:

**Example: Restrict to Specific Path**

```cmake
# Search only in the specified path
find_library(MyLib mylib 
    PATHS /usr/lib/i386-linux-gnu
    NO_DEFAULT_PATH
)
```

**Example: Multiple Paths with Priority**

```cmake
# Search in order of preference
find_library(SQLITE3_LIB sqlite3
    PATHS
        /usr/local/lib/i386-linux-gnu  # Custom build (priority)
        /usr/lib/i386-linux-gnu        # System library (fallback)
    NO_DEFAULT_PATH
)
```

### Solution 3: Verify the Library Path

Ensure that the correct version of the library is being linked by explicitly specifying the library path using the `CMAKE_PREFIX_PATH` variable:

**Set Prefix Path:**

```bash
cmake -B build \
  -DCMAKE_PREFIX_PATH=/usr/lib/i386-linux-gnu \
  <source-dir>
```

**Multiple Prefix Paths:**

```bash
cmake -B build \
  -DCMAKE_PREFIX_PATH="/opt/mylibs;/usr/local/lib/i386-linux-gnu" \
  <source-dir>
```

**Verify Library Architecture:**

Use `file` command to check library architecture:

```bash
file /usr/lib/i386-linux-gnu/libsqlite3.so
# Expected: ELF 32-bit LSB shared object, Intel 80386

file /usr/lib/x86_64-linux-gnu/libsqlite3.so
# Expected: ELF 64-bit LSB shared object, x86-64
```

### Solution 4: Use Toolchain Files

When cross-compiling, leverage toolchain files to enforce the correct target architecture. These files help define essential compiler and architecture settings.

**Example Toolchain File with Library Paths (`toolchain-i386.cmake`):**

```cmake
set(CMAKE_SYSTEM_NAME Linux)
set(CMAKE_SYSTEM_PROCESSOR i386)

# Compilers
set(CMAKE_C_COMPILER gcc)
set(CMAKE_C_COMPILER_TARGET i386-linux-gnu)
set(CMAKE_CXX_COMPILER g++)
set(CMAKE_CXX_COMPILER_TARGET i386-linux-gnu)

# Library architecture
set(CMAKE_LIBRARY_ARCHITECTURE i386-linux-gnu)

# Sysroot and library paths
set(CMAKE_FIND_ROOT_PATH /usr/lib/i386-linux-gnu)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
```

**Using the Toolchain:**

```bash
cmake -B build \
  -DCMAKE_TOOLCHAIN_FILE=toolchain-i386.cmake
```

> [!TIP]
> **Reference Examples**:
> - Example toolchain files: [`toolchains`](../../conf/toolchains/) directory
> - Complete examples: [`areg-sdk-demo`](https://github.com/aregtech/areg-sdk-demo) repository

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Summary

This guide covered three main categories of integration issues when working with Areg SDK:

1. **Variable Configuration**: `AREG_*` options set too late
2. **Compiler Mismatch**: Cross-compilation with inconsistent compilers causing linking errors
3. **Architecture Incompatibility**: Libraries for wrong target architecture being linked

### Key Takeaways

- ✅ Set `AREG_*` options before Areg SDK is added
- ✅ Always set both C and C++ compilers explicitly for cross-compilation
- ✅ Use toolchain files for consistent cross-compilation environments
- ✅ Verify library architecture compatibility before linking
- ✅ Clear CMake cache when switching between build configurations

### Best Practices

**Integration:**
- Set `AREG_*` options before `FetchContent_MakeAvailable(areg)` or on the command line
- Choose the compiler, the processor and the C++ standard with the standard CMake variables

**Cross-Compilation:**
- Create and use toolchain files for each target platform
- Set both `CMAKE_C_COMPILER` and `CMAKE_CXX_COMPILER`
- Verify the compiler in the Areg status report printed by every configure
- Clear CMake cache when changing target platforms

**Dependency Management:**
- Use package managers (vcpkg, Conan) for target-compatible libraries
- Verify library architecture with the `file` command
- Control library search paths with `CMAKE_PREFIX_PATH`
- Use `NO_DEFAULT_PATH` to restrict library search scope

### Troubleshooting Checklist

**Before Building:**
1. ☑ Verify `AREG_*` options are set before Areg SDK is added
2. ☑ Check `CMAKE_CXX_COMPILER` and `CMAKE_C_COMPILER` are set correctly
3. ☑ Confirm `CMAKE_BUILD_TYPE` matches intended build configuration
4. ☑ Verify toolchain file (if cross-compiling) has correct settings

**When Errors Occur:**
1. ☑ Clear CMake cache: `cmake --fresh -B build`
2. ☑ Read the Areg status report of the configure
3. ☑ Check library architecture with `file` command
4. ☑ Verify compiler is being used correctly (`CMAKE_VERBOSE_MAKEFILE=ON`)

### Additional Resources

For more information on Areg SDK integration and CMake configuration:
- [Areg SDK CMake Functions](./02e-cmake-functions.md)
- [CMake Toolchains Documentation](https://cmake.org/cmake/help/latest/manual/cmake-toolchains.7.html)
- [Areg SDK Demo Repository](https://github.com/aregtech/areg-sdk-demo)

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

Copyright © 2026-2027, Aregtech (Artak Avetyan), www.areg.tech, email: info[at]areg.tech
