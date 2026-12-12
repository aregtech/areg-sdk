# ###########################################################################
#               CMake options of Areg SDK
# Copyright 2022-2026 Aregtech (Artak Avetyan)
# ###########################################################################

cmake_minimum_required(VERSION 3.20.0)

# Removes the libraries repeated on a link line when the linker needs them only once.
if (POLICY CMP0156)
    cmake_policy(SET CMP0156 NEW)
endif()

# Areg root directory
set(AREG_SDK_ROOT           "${CMAKE_CURRENT_LIST_DIR}")
set(AREG_CMAKE_CONFIG_DIR   "${AREG_SDK_ROOT}/conf/cmake")

# Set 'AREG_SDK_ROOT' and optional 'AREG_CMAKE_CONFIG_DIR' variables
#  before 'setup.cmake', and include 'setup.cmake'
# before 'project' call.
include(${AREG_CMAKE_CONFIG_DIR}/setup.cmake)

# Areg SDK project name and version
set(AREG_PROJECT_NAME "areg-sdk")
set(AREG_PROJECT_VERSION "2.0.0")

# One build type per build directory when the Areg SDK is the top level project.
if (("${CMAKE_SOURCE_DIR}" STREQUAL "${CMAKE_CURRENT_SOURCE_DIR}") AND (NOT DEFINED CMAKE_CONFIGURATION_TYPES))
    if ("${CMAKE_BUILD_TYPE}" STREQUAL "")
        set(CMAKE_BUILD_TYPE Release)
    endif()
    set(CMAKE_CONFIGURATION_TYPES "${CMAKE_BUILD_TYPE}" CACHE STRING "Build types of this build directory")
endif()

# Project's properties
set(PROJECT_NAME ${AREG_PROJECT_NAME})
set(PROJECT_VERSION ${AREG_PROJECT_VERSION})
project("${PROJECT_NAME}" 
        VERSION      "${PROJECT_VERSION}" 
        DESCRIPTION  "Areg Communication Framework and Tools" 
        HOMEPAGE_URL "https://areg.tech" 
        LANGUAGES    CXX C)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
# The 'common.cmake' file should be included after 'project' call
include(${AREG_CMAKE_CONFIG_DIR}/common.cmake)

# Create output build directories at configure time so they exist before any
# compiler or archiver rule runs
if (CMAKE_CONFIGURATION_TYPES)
    foreach(_config IN LISTS CMAKE_CONFIGURATION_TYPES)
        string(TOUPPER "${_config}" _config)
        file(MAKE_DIRECTORY "${CMAKE_LIBRARY_OUTPUT_DIRECTORY_${_config}}" "${CMAKE_ARCHIVE_OUTPUT_DIRECTORY_${_config}}")
    endforeach()
    unset(_config)
else()
    file(MAKE_DIRECTORY "${CMAKE_LIBRARY_OUTPUT_DIRECTORY}" "${CMAKE_ARCHIVE_OUTPUT_DIRECTORY}")
endif()

# Dummy target used purely as a dependency anchor
add_custom_target(areg-dummy ALL)

include_directories(${AREG_FRAMEWORK})
include_directories(${AREG_THIRDPARTY})

# build Areg Framework thirdparty software
include(${AREG_THIRDPARTY}/CMakeLists.txt)
if (NOT AREG_SQLITE_FOUND)
    add_dependencies(aregsqlite3 areg-dummy)
endif()

# build Areg Framework software
include(${AREG_FRAMEWORK}/CMakeLists.txt)
add_dependencies(areg areg-dummy)

# With the MSVC runtime, the Debug libraries get the suffix 'd', so that Debug and Release builds
# share one directory. A Debug build ignores a '#pragma comment(lib)' naming the unsuffixed library.
if (MSVC OR ("${CMAKE_CXX_SIMULATE_ID}" STREQUAL "MSVC"))
    set(AREG_MSVC_RUNTIME TRUE)
    set(_areg_libs areg aregextend areglogger)
    if (NOT AREG_SQLITE_FOUND)
        list(APPEND _areg_libs aregsqlite3)
    endif()
    foreach(_lib ${_areg_libs})
        set_target_properties(${_lib} PROPERTIES DEBUG_POSTFIX "d")
        target_link_options(${_lib} INTERFACE "$<$<CONFIG:Debug>:LINKER:/NODEFAULTLIB:${_lib}.lib>")
    endforeach()
else()
    set(AREG_MSVC_RUNTIME FALSE)
endif()

# The examples and the unit tests run the code generator, which needs Java.
if (NOT Java_FOUND AND (AREG_EXAMPLES OR AREG_TESTS))
    message(WARNING "Areg: >>> Java 17 or newer is not found, the examples and the unit tests are not built. "
                    "The libraries and the tools are. Install Java to build the examples and the unit tests.")
    set(AREG_EXAMPLES OFF)
    set(AREG_TESTS    OFF)
endif()

# build optional Areg project examples, if required
if(AREG_EXAMPLES)
    include(${AREG_EXAMPLES_DIR}/CMakeLists.txt)
endif()

# build optional Areg Framework unit tests, if required
if(AREG_TESTS)
    include(${AREG_TESTS_DIR}/CMakeLists.txt)
    if (NOT AREG_GTEST_FOUND)
        # Set dependency of 'areg-dummy' to make sure
        # the build directories are created before the
        # 'gtest' libraries are built
        add_dependencies(areg-unit-tests areg-dummy)
    endif()
endif()

# build optional Areg Framework benchmarks, if required
if(AREG_BENCHMARKS)
    include(${AREG_BENCHMARKS_DIR}/CMakeLists.txt)
endif()

if (AREG_INSTALL)
    include(${AREG_CMAKE_CONFIG_DIR}/install.cmake)
endif()

# Print the configuration status
printAregConfigStatus(
    TRUE
    "Areg"
    "----------------------> Areg project CMake Status Report Begin <-----------------------"
    "-----------------------> Areg project CMake Status Report End <------------------------"
)
