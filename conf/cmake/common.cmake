# ###########################################################################
# Common settings for all projects
# Copyright 2022-2026 Aregtech (Artak Avetyan)
# ###########################################################################

set(AREG_PACKAGE_NAME   "areg")

# The processor and the bitness are the ones the compiler builds for. A requested AREG_ARCH that
# the compiler does not follow is reported and replaced.
set(_areg_requested_arch "${AREG_ARCH}")
macro_compiler_processor(AREG_ARCH AREG_BITNESS)
if (NOT "${_areg_requested_arch}" STREQUAL "" AND NOT "${_areg_requested_arch}" STREQUAL "${AREG_ARCH}")
    message(WARNING "Areg: >>> AREG_ARCH '${_areg_requested_arch}' is ignored, the compiler builds for '${AREG_ARCH}'. "
                    "It follows '-A', the toolchain file, CMAKE_CXX_COMPILER or the developer prompt. "
                    "To build for another processor, configure a new build directory.")
endif()
unset(_areg_requested_arch)

# Detect target platform
set(AREG_PLATFORM_LINUX     FALSE)
set(AREG_PLATFORM_MACOS     FALSE)
set(AREG_PLATFORM_WINDOWS   FALSE)
set(AREG_PLATFORM_POSIX     FALSE)
if (CMAKE_SYSTEM_NAME STREQUAL "Darwin")
    set(AREG_PLATFORM_MACOS TRUE)
    set(AREG_PLATFORM_POSIX TRUE)
    message(STATUS "Areg: >>> Target platform = macOS")
    
elseif (CMAKE_SYSTEM_NAME STREQUAL "Linux")
    set(AREG_PLATFORM_LINUX TRUE)
    set(AREG_PLATFORM_POSIX TRUE)
    message(STATUS "Areg: >>> Target platform = Linux")
    
elseif (CMAKE_SYSTEM_NAME STREQUAL "Windows")
    set(AREG_PLATFORM_WINDOWS TRUE)
    message(STATUS "Areg: >>> Target platform = Windows")

elseif (CMAKE_SYSTEM_NAME STREQUAL "CYGWIN" OR CYGWIN)
    # The CYGWIN CMake variable is set automatically when CMake is run inside a Cygwin shell;
    # CMAKE_SYSTEM_NAME may also be reported as "CYGWIN" depending on the CMake and toolchain version.
    set(AREG_PLATFORM_POSIX TRUE)
    message(STATUS "Areg: >>> Target platform = Cygwin")

else()
    message(WARNING "Areg: >>> Unknown target platform '${CMAKE_SYSTEM_NAME}'")
endif()

# Cross-compilation detection
if (CMAKE_CROSSCOMPILING)
    message(STATUS "Areg: >>> Cross-compiling ${CMAKE_HOST_SYSTEM_NAME}(${CMAKE_HOST_SYSTEM_PROCESSOR}) -> ${CMAKE_SYSTEM_NAME}(${CMAKE_SYSTEM_PROCESSOR})")
endif()

# Identify compiler short name
if ("${AREG_COMPILER_FAMILY}" STREQUAL "")

    set(_compiler_arch "${AREG_ARCH}")
    macro_setup_compilers_data("${CMAKE_CXX_COMPILER}" AREG_COMPILER_FAMILY AREG_COMPILER_SHORT AREG_CXX_COMPILER AREG_C_COMPILER AREG_TARGET _compiler_arch _compiler_bitness _compiler_found)
    unset(_compiler_arch)
    unset(_compiler_bitness)
    if (_compiler_found)
        message(STATUS "Areg: >>> Use system default settings:")
        message(STATUS "Areg: ... Compiler family = '${AREG_COMPILER_FAMILY}'")
        message(STATUS "Areg: ... CXX compiler = '${AREG_CXX_COMPILER}'")
        message(STATUS "Areg: ... CC  compiler = '${AREG_C_COMPILER}'")
        message(STATUS "Areg: ... Compiler Target = '${AREG_TARGET}'")
    else()
        message(WARNING "Areg: >>> The compiler \'${${CMAKE_CXX_COMPILER}}\' is unknown, the compilation result is unpredictable")
    endif()

