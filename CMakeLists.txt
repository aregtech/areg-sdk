# ###########################################################################
# Areg SDK
# Copyright 2022-2026 Aregtech (Artak Avetyan)
# ###########################################################################
#
# Build Areg:       cmake -B build && cmake --build build
# Build options:    conf/cmake/options.cmake
# Use in a project: find_package(areg CONFIG), FetchContent or add_subdirectory,
#                   then the functions of conf/cmake/areg-functions.cmake.
# ###########################################################################

cmake_minimum_required(VERSION 3.25...4.2)

# Release by default when Areg is the top level project and the generator builds one type.
# A multi-config generator such as Visual Studio keeps all its configurations.
if ("${CMAKE_SOURCE_DIR}" STREQUAL "${CMAKE_CURRENT_SOURCE_DIR}" AND "${CMAKE_BUILD_TYPE}" STREQUAL "")
    get_property(_areg_multi_config GLOBAL PROPERTY GENERATOR_IS_MULTI_CONFIG)
    if (NOT _areg_multi_config)
        set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
    endif()
    unset(_areg_multi_config)
endif()

project(areg-sdk
        VERSION      2.0.0
        DESCRIPTION  "Areg Communication Framework and Tools"
        HOMEPAGE_URL "https://areg.tech"
        LANGUAGES    CXX C)

set(AREG_SDK_ROOT "${CMAKE_CURRENT_SOURCE_DIR}")
include("${AREG_SDK_ROOT}/conf/cmake/options.cmake")
include("${AREG_SDK_ROOT}/conf/cmake/build.cmake")

# The functions for projects that use Areg, and where they find the SDK files.
set_property(GLOBAL PROPERTY AREG_SDK_ROOT        "${AREG_SDK_ROOT}")
set_property(GLOBAL PROPERTY AREG_SDK_HEADERS     "${AREG_FRAMEWORK}")
set_property(GLOBAL PROPERTY AREG_SDK_AGENT_DIR   "${AREG_SDK_ROOT}")
set_property(GLOBAL PROPERTY AREG_SDK_CODEGEN     "${AREG_SDK_TOOLS}/codegen.jar")
set_property(GLOBAL PROPERTY AREG_SDK_CONFIG_FILE "${AREG_FRAMEWORK}/areg/resources/areg.init")
include("${AREG_SDK_ROOT}/conf/cmake/areg-functions.cmake")

include("${AREG_THIRDPARTY}/CMakeLists.txt")
include("${AREG_FRAMEWORK}/CMakeLists.txt")

# A static library built with link time optimization links into a program built without it.
# Clang on ELF adds native code to the objects, or passes its LTO link option to the program
# when it is older than 17. GCC passes the link options its LTO code needs.
if (CMAKE_INTERPROCEDURAL_OPTIMIZATION AND NOT MSVC AND NOT APPLE)
    set(_areg_static_libs areg aregextend areglogger aregsqlite3)
    foreach(_lib IN LISTS _areg_static_libs)
        if (NOT TARGET ${_lib})
            continue()
        endif()
        get_target_property(_areg_type ${_lib} TYPE)
        if (NOT "${_areg_type}" STREQUAL "STATIC_LIBRARY")
            continue()
        endif()
        if ("${CMAKE_CXX_COMPILER_ID}" STREQUAL "Clang" AND NOT WIN32)
            if (CMAKE_CXX_COMPILER_VERSION VERSION_GREATER_EQUAL 17)
                target_compile_options(${_lib} PRIVATE -ffat-lto-objects)
            else()
                target_link_options(${_lib} INTERFACE ${CMAKE_CXX_LINK_OPTIONS_IPO})
            endif()
        elseif ("${CMAKE_CXX_COMPILER_ID}" STREQUAL "GNU" AND AREG_LTO_LINK_OPTIONS)
            target_link_options(${_lib} INTERFACE ${AREG_LTO_LINK_OPTIONS})
        endif()
    endforeach()
    unset(_areg_static_libs)
    unset(_areg_type)
    unset(_lib)
endif()

# In another project that names an executable folder and no library folder, the shared
# libraries of Areg are built beside the executables.
if (NOT PROJECT_IS_TOP_LEVEL AND NOT "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}" STREQUAL "" AND "${CMAKE_LIBRARY_OUTPUT_DIRECTORY}" STREQUAL "")
    foreach(_lib IN ITEMS areg areglogger)
        get_target_property(_areg_type ${_lib} TYPE)
        if ("${_areg_type}" STREQUAL "SHARED_LIBRARY")
            set_target_properties(${_lib} PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}")
        endif()
    endforeach()
    unset(_areg_type)
    unset(_lib)
endif()

# MSVC: the Debug libraries carry the suffix 'd', and a Debug program links no Release one.
if (MSVC)
    set(_areg_libs areg aregextend areglogger)
    if (TARGET aregsqlite3)
        list(APPEND _areg_libs aregsqlite3)
    endif()
    foreach(_lib IN LISTS _areg_libs)
        set_target_properties(${_lib} PROPERTIES DEBUG_POSTFIX "d")
        target_link_options(${_lib} INTERFACE "$<$<CONFIG:Debug>:LINKER:/NODEFAULTLIB:${_lib}.lib>")
    endforeach()
    unset(_areg_libs)
    unset(_lib)
endif()

# The examples and the unit tests generate code, which needs Java.
if (AREG_EXAMPLES OR AREG_TESTS)
    aregFindJava(_areg_java_found)
    if (NOT _areg_java_found)
        message(WARNING "Areg: Java 17 or newer is not found, the examples and the unit tests are not built. "
                        "The libraries and the tools are. Install Java to build the examples and the unit tests.")
        set(AREG_EXAMPLES OFF)
        set(AREG_TESTS    OFF)
    endif()
    unset(_areg_java_found)
endif()

if (AREG_EXAMPLES)
    include("${AREG_EXAMPLES_DIR}/CMakeLists.txt")
endif()

if (AREG_TESTS)
    include("${AREG_TESTS_DIR}/CMakeLists.txt")
endif()

if (AREG_BENCHMARKS)
    include("${AREG_BENCHMARKS_DIR}/CMakeLists.txt")
endif()

if (AREG_INSTALL)
    include("${AREG_SDK_ROOT}/conf/cmake/install.cmake")
endif()

aregPrintStatus()
