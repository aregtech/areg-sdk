# ###########################################################################
# Areg SDK build settings
# Copyright 2022-2026 Aregtech (Artak Avetyan)
# ###########################################################################
#
# The settings of the Areg build itself: the variables and the directory properties of
# the Areg source tree. They reach the Areg targets only, never the project that includes
# Areg. As a subproject Areg keeps the C++ standard and the output directories of that
# project and sets no build type.
# ###########################################################################

if ("${CMAKE_BINARY_DIR}" STREQUAL "${AREG_SDK_ROOT}")
    message(FATAL_ERROR "Areg: build in a separate directory, for example 'cmake -B build'. Delete 'CMakeCache.txt' and 'CMakeFiles' from '${AREG_SDK_ROOT}'.")
endif()

# Paths of the source tree.
set(AREG_PACKAGE_NAME   "areg")
set(AREG_FRAMEWORK      "${AREG_SDK_ROOT}/framework")
set(AREG_EXAMPLES_DIR   "${AREG_SDK_ROOT}/examples")
set(AREG_TESTS_DIR      "${AREG_SDK_ROOT}/tests")
set(AREG_BENCHMARKS_DIR "${AREG_TESTS_DIR}/benchmarks")
set(AREG_THIRDPARTY     "${AREG_SDK_ROOT}/thirdparty")
set(AREG_SDK_TOOLS      "${AREG_SDK_ROOT}/tools")
set(AREG_BUILD_DIR      "${CMAKE_BINARY_DIR}")
if ("${AREG_GENERATE_DIR}" STREQUAL "")
    set(AREG_GENERATE_DIR "${CMAKE_BINARY_DIR}/generate")
endif()

include("${CMAKE_CURRENT_LIST_DIR}/helpers.cmake")

# C++17 unless the project asks for a newer standard. The 'areg' target requires C++17.
if (NOT DEFINED CMAKE_CXX_STANDARD)
    set(CMAKE_CXX_STANDARD 17)
endif()
if (NOT DEFINED CMAKE_CXX_STANDARD_REQUIRED)
    set(CMAKE_CXX_STANDARD_REQUIRED ON)
endif()

