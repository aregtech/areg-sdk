# ###########################################################################
# Areg SDK build options
# Copyright 2022-2026 Aregtech (Artak Avetyan)
# ###########################################################################
#
# Every option is an input. Set it with '-D<name>=<value>' on the command line, or with
# 'set()' before 'add_subdirectory()' or 'FetchContent_MakeAvailable()'.
#
# The compiler, the processor, the C++ standard, the build type and the output directories
# are chosen the standard CMake way: CMAKE_CXX_COMPILER, a toolchain file, '-A', '-T',
# CMAKE_CXX_STANDARD, CMAKE_BUILD_TYPE, CMAKE_RUNTIME_OUTPUT_DIRECTORY. Areg reads them.
#
#   AREG_LIB_TYPE       'shared' or 'static' library 'areg'. Default 'shared', or 'static'
#                       when BUILD_SHARED_LIBS is defined and false.
#   AREG_LOGGING        Compile the logging in. Default ON.
#   AREG_LOG_VALUES     The generated code logs the values of parameters and attributes. Default
#                       empty: ON in Debug, OFF in the other build types.
#   AREG_EXAMPLES       Build the examples. Default ON when Areg is the top level project.
#   AREG_TESTS          Build the unit tests. Default ON when Areg is the top level project.
#   AREG_BENCHMARKS     Build the benchmarks. Default OFF.
#   AREG_INSTALL        Add the install rules. Default ON. As a subproject only the runtime
#                       is installed: the shared libraries, the tools and 'config/areg.init'.
#   AREG_NO_EXCEPTIONS  Compile Areg without exceptions and RTTI (GNU and Clang). Default OFF.
#   AREG_SYSTEM_SQLITE  Use an installed SQLite3. Default OFF: the bundled sources are built.
#   AREG_SYSTEM_GTEST   Use an installed GoogleTest. Default ON: fetched when not found.
#
# Example: cmake -B build -DAREG_LIB_TYPE=static -DAREG_EXAMPLES=OFF
# ###########################################################################

if (DEFINED BUILD_SHARED_LIBS AND NOT BUILD_SHARED_LIBS)
    set(_areg_lib_default static)
else()
    set(_areg_lib_default shared)
endif()
set(AREG_LIB_TYPE "${_areg_lib_default}" CACHE STRING "Type of the 'areg' library: 'shared' or 'static'")
set_property(CACHE AREG_LIB_TYPE PROPERTY STRINGS shared static)
unset(_areg_lib_default)
if (NOT AREG_LIB_TYPE STREQUAL "shared" AND NOT AREG_LIB_TYPE STREQUAL "static")
    message(FATAL_ERROR "Areg: AREG_LIB_TYPE is '${AREG_LIB_TYPE}', expected 'shared' or 'static'.")
endif()
set(AREG_LOGGER_LIB_TYPE "${AREG_LIB_TYPE}")

option(AREG_LOGGING         "Compile with logs"                                     ON)
set(AREG_LOG_VALUES "" CACHE STRING "Log the values in the generated code: ON, OFF or empty to log them in Debug only")
set_property(CACHE AREG_LOG_VALUES PROPERTY STRINGS "" ON OFF)
option(AREG_EXAMPLES        "Build the examples"                                    ${PROJECT_IS_TOP_LEVEL})
option(AREG_TESTS           "Build the unit tests"                                  ${PROJECT_IS_TOP_LEVEL})
option(AREG_BENCHMARKS      "Build the benchmarks"                                  OFF)
option(AREG_INSTALL         "Add the install rules"                                 ON)
option(AREG_NO_EXCEPTIONS   "Compile without exceptions and RTTI (GNU and Clang)"   OFF)
option(AREG_SYSTEM_SQLITE   "Use an installed SQLite3 package"                      OFF)
option(AREG_SYSTEM_GTEST    "Use an installed GoogleTest package"                   ON)
