# ###########################################################################
# Areg CMake functions used only by the Areg build itself
# Copyright 2022-2027 Aregtech (Artak Avetyan)
# ###########################################################################

# ---------------------------------------------------------------------------
# Function ...: aregAddSource
# Purpose ....: Appends existing source files to a list, each taken relative to a base directory.
#               Stops the configuration if a file does not exist.
# Parameters .: ${result_list}  -- Name of the list variable to append the source files to.
#               ${src_base_dir} -- Base directory of the source files.
#               ${ARGN}         -- List of source files, relative to the base directory.
# Usage ......: aregAddSource(<src-list-var> <base-dirpath> <files>)
# Example ....:
#       set(aregextend_SRC)
#       aregAddSource(areglogger_SRC "${AREG_FRAMEWORK}" areglogger/db/private/LogSqliteDatabase.cpp ...)
# ---------------------------------------------------------------------------
function(aregAddSource result_list src_base_dir)
    if (${ARGC} LESS 3)
        return()
    endif()

    set(_add_list "${${result_list}}")
    foreach(_item IN LISTS ARGN)
        set(_src "${src_base_dir}/${_item}")
        if (EXISTS "${_src}")
            list(APPEND _add_list "${_src}")
        else()
            message(FATAL_ERROR "Areg: >>> The item '${_item}' does not exist in '${src_base_dir}'")
        endif()
    endforeach()
    set(${result_list} "${_add_list}" PARENT_SCOPE)
endfunction(aregAddSource)