elseif("${AREG_COMPILER_SHORT}" STREQUAL "")

    # A toolchain file is read inside 'project()', after 'user.cmake' has run, so a family it
    # sets arrives here with no short name yet. The compilers stay as 'project()' resolved them.
    macro_setup_compilers_data_by_family("${AREG_COMPILER_FAMILY}" AREG_COMPILER_SHORT _family_cxx _family_c _family_target _compiler_found)
    if (_compiler_found)
        set(AREG_CXX_COMPILER "${CMAKE_CXX_COMPILER}")
        set(AREG_C_COMPILER   "${CMAKE_C_COMPILER}")
        if ("${AREG_TARGET}" STREQUAL "")
            set(AREG_TARGET "${_family_target}")
        endif()
        message(STATUS "Areg: >>> Compiler family '${AREG_COMPILER_FAMILY}' set outside 'user.cmake', resolved here:")
        message(STATUS "Areg: ... CXX compiler = '${AREG_CXX_COMPILER}'")
        message(STATUS "Areg: ... CC  compiler = '${AREG_C_COMPILER}'")
        message(STATUS "Areg: ... Compiler Target = '${AREG_TARGET}'")
    else()
        message(WARNING "Areg: >>> Unknown compiler family '${AREG_COMPILER_FAMILY}'; results may be unpredictable")
    endif()

    unset(_family_cxx)
    unset(_family_c)
    unset(_family_target)
    unset(_compiler_found)

endif()

# Set identified OS
set(AREG_OS ${CMAKE_SYSTEM_NAME})

# The target name of the compiler, used to find libraries of the same processor.
if (NOT "${CMAKE_CXX_COMPILER_TARGET}" STREQUAL "")
    set(AREG_TARGET ${CMAKE_CXX_COMPILER_TARGET})
else()
    string(REGEX MATCH "^[^-]+" _areg_target_cpu "${AREG_TARGET}")
    macro_get_processor("${_areg_target_cpu}" _areg_target_arch _areg_target_bits _areg_target_found)
    if ("${AREG_TARGET}" STREQUAL "" OR NOT "${_areg_target_arch}" STREQUAL "${AREG_ARCH}")
        macro_default_target(${AREG_ARCH} AREG_TARGET)
    endif()
    unset(_areg_target_cpu)
    unset(_areg_target_arch)
    unset(_areg_target_bits)
    unset(_areg_target_found)
endif()

set(CMAKE_FIND_PACKAGE_RESOLVE_SYMLINKS TRUE)
if (AREG_PLATFORM_LINUX AND NOT "${AREG_TARGET}" STREQUAL "")
    set(CMAKE_LIBRARY_ARCHITECTURE  ${AREG_TARGET})
endif()
if (AREG_BITNESS EQUAL 32)
    set_property(GLOBAL PROPERTY FIND_LIBRARY_USE_LIB64_PATHS OFF)
    set_property(GLOBAL PROPERTY FIND_LIBRARY_USE_LIB32_PATHS ON)
    set_property(GLOBAL PROPERTY FIND_LIBRARY_USE_LIBX32_PATHS ON)
else()
    set_property(GLOBAL PROPERTY FIND_LIBRARY_USE_LIB64_PATHS ON)
    set_property(GLOBAL PROPERTY FIND_LIBRARY_USE_LIB32_PATHS OFF)
    set_property(GLOBAL PROPERTY FIND_LIBRARY_USE_LIBX32_PATHS OFF)
endif()

# -----------------------------------------------------
# areg specific internal variable settings
# -----------------------------------------------------

# The development environment -- POSIX or Win32 API
set(AREG_DEVELOP_ENV)
# The linker flags
set(AREG_LDFLAGS)
set(AREG_LDFLAGS_STR "")
# The compiler options
set(AREG_COMPILER_OPTIONS)
set(AREG_TARGET_COMPILER_OPTIONS)
# Set the SQLite library reference
set(AREG_SQLITE_LIB_REF)
set(AREG_SQLITE_LIB     sqlite3)
set(AREG_SQLITE_FOUND FALSE)
set(AREG_GTEST_FOUND  FALSE)

