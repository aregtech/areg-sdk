# Areg SDK CMake Functions Reference

This document provides a comprehensive reference for the CMake functions defined in [functions.cmake](../../conf/cmake/functions.cmake) for projects built with Areg Framework.

> [!IMPORTANT]
> Include [areg.cmake](../../areg.cmake) (not functions.cmake directly) in your `CMakeLists.txt` after setting `AREG_SDK_ROOT` to the Areg SDK installation directory. See [CMake Integration Guide](./02b-cmake-integrate.md) for details.

---

## Table of Contents

1. [Quick Reference](#quick-reference)
2. [Public Functions](#public-functions)
3. [Helper Functions](#helper-functions)
4. [Deprecated Names](#deprecated-names)

---

## Quick Reference

### Public and Helper Functions

Every command is a CMake `function`: it changes only the variables it is given as outputs.

**Public functions** (`addExecutable`, `addServiceInterface`, ...):
- Creating executables and libraries
- Setting compilation options
- Code generation from `.siml`, `.fsml` and `.dtml` documents
- High-level project setup

**Helper functions** (`areg*`):
- Compiler and architecture detection
- Path normalization
- Package discovery
- Source file management

### Most Commonly Used Functions

| Function | Purpose | Typical Use Case |
|----------|---------|------------------|
| [addExecutable](#addexecutable) | Create executable | Building applications |
| [addStaticLib](#addstaticlib) | Create static library | Reusable code modules |
| [addSharedLib](#addsharedlib) | Create shared library | Dynamic libraries |
| [addServiceInterface](#addserviceinterface) | Generate service code | ORPC service implementation |
| [printAregConfigStatus](#printaregconfigstatus) | Print build config | Debugging build issues |

### All Helper Functions Quick Reference

| Function | One-Line Purpose |
|----------|------------------|
| [aregCheckCxxStandard](#aregcheckcxxstandard) | Validate C++ standard compatibility |
| [aregNormalizePath](#aregnormalizepath) | Convert Windows paths to Cygwin format |
| [aregGetProcessor](#areggetprocessor) | Detect processor architecture |
| [aregCheckModuleArchitecture](#aregcheckmodulearchitecture) | Validate binary architecture compatibility |
| [aregFindGTestPackage](#aregfindgtestpackage) | Locate Google Test package |
| [aregFindSQLitePackage](#aregfindsqlitepackage) | Locate SQLite3 package |
| [aregCreateOption](#aregcreateoption) | Create CMake boolean option |
| [aregAddSource](#aregaddsource) | Add source files to list |
| [aregParseArguments](#aregparsearguments) | Parse sources/libraries/resources |
| [aregGuessProcessorArchitecture](#aregguessprocessorarchitecture) | Detect architecture from compiler |
| [aregSystemBitness](#aregsystembitness) | Get system bitness (32/64) |
| [aregDefaultTarget](#aregdefaulttarget) | Configure compiler target |
| [aregSetupCompilersData](#aregsetupcompilersdata) | Identify compiler family |
| [aregSetupCompilersDataByFamily](#aregsetupcompilersdatabyfamily) | Configure compiler by family |

### All Public Functions Quick Reference

| Function | One-Line Purpose |
|----------|------------------|
| [setAppOptions](#setappoptions) | Configure application compilation |
| [addExecutableEx](#addexecutableex) | Create executable with options |
| [addExecutable](#addexecutable) | Create executable from sources, libraries, resources |
| [setStaticLibOptions](#setstaticliboptions) | Configure static library |
| [addStaticLibEx](#addstaticlibex) | Create static library with options |
| [addStaticLib](#addstaticlib) | Create static library from sources, libraries, resources |
| [addStaticLibEx_C](#addstaticlibex_c) | Create C static library with options |
| [addStaticLib_C](#addstaticlib_c) | Create simple C static library |
| [setSharedLibOptions](#setsharedliboptions) | Configure shared library |
| [addSharedLibEx](#addsharedlibex) | Create shared library with options |
| [addSharedLib](#addsharedlib) | Create shared library from sources, libraries, resources |
| [addServiceInterfaceEx](#addserviceinterfaceex) | Generate service interface (extended) |
| [addServiceInterface](#addserviceinterface) | Generate service interface (simple) |
| [addStateMachineEx](#addstatemachineex) | Generate state machine (extended) |
| [addStateMachine](#addstatemachine) | Generate state machine (simple) |
| [addDataTypeEx](#adddatatypeex) | Generate data types (extended) |
| [addDataType](#adddatatype) | Generate data types (simple) |
| [printAregConfigStatus](#printaregconfigstatus) | Print configuration status |

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Public Functions

### setAppOptions

**Syntax:** `setAppOptions(target_name library_list)`

**Purpose:** Configures compiler and linker settings for application target, automatically linking Areg Framework library.

**Parameters:**
- `target_name` [in] - Target application
- `library_list` [in] - Additional libraries to link

**Usage:**
```cmake
setAppOptions(myapp "pthread;dl")
```

<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### addExecutableEx

**Syntax:** `addExecutableEx(target_name target_namespace source_list library_list)`

**Purpose:** Creates executable target with specified source files and libraries.

**Parameters:**
- `target_name` [in] - Name of executable
- `target_namespace` [in] - Namespace for aliasing (can be empty)
- `source_list` [in] - List of source files
- `library_list` [in] - Libraries to link

**Usage:**
```cmake
addExecutableEx(myapp "myproject" "${SOURCES}" "areg::areg;pthread")
```

<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### addExecutable

**Syntax:** `addExecutable(target_name <sources, targets, resources...>)`

**Purpose:** Creates an executable. The arguments after the name are sorted by [aregParseArguments](#aregparsearguments) into source files, libraries to link and resource files, in any order. A plain source list, like `"${SOURCES}"`, is valid too. The Areg libraries are linked automatically.

**Parameters:**
- `target_name` [in] - Name of executable
- `${ARGN}` [in] - Source files, library targets and resource files

**Usage:**
```cmake
addServiceInterface(my_generated src/services/HelloService.siml)
addExecutable(myapp my_generated src/main.cpp src/util.cpp)

# a plain source list
set(SOURCES main.cpp util.cpp)
addExecutable(myapp2 "${SOURCES}")
```
<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### setStaticLibOptions

**Syntax:** `setStaticLibOptions(target_name library_list)`

**Purpose:** Configures compiler and linker settings for static library, automatically linking Areg Framework.

**Parameters:**
- `target_name` [in] - Name of static library
- `library_list` [in] - List of libraries to link

**Usage:**
```cmake
setStaticLibOptions(mylib "pthread")
```

<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### addStaticLibEx

**Syntax:** `addStaticLibEx(target_name target_namespace source_list library_list)`

**Purpose:** Creates static library with specified source files and options.

**Parameters:**
- `target_name` [in] - Name of static library
- `target_namespace` [in] - Namespace for aliasing (can be empty)
- `source_list` [in] - List of source files
- `library_list` [in] - Libraries to link

**Usage:**
```cmake
addStaticLibEx(mylib "myproject" "${SOURCES}" "areg::areg")
```

<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### addStaticLib

**Syntax:** `addStaticLib(target_name <sources, targets, resources...>)`

**Purpose:** Creates a static library. The arguments after the name are sorted by [aregParseArguments](#aregparsearguments) into source files, libraries to link and resource files, in any order. A plain source list, like `"${SOURCES}"`, is valid too. The Areg libraries are linked automatically.

**Parameters:**
- `target_name` [in] - Name of static library
- `${ARGN}` [in] - Source files, library targets and resource files

**Usage:**
```cmake
addStaticLib(mylib my_generated service.cpp handler.cpp)
```
<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### addStaticLibEx_C

**Syntax:** `addStaticLibEx_C(target_name target_namespace source_list library_list)`

**Purpose:** Creates static library compiled with C compiler.

**Parameters:**
- `target_name` [in] - Name of static library
- `target_namespace` [in] - Namespace for aliasing (can be empty)
- `source_list` [in] - List of C source files
- `library_list` [in] - Libraries to link

**Usage:**
```cmake
addStaticLibEx_C(mylib "myproject" "${C_SOURCES}" "m")
```

<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### addStaticLib_C

**Syntax:** `addStaticLib_C(target_name source_list)`

**Purpose:** Wrapper for `addStaticLibEx_C` with no aliasing and automatic Areg Framework linking.

**Parameters:**
- `target_name` [in] - Name of static library
- `source_list` [in] - List of C source files

**Usage:**
```cmake
set(C_SOURCES utils.c helpers.c)
addStaticLib_C(mylib "${C_SOURCES}")
```

<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### setSharedLibOptions

**Syntax:** `setSharedLibOptions(target_name library_list)`

**Purpose:** Configures settings for shared library, automatically linking Areg Framework.

**Parameters:**
- `target_name` [in] - Name of shared library
- `library_list` [in] - List of libraries to link

**Usage:**
```cmake
setSharedLibOptions(mysharedlib "pthread;dl")
```

<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### addSharedLibEx

**Syntax:** `addSharedLibEx(target_name target_namespace source_list library_list)`

**Purpose:** Creates shared library with specified source files and options.

**Parameters:**
- `target_name` [in] - Name of shared library
- `target_namespace` [in] - Namespace for aliasing (can be empty)
- `source_list` [in] - List of source files
- `library_list` [in] - Libraries to link

**Usage:**
```cmake
addSharedLibEx(mysharedlib "myproject" "${SOURCES}" "areg::areg;pthread")
```

<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### addSharedLib

**Syntax:** `addSharedLib(target_name <sources, targets, resources...>)`

**Purpose:** Creates a shared library. The arguments after the name are sorted by [aregParseArguments](#aregparsearguments) into source files, libraries to link and resource files, in any order. A plain source list, like `"${SOURCES}"`, is valid too. The Areg libraries are linked automatically.

**Parameters:**
- `target_name` [in] - Name of shared library
- `${ARGN}` [in] - Source files, library targets and resource files

**Usage:**
```cmake
addSharedLib(mysharedlib my_generated service.cpp handler.cpp)
```
<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### addServiceInterfaceEx

**Syntax:** `addServiceInterfaceEx(lib_name source_root siml_path [lib_type] [export_keyword])`

**Purpose:** Generates code for a Service Interface document (`.siml`) into a library, static by default.

**Parameters:**
- `lib_name` [in] - Name of static library
- `source_root` [in] - Root directory containing source files
- `siml_path` [in] - Path to `.siml` file relative to `${source_root}`
- `lib_type` [in, optional] - `static` (default) or `shared`
- `export_keyword` [in, optional] - Symbol export keyword, empty by default

> [!NOTE]
> Assumes code generator is at `${AREG_SDK_TOOLS}/codegen.jar`.

> [!NOTE]
> **When the code is generated.** The generator runs while CMake configures the project, and it rewrites only the files whose content changed. A change to a document, to `codegen.jar` or to a schema file makes the next build configure again, so editing a `.siml` and running `cmake --build` is enough. The build itself starts the generator only when a generated file is missing, for example after `generate/` was deleted. A build with nothing changed does not start it.

> [!IMPORTANT]
> The generated files of a document are placed under `${AREG_GENERATE_DIR}` in the folder the document's own path names, so this function no longer takes a generate path. A call that still passes one stops the configuration with an error.

**Usage:**
```cmake
addServiceInterfaceEx(fun_library 
                     "/home/dev/project/fun/src" 
                     "fun/service/interfaces/FunService.siml")
```

<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### addServiceInterface

**Syntax:** `addServiceInterface(lib_name siml_path)`

**Purpose:** Simplified wrapper for `addServiceInterfaceEx`, uses `PROJECT_SOURCE_DIR` as source root.

**Parameters:**
- `lib_name` [in] - Name of static library
- `siml_path` [in] - Path to `.siml` file relative to `${PROJECT_SOURCE_DIR}`

**Usage:**
```cmake
addServiceInterface(fun_library "fun/service/interface/FunService.siml")
```

<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### addStateMachineEx

**Syntax:** `addStateMachineEx(lib_name source_root fsml_path [lib_type] [export_keyword])`

**Purpose:** The `.fsml` counterpart of `addServiceInterfaceEx`. Generates code for a State Machine document within a library. Same jar, same generated tree, same rules; only the document type differs.

**Parameters:**
- `lib_name` [in] - Name of static library
- `source_root` [in] - Root directory containing source files
- `fsml_path` [in] - Path to `.fsml` file relative to `${source_root}`
- `lib_type` [in, optional] - `static` (default) or `shared`
- `export_keyword` [in, optional] - Symbol export keyword, empty by default

**Usage:**
```cmake
addStateMachineEx(fun_library 
                 "/home/dev/project/fun/src" 
                 "fun/fsm/TrafficLight.fsml")
```

<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### addStateMachine

**Syntax:** `addStateMachine(lib_name fsml_path)`

**Purpose:** Simplified wrapper for `addStateMachineEx`, uses `PROJECT_SOURCE_DIR` as source root.

**Parameters:**
- `lib_name` [in] - Name of static library
- `fsml_path` [in] - Path to `.fsml` file relative to `${PROJECT_SOURCE_DIR}`

**Usage:**
```cmake
addStateMachine(fun_library "fun/fsm/TrafficLight.fsml")
```

<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### addDataTypeEx

**Syntax:** `addDataTypeEx(lib_name source_root dtml_path [lib_type] [export_keyword])`

**Purpose:** The `.dtml` counterpart of `addServiceInterfaceEx`. Generates the types declared in a Data Type document into a library.

**Parameters:**
- `lib_name` [in] - Name of static library
- `source_root` [in] - Root directory containing source files
- `dtml_path` [in] - Path to `.dtml` file relative to `${source_root}`
- `lib_type` [in, optional] - `static` (default) or `shared`
- `export_keyword` [in, optional] - Symbol export keyword, empty by default

> [!IMPORTANT]
> A `.dtml` that is **included** by a `.siml` or a `.fsml` must not be listed separately: the code generator produces it together with the document that includes it, into the folder the `.dtml`'s own path names. Call this only for a data type document that nothing includes, or to place one in the build ahead of the documents that use it.

**Usage:**
```cmake
addDataTypeEx(fun_library 
             "/home/dev/project/fun/src" 
             "fun/common/SharedTypes.dtml")
```

<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### addDataType

**Syntax:** `addDataType(lib_name dtml_path)`

**Purpose:** Simplified wrapper for `addDataTypeEx`, uses `PROJECT_SOURCE_DIR` as source root.

**Parameters:**
- `lib_name` [in] - Name of static library
- `dtml_path` [in] - Path to `.dtml` file relative to `${PROJECT_SOURCE_DIR}`

**Usage:**
```cmake
addDataType(fun_library "fun/common/SharedTypes.dtml")
```

<div align="right"><kbd><a href="#public-functions">↑ Back to functions ↑</a></kbd></div>

---

### printAregConfigStatus

**Syntax:** `printAregConfigStatus(var_make_print var_prefix var_header var_footer)`

**Purpose:** Prints detailed status of Areg's CMake configuration.

**Parameters:**
- `var_make_print` [in] - Boolean flag to print (FALSE skips printing)
- `var_prefix` [in] - Prefix for each line
- `var_header` [in] - Custom header message
- `var_footer` [in] - Custom footer message

**Usage:**
```cmake
printAregConfigStatus(TRUE 
                     "Areg"
                     "--- Areg Configuration Begin ---"
                     "--- Areg Configuration End ---")
```

**Example output:**
```
--- Areg Configuration Begin ---
Areg: >>> CMAKE_SOURCE_DIR    = '/home/user/project', build type 'Debug'
Areg: >>> Build Environment ..: System 'Linux', 64-bit 'x86_64' platform
Areg: >>> Used CXX-Compiler ..: '/usr/bin/clang++'
Areg: >>> Areg SDK Root ......: '/opt/areg-sdk'
Areg: >>> Binary Output Dir ..: '/home/user/project/build/bin'
Areg: >>> Build Modules ......: areg = 'shared', areglogger = 'shared'
--- Areg Configuration End ---
```

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

## Helper Functions

The functions below are the building blocks of Areg's own build scripts. A project may call them,
but most projects need only the [public functions](#public-functions). Each one returns its
results through the variables it is given and leaves no other variable behind.

### aregCheckCxxStandard

**Syntax:** `aregCheckCxxStandard()`

**Purpose:** Validates and sets C++ standard compatibility.

**Details:** Sets `CMAKE_CXX_STANDARD` in the calling scope to `AREG_CXX_STANDARD` when it is not set, and warns when it is lower. Variable `AREG_CXX_STANDARD` must be defined before calling this function.

**Usage:**
```cmake
aregCheckCxxStandard()
```

<div align="right"><kbd><a href="#helper-functions">↑ Back to helpers ↑</a></kbd></div>

---

### aregNormalizePath

**Syntax:** `aregNormalizePath(normal_path os_path)`

**Purpose:** Normalizes Windows paths to Cygwin format if applicable.

**Parameters:**
- `normal_path` [out] - Variable to hold normalized path
- `os_path` [in] - Windows-specific path to normalize

> [!NOTE]
> This function does not address OS-specific path separator issues.

**Usage:**
```cmake
aregNormalizePath(_norm_path "c:/path/to/my/directory")
```

<div align="right"><kbd><a href="#helper-functions">↑ Back to helpers ↑</a></kbd></div>

---

### aregGetProcessor

**Syntax:** `aregGetProcessor(processor_name var_processor var_bitness var_found)`

**Purpose:** Detects and validates processor architecture from input name.

**Parameters:**
- `processor_name` [in] - Input processor architecture name
- `var_processor` [out] - Canonical processor architecture name
- `var_bitness` [out] - Processor bitness (32 or 64)
- `var_found` [out] - Boolean indicating if processor is supported

**Usage:**
```cmake
aregGetProcessor("arm64" AREG_ARCH AREG_BITNESS _entry_found)
if(_entry_found)
    message(STATUS "Processor: ${AREG_ARCH}, Bitness: ${AREG_BITNESS}")
endif()
```

<div align="right"><kbd><a href="#helper-functions">↑ Back to helpers ↑</a></kbd></div>

---

### aregCheckModuleArchitecture

**Syntax:** `aregCheckModuleArchitecture(path_module target_name target_proc var_compatible)`

**Purpose:** Validates whether a binary module matches specified processor architecture.

**Parameters:**
- `path_module` [in] - Full path to binary (executable, shared, or static library)
- `target_name` [in] - Target name (typically same as AREG_TARGET)
- `target_proc` [in] - Target processor architecture
- `var_compatible` [out] - TRUE if binary is compatible, FALSE otherwise

**Usage:**
```cmake
find_library(_library NAMES sqlite3)
if(_library)
    aregCheckModuleArchitecture("${_library}"
                                "${AREG_TARGET}"
                                "${AREG_ARCH}"
                                _is_compatible)
    if(_is_compatible)
        message(STATUS "sqlite3 library is compatible")
    endif()
endif()
```

<div align="right"><kbd><a href="#helper-functions">↑ Back to helpers ↑</a></kbd></div>

---

### aregFindGTestPackage

**Syntax:** `aregFindGTestPackage(var_include var_library var_found)`

**Purpose:** Locates Google Test package, headers, and libraries.

**Parameters:**
- `var_include` [out] - Path to GTest header directory
- `var_library` [out] - Full path to GTest libraries
- `var_found` [out] - TRUE if found, FALSE otherwise

**Usage:**
```cmake
aregFindGTestPackage(GTEST_INCLUDE GTEST_LIB GTEST_FOUND)
if(GTEST_FOUND)
    message(STATUS "Google Test found: ${GTEST_LIB}")
endif()
```

<div align="right"><kbd><a href="#helper-functions">↑ Back to helpers ↑</a></kbd></div>

---

### aregFindSQLitePackage

**Syntax:** `aregFindSQLitePackage(var_include var_library var_found)`

**Purpose:** Locates SQLite3 package, headers, and libraries.

**Parameters:**
- `var_include` [out] - Path to SQLite3 header directory
- `var_library` [out] - Full path to SQLite3 library
- `var_found` [out] - TRUE if found, FALSE otherwise

**Usage:**
```cmake
aregFindSQLitePackage(SQLITE_INCLUDE SQLITE_LIB SQLITE_FOUND)
if(SQLITE_FOUND)
    message(STATUS "SQLite3 found: ${SQLITE_LIB}")
endif()
```

<div align="right"><kbd><a href="#helper-functions">↑ Back to helpers ↑</a></kbd></div>

---

### aregCreateOption

**Syntax:** `aregCreateOption(var_name var_value var_describe)`

**Purpose:** Creates boolean cache variable with default value.

**Parameters:**
- `var_name` [out] - Name of boolean variable
- `var_value` [in] - Default value if not yet defined
- `var_describe` [in] - Description for CMake cache

**Usage:**
```cmake
aregCreateOption(ENABLE_LOGGING ON "Enable application logging")
aregCreateOption(BUILD_TESTS OFF "Build unit tests")
```

<div align="right"><kbd><a href="#helper-functions">↑ Back to helpers ↑</a></kbd></div>

---

### aregAddSource

**Syntax:** `aregAddSource(result_list src_base_dir ...)`

**Purpose:** Adds existing source files to a list based on base directory.

**Parameters:**
- `result_list` [in, out] - Variable containing list of source files
- `src_base_dir` [in] - Base directory of source files
- `${ARGN}` [in] - List of source files relative to base directory

**Usage:**
```cmake
set(MY_SOURCES)
aregAddSource(MY_SOURCES 
                "${PROJECT_SOURCE_DIR}/src"
                main.cpp
                util.cpp
                handler.cpp)
```

<div align="right"><kbd><a href="#helper-functions">↑ Back to helpers ↑</a></kbd></div>

---

### aregParseArguments

**Syntax:** `aregParseArguments(res_sources res_libs res_resources)`

**Purpose:** Parses files and libraries into separate lists for sources, libraries, and resources.

**Parameters:**
- `res_sources` [out] - Variable for source files list
- `res_libs` [out] - Variable for recognized CMake targets
- `res_resources` [out] - Variable for resource files (`*.rc`)
- `${ARGN}` [in] - List of files, libraries, or resources

How each item is sorted:

| Item | Goes to |
|---|---|
| a CMake target | libraries |
| a file ending in `.a`, `.lib`, `.so`, `.dylib` | libraries |
| an existing file, relative to the calling `CMakeLists.txt` or absolute | sources; a `.rc` file is a resource as well |
| a generator expression, or a path with an extension that does not exist yet | sources, CMake reports it if nothing creates it |
| anything else | configuration stops: a library target must be declared before the target that links it |

Each list is appended to, so initialize it first.

**Usage:**
```cmake
aregParseArguments(SRC_FILES LIB_TARGETS RES_FILES 
                     mylib 
                     src/main.cpp 
                     src/object.cpp 
                     res/resource.rc)
```

<div align="right"><kbd><a href="#helper-functions">↑ Back to helpers ↑</a></kbd></div>

---

### aregGuessProcessorArchitecture

**Syntax:** `aregGuessProcessorArchitecture(compiler_path target_processor target_bitness)`

**Purpose:** Detects processor architecture and bitness from compiler path.

**Parameters:**
- `compiler_path` [in] - Compiler path
- `target_processor` [out] - Variable for CPU architecture
- `target_bitness` [out] - Variable for CPU bitness

**Usage:**
```cmake
aregGuessProcessorArchitecture("arm-linux-gnueabihf-g++" 
                                   CPU_ARCH 
                                   CPU_BITS)
message(STATUS "Architecture: ${CPU_ARCH}, Bitness: ${CPU_BITS}")
```

<div align="right"><kbd><a href="#helper-functions">↑ Back to helpers ↑</a></kbd></div>

---

### aregSystemBitness

**Syntax:** `aregSystemBitness(var_bitness)`

**Purpose:** Extracts system default bitness (32 or 64).

**Parameters:**
- `var_bitness` [out] - Variable for system bitness

**Usage:**
```cmake
aregSystemBitness(_sys_bitness)
message(STATUS "System bitness: ${_sys_bitness}")
```

<div align="right"><kbd><a href="#helper-functions">↑ Back to helpers ↑</a></kbd></div>

---

### aregDefaultTarget

**Syntax:** `aregDefaultTarget(target_processor var_name_target)`

**Purpose:** Configures default compiler target based on processor architecture.

**Parameters:**
- `target_processor` [in] - Target processor architecture
- `var_name_target` [out] - Variable for determined compiler target

**Usage:**
```cmake
aregDefaultTarget(AARCH64 AREG_TARGET)
message(STATUS "Compiler target: ${AREG_TARGET}")
```

<div align="right"><kbd><a href="#helper-functions">↑ Back to helpers ↑</a></kbd></div>

---

### aregSetupCompilersData

**Syntax:** `aregSetupCompilersData(compiler_path compiler_family compiler_short compiler_cxx compiler_c var_name_target var_name_arch var_name_bitness is_identified)`

**Purpose:** Identifies and configures compiler family, short names, and paths.

**Parameters:**
- `compiler_path` [in] - Path to C++ compiler
- `compiler_family` [out] - Variable for compiler family (`gnu`, `msvc`, `llvm`, `cygwin`)
- `compiler_short` [out] - Variable for compiler short name (`gcc`, `clang`, `cl`)
- `compiler_cxx` [out] - Variable for C++ compiler name
- `compiler_c` [out] - Variable for C compiler path
- `var_name_target` [out] - Variable for compiler target value
- `var_name_arch` [in, out] - Variable for processor architecture
- `var_name_bitness` [out] - Variable for application bitness
- `is_identified` [out] - Variable for Boolean success flag

> [!NOTE]
> Compiler families include `gnu`, `llvm`, `msvc`, and `cygwin` (GNU compilers for Cygwin on Windows).

**Usage:**
```cmake
aregSetupCompilersData("${CMAKE_CXX_COMPILER}"
                          AREG_COMPILER_FAMILY 
                          AREG_COMPILER_SHORT 
                          AREG_CXX_COMPILER 
                          AREG_C_COMPILER 
                          AREG_TARGET 
                          AREG_ARCH 
                          AREG_BITNESS 
                          _compiler_supports)
```

<div align="right"><kbd><a href="#helper-functions">↑ Back to helpers ↑</a></kbd></div>

---

### aregSetupCompilersDataByFamily

**Syntax:** `aregSetupCompilersDataByFamily(compiler_family compiler_short compiler_cxx compiler_c var_name_target is_identified)`

**Purpose:** Configures compiler names based on family.

**Parameters:**
- `compiler_family` [in] - Compiler family (`gnu`, `msvc`, `llvm`, `cygwin`)
- `compiler_short` [out] - Variable for compiler short name
- `compiler_cxx` [out] - Variable for C++ compiler path
- `compiler_c` [out] - Variable for C compiler path
- `var_name_target` [out] - Variable for compiler default target
- `is_identified` [out] - Variable for Boolean success flag

**Usage:**
```cmake
aregSetupCompilersDataByFamily("gnu" 
                                    AREG_COMPILER_SHORT 
                                    AREG_CXX_COMPILER 
                                    AREG_C_COMPILER 
                                    AREG_TARGET 
                                    _is_identified)
```

<div align="right"><kbd><a href="#helper-functions">↑ Back to helpers ↑</a></kbd></div>

---

## Deprecated Names

These four names still work in Areg 2.x. Each call prints a CMake deprecation warning, and they
are removed in Areg 3.0. The replacement takes the same arguments.

| Deprecated | Replacement |
|---|---|
| `macro_declare_executable(<name> <sources, targets, resources...>)` | [addExecutable](#addexecutable) |
| `macro_declare_static_library(<name> <sources, targets, resources...>)` | [addStaticLib](#addstaticlib) |
| `macro_declare_shared_library(<name> <sources, targets, resources...>)` | [addSharedLib](#addsharedlib) |
| `macro_add_service_interface(<lib> <doc> <root> <gen-root> <out-path> <codegen.jar>)` | [addServiceInterfaceEx](#addserviceinterfaceex) or [addServiceInterface](#addserviceinterface) |

The other `macro_*` names of Areg 1.x are now the helper functions above, under their `areg*`
names: `macro_add_source` is `aregAddSource`, `macro_get_processor` is `aregGetProcessor`, and so on.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

---

## Additional Resources

**Integration Guides:**
- [CMake Integration](./02b-cmake-integrate.md) - Using Areg Framework in your projects
- [CMake Configuration](./02d-cmake-config.md) - Configuration options
- [CMake Build Guide](./01b-cmake-build.md) - Building Areg SDK

**Configuration Files:**
- [functions.cmake](../../conf/cmake/functions.cmake) - Source file
- [areg.cmake](../../areg.cmake) - Main include file
- [setup.cmake](../../conf/cmake/setup.cmake) - Setup utilities

**Examples:**
- [Areg SDK Examples](../../examples/README.md) - Sample applications
- [Areg SDK Demo](https://github.com/aregtech/areg-sdk-demo) - Integration examples

**Help:**
For questions, open a [discussion](https://github.com/aregtech/areg-sdk/discussions) or [issue](https://github.com/aregtech/areg-sdk/issues) on GitHub.

<div align="right"><kbd><a href="#table-of-contents">↑ Back to top ↑</a></kbd></div>

---

Copyright © 2026, Aregtech (Artak Avetyan), www.areg.tech, email: info[at]areg.tech