# As the top level project, binaries go to '<build>/bin' and '<build>/lib', unless set.
# A build tree with several build types puts them in '<build>/<type>/bin' and '<build>/<type>/lib'.
# The generator expression keeps a multi-config generator from adding a folder of its own.
if (PROJECT_IS_TOP_LEVEL)
    get_property(_areg_multi_config GLOBAL PROPERTY GENERATOR_IS_MULTI_CONFIG)
    list(LENGTH CMAKE_CONFIGURATION_TYPES _areg_types)
    if (_areg_multi_config AND _areg_types GREATER 1)
        set(_areg_type_dir "$<LOWER_CASE:$<CONFIG>>/")
    else()
        set(_areg_type_dir "")
    endif()
    if ("${CMAKE_RUNTIME_OUTPUT_DIRECTORY}" STREQUAL "")
        set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/$<1:${_areg_type_dir}>bin")
    endif()
    if ("${CMAKE_LIBRARY_OUTPUT_DIRECTORY}" STREQUAL "")
        set(CMAKE_LIBRARY_OUTPUT_DIRECTORY "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}")
    endif()
    if ("${CMAKE_ARCHIVE_OUTPUT_DIRECTORY}" STREQUAL "")
        set(CMAKE_ARCHIVE_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/$<1:${_areg_type_dir}>lib")
    endif()
    unset(_areg_multi_config)
    unset(_areg_types)
    unset(_areg_type_dir)
endif()

set(CMAKE_FIND_PACKAGE_RESOLVE_SYMLINKS TRUE)

set(AREG_LDFLAGS)
set(AREG_LDFLAGS_STR "")
set(AREG_LTO_LINK_OPTIONS)
set(AREG_COMPILER_OPTIONS)
set(AREG_OPT_DISABLE_WARN_COMMON)
set(AREG_OPT_DISABLE_WARN_FRAMEWORK)
set(AREG_OPT_DISABLE_WARN_TOOLS)
set(AREG_OPT_DISABLE_WARN_EXAMPLES)
set(AREG_OPT_DISABLE_WARN_THIRDPARTY)

add_compile_definitions(UNICODE _UNICODE)

# The Areg targets of a Visual Studio build do not use the MSBuild integration of vcpkg, which links
# every installed vcpkg library into each target. Packages come from find_package() only.
if (CMAKE_GENERATOR MATCHES "^Visual Studio")
    list(APPEND CMAKE_VS_GLOBALS "VcpkgEnabled=false")
endif()

set(AREG_BUILD_OPTIMIZED TRUE)
if ("${CMAKE_BUILD_TYPE}" STREQUAL "Debug")
    set(AREG_BUILD_OPTIMIZED FALSE)
endif()
aregOptimizationOption("${CMAKE_BUILD_TYPE}" AREG_OPTIMIZATION)

if (CMAKE_CXX_COMPILER_ID MATCHES "Clang")
    include("${CMAKE_CURRENT_LIST_DIR}/clang.cmake")
elseif (CMAKE_CXX_COMPILER_ID STREQUAL "GNU")
    include("${CMAKE_CURRENT_LIST_DIR}/gnu.cmake")
elseif (MSVC)
    include("${CMAKE_CURRENT_LIST_DIR}/msvc.cmake")
else()
    message(WARNING "Areg: the compiler '${CMAKE_CXX_COMPILER_ID}' is not tested, the GNU settings are used.")
    include("${CMAKE_CURRENT_LIST_DIR}/gnu.cmake")
endif()

if (AREG_NO_EXCEPTIONS)
    if (MSVC)
        message(STATUS "Areg: 'AREG_NO_EXCEPTIONS' is ignored, the MSVC standard library requires an exception handling model.")
    else()
        list(APPEND AREG_COMPILER_OPTIONS -fno-exceptions -fno-rtti)
    endif()
endif()

if (AREG_LOGGING)
    add_compile_definitions(AREG_LOGGING=1)
else()
    add_compile_definitions(AREG_LOGGING=0)
endif()

# Linker options apply to every Areg binary. The system libraries are linked by the 'areg' target
# and follow it on the link line of every target that links it.
set(AREG_LINK_OPTIONS)
set(AREG_LINK_LIBRARIES)
foreach(_areg_item IN LISTS AREG_LDFLAGS)
    if ("${_areg_item}" MATCHES "^-")
        list(APPEND AREG_LINK_OPTIONS "${_areg_item}")
    else()
        list(APPEND AREG_LINK_LIBRARIES "${_areg_item}")
    endif()
endforeach()
unset(_areg_item)

add_compile_options(${AREG_COMPILER_OPTIONS} ${AREG_OPT_DISABLE_WARN_COMMON})
add_link_options(${AREG_LINK_OPTIONS})
include_directories(BEFORE "${AREG_FRAMEWORK}" "${AREG_BUILD_DIR}" "${AREG_GENERATE_DIR}" "${AREG_THIRDPARTY}")

if (APPLE)
    # Static libraries without symbols, like the stubs of another platform, are not reported.
    set(CMAKE_C_ARCHIVE_CREATE   "<CMAKE_AR> Scr <TARGET> <LINK_FLAGS> <OBJECTS>")
    set(CMAKE_CXX_ARCHIVE_CREATE "<CMAKE_AR> Scr <TARGET> <LINK_FLAGS> <OBJECTS>")
    set(CMAKE_C_ARCHIVE_FINISH   "<CMAKE_RANLIB> -no_warning_for_no_symbols -c <TARGET>")
    set(CMAKE_CXX_ARCHIVE_FINISH "<CMAKE_RANLIB> -no_warning_for_no_symbols -c <TARGET>")
endif()