# Adding common definition
add_definitions(-DUNICODE -D_UNICODE)
remove_definitions(-D_MBCS -DMBCS)

# ########################################################
# Warnings to disable
# ########################################################

# Disable common warnings for all projects
set(AREG_OPT_DISABLE_WARN_COMMON)
# Disable warnings only for areg framework
set(AREG_OPT_DISABLE_WARN_FRAMEWORK)
# Disable warnings only for tools 
set(AREG_OPT_DISABLE_WARN_TOOLS)
# Disable warnings only for examples
set(AREG_OPT_DISABLE_WARN_EXAMPLES)
# Disable warnings only for generated codes
set(AREG_OPT_DISABLE_WARN_CODEGEN)
# Disable warnings only for thirdparty projects
set(AREG_OPT_DISABLE_WARN_THIRDPARTY)

# Debug is the only unoptimized configuration. MinSizeRel and RelWithDebInfo take the same
# sections, visibility and link time settings as Release.
set(AREG_BUILD_OPTIMIZED TRUE)
if ("${CMAKE_BUILD_TYPE}" STREQUAL "Debug")
    set(AREG_BUILD_OPTIMIZED FALSE)
endif()

# The optimization option Areg adds, empty when the caller already set one.
macro_optimization_option("${CMAKE_BUILD_TYPE}" AREG_OPTIMIZATION)

# Checking Compiler for adding corresponded tweaks and flags
if (CMAKE_CXX_COMPILER_ID MATCHES "Clang")

    include(${AREG_CMAKE_CONFIG_DIR}/clang.cmake)

elseif (CMAKE_COMPILER_IS_GNUCXX OR CMAKE_COMPILER_IS_GNUCC)

    include(${AREG_CMAKE_CONFIG_DIR}/gnu.cmake)

elseif (MSVC)

    include(${AREG_CMAKE_CONFIG_DIR}/msvc.cmake)

else()

    message(WARNING "Areg: >>> Unsupported compiler type may cause unpredicted results, use default GNU compiler settings and POSIX API")
    include(${AREG_CMAKE_CONFIG_DIR}/gnu.cmake)

endif()

# Compile without exceptions and RTTI. MSVC is excluded: its standard library is not
# supported without an exception handling model.
if (AREG_NO_EXCEPTIONS)
    if (MSVC)
        message(STATUS "Areg: >>> 'AREG_NO_EXCEPTIONS' is ignored, the MSVC standard library requires an exception handling model.")
    else()
        list(APPEND AREG_COMPILER_OPTIONS -fno-exceptions -fno-rtti)
    endif()
endif()

if (AREG_LOGGING)
    add_definitions(-DAREG_LOGGING=1)
else()
    add_definitions(-DAREG_LOGGING=0)
endif()

# -------------------------------------------------------
# Setup product paths
# -------------------------------------------------------

# The directory to output generated files
if ("${AREG_GENERATE_DIR}" STREQUAL "")
    set(AREG_GENERATE_DIR "${AREG_BUILD_DIR}/${AREG_GENERATE}")
endif()

# Binaries go to '<AREG_OUTPUT_DIR>/bin' and '<AREG_OUTPUT_DIR>/lib', the build directory when not set.
# The standard CMake output directories win when the caller sets them.
if ("${AREG_OUTPUT_DIR}" STREQUAL "")
    set(_areg_output "${CMAKE_BINARY_DIR}")
else()
    get_filename_component(_areg_output "${AREG_OUTPUT_DIR}" ABSOLUTE BASE_DIR "${CMAKE_BINARY_DIR}")
endif()
if ("${CMAKE_RUNTIME_OUTPUT_DIRECTORY}" STREQUAL "")
    set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${_areg_output}/bin")
endif()
if ("${CMAKE_LIBRARY_OUTPUT_DIRECTORY}" STREQUAL "")
    set(CMAKE_LIBRARY_OUTPUT_DIRECTORY "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}")
endif()
if ("${CMAKE_ARCHIVE_OUTPUT_DIRECTORY}" STREQUAL "")
    set(CMAKE_ARCHIVE_OUTPUT_DIRECTORY "${_areg_output}/lib")