# ---------------------------------------------------------------------------
# Function ...: aregCheckSse42
# Purpose ....: Verifies that the build host can compile AND execute SSE4.2
#               CRC32C intrinsics when compiled with '-msse4.2'. Used by the
#               GNU and Clang Release configurations to select a portable
#               hardware-accelerated ISA baseline.
#               The check runs once, the result is cached.
# Parameters .: ${var_name} [out] -- Name of the cached result variable (TRUE/FALSE).
# Usage ......: aregCheckSse42(<out-var>)
# Example ....: aregCheckSse42(AREG_SSE42_HW)
# ---------------------------------------------------------------------------
function(aregCheckSse42 var_name)
    if (NOT DEFINED ${var_name})
        include(CheckCXXSourceRuns)
        set(CMAKE_REQUIRED_FLAGS "-msse4.2")
        check_cxx_source_runs("
            #include <nmmintrin.h>
            int main()
            {
                volatile unsigned char byte = 42;
                volatile unsigned int crc = _mm_crc32_u8(0xFFFFFFFFu, byte);
                return (crc == 0u) ? 1 : 0;
            }
        " ${var_name})
    endif()
endfunction(aregCheckSse42)

# ---------------------------------------------------------------------------
# Function ...: aregOptimizationOption
# Purpose ....: Sets the optimization option that Areg adds for a build configuration.
#               Sets an empty string when the caller's own flags already carry one, so
#               that CMAKE_CXX_FLAGS and CMAKE_CXX_FLAGS_<CONFIG> are not overridden.
# Parameters .: ${config}  -- The build configuration, like Release or MinSizeRel.
#               ${var_opt} -- Name of the variable to hold the option.
# Usage ......: aregOptimizationOption("Release" _areg_opt)
# ---------------------------------------------------------------------------
function(aregOptimizationOption config var_opt)

    string(TOUPPER "${config}" _areg_cfg_name)
    set(_areg_opt "")

    if (NOT "${CMAKE_CXX_FLAGS} ${CMAKE_CXX_FLAGS_${_areg_cfg_name}}" MATCHES "(^| )[-/]O")
        if (MSVC)
            if ("${_areg_cfg_name}" STREQUAL "DEBUG")
                set(_areg_opt /Od)
            elseif ("${_areg_cfg_name}" STREQUAL "MINSIZEREL")
                set(_areg_opt /O1)
            else()
                set(_areg_opt /O2)
            endif()
        else()
            if ("${_areg_cfg_name}" STREQUAL "DEBUG")
                set(_areg_opt -O0)
            elseif ("${_areg_cfg_name}" STREQUAL "MINSIZEREL")
                set(_areg_opt -Os)
            elseif ("${_areg_cfg_name}" STREQUAL "RELWITHDEBINFO")
                set(_areg_opt -O2)
            else()
                set(_areg_opt -O3)
            endif()
        endif()
    endif()

    set(${var_opt} "${_areg_opt}" PARENT_SCOPE)

endfunction(aregOptimizationOption)

# ---------------------------------------------------------------------------
# Function ...: aregFindSQLitePackage
# Purpose ....: Looks for an installed SQLite3 and accepts it only when a test program
#               compiles and links against it, which also rejects a library built for
#               another processor. The imported target is SQLite::SQLite3.
# Parameters .: ${var_found} [out] -- Name of the variable set to TRUE or FALSE.
# Usage ......: aregFindSQLitePackage(<found-var>)
# ---------------------------------------------------------------------------
function(aregFindSQLitePackage var_found)
    set(_found FALSE)
    find_package(SQLite3 QUIET)
    if (SQLite3_FOUND AND TARGET SQLite::SQLite3)
        include(CheckSourceCompiles)
        set(CMAKE_REQUIRED_LIBRARIES SQLite::SQLite3)
        set(CMAKE_REQUIRED_QUIET ON)
        check_source_compiles(C "#include <sqlite3.h>\nint main(void) { return (sqlite3_libversion_number() > 0) ? 0 : 1; }" AREG_SQLITE_LINKS)
        if (AREG_SQLITE_LINKS)
            set(_found TRUE)
        else()
            message(STATUS "Areg: The installed SQLite3 does not link with this compiler and is not used.")
        endif()
    endif()
    set(${var_found} ${_found} PARENT_SCOPE)
endfunction(aregFindSQLitePackage)

# ---------------------------------------------------------------------------
# Function ...: aregFindGTestPackage
# Purpose ....: Looks for an installed GoogleTest and accepts it only when a test program
#               compiles and links against it, which also rejects a library built for
#               another processor. The imported targets are GTest::gtest and GTest::gtest_main.
# Parameters .: ${var_found} [out] -- Name of the variable set to TRUE or FALSE.
# Usage ......: aregFindGTestPackage(<found-var>)
# ---------------------------------------------------------------------------
function(aregFindGTestPackage var_found)
    set(_found FALSE)
    find_package(GTest QUIET)
    if (GTest_FOUND AND TARGET GTest::gtest_main)
        include(CheckSourceCompiles)
        set(CMAKE_REQUIRED_LIBRARIES GTest::gtest_main)
        set(CMAKE_REQUIRED_QUIET ON)
        check_source_compiles(CXX "#include <gtest/gtest.h>\nTEST(Areg, Links) { EXPECT_TRUE(true); }" AREG_GTEST_LINKS)
        if (AREG_GTEST_LINKS)
            set(_found TRUE)
        else()
            message(STATUS "Areg: The installed GoogleTest does not link with this compiler and is not used.")
        endif()
    endif()
    set(${var_found} ${_found} PARENT_SCOPE)
endfunction(aregFindGTestPackage)

# ---------------------------------------------------------------------------
# Function ...: aregPrintStatus
# Purpose ....: Prints the configuration of the Areg build.
# Usage ......: aregPrintStatus()
# ---------------------------------------------------------------------------
function(aregPrintStatus)
    get_property(_multi_config GLOBAL PROPERTY GENERATOR_IS_MULTI_CONFIG)
    if (_multi_config)
        set(_build_types "configurations '${CMAKE_CONFIGURATION_TYPES}', chosen with 'cmake --build --config'")
    else()
        set(_build_types "build type '${CMAKE_BUILD_TYPE}'")
    endif()
    if (PROJECT_IS_TOP_LEVEL)
        set(_role "top level project")
    else()
        set(_role "subproject of '${CMAKE_PROJECT_NAME}'")
    endif()
    math(EXPR _bits "${CMAKE_SIZEOF_VOID_P} * 8")
    aregFindJava(_java_found)
    get_property(_java GLOBAL PROPERTY AREG_JAVA)
    if (NOT _java_found)
        set(_java "not found")
    endif()
    if ("${CMAKE_RUNTIME_OUTPUT_DIRECTORY}" STREQUAL "")
        set(_bin_dir "CMake default, beside each target")
    else()
        string(REPLACE "$<LOWER_CASE:$<CONFIG>>" "@type@" _bin_dir "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}")
        string(REGEX REPLACE "\\$<1:([^>]*)>" "\\1" _bin_dir "${_bin_dir}")
        string(GENEX_STRIP "${_bin_dir}" _bin_dir)
        string(REPLACE "@type@" "<type>" _bin_dir "${_bin_dir}")
    endif()
    if (AREG_SQLITE_FOUND)
        set(_sqlite "system package")
    else()
        set(_sqlite "bundled sources")
    endif()
    if (NOT AREG_TESTS)
        set(_gtest "not used")
    elseif (AREG_GTEST_FOUND)
        set(_gtest "system package")
    else()
        set(_gtest "fetched sources")
    endif()

    message(STATUS "=======================================================================================")
    message(STATUS "----------------------> Areg project CMake Status Report Begin <-----------------------")
    message(STATUS "=======================================================================================")
    message(STATUS "Areg: >>> Areg SDK ${PROJECT_VERSION} ......: '${AREG_SDK_ROOT}', ${_role}, ${_build_types}")
    message(STATUS "Areg: >>> Build Environment ..: System '${CMAKE_SYSTEM_NAME}', ${_bits}-bit '${CMAKE_SYSTEM_PROCESSOR}' processor")
    message(STATUS "Areg: >>> CXX Compiler .......: ${CMAKE_CXX_COMPILER_ID} ${CMAKE_CXX_COMPILER_VERSION}, C++${CMAKE_CXX_STANDARD}, '${CMAKE_CXX_COMPILER}'")
    message(STATUS "Areg: >>> C Compiler .........: ${CMAKE_C_COMPILER_ID} ${CMAKE_C_COMPILER_VERSION}, '${CMAKE_C_COMPILER}'")
    message(STATUS "Areg: >>> CMake Build Dir ....: '${CMAKE_BINARY_DIR}'")
    message(STATUS "Areg: >>> Binary Output Dir ..: '${_bin_dir}'")
    message(STATUS "Areg: >>> Generated Files Dir : '${AREG_GENERATE_DIR}'")
    message(STATUS "Areg: >>> Build Modules ......: areg = '${AREG_LIB_TYPE}', aregextend = static, areglogger = '${AREG_LOGGER_LIB_TYPE}'")
    message(STATUS "Areg: >>> Code Generator .....: Java = '${_java}', generator = '${AREG_SDK_TOOLS}/codegen.jar'")
    message(STATUS "Areg: >>> Packages Use .......: SQLite3 = ${_sqlite}, GoogleTest = ${_gtest}")
    set(_log_values "${AREG_LOG_VALUES}")
    if ("${_log_values}" STREQUAL "")
        set(_log_values "Debug only")
    endif()
    message(STATUS "Areg: >>> Feature Options ....: Logs = '${AREG_LOGGING}', Log values = '${_log_values}', No exceptions = '${AREG_NO_EXCEPTIONS}'")
    message(STATUS "Areg: >>> Other Options ......: Examples = '${AREG_EXAMPLES}', Unit Tests = '${AREG_TESTS}', Benchmarks = '${AREG_BENCHMARKS}'")
    message(STATUS "Areg: >>> Installation .......: Enabled = '${AREG_INSTALL}', location = '${CMAKE_INSTALL_PREFIX}'")
    message(STATUS "=======================================================================================")
    message(STATUS "-----------------------> Areg project CMake Status Report End <------------------------")
    message(STATUS "=======================================================================================")
endfunction(aregPrintStatus)