endif()
unset(_areg_output)
set(AREG_BIN_DIR "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}")
set(AREG_LIB_DIR "${CMAKE_ARCHIVE_OUTPUT_DIRECTORY}")

# Make sure that the output directories are set for each configuration.
foreach( OUTPUTCONFIG ${CMAKE_CONFIGURATION_TYPES} )
    string( TOUPPER ${OUTPUTCONFIG} AREG_OUTPUTCONFIG )
    set( CMAKE_RUNTIME_OUTPUT_DIRECTORY_${AREG_OUTPUTCONFIG} ${CMAKE_RUNTIME_OUTPUT_DIRECTORY} )
    set( CMAKE_LIBRARY_OUTPUT_DIRECTORY_${AREG_OUTPUTCONFIG} ${CMAKE_LIBRARY_OUTPUT_DIRECTORY} )
    set( CMAKE_ARCHIVE_OUTPUT_DIRECTORY_${AREG_OUTPUTCONFIG} ${CMAKE_ARCHIVE_OUTPUT_DIRECTORY} )
endforeach( OUTPUTCONFIG CMAKE_CONFIGURATION_TYPES )

# Adding compile options
add_compile_options(${AREG_COMPILER_OPTIONS})

# Add include search paths
include_directories(BEFORE "${AREG_FRAMEWORK}" "${AREG_BUILD_DIR}" "${AREG_GENERATE_DIR}" "${AREG_THIRDPARTY}")

# Adding library search paths
link_directories(BEFORE "${CMAKE_LIBRARY_OUTPUT_DIRECTORY}" "${CMAKE_ARCHIVE_OUTPUT_DIRECTORY}")

# Pass -no_warning_for_no_symbols on macOS to suppress harmless warnings.
if (APPLE)
    set(CMAKE_C_ARCHIVE_CREATE   "<CMAKE_AR> Scr <TARGET> <LINK_FLAGS> <OBJECTS>")
    set(CMAKE_CXX_ARCHIVE_CREATE "<CMAKE_AR> Scr <TARGET> <LINK_FLAGS> <OBJECTS>")
    set(CMAKE_C_ARCHIVE_FINISH   "<CMAKE_RANLIB> -no_warning_for_no_symbols -c <TARGET>")
    set(CMAKE_CXX_ARCHIVE_FINISH "<CMAKE_RANLIB> -no_warning_for_no_symbols -c <TARGET>")
endif()

if (NOT DEFINED CMAKE_EXECUTABLE_SUFFIX OR "${CMAKE_EXECUTABLE_SUFFIX}" STREQUAL "")
    if (AREG_PLATFORM_MACOS)
        # Only for macOS
        set(CMAKE_EXECUTABLE_SUFFIX ".mac")
    elseif ((UNIX) AND (NOT CYGWIN) AND (NOT MINGW))
        # Only for Linux
        set(CMAKE_EXECUTABLE_SUFFIX ".elf")
    endif()
endif() 

set(COMMON_COMPILE_DEF)
if(AREG_LIB_TYPE MATCHES "static")
    set(COMMON_COMPILE_DEF IMP_AREG_LIB)
else()
    set(COMMON_COMPILE_DEF IMP_AREG_DLL)
endif()

find_package(Java COMPONENTS Runtime)
if (NOT ${Java_FOUND})
    find_package(Java COMPONENTS Development)
endif()

# Short-lived JVM options for the code generator, probed once. 
# Empty if the runtime rejects them: an unknown -XX option stops the JVM instead of warning.
set(AREG_JAVA_FAST_OPT "")
if (Java_FOUND)
    execute_process(COMMAND ${Java_JAVA_EXECUTABLE} -XX:TieredStopAtLevel=1 -XX:+UseSerialGC -version
                    OUTPUT_QUIET ERROR_QUIET RESULT_VARIABLE _java_fast)
    if (_java_fast EQUAL 0)
        set(AREG_JAVA_FAST_OPT -XX:TieredStopAtLevel=1 -XX:+UseSerialGC)
    endif()
    unset(_java_fast)
endif()

# GoogleTest is never installed with areg
if (AREG_INSTALL)
    option(INSTALL_GTEST "Disable Googletest installation" OFF)
endif()
