# ###########################################################################
# Areg CMake functions
# Copyright 2022-2026 Aregtech (Artak Avetyan)
# ###########################################################################

# ---------------------------------------------------------------------------
# Function ...: aregCheckCxxStandard
# Purpose ....: Validates and sets C++ standard compatibility.
#               The variable 'AREG_CXX_STANDARD' must be defined before calling this function.
# Details ....: Sets `CMAKE_CXX_STANDARD` in the caller to `AREG_CXX_STANDARD` when it is not set,
#               and warns when it is set lower.
# Usage ......: aregCheckCxxStandard()
# ---------------------------------------------------------------------------
function(aregCheckCxxStandard)

    # Ensure that the required 'AREG_CXX_STANDARD' variable is defined.
    if (DEFINED AREG_CXX_STANDARD)
        # If 'CMAKE_CXX_STANDARD' is not set, assign 'AREG_CXX_STANDARD' to it.
        if (NOT DEFINED CMAKE_CXX_STANDARD)
            set(CMAKE_CXX_STANDARD          ${AREG_CXX_STANDARD} PARENT_SCOPE)

            # ###################################################################
            # Do not disable extensions if googletest compilation is included.
            # It causes googletest compilation due to using non-standard POSIX API use
            # like 'fileno', 'fdopen' and 'mkstemp' method calls.
            # ###################################################################
            # set(CMAKE_CXX_EXTENSIONS        OFF)
            # set(CMAKE_CXX_STANDARD_REQUIRED ON)
            # ###################################################################

            # If the current C++ standard is less than the required 'AREG_CXX_STANDARD', issue a warning.
        elseif(${CMAKE_CXX_STANDARD} LESS ${AREG_CXX_STANDARD})
            message(WARNING "Areg: >>> Areg requires C++${AREG_CXX_STANDARD} or higher, \
                            current version is C++${CMAKE_CXX_STANDARD}. \
                            To avoid compilation errors, set 'CMAKE_CXX_STANDARD' to ${AREG_CXX_STANDARD}. \
                            Example: 'set(CMAKE_CXX_STANDARD ${AREG_CXX_STANDARD})'")
        endif()
    else()
        message(WARNING "Areg: >>> Cannot check and set C++ standard, variable 'AREG_CXX_STANDARD' is not defined.")
    endif()

endfunction(aregCheckCxxStandard)

# ---------------------------------------------------------------------------
# Function ...: aregNormalizePath
# Purpose ....: Normalizes Windows paths to Cygwin format if applicable.
# Note .......: This function does not address OS-specific path separator issues.
# Parameters .: ${normal_path} [out] -- Name of variable to hold normalized path.
#               ${os_path}     [in]  -- The Windows-specific path to normalize.
# Usage ......: aregNormalizePath(<out-var> <windows-path>)
# Example ....: aregNormalizePath(_norm_path "c:/path/to/my/directory")
# ---------------------------------------------------------------------------
function(aregNormalizePath normal_path os_path)
    if (CYGWIN)
        execute_process(COMMAND cygpath.exe -m "${os_path}" OUTPUT_VARIABLE _normalized_path OUTPUT_STRIP_TRAILING_WHITESPACE)
        set(${normal_path} "${_normalized_path}" PARENT_SCOPE)
    else()
        set(${normal_path} "${os_path}" PARENT_SCOPE)
    endif()
endfunction(aregNormalizePath)

# ---------------------------------------------------------------------------
# Function ...: aregCMakePath
# Purpose ....: The counterpart of 'aregNormalizePath'. Converts a path back into the
#               form CMake itself works with.
# Note .......: Under Cygwin a path that starts with a drive letter is understood by the
#               compilers and by the Windows tools, but not by CMake: file(GLOB) and the
#               other commands that take a path apart read it as a relative path. Only a
#               drive letter path is converted, and only under Cygwin.
# Parameters .: ${cmake_path} [out] -- Name of variable to hold the converted path.
#               ${any_path}   [in]  -- The path to convert.
# Usage ......: aregCMakePath(<out-var> <path>)
# ---------------------------------------------------------------------------
function(aregCMakePath cmake_path any_path)
    if (CYGWIN AND "${any_path}" MATCHES "^[A-Za-z]:")
        execute_process(COMMAND cygpath.exe -u "${any_path}" OUTPUT_VARIABLE _converted_path OUTPUT_STRIP_TRAILING_WHITESPACE)
        set(${cmake_path} "${_converted_path}" PARENT_SCOPE)
    else()
        set(${cmake_path} "${any_path}" PARENT_SCOPE)
    endif()
endfunction(aregCMakePath)

# ---------------------------------------------------------------------------
# Function ...: aregAbsolutePath
# Purpose ....: Makes a path absolute and leaves one that already is alone. A relative path is
#               taken from ${base_dir}.
# Parameters .: ${abs_path} [out] -- Name of variable to hold the absolute path.
#               ${any_path} [in]  -- The path to convert.
#               ${base_dir} [in]  -- The directory a relative path is taken from.
# Usage ......: aregAbsolutePath(<out-var> <path> <base-dir>)
# ---------------------------------------------------------------------------
function(aregAbsolutePath abs_path any_path base_dir)
    set(_abs_path "${any_path}")
    cmake_path(IS_ABSOLUTE _abs_path _path_is_absolute)
    if (NOT _path_is_absolute)
        cmake_path(ABSOLUTE_PATH _abs_path BASE_DIRECTORY "${base_dir}" NORMALIZE)
    endif()
    set(${abs_path} "${_abs_path}" PARENT_SCOPE)
endfunction(aregAbsolutePath)

# ---------------------------------------------------------------------------
# Function ...: aregDocumentKey
# Purpose ....: Turns the path of a model document into a stable key, so that the same
#               document reached by two different calls -- once because the user named it,
#               once because another document imports it -- is recognized as one document.
#               Used only as the tail of a global property name, never as a path.
# Note .......: Compared case-insensitively on Windows and case-sensitively everywhere else.
# Parameters .: ${doc_key}  [out] -- Name of variable to hold the key.
#               ${doc_path} [in]  -- Path of the model document.
# Usage ......: aregDocumentKey(<out-var> <document-path>)
# ---------------------------------------------------------------------------
function(aregDocumentKey doc_key doc_path)
    file(TO_CMAKE_PATH "${doc_path}" _doc_key_path)
    if (WIN32)
        string(TOLOWER "${_doc_key_path}" _doc_key_path)
    endif()
    string(MAKE_C_IDENTIFIER "${_doc_key_path}" _doc_key_value)
    set(${doc_key} "${_doc_key_value}" PARENT_SCOPE)
endfunction(aregDocumentKey)

# Read-only variable of 32-bit 'x86' processor name
set(_proc_x86   "i386")
# Read-only variable of 64-bit 'x64' processor name
set(_proc_x64   "x86_64")
# Read-only variable of 32-bit 'arm' processor name
set(_proc_arm32 "ARM")
# Read-only variable of 64-bit 'aarch64' processor name
set(_proc_arm64 "AARCH64")

# ---------------------------------------------------------------------------
# Function ....: aregGetProcessor
# Purpose .....: Detects and validates a processor architecture from an input name.
#                Matches the provided name against a predefined list of supported
#                architectures and retrieves:
#                  - The canonical architecture name.
#                  - The bitness (32-bit or 64-bit).
#                The processor and bitness variables are left untouched when the name is unknown.
# Parameters ...: ${processor_name} [in]   -- The input processor architecture name to validate.
#                 ${var_processor}  [out]  -- The canonical name of the processor architecture (if supported).
#                 ${var_bitness}    [out]  -- The bitness (32/64) of the processor.
#                 ${var_found}      [out]  -- Boolean flag indicating whether the processor is supported (TRUE/FALSE).
# Usage ........: aregGetProcessor(<processor_name> <var_processor> <var_bitness> <var_found>)
# Example ......:
#   aregGetProcessor("arm64" AREG_ARCH AREG_BITNESS _entry_found)
# ---------------------------------------------------------------------------
function(aregGetProcessor processor_name var_processor var_bitness var_found)
    set(_gp_found FALSE)
    string(TOLOWER "${processor_name}" _gp_name)
    set(_gp_list    "x86|${_proc_x86}|32"
                    "i386|${_proc_x86}|32"
                    "i486|${_proc_x86}|32"
                    "i686|${_proc_x86}|32"
                    "x64|${_proc_x64}|64"
                    "x86_64|${_proc_x64}|64"
                    "x86-64|${_proc_x64}|64"
                    "amd64|${_proc_x64}|64"
                    "ia64|${_proc_x64}|64"
                    "arm|${_proc_arm32}|32"
                    "arm32|${_proc_arm32}|32"
                    "armv7|${_proc_arm32}|32"
                    "arm64|${_proc_arm64}|64"
                    "aarch64|${_proc_arm64}|64"
    )

    foreach(_gp_entry IN LISTS _gp_list)
        string(REPLACE "|" ";" _gp_entry "${_gp_entry}")
        list(GET _gp_entry 0 _gp_arch)
        if ("${_gp_arch}" STREQUAL "${_gp_name}")
            list(GET _gp_entry 1 _gp_proc)
            list(GET _gp_entry 2 _gp_bits)
            set(_gp_found TRUE)
            break()
        endif()
    endforeach()

    if (_gp_found)
        set(${var_processor} "${_gp_proc}" PARENT_SCOPE)
        set(${var_bitness}   "${_gp_bits}" PARENT_SCOPE)
    endif()
    set(${var_found} ${_gp_found} PARENT_SCOPE)
endfunction(aregGetProcessor)

# ---------------------------------------------------------------------------
# Function .....: aregCheckModuleArchitecture
# Purpose ......: Validates whether a given binary module (executable or library)
#                 matches the specified processor architecture. The validation
#                 uses object dumping tools to analyze the module. Typically,
#                 this function is invoked after identifying a package or library.
#
# Parameters ...: ${path_module}    [in]  -- Full path to the binary module (executable, shared, or static library).
#                 ${target_name}    [in]  -- Target name, typically the same as AREG_TARGET.
#                 ${target_proc}    [in]  -- Target processor architecture to validate.
#                 ${var_compatible} [out] -- Boolean variable set to TRUE if the binary is compatible with the target processor, FALSE otherwise.
#
# Usage ........: aregCheckModuleArchitecture(<path_to_binary> <target_name> <target_processor> <output_compatibility_var>)
# Example ......:
#   aregCheckModuleArchitecture("/usr/lib/i386-linux-gnu/sqlite3.so" "i386-linux-gnu" i386 _is_compatible)
# ---------------------------------------------------------------------------
function(aregCheckModuleArchitecture path_module target_name target_proc var_compatible)
    message(STATUS "Areg: >>> Validating binary '${path_module}' for compatibility with processor '${target_proc}'")

    # Determine the appropriate objdump command
    if (NOT "${CMAKE_OBJDUMP}" STREQUAL "")
        set(_objdump "${CMAKE_OBJDUMP}")
    else()
        set(_objdump "${target_name}-objdump")
    endif()

    set(_compatible FALSE)
    # Check existence of the binary and objdump tool
    if (EXISTS "${path_module}")

        set(_tool_exists FALSE)
        set(_data "")
        if (APPLE)
            # Check if it's a .tbd file (text-based stub) - these are multi-arch by design
            set(_module_path "${path_module}")
            cmake_path(GET _module_path EXTENSION _file_ext)
            if ("${_file_ext}" STREQUAL ".tbd")
                # .tbd files are text-based stubs provided by Apple's SDK.
                set(_compatible TRUE)
                message(STATUS "Areg: >>> File '${path_module}' is a macOS stub library (.tbd), assuming compatible")
            else()
                # Use lipo for actual Mach-O binaries
                # lipo output: "Non-fat file: /path is architecture: arm64" or
                #              "Architectures in the fat file: /path are: x86_64 arm64"
                execute_process(
                    COMMAND lipo -info "${path_module}"
                    OUTPUT_VARIABLE _data
                    OUTPUT_STRIP_TRAILING_WHITESPACE
                    ERROR_QUIET
                    RESULT_VARIABLE _lipo_result
                )
                if (_lipo_result EQUAL 0)
                    set(_tool_exists TRUE)
                endif()
            endif()

        elseif (EXISTS "${_objdump}")
            # A GNU ld script (INPUT or GROUP) is text; check the first library it names instead.
            set(_module_binary "${path_module}")
            file(READ "${path_module}" _module_head LIMIT 512)
            if ("${_module_head}" MATCHES "(INPUT|GROUP)[ \t]*\\([ \t]*([^ \t\r\n()]+)")
                set(_script_lib "${CMAKE_MATCH_2}")
                if (NOT "${_script_lib}" MATCHES "^-l")
                    if (NOT IS_ABSOLUTE "${_script_lib}")
                        get_filename_component(_script_dir "${path_module}" DIRECTORY)
                        set(_script_lib "${_script_dir}/${_script_lib}")
                    endif()
                    if (EXISTS "${_script_lib}")
                        set(_module_binary "${_script_lib}")
                        message(STATUS "Areg: >>> '${path_module}' is a linker script, validating '${_module_binary}'")
                    endif()
                endif()
            endif()

            set(_tool_exists TRUE)
            execute_process(
                COMMAND bash -c "${_objdump} -f ${_module_binary} | grep ^architecture | cut -d' ' -f2 | sort -u"
                OUTPUT_VARIABLE _data
                OUTPUT_STRIP_TRAILING_WHITESPACE
                ERROR_QUIET
            )
        endif()

        if (_tool_exists)
            set(_proc "")
            aregGetProcessor("${target_proc}" _proc _bitness _found)
            set(_pos -1)
            # Match the processor type with extracted architecture
            if ("${_proc}" STREQUAL "${_proc_x86}")
                string(FIND "${_data}" "x86_64" _pos)
                if (_pos EQUAL -1)
                    string(FIND "${_data}" "x86-64" _pos)
                endif()
                if (_pos EQUAL -1)
                    string(FIND "${_data}" "i386" _pos)
                endif()
                # For x86 (32-bit), exclude if x86_64 is found
                if (_pos GREATER -1)
                    string(FIND "${_data}" "x86_64" _pos64)
                    string(FIND "${_data}" "x86-64" _pos64_alt)
                    if ((_pos64 GREATER -1) OR (_pos64_alt GREATER -1))
                        set(_pos -1)
                    endif()
                endif()
            elseif ("${_proc}" STREQUAL "${_proc_x64}")
                string(FIND "${_data}" "x86_64" _pos)
                if (_pos EQUAL -1)
                    string(FIND "${_data}" "x86-64" _pos)
                endif()
            elseif ("${_proc}" STREQUAL "${_proc_arm32}")
                string(FIND "${_data}" "arm" _pos)
                # Exclude arm64
                if (_pos GREATER -1)
                    string(FIND "${_data}" "arm64" _pos64)
                    if (_pos64 GREATER -1)
                        set(_pos -1)
                    endif()
                endif()
            elseif ("${_proc}" STREQUAL "${_proc_arm64}")
                # macOS uses "arm64", Linux uses "AARCH64" or "aarch64"
                string(FIND "${_data}" "arm64" _pos)
                if (_pos EQUAL -1)
                    string(FIND "${_data}" "AARCH64" _pos)
                endif()
                if (_pos EQUAL -1)
                    string(FIND "${_data}" "aarch64" _pos)
                endif()
            else()
                string(FIND "${_data}" "${_proc}" _pos)
            endif()

            # Set compatibility flag based on architecture match
            if (_pos GREATER -1)
                set(_compatible TRUE)
            else()
                message(WARNING "Areg: >>> Binary '${path_module}' is NOT compatible with target processor '${target_proc}'. Detected: '${_data}'")
            endif()
        elseif (AREG_PLATFORM_WINDOWS)
            set(_compatible TRUE)
        endif()

    elseif (AREG_PLATFORM_WINDOWS)
        set(_compatible TRUE)
    endif()

    set(${var_compatible} ${_compatible} PARENT_SCOPE)
endfunction(aregCheckModuleArchitecture)

# ---------------------------------------------------------------------------
# Function ....: aregFindGTestPackage
# Purpose .....: Locates the Google Test (GTest) package, including its header files and libraries.
#                Sets output variables with the include directory and library paths if found.
#                The imported GTest targets are created in the calling directory.
# Parameters ...: ${var_include} [out] -- Variable to store the path to the directory containing GTest header files.
#                 ${var_library} [out] -- Variable to store the full paths to the GTest libraries.
#                 ${var_found}   [out] -- Variable to indicate whether the GTest package was successfully located (TRUE/FALSE).
# Usage ........: aregFindGTestPackage(<gtest-include-var> <gtest-library-var> <gtest-found-flag-var>)
# Example ......:
#   aregFindGTestPackage(GTEST_INCLUDE GTEST_LIB GTEST_FOUND)
# ---------------------------------------------------------------------------
function(aregFindGTestPackage var_include var_library var_found)
    set(_gtest_found FALSE)
    unset(${var_include} PARENT_SCOPE)
    unset(${var_library} PARENT_SCOPE)

    include(FindGTest)
    if (GTest_FOUND)
        set(${var_library} "${GTEST_LIBRARIES}" PARENT_SCOPE)
        set(${var_include} "${GTEST_INCLUDE_DIRS}" PARENT_SCOPE)
        if (NOT EXISTS "${GTEST_LIBRARIES}")
            get_target_property(_gtest_location GTest::gtest LOCATION)
            if (NOT _gtest_location)
                get_target_property(_gtest_location GTest::gtest IMPORTED_LOCATION)
                if (NOT _gtest_location)
                    get_target_property(_gtest_location GTest::GTest LOCATION)
                    if (NOT _gtest_location)
                        get_target_property(_gtest_location GTest::GTest IMPORTED_LOCATION)
                    endif()
                endif()
            endif()
        else()
            set(_gtest_location "${GTEST_LIBRARIES}")
        endif()

        if (EXISTS "${_gtest_location}")
            aregCheckModuleArchitecture("${_gtest_location}" "${AREG_TARGET}" "${AREG_ARCH}" _gtest_found)
        else()
            set(_gtest_found TRUE)
        endif()
    endif()

    set(${var_found} ${_gtest_found} PARENT_SCOPE)
endfunction(aregFindGTestPackage)

# ---------------------------------------------------------------------------
# Function ....: aregFindSQLitePackage
# Purpose .....: Locates the SQLite3 package, including its header files and libraries.
#                Sets output variables with the include directory and library paths if found.
#                The imported SQLite target is created in the calling directory.
# Parameters ...: ${var_include} [out] -- Variable to store the path to the directory containing SQLite3 header files.
#                 ${var_library} [out] -- Variable to store the full path to the SQLite3 library file(s).
#                 ${var_found}   [out] -- Variable to indicate whether the SQLite3 package was successfully located (TRUE/FALSE).
# Usage ........: aregFindSQLitePackage(<sqlite3-include-var> <sqlite3-library-var> <sqlite3-found-flag-var>)
# Example ......:
#   aregFindSQLitePackage(SQLITE_INCLUDE SQLITE_LIB SQLITE_FOUND)
# ---------------------------------------------------------------------------
function(aregFindSQLitePackage var_include var_library var_found)
    set(_sqlite_found FALSE)
    unset(${var_include} PARENT_SCOPE)
    unset(${var_library} PARENT_SCOPE)

    include(FindSQLite3)
    if (SQLite3_FOUND)
        set(${var_library} "${SQLite3_LIBRARIES}" PARENT_SCOPE)
        set(${var_include} "${SQLite3_INCLUDE_DIRS}" PARENT_SCOPE)
        aregCheckModuleArchitecture("${SQLite3_LIBRARY}" "${AREG_TARGET}" "${AREG_ARCH}" _sqlite_found)
    endif()

    set(${var_found} ${_sqlite_found} PARENT_SCOPE)
endfunction(aregFindSQLitePackage)

# ---------------------------------------------------------------------------
# Function ...: aregCreateOption
# Purpose ....: Creates a boolean cache variable with a default value.
# Parameters .: ${var_name}     [out] -- Name of the boolean variable.
#               ${var_value}    [in]  -- Default value if the variable is not yet defined.
#               ${var_describe} [in]  -- Description of the variable for the CMake cache.
# Usage ......: aregCreateOption(<name-var> <default-value> <describe>)
# Example ....: aregCreateOption(AREG_LOGGING ON "Compile with logs")
# ---------------------------------------------------------------------------
function(aregCreateOption var_name var_value var_describe)
    if (NOT DEFINED ${var_name})
        option(${var_name} "${var_describe}" ${var_value})
    else()
        option(${var_name} "${${var_name}}" ${var_value})
    endif()
endfunction(aregCreateOption)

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
# Function ...: aregAddSource
# Purpose ....: Appends existing source files to a list, each taken relative to a base directory.
#               Stops the configuration if a file does not exist.
# Parameters .: ${result_list}  -- Name of the list variable to append the source files to.
#               ${src_base_dir} -- Base directory of the source files.
#               ${ARGN}         -- List of source files, relative to the base directory.
# Usage ......: aregAddSource(<src-list-var> <base-dirpath> <files>)
# Example ....:
#       set(aregextend_SRC)
#       aregAddSource(aregextend_SRC "${AREG_FRAMEWORK}" aregextend/db/private/LogSqliteDatabase.cpp ...)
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
# Function ...: aregParseArguments
# Purpose ....: Sorts a mixed list into source files, libraries and resources, and appends
#               each to its list:
#                 - a CMake target is a library;
#                 - a file with a library extension ('.a', '.lib', '.so', '.dylib') is a library;
#                 - an existing file is a source, a '.rc' file is a resource as well;
#                   a relative path is taken from the directory of the calling CMakeLists.txt,
#                   then from the current source directory;
#                 - a generator expression, or a path with an extension that does not exist yet,
#                   is passed on as a source, and CMake reports it if it is never created;
#                 - anything else stops the configuration: a library target must be declared
#                   before the target that links it.
# Parameters .: ${res_sources}   [out]  -- Name of the list variable to append the source files to.
#               ${res_libs}      [out]  -- Name of the list variable to append the libraries to.
#               ${res_resources} [out]  -- Name of the list variable to append the resource files ('*.rc') to.
#               ${ARGN}          [in]   -- List of files, libraries, or resources to categorize.
#
# Usage ......: aregParseArguments(<sources-var> <libs-var> <resources-var> <sources-targets-resources>)
# Example ....:
#   aregParseArguments(src_files lib_targets res_files my_lib src/main.cpp src/object.cpp res/resource.rc)
# ---------------------------------------------------------------------------
function(aregParseArguments res_sources res_libs res_resources)
    set(_pa_sources   "${${res_sources}}")
    set(_pa_libs      "${${res_libs}}")
    set(_pa_resources "${${res_resources}}")

    foreach(_item IN LISTS ARGN)
        if ("${_item}" STREQUAL "")
            continue()
        endif()

        if (TARGET "${_item}")
            list(APPEND _pa_libs "${_item}")
            continue()
        endif()

        if ("${_item}" MATCHES "^\\$<")
            list(APPEND _pa_sources "${_item}")
            continue()
        endif()

        set(_full_path "")
        if (IS_ABSOLUTE "${_item}")
            set(_full_path "${_item}")
        elseif (EXISTS "${CMAKE_CURRENT_LIST_DIR}/${_item}")
            set(_full_path "${CMAKE_CURRENT_LIST_DIR}/${_item}")
        elseif (EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/${_item}")
            set(_full_path "${CMAKE_CURRENT_SOURCE_DIR}/${_item}")
        endif()

        if ("${_item}" MATCHES "\\.(a|lib|so|dylib|tbd)$" OR "${_item}" MATCHES "\\.so\\.[0-9.]+$")
            if ("${_full_path}" STREQUAL "")
                list(APPEND _pa_libs "${_item}")
            else()
                list(APPEND _pa_libs "${_full_path}")
            endif()
        elseif (NOT "${_full_path}" STREQUAL "" AND EXISTS "${_full_path}")
            list(APPEND _pa_sources "${_full_path}")
            if ("${_full_path}" MATCHES "\\.rc$")
                list(APPEND _pa_resources "${_full_path}")
            endif()
        elseif ("${_item}" MATCHES "\\.[A-Za-z0-9_+]+$")
            list(APPEND _pa_sources "${_item}")
        else()
            message(FATAL_ERROR "Areg: >>> '${_item}' is neither a target nor a file. A library target must be declared before the target that links it, stopping.")
        endif()
    endforeach()

    set(${res_sources}   "${_pa_sources}"   PARENT_SCOPE)
    set(${res_libs}      "${_pa_libs}"      PARENT_SCOPE)
    set(${res_resources} "${_pa_resources}" PARENT_SCOPE)
endfunction(aregParseArguments)

# ---------------------------------------------------------------------------
# Function ...: aregGuessProcessorArchitecture
# Purpose ....: If possible, detects the processor architecture and bitness by given compiler path.
#               Both variables are left untouched when the path names no known processor.
# Parameters .: ${compiler_path}    [in]   -- Path of the cross-compiler.
#               ${target_processor} [out]  -- Name of variable to store the CPU type.
#               ${target_bitness}   [out]  -- Name of variable to store bitness.
#
# Usage ......: aregGuessProcessorArchitecture(<compiler-path> <processor-var> <bitness-var>)
# Example ....:
#   aregGuessProcessorArchitecture("arm-linux-gnueabihf-g++" cpu_architect cpu_bitness)
# ---------------------------------------------------------------------------
function(aregGuessProcessorArchitecture compiler_path target_processor target_bitness)
    foreach(_entry "arm;${_proc_arm32};32" "aarch64;${_proc_arm64};64")
        list(GET _entry 0 _proc)
        list(GET _entry 1 _arch)
        list(GET _entry 2 _bits)
        string(FIND "${compiler_path}" ${_proc} _proc_pos)
        if (_proc_pos GREATER -1)
            set(${target_processor} ${_arch} PARENT_SCOPE)
            set(${target_bitness}   ${_bits} PARENT_SCOPE)
            break()
        endif()
    endforeach()
endfunction(aregGuessProcessorArchitecture)

# ---------------------------------------------------------------------------
# Function ...: aregSystemBitness
# Purpose ....: Extracts the system default bitness. The function always sets a usable
#               value, it never leaves the variable empty.
# Parameters  : ${var_bitness} [out] -- The name of variable to set the bitness.
# Usage ......: aregSystemBitness(<var-name>)
# Example ....:
#   aregSystemBitness(_sys_bitness)
# Note .......: Three sources are consulted, in this order, and the first that answers
#               wins:
#                 1. CMAKE_SIZEOF_VOID_P -- the result of the compiler ABI detection,
#                    which may be undefined, for example with a Cygwin toolchain.
#                 2. The name of the target architecture, which carries the bitness.
#                 3. The architecture of the machine that runs CMake, defaulting to 64.
# ---------------------------------------------------------------------------
function(aregSystemBitness var_bitness)
    # 8 bytes ==> 64-bits (x64) and 4 bytes ==> 32-bit (x86)
    set(_bitness 0)
    if (DEFINED CMAKE_SIZEOF_VOID_P AND NOT "${CMAKE_SIZEOF_VOID_P}" STREQUAL "")
        if (CMAKE_SIZEOF_VOID_P EQUAL 8)
            set(_bitness 64)
        elseif (CMAKE_SIZEOF_VOID_P EQUAL 4)
            set(_bitness 32)
        endif()
    endif()

    if ("${_bitness}" STREQUAL "0")
        # The compiler did not report the size of a pointer, use the target architecture.
        set(_bitness_arch "${AREG_ARCH}")
        if ("${_bitness_arch}" STREQUAL "")
            set(_bitness_arch "${CMAKE_SYSTEM_PROCESSOR}")
        endif()

        set(_bitness_value 0)
        aregGetProcessor("${_bitness_arch}" _bitness_proc _bitness_value _bitness_found)
        if (_bitness_found)
            set(_bitness ${_bitness_value})
        endif()
    endif()

    if ("${_bitness}" STREQUAL "0")
        # The last source is the machine that runs CMake, with 64 as the fallback.
        set(_bitness_value 0)
        aregGetProcessor("${CMAKE_HOST_SYSTEM_PROCESSOR}" _bitness_proc _bitness_value _bitness_found)
        if (_bitness_found)
            set(_bitness ${_bitness_value})
        else()
            set(_bitness 64)
            # Before 'project()' none of the three sources exists yet and the value is a
            # placeholder that 'common.cmake' replaces once the compiler is known. Only a
            # known host that stays unresolved is reported.
            if (NOT "${CMAKE_HOST_SYSTEM_PROCESSOR}" STREQUAL "")
                message(WARNING "Areg: >>> Neither the compiler nor the architecture '${AREG_ARCH}' reported the bitness, assuming ${_bitness}-bit")
            endif()
        endif()
    endif()

    set(${var_bitness} ${_bitness} PARENT_SCOPE)
endfunction(aregSystemBitness)

# ---------------------------------------------------------------------------
# Function ...: aregCompilerProcessor
# Purpose ....: Sets the processor and the bitness the compiler builds for. Called after
#               'project()', when CMake has probed the compiler.
# Parameters .: ${var_arch}    [out] -- Name of the variable to set the processor, like 'x86_64'.
#               ${var_bitness} [out] -- Name of the variable to set the bitness, 32 or 64.
# Usage ......: aregCompilerProcessor(<arch-var> <bitness-var>)
# Note .......: The sources are, in this order: the target of MSVC and clang-cl, the macOS
#               architecture, the compiler target triple, the name of a cross compiler, and the
#               system processor. The size of a pointer then selects the 32-bit or the 64-bit
#               variant, which is what '-m32' changes.
# ---------------------------------------------------------------------------
function(aregCompilerProcessor var_arch var_bitness)
    set(_cp_name "")
    if (NOT "${MSVC_CXX_ARCHITECTURE_ID}" STREQUAL "")
        set(_cp_name "${MSVC_CXX_ARCHITECTURE_ID}")
    elseif (APPLE AND NOT "${CMAKE_OSX_ARCHITECTURES}" STREQUAL "")
        list(GET CMAKE_OSX_ARCHITECTURES 0 _cp_name)
    elseif (NOT "${CMAKE_CXX_COMPILER_TARGET}" STREQUAL "")
        string(REGEX MATCH "^[^-]+" _cp_name "${CMAKE_CXX_COMPILER_TARGET}")
    else()
        cmake_path(GET CMAKE_CXX_COMPILER FILENAME _cp_file)
        aregGuessProcessorArchitecture("${_cp_file}" _cp_name _cp_bits)
        if ("${_cp_name}" STREQUAL "")
            set(_cp_name "${CMAKE_SYSTEM_PROCESSOR}")
        endif()
    endif()

    aregGetProcessor("${_cp_name}" _cp_arch _cp_bitness _cp_found)
    if (NOT _cp_found)
        set(_cp_arch "${_cp_name}")
        set(_cp_bitness 0)
    endif()

    if (CMAKE_SIZEOF_VOID_P EQUAL 4)
        set(_cp_bitness 32)
        if ("${_cp_arch}" STREQUAL "${_proc_x64}")
            set(_cp_arch "${_proc_x86}")
        elseif ("${_cp_arch}" STREQUAL "${_proc_arm64}")
            set(_cp_arch "${_proc_arm32}")
        endif()
    elseif (CMAKE_SIZEOF_VOID_P EQUAL 8)
        set(_cp_bitness 64)
        if ("${_cp_arch}" STREQUAL "${_proc_x86}")
            set(_cp_arch "${_proc_x64}")
        endif()
    elseif ("${_cp_bitness}" STREQUAL "0")
        # The bitness fallback reads the processor under the caller's variable name.
        set(${var_arch} "${_cp_arch}")
        aregSystemBitness(_cp_bitness)
    endif()

    set(${var_arch}    "${_cp_arch}"    PARENT_SCOPE)
    set(${var_bitness} "${_cp_bitness}" PARENT_SCOPE)
endfunction(aregCompilerProcessor)

# ---------------------------------------------------------------------------
# Function ....: aregDefaultTargetMode
# Purpose .....: Finds the default compiler target of a processor architecture, and how the
#                target variable is changed: 'SET' to the found value, 'CLEAR' to unset it, or
#                'KEEP' to leave it as it is when the platform has no default for the processor.
# Parameters ...: ${target_processor} [in]  -- The target processor architecture (e.g., AARCH64, X86_64).
#                 ${var_target}       [out] -- Variable to store the compiler target, set only with 'SET'.
#                 ${var_mode}         [out] -- Variable to store 'SET', 'CLEAR' or 'KEEP'.
# Usage ........: aregDefaultTargetMode(<target-processor> <target-var> <mode-var>)
# ---------------------------------------------------------------------------
function(aregDefaultTargetMode target_processor var_target var_mode)
    set(_proc "")
    aregGetProcessor("${target_processor}" _proc _bitness _found)
    set(_dt_mode KEEP)
    set(_dt_value "")
    if ("${_proc}" STREQUAL "")
        set(_dt_mode CLEAR)
    elseif (UNIX AND NOT APPLE)
        if ("${_proc}" MATCHES "${_proc_x64}")
            set(_dt_value x86_64-linux-gnu)
        elseif ("${_proc}" MATCHES "${_proc_x86}")
            set(_dt_value i386-linux-gnu)
        elseif ("${_proc}" MATCHES "${_proc_arm64}")
            set(_dt_value aarch64-linux-gnu)
        elseif ("${_proc}" MATCHES "${_proc_arm32}")
            set(_dt_value arm-linux-gnueabihf)
        endif()
    elseif (APPLE)
        if ("${_proc}" MATCHES "${_proc_x64}")
            set(_dt_value x86_64-apple-darwin)
        elseif ("${_proc}" MATCHES "${_proc_arm64}")
            set(_dt_value arm64-apple-darwin)
        endif()
    elseif (MSVC)
        # clang-cl takes the target as a triple, cl has no target option.
        if ("${CMAKE_CXX_COMPILER_ID}" MATCHES "Clang")
            if ("${_proc}" MATCHES "${_proc_x64}")
                set(_dt_value x86_64-pc-windows-msvc)
            elseif ("${_proc}" MATCHES "${_proc_x86}")
                set(_dt_value i686-pc-windows-msvc)
            endif()
        elseif ("${_proc}" MATCHES "${_proc_x64}")
            set(_dt_value x64)
        elseif ("${_proc}" MATCHES "${_proc_x86}")
            set(_dt_value "win32")
        endif()
    elseif(CYGWIN)
        if ("${_proc}" MATCHES "${_proc_x64}")
            set(_dt_value "x86_64-pc-cygwin")
        elseif ("${_proc}" MATCHES "${_proc_x86}")
            set(_dt_value "i386-pc-cygwin")
        endif()
    elseif(MINGW)
        if ("${_proc}" MATCHES "${_proc_x64}")
            set(_dt_value "x86_64-w64-mingw32")
        elseif ("${_proc}" MATCHES "${_proc_x86}")
            set(_dt_value "i686-w64-mingw32")
        endif()
    else()
        set(_dt_mode CLEAR)
    endif()

    if (NOT "${_dt_value}" STREQUAL "")
        set(_dt_mode SET)
    endif()
    set(${var_target} "${_dt_value}" PARENT_SCOPE)
    set(${var_mode}   "${_dt_mode}"  PARENT_SCOPE)
endfunction(aregDefaultTargetMode)

# ---------------------------------------------------------------------------
# Function ....: aregDefaultTarget
# Purpose .....: Configures the default compiler target based on the specified processor architecture.
#                The configured target is also used to determine the library architecture for linking.
#                The variable is unset for an unknown processor, and left as it is when the
#                platform has no default target for the processor.
# Parameters ...: ${target_processor} [in]  -- The target processor architecture (e.g., AARCH64, X86_64).
#                 ${var_name_target}  [out] -- Variable to store the determined compiler target.
# Usage ........: aregDefaultTarget(<target-processor> <compiler-target-var>)
# Example ......:
#   aregDefaultTarget(AARCH64 AREG_TARGET)
# ---------------------------------------------------------------------------
function(aregDefaultTarget target_processor var_name_target)
    aregDefaultTargetMode("${target_processor}" _target_value _target_mode)
    if ("${_target_mode}" STREQUAL "SET")
        set(${var_name_target} "${_target_value}" PARENT_SCOPE)
    elseif ("${_target_mode}" STREQUAL "CLEAR")
        unset(${var_name_target} PARENT_SCOPE)
    endif()
endfunction(aregDefaultTarget)

# ---------------------------------------------------------------------------
# Function ....: aregSetupCompilersData
# Purpose .....: Detects and configures compiler attributes including family, short name, paths,
#                target, processor architecture, and application bitness.
#                When the compiler is unknown, only ${var_name_found} and the processor values change.
# Note ........: In addition to "gnu", "llvm", and "msvc", GNU compilers used in CYGWIN are
#                categorized under the "cygwin" family, and MINGW is "mingw".
# Parameters ...: ${compiler_path}    [in]       -- Path to the C++ compiler.
#                 ${var_name_family}  [out]      -- Variable to store the compiler family (e.g., "gnu", "msvc", "llvm", "cygwin", "mingw").
#                 ${var_name_short}   [out]      -- Variable to store the short name of the compiler (e.g., "gcc", "clang", "cl").
#                 ${var_name_cxx}     [out]      -- Variable to store the path to the C++ compiler (typically same as ${compiler_path}).
#                 ${var_name_c}       [out]      -- Variable to store the corresponding C compiler name or path.
#                 ${var_name_target}  [out]      -- Variable to store the compiler target value.
#                 ${var_name_arch}    [in, out]  -- Variable containing the processor architecture (input) and updated with the determined architecture (output).
#                 ${var_name_bitness} [out]      -- Variable to store the application bitness value (e.g., 32 or 64).
#                 ${var_name_found}   [out]      -- Variable to indicate whether the compiler was successfully identified (TRUE/FALSE).
# Usage ........: aregSetupCompilersData(<compiler-path> <family-var> <short-var>
#                                        <CXX-compiler-var> <C-compiler-var>
#                                        <compiler-target-var> <processor-architecture-var>
#                                        <target-bitness-var> <found-flag-var>)
# Example ......: aregSetupCompilersData("${CMAKE_CXX_COMPILER}"
#                                         AREG_COMPILER_FAMILY
#                                         AREG_COMPILER_SHORT
#                                         AREG_CXX_COMPILER
#                                         AREG_C_COMPILER
#                                         AREG_TARGET
#                                         AREG_ARCH
#                                         AREG_BITNESS
#                                         _compiler_supports)
# ---------------------------------------------------------------------------
function(aregSetupCompilersData
        compiler_path
        var_name_family
        var_name_short
        var_name_cxx
        var_name_c
        var_name_target
        var_name_arch
        var_name_bitness
        var_name_found)

    set(_sc_arch "${${var_name_arch}}")
    set(_sc_bits "${${var_name_bitness}}")
    set(_sc_arch_changed FALSE)
    set(_sc_bits_changed FALSE)
    if (NOT "${_sc_arch}" STREQUAL "")
        aregGetProcessor("${_sc_arch}" _sc_new_arch _sc_new_bits _sc_arch_found)
        if (_sc_arch_found)
            set(_sc_arch "${_sc_new_arch}")
            set(_sc_bits "${_sc_new_bits}")
            set(_sc_arch_changed TRUE)
            set(_sc_bits_changed TRUE)
        endif()
    else()
        aregSystemBitness(_sc_bits)
        set(_sc_bits_changed TRUE)
    endif()

    set(_sc_found FALSE)
    set(_sc_target "")
    set(_sc_target_mode KEEP)
    string(TOLOWER "${compiler_path}" _comp_path)

    # Iterate over known compilers to identify the compiler type
    # Note: "c++" and "cc" use "wrapper" family - they need runtime detection since they
    # can be symlinks/wrappers for either GCC or Clang depending on the system
    foreach(_entry "clang-cl;llvm;clang-cl" "appleclang++;llvm;appleclang" "clang++;llvm;clang" "clang;llvm;clang" "g++;gnu;gcc" "gcc;gnu;gcc" "c++;wrapper;cc" "cc;wrapper;cc" "cl;msvc;cl")
        list(GET _entry 0 _cxx_comp)

        # Check if the provided compiler matches the known C++ compiler
        string(FIND "${_comp_path}" "${_cxx_comp}" _found_pos REVERSE)
        if (_found_pos GREATER -1)
            list(GET _entry 1 _family)
            list(GET _entry 2 _cc_comp)

            # Handle cc/c++ wrapper compilers - detect actual compiler by running --version
            if ("${_family}" STREQUAL "wrapper")
                execute_process(
                    COMMAND "${compiler_path}" --version
                    OUTPUT_VARIABLE _version_output
                    ERROR_QUIET
                    OUTPUT_STRIP_TRAILING_WHITESPACE
                    RESULT_VARIABLE _version_result
                )
                string(TOLOWER "${_version_output}" _version_lower)

                if ("${_version_lower}" MATCHES "clang")
                    # cc/c++ is actually Clang (common on macOS and some Linux distros)
                    set(_family "llvm")
                else()
                    # Assume GNU/GCC
                    set(_family "gnu")
                endif()
            endif()

            # Handle special case for CYGWIN and GNU family compilers
            if ("${_family}" STREQUAL "gnu")
                if (CYGWIN)
                    set(_sc_family "cygwin")
                    aregDefaultTargetMode("${_sc_arch}" _sc_target _sc_target_mode)
                elseif(MINGW)
                    set(_sc_family "mingw")
                    aregDefaultTargetMode("${_sc_arch}" _sc_target _sc_target_mode)
                else()
                    set(_sc_family "gnu")
                    set(_sc_guess_arch "")
                    aregGuessProcessorArchitecture("${_comp_path}" _sc_guess_arch _sc_guess_bits)
                    if (NOT "${_sc_guess_arch}" STREQUAL "")
                        set(_sc_arch "${_sc_guess_arch}")
                        set(_sc_bits "${_sc_guess_bits}")
                        set(_sc_arch_changed TRUE)
                        set(_sc_bits_changed TRUE)
                    endif()
                    string(FIND "${_comp_path}" "-${_cxx_comp}" _found_pos REVERSE)
                    if (_found_pos GREATER -1)
                        cmake_path(GET _comp_path FILENAME _file_name)
                        string(REPLACE "-${_cxx_comp}" "" _sc_target "${_file_name}")
                        set(_sc_target_mode SET)
                    else()
                        aregDefaultTargetMode("${_sc_arch}" _sc_target _sc_target_mode)
                    endif()
                endif()
            else()
                set(_sc_family "${_family}")
                aregDefaultTargetMode("${_sc_arch}" _sc_target _sc_target_mode)
            endif()

            set(${var_name_short} "${_cxx_comp}"     PARENT_SCOPE)
            set(${var_name_cxx}   "${compiler_path}" PARENT_SCOPE)

            # Determine the corresponding C compiler path or name
            if ("${_cxx_comp}" STREQUAL "${_cc_comp}")
                set(${var_name_c} "${compiler_path}" PARENT_SCOPE)
            else()
                string(REPLACE "${_cxx_comp}" "${_cc_comp}" _sc_c_compiler "${compiler_path}")
                set(${var_name_c} "${_sc_c_compiler}" PARENT_SCOPE)
            endif()

            set(${var_name_family} "${_sc_family}" PARENT_SCOPE)
            set(_sc_found TRUE)

            # break the loop, we have found
            break()
        endif()
    endforeach()

    if ("${_sc_target_mode}" STREQUAL "SET")
        set(${var_name_target} "${_sc_target}" PARENT_SCOPE)
    elseif ("${_sc_target_mode}" STREQUAL "CLEAR")
        unset(${var_name_target} PARENT_SCOPE)
    endif()
    if (_sc_arch_changed)
        set(${var_name_arch} "${_sc_arch}" PARENT_SCOPE)
    endif()
    if (_sc_bits_changed)
        set(${var_name_bitness} "${_sc_bits}" PARENT_SCOPE)
    endif()
    set(${var_name_found} ${_sc_found} PARENT_SCOPE)

endfunction(aregSetupCompilersData)

# ---------------------------------------------------------------------------
# Function ...: aregSetupCompilersDataByFamily
# Purpose ....: Configures compiler names based on family (e.g., gnu, msvc, llvm, cygwin), and compiler target.
#               When the family is unknown, only ${var_name_found} changes.
# Note .......: The "cygwin" family is supported for GNU compilers on the CYGWIN platform in Windows.
# Parameters .: ${compiler_family} [in]  -- Compiler family  name (e.g., "gnu", "msvc").
#               ${var_name_short}  [out] -- Variable to hold the short name of the compiler (e.g., "gcc", "clang").
#               ${var_name_cxx}    [out] -- Variable to hold the C++ compiler name.
#               ${var_name_c}      [out] -- Variable to hold the corresponding C compiler name.
#               ${var_name_target} [out] -- Variable to hold the compiler default target name.
#               ${var_name_found}  [out] -- Name of variable to hold Boolean indicating successful identification.
# Usage ......: aregSetupCompilersDataByFamily(<compiler-family> <short-var> <CXX-compiler-var> <C-compiler-var> <target-var> <identified-var>)
# Example ....: aregSetupCompilersDataByFamily("gnu"
#                                              AREG_COMPILER_SHORT
#                                              AREG_CXX_COMPILER
#                                              AREG_C_COMPILER
#                                              AREG_TARGET
#                                              _compiler_supports
#                                             )
# ---------------------------------------------------------------------------
function(aregSetupCompilersDataByFamily compiler_family var_name_short var_name_cxx var_name_c var_name_target var_name_found)

    set(_sf_found FALSE)
    set(_sf_target "")
    set(_sf_target_mode KEEP)

    # Iterate over known compilers and match the family
    foreach(_entry "clang++;llvm;clang" "g++;gnu;gcc" "cl;msvc;cl" "g++;cygwin;gcc" "g++;mingw;gcc")
        list(GET _entry 1 _family)

        if ("${_family}" STREQUAL "${compiler_family}")
            list(GET _entry 0 _cxx_comp)
            list(GET _entry 2 _cc_comp)
            # Special case for Windows. MSVC is defined only after project().
            if ("${_family}" STREQUAL "llvm")
                if (CMAKE_HOST_WIN32)
                    set(_sf_short "clang-cl")
                    set(_sf_cxx   "clang-cl")
                    set(_sf_c     "clang-cl")
                else()
                    set(_sf_short "${_cxx_comp}")
                    set(_sf_cxx   "${_cxx_comp}")
                    set(_sf_c     "${_cc_comp}")
                endif()
                aregDefaultTargetMode("${AREG_ARCH}" _sf_target _sf_target_mode)
            elseif ("${AREG_ARCH}" STREQUAL "${_proc_arm32}" AND "${_family}" STREQUAL "gnu")
                set(_sf_short       g++)
                set(_sf_cxx         arm-linux-gnueabihf-g++)
                set(_sf_c           arm-linux-gnueabihf-gcc)
                set(_sf_target      arm-linux-gnueabihf)
                set(_sf_target_mode SET)
            elseif ("${AREG_ARCH}" STREQUAL "${_proc_arm64}" AND "${_family}" STREQUAL "gnu")
                set(_sf_short       g++)
                set(_sf_cxx         aarch64-linux-gnu-g++)
                set(_sf_c           aarch64-linux-gnu-gcc)
                set(_sf_target      aarch64-linux-gnu)
                set(_sf_target_mode SET)
            else()
                set(_sf_short "${_cxx_comp}")
                set(_sf_cxx   "${_cxx_comp}")
                set(_sf_c     "${_cc_comp}")
                aregDefaultTargetMode("${AREG_ARCH}" _sf_target _sf_target_mode)
            endif()

            set(${var_name_short} "${_sf_short}" PARENT_SCOPE)
            set(${var_name_cxx}   "${_sf_cxx}"   PARENT_SCOPE)
            set(${var_name_c}     "${_sf_c}"     PARENT_SCOPE)
            if ("${_sf_target_mode}" STREQUAL "SET")
                set(${var_name_target} "${_sf_target}" PARENT_SCOPE)
            elseif ("${_sf_target_mode}" STREQUAL "CLEAR")
                unset(${var_name_target} PARENT_SCOPE)
            endif()

            set(_sf_found TRUE)
            break()
        endif()
    endforeach()

    set(${var_name_found} ${_sf_found} PARENT_SCOPE)

endfunction(aregSetupCompilersDataByFamily)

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
# Function ...: setAppOptions
# Purpose ....: Configures the compiler and linker options for executable applications.
#               Automatically links the Areg library, along with any additional libraries specified.
# Parameters .: ${target_name}  -- Name of the executable to apply options to.
#               ${library_list} -- List of additional libraries to link.
# Usage ......: setAppOptions(<target-name> <library-list>)
# ---------------------------------------------------------------------------
function(setAppOptions target_name library_list)

    # Set common compile definitions for the executable
    target_compile_definitions(${target_name} PRIVATE ${COMMON_COMPILE_DEF})

    # Apply common compiler options, such as disabling certain warnings
    target_compile_options(${target_name} PRIVATE "${AREG_OPT_DISABLE_WARN_COMMON}")

    # Link areg library, the extended library and additional specified libraries.
    # Wrapping the archive group in --start-group/--end-group forces the linker to make
    # multiple passes until all inter-archive symbol references are resolved.
    if (NOT MSVC AND NOT APPLE AND "${AREG_LIB_TYPE}" STREQUAL "static")
        target_link_libraries(${target_name} PRIVATE
            -Wl,--start-group
            ${AREG_PACKAGE_NAME}::aregextend
            ${library_list}
            ${AREG_PACKAGE_NAME}::areg
            -Wl,--end-group
            ${AREG_LDFLAGS}
            )
    else()
        target_link_libraries(${target_name} PRIVATE
            ${AREG_PACKAGE_NAME}::aregextend   # Areg extended library
            ${library_list}                    # Custom libraries to link
            ${AREG_PACKAGE_NAME}::areg         # Core Areg library
            ${AREG_LDFLAGS}                    # Linker flags (stdc++, pthread, etc.)
            )
    endif()

endfunction(setAppOptions)

# ---------------------------------------------------------------------------
# Purpose ....: Creates an executable, sets its source files, applies necessary options, 
#               and links it with the provided list of libraries. 
#               The Areg library is automatically linked, no need to specify it.
# Function ...: addExecutableEx
# Parameters .: ${target_name}      -- The name of the executable target.
#               ${target_namespace} -- Namespace for aliasing. Can be empty.
#               ${source_list}      -- List of source files used to build the target executable.
#               ${library_list}     -- Libraries to link with the executable.
# Usage ......: addExecutableEx(<target-name> <namespace-opt> <source-list> <library-list>)
# ---------------------------------------------------------------------------
function(addExecutableEx target_name target_namespace source_list library_list)

    # Ensure the source list is not empty
    if (NOT source_list)
        message(FATAL_ERROR "Areg: >>> Source list for executable \'${target_name}\' is empty")
    endif()

    # Gather any additional libraries passed as arguments (ARGN)
    set(exList "${ARGN}")
    foreach(_item IN LISTS exList)
        list(APPEND library_list "${_item}")
    endforeach()

    # Create the executable with the specified source files
    add_executable(${target_name} ${source_list})

    # Optionally create an alias for the executable using the specified namespace
    if (NOT "${target_namespace}" STREQUAL "")
        add_executable(${target_namespace}::${target_name} ALIAS ${target_name})
    endif()

    # Apply compiler and linker options, including linking with Areg and additional libraries
    setAppOptions(${target_name} "${library_list}")

    # Set the include directories for the executable
    target_include_directories(${target_name} BEFORE PRIVATE ${CMAKE_CURRENT_LIST_DIR})

endfunction(addExecutableEx)

# ---------------------------------------------------------------------------
# Function ...: aregSetResourceLanguage
# Purpose ....: Compiles the given '.rc' files with the resource compiler, on Windows only.
# Parameters .: ${ARGN} -- The resource files.
# Usage ......: aregSetResourceLanguage(<resource-files>)
# ---------------------------------------------------------------------------
function(aregSetResourceLanguage)
    if ((AREG_DEVELOP_ENV MATCHES "Win32") AND (NOT MINGW) AND NOT "${ARGN}" STREQUAL "")
        set_source_files_properties(${ARGN} PROPERTIES LANGUAGE RC)
    endif()
endfunction(aregSetResourceLanguage)

# ---------------------------------------------------------------------------
# Function ...: addExecutable
# Purpose ....: Creates an executable from a mixed list of source files, libraries and resources,
#               in any order, sorted by aregParseArguments. A plain source list is valid too.
#               The Areg library is automatically linked, no need to specify it.
# Parameters .: ${target_name}  -- Name of the executable to build.
#               ${ARGN}         -- Source files, library targets and resource files.
# Usage ......: addExecutable(<target-name> <sources-targets-resources>)
# Example ....:
#   addExecutable(myApplication my_generated src/main.cpp src/resource.rc)
# ---------------------------------------------------------------------------
function(addExecutable target_name)
    set(_sources "")
    set(_libs "")
    set(_resources "")
    aregParseArguments(_sources _libs _resources ${ARGN})
    addExecutableEx(${target_name} "" "${_sources}" "${_libs}")
    aregSetResourceLanguage(${_resources})
endfunction(addExecutable)

# ---------------------------------------------------------------------------
# Function ...: setStaticLibOptions
# Purpose ....: Configures compiler and linker settings for a static library,
#               automatically linking the Areg Framework library along with any 
#               additional specified libraries
# Parameters .: ${target_name}  -- Name of the static library to apply options to.
#               ${library_list} -- List of libraries to link with the static library.
# Usage ......: setStaticLibOptions(<target-name> <library-list>)
# ---------------------------------------------------------------------------
function(setStaticLibOptions target_name library_list)

    # Apply common compile definitions and options for static libraries
    target_compile_definitions(${target_name} PRIVATE ${COMMON_COMPILE_DEF} _LIB)
    target_compile_options(${target_name} PRIVATE "${AREG_OPT_DISABLE_WARN_COMMON}")

    # Position-independent code is required on non-Windows platforms so that static
    # library object files can be linked into shared libraries or position-independent executables.
    if (NOT ${AREG_DEVELOP_ENV} MATCHES "Win32" OR MINGW)
        target_compile_options(${target_name} PRIVATE -fPIC)
    endif()

    # On Cygwin with a shared areg, AREG_API expands to __attribute__((dllimport)),
    # GNU ld must encounter the areg import library during the same archive.
    # On other platforms areg is intentionally omitted.
    if (CYGWIN AND NOT "${AREG_LIB_TYPE}" STREQUAL "static")
        target_link_libraries(${target_name} PRIVATE
                              ${library_list}
                              ${AREG_PACKAGE_NAME}::areg)
    else()
        target_link_libraries(${target_name} PRIVATE ${library_list})
    endif()

endfunction(setStaticLibOptions)

# ---------------------------------------------------------------------------
# Function ...: addStaticLibEx
# Purpose ....: Creates a static library with specified source files and options,
#               importing and auto-linking the Areg Framework library along with
#               any additional libraries.
# Parameters .: ${target_name}      -- Name of the static library to build.
#               ${target_namespace} -- Namespace for aliasing. Can be empty string if no aliasing.
#               ${source_list}      -- List of source files to build the static library.
#               ${library_list}     -- List of libraries to link.
# Usage ......: addStaticLibEx(<target-name> <namespace-opt> <source-list> <library-list>)
# ---------------------------------------------------------------------------
function(addStaticLibEx target_name target_namespace source_list library_list)

    # Gather any additional libraries passed as arguments (ARGN)
    set(exList "${ARGN}")
    foreach(_item IN LISTS exList)
        list(APPEND library_list "${_item}")
    endforeach()

    # Create the static library with the specified source files
    add_library(${target_name} STATIC ${source_list})

    # Optionally create an alias for the static library using the specified namespace
    if (NOT "${target_namespace}" STREQUAL "")
        add_library(${target_namespace}::${target_name} ALIAS ${target_name})
    endif()

    # Apply compiler and linker options, including linking with Areg and additional libraries
    setStaticLibOptions(${target_name} "${library_list}")

    # Set the include directories for the static library
    target_include_directories(${target_name} BEFORE PRIVATE ${CMAKE_CURRENT_LIST_DIR})

endfunction(addStaticLibEx)

# ---------------------------------------------------------------------------
# Function ...: addStaticLib
# Purpose ....: Creates a static library from a mixed list of source files, libraries and
#               resources, in any order, sorted by aregParseArguments. A plain source list is
#               valid too.
# Parameters .: ${target_name}  -- Name of the static library to build.
#               ${ARGN}         -- Source files, library targets and resource files.
# Usage ......: addStaticLib(<target-name> <sources-targets-resources>)
# Example ....:
#   addStaticLib(my_common my_generated common/src/Client.cpp common/src/Service.cpp)
# ---------------------------------------------------------------------------
function(addStaticLib target_name)
    set(_sources "")
    set(_libs "")
    set(_resources "")
    aregParseArguments(_sources _libs _resources ${ARGN})
    addStaticLibEx(${target_name} "" "${_sources}" "${_libs}")
    aregSetResourceLanguage(${_resources})
endfunction(addStaticLib)

# ---------------------------------------------------------------------------
# Function ...: addStaticLibEx_C
# Purpose ....: Creates a static library compiled with C, setting sources, 
#               importing, and auto-linking the Areg Framework library along 
#               with any additional libraries.
# Parameters .: ${target_name}      -- Name of the static library to build.
#               ${target_namespace} -- Namespace for aliasing. Pass empty string if no aliasing.
#               ${source_list}      -- List of C-source files to build the static library.
#               ${library_list}     -- Libraries to link with the static library.
# Usage ......: addStaticLibEx_C(<target-name> <namespace-opt> <C-source-list> <library-list>)
# ---------------------------------------------------------------------------
function(addStaticLibEx_C target_name target_namespace source_list library_list)
    set(exList "${ARGN}")
    foreach(_item IN LISTS exList)
        list(APPEND library_list "${_item}")
    endforeach()
    add_library(${target_name} STATIC ${source_list})
    if (NOT "${target_namespace}" STREQUAL "")
        add_library(${target_namespace}::${target_name} ALIAS ${target_name})
    endif()

    target_compile_options(${target_name} PRIVATE "${AREG_OPT_DISABLE_WARN_COMMON}")

    # Set common compile definition
    target_compile_definitions(${target_name} PRIVATE ${COMMON_COMPILE_DEF} _LIB)

    if (NOT ${AREG_DEVELOP_ENV} MATCHES "Win32" OR MINGW)
        target_compile_options(${target_name} PRIVATE "-Bstatic")
        target_compile_options(${target_name} PRIVATE -fPIC)
    endif()

    # Cygwin shared builds, record areg as a direct dep.
    # On other platforms, omit areg to avoid duplicate entries on macOS ld.
    if (CYGWIN AND NOT "${AREG_LIB_TYPE}" STREQUAL "static")
        target_link_libraries(${target_name} PRIVATE
                             ${library_list}
                             ${AREG_PACKAGE_NAME}::areg)
    else()
        target_link_libraries(${target_name} PRIVATE ${library_list})
    endif()
endfunction(addStaticLibEx_C)

# ---------------------------------------------------------------------------
# Function ...: addStaticLib_C
# Purpose ....: Wrapper for addStaticLibEx_C, assuming there is no aliasing and 
#               list of libraries for linking. Creates a static library compiled with C,
#               setting sources, importing, and auto-linking the Areg Framework library.
# Parameters .: ${target_name}  -- Name of the static library to build.
#               ${source_list}  -- List of C-source files to build the static library.
# Usage ......: addStaticLib_C(<target-name> <C-source-list>)
# ---------------------------------------------------------------------------
function(addStaticLib_C target_name source_list)
    addStaticLibEx_C(${target_name} "" "${source_list}" "")
endfunction(addStaticLib_C)

# ---------------------------------------------------------------------------
# Function ...: setSharedLibOptions
# Purpose ....: Configures settings for a shared library, automatically linking
#               the Areg Framework library and any additional specified libraries.
# Parameters .: ${target_name}  -- Name of the shared library to apply options to.
#               ${library_list} -- List of libraries for linking.
# Usage ......: setSharedLibOptions(<target-name> <library-list>)
# ---------------------------------------------------------------------------
function(setSharedLibOptions target_name library_list)

    # Apply common compile definitions for shared libraries
    target_compile_definitions(${target_name} PRIVATE ${COMMON_COMPILE_DEF} _USRDLL)
    target_compile_options(${target_name} PRIVATE "${AREG_OPT_DISABLE_WARN_COMMON}")

    # Link the shared library with provided libraries and Areg framework
    target_link_libraries(${target_name} PRIVATE
                          ${AREG_PACKAGE_NAME}::aregextend
                          ${library_list}
                          ${AREG_PACKAGE_NAME}::areg
                          ${AREG_LDFLAGS}
    )

    # Additional compile options for non-Windows platforms
    if (NOT ${AREG_DEVELOP_ENV} MATCHES "Win32" OR MINGW)
        target_compile_options(${target_name} PRIVATE "-Bdynamic") # Ensure dynamic linking
        target_compile_options(${target_name} PRIVATE -fPIC)       # Position-independent code for shared libraries
    endif()

endfunction(setSharedLibOptions)

# ---------------------------------------------------------------------------
# Function ...: addSharedLibEx
# Purpose ....: Creates a shared library with specified source files and options,
#               importing and auto-linking the Areg Framework library along with
#               any additional libraries.
# Parameters .: ${target_name}      -- Name of the shared library to build.
#               ${target_namespace} -- Namespace for aliasing. Can be empty string if no aliasing.
#               ${source_list}      -- List of source files to build the shared library.
#               ${library_list}     -- Libraries for linking.
# Usage ......: addSharedLibEx(<target-name> <namespace-opt> <source-list> <library-list>)
# ---------------------------------------------------------------------------
function(addSharedLibEx target_name target_namespace source_list library_list)

    # Gather any additional libraries passed as arguments (ARGN)
    set(exList "${ARGN}")
    foreach(_item IN LISTS exList)
        list(APPEND library_list "${_item}")
    endforeach()

    # Create the shared library with the specified source files
    add_library(${target_name} SHARED ${source_list})

    # Optionally create an alias for the shared library using the specified namespace
    if (NOT "${target_namespace}" STREQUAL "")
        add_library(${target_namespace}::${target_name} ALIAS ${target_name})
    endif()

    # Apply compiler and linker options, including linking with Areg and additional libraries
    setSharedLibOptions(${target_name} "${library_list}")

    # Set the include directories for the shared library
    target_include_directories(${target_name} BEFORE PRIVATE ${CMAKE_CURRENT_LIST_DIR})

endfunction(addSharedLibEx)

# ---------------------------------------------------------------------------
# Function ...: addSharedLib
# Purpose ....: Creates a shared library from a mixed list of source files, libraries and
#               resources, in any order, sorted by aregParseArguments. A plain source list is
#               valid too.
# Parameters .: ${target_name}  -- Name of the shared library to build.
#               ${ARGN}         -- Source files, library targets and resource files.
# Usage ......: addSharedLib(<target-name> <sources-targets-resources>)
# Example ....:
#   addSharedLib(my_shared my_generated src/Shared.cpp)
# ---------------------------------------------------------------------------
function(addSharedLib target_name)
    set(_sources "")
    set(_libs "")
    set(_resources "")
    aregParseArguments(_sources _libs _resources ${ARGN})
    addSharedLibEx(${target_name} "" "${_sources}" "${_libs}")
    aregSetResourceLanguage(${_resources})
endfunction(addSharedLib)

# ---------------------------------------------------------------------------
# Function ...: aregAddGeneratedDocument
# Purpose ....: Registers one model document (.siml, .fsml, .dtml) for code generation and binds
#               its generated sources to a library target. The generator is picked by extension.
#               Backend of addServiceInterface, addStateMachine and addDataType.
#
#               Steps:
#                 - Resolves ${source_root} against CMAKE_CURRENT_SOURCE_DIR, then ${model_doc}
#                   and ${codegen_root} against ${source_root}.
#                 - Creates ${lib_name} with no sources if it does not exist, so target_*() calls
#                   work right after this call. An existing target is reused and ${lib_type}
#                   is ignored.
#                 - Appends the document to the global properties AREG_GENDOC_<index>_* and
#                   increments AREG_GENDOC_COUNT.
#                 - On the first call, defers aregGenerateDocuments to the end of
#                   CMAKE_SOURCE_DIR, guarded by AREG_GENDOC_ARMED.
#
#               Generates nothing itself. aregGenerateDocuments runs the tool, reads the
#               manifest '<Name>.<kind>.files' from ${codegen_root}/${output_path} ('out:' lines
#               are generated files, 'in:' lines are documents read) and adds the 'out:' files to
#               ${lib_name}. Repeated calls with the same target are expected, CMake drops
#               duplicate paths. An imported document is generated with its host, once per library.
#
#               FATAL_ERROR on: Java not found, ${model_doc} does not exist, ${model_doc} has no
#               file name, manifest absent after the run.
#
# Parameters .: ${lib_name}         -- Target to receive the generated sources. Created if absent.
#               ${model_doc}        -- Model document path, absolute or relative to ${source_root}.
#               ${source_root}      -- Project root, absolute or relative to CMAKE_CURRENT_SOURCE_DIR.
#                                      Every path in the document, imports included, resolves against it.
#               ${codegen_root}     -- Root of the generated output, absolute or relative to ${source_root}.
#               ${output_path}      -- Subdirectory under ${codegen_root} for this document, given as
#                                      the document's parent path relative to ${source_root}.
#               ${codegen_tool}     -- Full path to codegen.jar.
#               ${lib_type}         -- Optional, ARGV6: 'static' (default) or 'shared'.
#               ${export_keyword}   -- Optional, ARGV7: passed as --export=<KEYWORD> when not empty.
#
# Usage ......: aregAddGeneratedDocument(<lib-name> <document> <source-root> <codegen-root> <output-path> <codegen-tool> [<lib-type>] [<export>])
# Example ....:
#   aregAddGeneratedDocument(funlib "/home/dev/fun/src/service/HelloWorld.siml" "/home/dev/fun/src" "/home/dev/fun/product/generate" "service" /tools/areg/codegen.jar)
#   aregAddGeneratedDocument(funlib "/home/dev/fun/src/fsm/TrafficLight.fsml"   "/home/dev/fun/src" "/home/dev/fun/product/generate" "fsm"     /tools/areg/codegen.jar)
# ---------------------------------------------------------------------------
function(aregAddGeneratedDocument lib_name model_doc source_root codegen_root output_path codegen_tool)

    if (NOT ${Java_FOUND})
        message(FATAL_ERROR "Areg Setup: Java not found! Install Java 17 or higher to run the code generator.")
        return()
    endif()

    # Two forms of the same path, differing only under Cygwin. The generator runs there as
    # a Windows program and gets the drive letter form, while the manifest lookup, the
    # source list and the configure dependency keep the form CMake can open.
    aregCMakePath(_doc_path "${model_doc}")
    aregCMakePath(_src_root "${source_root}")
    aregCMakePath(_gen_root "${codegen_root}")
    file(TO_CMAKE_PATH "${output_path}" _gen_target)

    # The project root is taken from the directory being configured, the document and the
    # generate root from the project root, which is how the generator reads its own arguments.
    aregAbsolutePath(_src_root "${_src_root}" "${CMAKE_CURRENT_SOURCE_DIR}")
    aregAbsolutePath(_doc_path "${_doc_path}" "${_src_root}")
    aregAbsolutePath(_gen_root "${_gen_root}" "${_src_root}")

    if (NOT EXISTS "${_doc_path}")
        message(FATAL_ERROR "Areg Setup: The model document \'${model_doc}\' does not exist. Cannot generate files.")
        return()
    endif()

    cmake_path(GET _doc_path STEM _doc_name)
    if ("${_doc_name}" STREQUAL "")
        message(FATAL_ERROR "Areg Setup: The path \'${model_doc}\' has no file name. Cannot generate files.")
        return()
    endif()

    set(_lib_type "static")
    if (${ARGC} GREATER 6 AND NOT "${ARGV6}" STREQUAL "")
        set(_lib_type "${ARGV6}")
    endif()

    set(_export_keyword "")
    if (${ARGC} GREATER 7)
        set(_export_keyword "${ARGV7}")
    endif()

    aregDocumentKey(_doc_id "${_doc_path}")

    # Create the library target empty. Callers name it right after this call and detect a
    # library by 'if (TARGET)'. Its sources are added by aregGenerateDocuments.
    if (TARGET ${lib_name})
        # The sources join the existing target and the requested library type does not apply.
        if (NOT "${_lib_type}" STREQUAL "static")
            message(STATUS "Areg Setup: Target '${lib_name}' already exists; the requested '${_lib_type}' library type is ignored.")
        endif()
    elseif ("${_lib_type}" STREQUAL "shared")
        message(STATUS "Areg Setup: Adding new generated shared library ${lib_name}")
        addSharedLibEx(${lib_name} "" "" "")
        target_compile_options(${lib_name} PRIVATE "${AREG_OPT_DISABLE_WARN_CODEGEN}")
    else()
        message(STATUS "Areg Setup: Adding new generated static library ${lib_name}")
        addStaticLibEx(${lib_name} "" "" "")
        target_compile_options(${lib_name} PRIVATE "${AREG_OPT_DISABLE_WARN_CODEGEN}")
    endif()

    # Record the document for aregGenerateDocuments. '_DIR' is the calling directory, needed
    # because source file and directory properties are set there, not where the generate runs.
    get_property(_doc_index GLOBAL PROPERTY AREG_GENDOC_COUNT)
    if (NOT _doc_index)
        set(_doc_index 0)
    endif()
    set_property(GLOBAL PROPERTY AREG_GENDOC_${_doc_index}_LIB     "${lib_name}")
    set_property(GLOBAL PROPERTY AREG_GENDOC_${_doc_index}_MODEL   "${model_doc}")
    set_property(GLOBAL PROPERTY AREG_GENDOC_${_doc_index}_DOC     "${_doc_path}")
    set_property(GLOBAL PROPERTY AREG_GENDOC_${_doc_index}_NAME    "${_doc_name}")
    set_property(GLOBAL PROPERTY AREG_GENDOC_${_doc_index}_ID      "${_doc_id}")
    set_property(GLOBAL PROPERTY AREG_GENDOC_${_doc_index}_SRCROOT "${_src_root}")
    set_property(GLOBAL PROPERTY AREG_GENDOC_${_doc_index}_GENROOT "${_gen_root}")
    set_property(GLOBAL PROPERTY AREG_GENDOC_${_doc_index}_GENDIR  "${_gen_root}/${_gen_target}")
    set_property(GLOBAL PROPERTY AREG_GENDOC_${_doc_index}_EXPORT  "${_export_keyword}")
    set_property(GLOBAL PROPERTY AREG_GENDOC_${_doc_index}_JAR     "${codegen_tool}")
    set_property(GLOBAL PROPERTY AREG_GENDOC_${_doc_index}_DIR     "${CMAKE_CURRENT_SOURCE_DIR}")
    math(EXPR _doc_index "${_doc_index} + 1")
    set_property(GLOBAL PROPERTY AREG_GENDOC_COUNT ${_doc_index})

    # Arm the generate step once, deferred to the end of the top level directory.
    get_property(_doc_armed GLOBAL PROPERTY AREG_GENDOC_ARMED)
    if (NOT _doc_armed)
        set_property(GLOBAL PROPERTY AREG_GENDOC_ARMED TRUE)
        cmake_language(DEFER DIRECTORY "${CMAKE_SOURCE_DIR}" CALL aregGenerateDocuments)
    endif()

endfunction(aregAddGeneratedDocument)

# ---------------------------------------------------------------------------
# Function ...: aregGenerateDocuments
# Purpose ....: Generates every document collected by aregAddGeneratedDocument, then adds
#               the generated files to the library each document was declared for.
#
#               Documents sharing project root, generate root, export keyword and tool are
#               generated by one run of the tool: '--docs' takes a list file and applies one
#               command line to all of it. One JVM per project instead of one per document.
#
#               Runs once. Deferred by the first aregAddGeneratedDocument call to the end
#               of the top level directory, where the whole set is known.
# Parameters .: None. Reads the AREG_GENDOC_* global properties written by the collect step.
# Usage ......: Not called directly.
# ---------------------------------------------------------------------------
function(aregGenerateDocuments)

    get_property(_count GLOBAL PROPERTY AREG_GENDOC_COUNT)
    if (NOT _count)
        return()
    endif()
    math(EXPR _last "${_count} - 1")

    # Group the documents by everything a single run cannot vary inside itself.
    set(_group_ids)
    foreach(_i RANGE 0 ${_last})
        get_property(_src    GLOBAL PROPERTY AREG_GENDOC_${_i}_SRCROOT)
        get_property(_gen    GLOBAL PROPERTY AREG_GENDOC_${_i}_GENROOT)
        get_property(_export GLOBAL PROPERTY AREG_GENDOC_${_i}_EXPORT)
        get_property(_jar    GLOBAL PROPERTY AREG_GENDOC_${_i}_JAR)
        get_property(_doc    GLOBAL PROPERTY AREG_GENDOC_${_i}_DOC)

        string(MD5 _gid "${_src}|${_gen}|${_export}|${_jar}")
        if (NOT "${_gid}" IN_LIST _group_ids)
            list(APPEND _group_ids "${_gid}")
            set(_grp_${_gid}_SRCROOT "${_src}")
            set(_grp_${_gid}_GENROOT "${_gen}")
            set(_grp_${_gid}_EXPORT  "${_export}")
            set(_grp_${_gid}_JAR     "${_jar}")
        endif()
        list(APPEND _grp_${_gid}_DOCS "${_doc}")
        set(_doc_gid_${_i} "${_gid}")
    endforeach()

    # Run the tool, once per group.
    set(_group_nr 0)
    foreach(_gid IN LISTS _group_ids)
        set(_src    "${_grp_${_gid}_SRCROOT}")
        set(_gen    "${_grp_${_gid}_GENROOT}")
        set(_export "${_grp_${_gid}_EXPORT}")
        set(_jar    "${_grp_${_gid}_JAR}")
        set(_docs   "${_grp_${_gid}_DOCS}")

        aregNormalizePath(_tool_root   "${_src}")
        aregNormalizePath(_tool_target "${_gen}")
        aregNormalizePath(_tool_jar    "${_jar}")

        # The list the tool reads: one document per line, in the order they were declared.
        file(MAKE_DIRECTORY "${_gen}")
        set(_list_file "${_gen}/codegen-documents-${_group_nr}.lst")
        set(_list_text "")
        foreach(_doc IN LISTS _docs)
            aregNormalizePath(_tool_doc "${_doc}")
            string(APPEND _list_text "${_tool_doc}\n")
        endforeach()
        file(WRITE "${_list_file}" "${_list_text}")
        aregNormalizePath(_tool_list "${_list_file}")

        set(_codegen_args --docs=${_tool_list} --root=${_tool_root} --target=${_tool_target})
        if (NOT "${_export}" STREQUAL "")
            list(APPEND _codegen_args --export=${_export})
        endif()
        set(_grp_${_gid}_NR       ${_group_nr})
        set(_grp_${_gid}_LIST     "${_list_file}")
        set(_grp_${_gid}_LISTTEXT "${_list_text}")
        set(_grp_${_gid}_COMMAND  ${Java_JAVA_EXECUTABLE} ${AREG_JAVA_FAST_OPT} -jar ${_tool_jar} ${_codegen_args})

        # A rejected document reaches the compiler as a missing header, naming neither the
        # document nor the reason. The tool output names them, this only stops the configure.
        execute_process(COMMAND ${Java_JAVA_EXECUTABLE} ${AREG_JAVA_FAST_OPT} -jar ${_tool_jar} ${_codegen_args}
                        RESULT_VARIABLE _codegen_result)
        if (NOT _codegen_result EQUAL 0)
            message(FATAL_ERROR "Areg Setup: The code generator refused or failed on the documents of \'${_list_file}\' (exit ${_codegen_result}). See the output above for the document, the rule and the element.")
            return()
        endif()

        # A new generator or schema regenerates the code like a changed document does.
        aregCMakePath(_jar_path "${_jar}")
        cmake_path(GET _jar_path PARENT_PATH _jar_dir)
        file(GLOB _schema_files LIST_DIRECTORIES false "${_jar_dir}/schema/*")
        set_property(DIRECTORY "${CMAKE_SOURCE_DIR}" APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${_jar_path}" ${_schema_files})

        math(EXPR _group_nr "${_group_nr} + 1")
    endforeach()

    # Give every library the files its own documents produced, in the order they were declared.
    foreach(_i RANGE 0 ${_last})
        get_property(_lib       GLOBAL PROPERTY AREG_GENDOC_${_i}_LIB)
        get_property(_model     GLOBAL PROPERTY AREG_GENDOC_${_i}_MODEL)
        get_property(_doc       GLOBAL PROPERTY AREG_GENDOC_${_i}_DOC)
        get_property(_doc_name  GLOBAL PROPERTY AREG_GENDOC_${_i}_NAME)
        get_property(_doc_id    GLOBAL PROPERTY AREG_GENDOC_${_i}_ID)
        get_property(_src_root  GLOBAL PROPERTY AREG_GENDOC_${_i}_SRCROOT)
        get_property(_gen_root  GLOBAL PROPERTY AREG_GENDOC_${_i}_GENROOT)
        get_property(_generate  GLOBAL PROPERTY AREG_GENDOC_${_i}_GENDIR)
        get_property(_call_dir  GLOBAL PROPERTY AREG_GENDOC_${_i}_DIR)

        # Skip if an earlier document of this run already generated it as an import into the
        # same library. A different library gets its own copy.
        get_property(_doc_owner GLOBAL PROPERTY AREG_GENDOC_${_doc_id}_LIB)
        if (_doc_owner)
            if ("${_doc_owner}" STREQUAL "${_lib}")
                message(STATUS "Areg Setup: \'${_model}\' is already generated into \'${_lib}\' by the document that imports it. Nothing to do.")
                continue()
            else()
                message(WARNING "Areg Setup: \'${_model}\' is generated into \'${_doc_owner}\' and now into \'${_lib}\' as well. Linking both libraries into one program is a duplicate symbol error. All generated documents of a project belong in one library.")
            endif()
        endif()

        # Find this document's manifest. It is named after the document's declared name, which
        # may differ from the file name, match on content: the last 'in:' line of a manifest
        # is the document it was written for, the earlier ones are its imports.
        file(GLOB _manifests "${_generate}/*.files")
        set(_manifests_kept)
        foreach(_manifest IN LISTS _manifests)
            file(STRINGS "${_manifest}" _in_lines REGEX "^in:")
            list(LENGTH _in_lines _in_count)
            if (_in_count GREATER 0)
                math(EXPR _in_count "${_in_count} - 1")
                list(GET _in_lines ${_in_count} _line)
                string(REGEX REPLACE "^in:" "" _line "${_line}")
                aregCMakePath(_in_path "${_line}")
                aregDocumentKey(_in_id "${_in_path}")
                if ("${_in_id}" STREQUAL "${_doc_id}")
                    list(APPEND _manifests_kept "${_manifest}")
                endif()
            endif()
        endforeach()

        if (_manifests_kept)
            set(_manifests "${_manifests_kept}")
        else()
            # No manifest claimed it. Fall back to the file name.
            file(GLOB _manifests "${_generate}/${_doc_name}.*.files")
        endif()

        if (NOT _manifests)
            message(FATAL_ERROR "Areg Setup: The code generator wrote no manifest for \'${_model}\'. Expected a \'<name>.<kind>.files\' file under \'${_generate}\'.")
            return()
        endif()

        set(_sources)
        set(_inputs)
        foreach(_manifest IN LISTS _manifests)
            file(STRINGS "${_manifest}" _out_lines REGEX "^out:")
            foreach(_line IN LISTS _out_lines)
                string(REGEX REPLACE "^out:" "" _line "${_line}")
                list(APPEND _sources "${_gen_root}/${_line}")
            endforeach()

            file(STRINGS "${_manifest}" _in_lines REGEX "^in:")
            foreach(_line IN LISTS _in_lines)
                string(REGEX REPLACE "^in:" "" _line "${_line}")
                aregCMakePath(_in_path "${_line}")
                list(APPEND _inputs "${_in_path}")
            endforeach()
        endforeach()

        if (NOT _sources)
            message(FATAL_ERROR "Areg Setup: The manifest for \'${_model}\' lists no generated file.")
            return()
        endif()

        # Claim every document read, imports included, so a later one naming it skips. The
        # generated folder follows the document, so it differs only on a different project root,
        # which would put two copies of the same classes in one library.
        foreach(_input IN LISTS _inputs)
            cmake_path(RELATIVE_PATH _input BASE_DIRECTORY "${_src_root}" OUTPUT_VARIABLE _input_rel)
            cmake_path(GET _input_rel PARENT_PATH _input_gen)
            # A document above the project root keeps its files inside the generate root.
            string(REGEX REPLACE "^(\\.\\./)+" "" _input_gen "${_input_gen}")
            set(_input_gen "${_gen_root}/${_input_gen}")

            aregDocumentKey(_input_id "${_input}")
            get_property(_input_lib GLOBAL PROPERTY AREG_GENDOC_${_input_id}_LIB)
            get_property(_input_dir GLOBAL PROPERTY AREG_GENDOC_${_input_id}_DIR)
            if (_input_lib AND "${_input_lib}" STREQUAL "${_lib}" AND NOT "${_input_dir}" STREQUAL "${_input_gen}")
                message(WARNING "Areg Setup: \'${_input}\' is generated into \'${_lib}\' twice, under \'${_input_dir}\' and under \'${_input_gen}\'. That is two copies of the same classes in one library. The two calls that reach this document gave different project roots; give them one root so the document keeps one place.")
            endif()
            set_property(GLOBAL PROPERTY AREG_GENDOC_${_input_id}_LIB "${_lib}")
            set_property(GLOBAL PROPERTY AREG_GENDOC_${_input_id}_DIR "${_input_gen}")
        endforeach()

        set_property(DIRECTORY "${CMAKE_SOURCE_DIR}" APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${_inputs})

        target_sources(${_lib} PRIVATE "${_sources}")

        set(_gid "${_doc_gid_${_i}}")
        list(APPEND _grp_${_gid}_OUTPUTS ${_sources})
        list(APPEND _grp_${_gid}_LIBS "${_lib}")

        # On the sources, so the rest of the target keeps its own warning level.
        set_source_files_properties(${_sources} DIRECTORY "${_call_dir}"
                                    PROPERTIES COMPILE_OPTIONS "${AREG_OPT_DISABLE_WARN_CODEGEN}")
    endforeach()

    # A build restores the generated files of a group when one is missing. A changed document,
    # tool or schema is a configure dependency, so the configure step regenerates those.
    foreach(_gid IN LISTS _group_ids)
        if (NOT _grp_${_gid}_OUTPUTS)
            continue()
        endif()
        set(_outputs "${_grp_${_gid}_OUTPUTS}")
        list(REMOVE_DUPLICATES _outputs)
        set(_libs "${_grp_${_gid}_LIBS}")
        list(REMOVE_DUPLICATES _libs)

        set(_target "areg_codegen_${_grp_${_gid}_NR}")
        set(_script "${CMAKE_CURRENT_BINARY_DIR}/CMakeFiles/${_target}.cmake")
        aregGenerateRestoreScript("${_script}" "${_grp_${_gid}_GENROOT}" "${_grp_${_gid}_LIST}"
                                  "${_grp_${_gid}_LISTTEXT}" "${_grp_${_gid}_COMMAND}" "${_outputs}")

        add_custom_command(OUTPUT ${_outputs}
                           COMMAND "${CMAKE_COMMAND}" -P "${_script}"
                           COMMENT "Areg: checking the generated files of the documents in '${_grp_${_gid}_LIST}'"
                           VERBATIM)
        add_custom_target(${_target} DEPENDS ${_outputs})
        foreach(_lib IN LISTS _libs)
            add_dependencies(${_lib} ${_target})
        endforeach()
    endforeach()

endfunction(aregGenerateDocuments)

# ---------------------------------------------------------------------------
# Function ...: aregGenerateRestoreScript
# Purpose ....: Writes the script a build runs to restore the generated files of one group of
#               documents. The script starts the code generator only when one of the files is
#               missing, and the file is rewritten only when its content changes.
# Parameters .: ${script_path} -- The script to write.
#               ${gen_root}    -- The generate root of the group.
#               ${list_file}   -- The document list the generator reads.
#               ${list_text}   -- The content of the document list.
#               ${command}     -- The generator command line, as a list.
#               ${outputs}     -- The generated files of the group, as a list.
# Usage ......: aregGenerateRestoreScript(<script> <gen-root> <list-file> <list-text> <command> <outputs>)
# ---------------------------------------------------------------------------
function(aregGenerateRestoreScript script_path gen_root list_file list_text command outputs)

    set(_text "# Generated by Areg. Restores the generated files of a group of documents when one is missing.\n")
    string(APPEND _text "file(LOCK \"${script_path}.lock\" GUARD PROCESS)\n")
    string(APPEND _text "set(_areg_missing FALSE)\n")
    string(APPEND _text "foreach(_areg_file IN ITEMS\n")
    foreach(_item IN LISTS outputs)
        aregScriptQuote(_quoted "${_item}")
        string(APPEND _text "        ${_quoted}\n")
    endforeach()
    string(APPEND _text "        )\n")
    string(APPEND _text "    if (NOT EXISTS \"\${_areg_file}\")\n")
    string(APPEND _text "        set(_areg_missing TRUE)\n")
    string(APPEND _text "        break()\n")
    string(APPEND _text "    endif()\n")
    string(APPEND _text "endforeach()\n")
    string(APPEND _text "if (_areg_missing)\n")
    aregScriptQuote(_quoted_gen "${gen_root}")
    aregScriptQuote(_quoted_list "${list_file}")
    aregScriptQuote(_quoted_list_text "${list_text}")
    string(APPEND _text "    message(STATUS \"Areg: >>> Generated files are missing, running the code generator\")\n")
    string(APPEND _text "    file(MAKE_DIRECTORY ${_quoted_gen})\n")
    string(APPEND _text "    file(WRITE ${_quoted_list} ${_quoted_list_text})\n")
    string(APPEND _text "    execute_process(COMMAND")
    foreach(_item IN LISTS command)
        aregScriptQuote(_quoted "${_item}")
        string(APPEND _text " ${_quoted}")
    endforeach()
    string(APPEND _text " RESULT_VARIABLE _areg_result)\n")
    string(APPEND _text "    if (NOT _areg_result EQUAL 0)\n")
    string(APPEND _text "        message(FATAL_ERROR \"Areg: >>> The code generator failed on the documents of \" ${_quoted_list} \" (exit \${_areg_result}).\")\n")
    string(APPEND _text "    endif()\n")
    string(APPEND _text "endif()\n")

    set(_old_text "")
    if (EXISTS "${script_path}")
        file(READ "${script_path}" _old_text)
    endif()
    if (NOT "${_old_text}" STREQUAL "${_text}")
        file(WRITE "${script_path}" "${_text}")
    endif()

endfunction(aregGenerateRestoreScript)

# ---------------------------------------------------------------------------
# Function ...: aregScriptQuote
# Purpose ....: Quotes a value as a CMake string argument for a generated script.
# Parameters .: ${var_quoted} [out] -- Name of the variable to hold the quoted value.
#               ${value}      [in]  -- The value to quote.
# Usage ......: aregScriptQuote(<out-var> <value>)
# ---------------------------------------------------------------------------
function(aregScriptQuote var_quoted value)
    string(REPLACE "\\" "\\\\" _value "${value}")
    string(REPLACE "\"" "\\\"" _value "${_value}")
    string(REPLACE "$" "\\$" _value "${_value}")
    string(REPLACE "\n" "\\n" _value "${_value}")
    set(${var_quoted} "\"${_value}\"" PARENT_SCOPE)
endfunction(aregScriptQuote)

# ---------------------------------------------------------------------------
# Function ...: aregAddProjectDocument
# Purpose ....: The shared body of addServiceInterfaceEx, addStateMachineEx and addDataTypeEx:
#               takes the document's own parent path as the output path and calls
#               aregAddGeneratedDocument.
# Parameters .: As addServiceInterfaceEx / addStateMachineEx / addDataTypeEx, with the optional
#               <lib-type> and <export> arriving in ${ARGN}.
# Usage ......: aregAddProjectDocument(<library-name> <source-root> <doc-relative-path> [<lib-type>] [<export>])
# ---------------------------------------------------------------------------
function(aregAddProjectDocument lib_name source_root doc_path)

    # The Ex functions used to take a generate path in this position. The output folder now
    # follows the document, so a fourth argument can only be the library type.
    set(_first_option "")
    if (${ARGC} GREATER 3)
        set(_first_option "${ARGV3}")
    endif()
    if (NOT "${_first_option}" STREQUAL "" AND NOT "${_first_option}" STREQUAL "static" AND NOT "${_first_option}" STREQUAL "shared")
        message(FATAL_ERROR "Areg Setup: \'${_first_option}\' is not a library type. The generate path argument of addServiceInterfaceEx, addStateMachineEx and addDataTypeEx was removed, because a document's generated files now go under the document's own path. Drop that argument. The call reads: addServiceInterfaceEx(<library> <source-root> <document> [static|shared] [<export>]).")
        return()
    endif()

    # The output folder mirrors where the document sits under the source root, whether the
    # document is named relative to the source root or by an absolute path.
    aregAbsolutePath(_src_root "${source_root}" "${CMAKE_CURRENT_SOURCE_DIR}")
    aregAbsolutePath(_doc_full "${doc_path}" "${_src_root}")
    cmake_path(RELATIVE_PATH _doc_full BASE_DIRECTORY "${_src_root}" OUTPUT_VARIABLE _doc_rel)
    cmake_path(GET _doc_rel PARENT_PATH _gen_path)

    # A document above the source root keeps its generated files inside the generate root.
    string(REGEX REPLACE "^(\\.\\./)+" "" _gen_path "${_gen_path}")

    aregAddGeneratedDocument(${lib_name}
                             "${_doc_full}"
                             "${_src_root}"
                             "${AREG_GENERATE_DIR}"
                             "${_gen_path}"
                             "${AREG_SDK_TOOLS}/codegen.jar"
                             ${ARGN})
endfunction(aregAddProjectDocument)

# ---------------------------------------------------------------------------
# Function ...: addServiceInterfaceEx
# Purpose ....: Generates the code of one Service Interface document (.siml) into a library.
#               The code generator tool is assumed to be at ${AREG_SDK_TOOLS}/codegen.jar and
#               the generated files are placed under ${AREG_GENERATE_DIR}, in the folder the
#               document's own path names under ${source_root}.
# Parameters .: ${lib_name}         -- The name of the library to receive the generated code.
#               ${source_root}      -- The root directory containing the project's source files.
#               ${siml_path}        -- Path to the Service Interface document (.siml), relative to ${source_root}.
#               ${lib_type}         -- Optional: 'static' (default) or 'shared'.
#               ${export_keyword}   -- Optional: the symbol export keyword. Empty by default for BOTH library
#                                      types, including shared: an interface used only inside its own library
#                                      needs no keyword, and a static library must never be given one.
# Usage ......: addServiceInterfaceEx(<library-name> <source-root> <siml-relative-path> [<lib-type>] [<export>])
# Example ....:
#   addServiceInterfaceEx(fun_library "/home/dev/project/fun/src" "fun/service/interfaces/FunService.siml")
# ---------------------------------------------------------------------------
function(addServiceInterfaceEx lib_name source_root siml_path)
    aregAddProjectDocument("${lib_name}" "${source_root}" "${siml_path}" ${ARGN})
endfunction(addServiceInterfaceEx)

# ---------------------------------------------------------------------------
# Function ...: addServiceInterface
# Purpose ....: Simplified wrapper for addServiceInterfaceEx, taking the source root to be
#               ${PROJECT_SOURCE_DIR} and mirroring the document's parent path under
#               ${AREG_GENERATE_DIR}.
# Parameters .: ${lib_name}     -- The name of the library to receive the generated code.
#               ${siml_path}    -- Path to the Service Interface document (.siml), relative to PROJECT_SOURCE_DIR.
# Usage ......: addServiceInterface(<library-name> <siml-relative-path>)
# Example ....:
#   addServiceInterface(fun_library fun/service/interface/FunService.siml)
# ---------------------------------------------------------------------------
function(addServiceInterface lib_name siml_path)
    addServiceInterfaceEx(${lib_name} "${PROJECT_SOURCE_DIR}" "${siml_path}")
endfunction(addServiceInterface)

# ---------------------------------------------------------------------------
# Function ...: addStateMachineEx
# Purpose ....: Generates the code of one State Machine document (.fsml) into a library.
#               The same jar, the same generated tree and the same rules as
#               addServiceInterfaceEx -- only the document type differs, and the tool picks
#               its generator from the extension.
#
#               A document that IMPORTS other machines needs no more calls than one that does
#               not: the generator produces the whole closure and lists all of it in the
#               manifest. Naming an import in a second call is harmless and generates nothing
#               twice.
# Parameters .: ${lib_name}         -- The name of the library to receive the generated code.
#               ${source_root}      -- The root directory containing the project's source files.
#               ${fsml_path}        -- Path to the State Machine document (.fsml), relative to ${source_root}.
#               ${lib_type}         -- Optional: 'static' (default) or 'shared'.
#               ${export_keyword}   -- Optional: the symbol export keyword, empty by default.
# Usage ......: addStateMachineEx(<library-name> <source-root> <fsml-relative-path> [<lib-type>] [<export>])
# Example ....:
#   addStateMachineEx(fun_library "/home/dev/project/fun/src" "fun/fsm/TrafficLight.fsml")
# ---------------------------------------------------------------------------
function(addStateMachineEx lib_name source_root fsml_path)
    aregAddProjectDocument("${lib_name}" "${source_root}" "${fsml_path}" ${ARGN})
endfunction(addStateMachineEx)

# ---------------------------------------------------------------------------
# Function ...: addStateMachine
# Purpose ....: Simplified wrapper for addStateMachineEx, taking the source root to be
#               ${PROJECT_SOURCE_DIR} and mirroring the document's parent path under
#               ${AREG_GENERATE_DIR}. The .fsml counterpart of addServiceInterface, and
#               deliberately the same call shape.
# Parameters .: ${lib_name}     -- The name of the library to receive the generated code.
#               ${fsml_path}    -- Path to the State Machine document (.fsml), relative to PROJECT_SOURCE_DIR.
# Usage ......: addStateMachine(<library-name> <fsml-relative-path>)
# Example ....:
#   addStateMachine(fun_library fun/fsm/TrafficLight.fsml)
# ---------------------------------------------------------------------------
function(addStateMachine lib_name fsml_path)
    addStateMachineEx(${lib_name} "${PROJECT_SOURCE_DIR}" "${fsml_path}")
endfunction(addStateMachine)

# ---------------------------------------------------------------------------
# Function ...: addDataTypeEx
# Purpose ....: Generates the code of one Data Type document (.dtml) into a library.
#               The same jar, the same generated tree and the same rules as
#               addServiceInterfaceEx -- only the document type differs.
#
#               A .dtml that is INCLUDED by a service interface or a state machine needs no
#               call of its own: the generator produces it together with the document that
#               includes it and lists it in the manifest. Call this only for a data type
#               document that nothing includes, or to place one in the build before the
#               documents that use it.
# Parameters .: ${lib_name}         -- The name of the library to receive the generated code.
#               ${source_root}      -- The root directory containing the project's source files.
#               ${dtml_path}        -- Path to the Data Type document (.dtml), relative to ${source_root}.
#               ${lib_type}         -- Optional: 'static' (default) or 'shared'.
#               ${export_keyword}   -- Optional: the symbol export keyword, empty by default.
# Usage ......: addDataTypeEx(<library-name> <source-root> <dtml-relative-path> [<lib-type>] [<export>])
# Example ....:
#   addDataTypeEx(fun_library "/home/dev/project/fun/src" "fun/common/SharedTypes.dtml")
# ---------------------------------------------------------------------------
function(addDataTypeEx lib_name source_root dtml_path)
    aregAddProjectDocument("${lib_name}" "${source_root}" "${dtml_path}" ${ARGN})
endfunction(addDataTypeEx)

# ---------------------------------------------------------------------------
# Function ...: addDataType
# Purpose ....: Simplified wrapper for addDataTypeEx, taking the source root to be
#               ${PROJECT_SOURCE_DIR}. The .dtml counterpart of addServiceInterface, and
#               deliberately the same call shape.
# Parameters .: ${lib_name}     -- The name of the library to receive the generated code.
#               ${dtml_path}    -- Path to the Data Type document (.dtml), relative to PROJECT_SOURCE_DIR.
# Usage ......: addDataType(<library-name> <dtml-relative-path>)
# Example ....:
#   addDataType(fun_library fun/common/SharedTypes.dtml)
# ---------------------------------------------------------------------------
function(addDataType lib_name dtml_path)
    addDataTypeEx(${lib_name} "${PROJECT_SOURCE_DIR}" "${dtml_path}")
endfunction(addDataType)

# ---------------------------------------------------------------------------
# Function ...: aregCopyConfigPerType
# Purpose ....: Copies the folder '<bin>/config' into the 'bin' folder of every build type,
#               in a build tree that holds several build types. common.cmake schedules it
#               once, at the end of the top level directory.
# Usage ......: aregCopyConfigPerType()
# ---------------------------------------------------------------------------
function(aregCopyConfigPerType)
    get_property(_source GLOBAL PROPERTY AREG_CONFIG_SOURCE_DIR)
    get_property(_targets GLOBAL PROPERTY AREG_CONFIG_TARGET_DIRS)
    if (NOT IS_DIRECTORY "${_source}")
        return()
    endif()
    foreach(_target IN LISTS _targets)
        file(COPY "${_source}" DESTINATION "${_target}")
    endforeach()
endfunction(aregCopyConfigPerType)

# ---------------------------------------------------------------------------
# Function ...: macro_add_service_interface
# Purpose ....: Deprecated, removed in Areg 3.0. Use addServiceInterfaceEx or addServiceInterface.
# Usage ......: macro_add_service_interface(<name-lib> <full-path-siml> <source-root> <root-gen> <doc-parent-path> <codegen-tool> [<lib-type>] [<export>])
# ---------------------------------------------------------------------------
function(macro_add_service_interface lib_name interface_doc source_root codegen_root output_path codegen_tool)
    message(DEPRECATION "Areg: >>> 'macro_add_service_interface' is deprecated and is removed in Areg 3.0. Use 'addServiceInterfaceEx' or 'addServiceInterface'.")
    aregAddGeneratedDocument(${lib_name} "${interface_doc}" "${source_root}" "${codegen_root}" "${output_path}" "${codegen_tool}" ${ARGN})
endfunction(macro_add_service_interface)

# ---------------------------------------------------------------------------
# Function ...: macro_declare_static_library
# Purpose ....: Deprecated, removed in Areg 3.0. Use addStaticLib, which takes the same arguments.
# Usage ......: macro_declare_static_library(<lib-name> <sources-targets-resources>)
# ---------------------------------------------------------------------------
function(macro_declare_static_library lib_name)
    message(DEPRECATION "Areg: >>> 'macro_declare_static_library' is deprecated and is removed in Areg 3.0. Use 'addStaticLib' with the same arguments.")
    addStaticLib(${lib_name} ${ARGN})
endfunction(macro_declare_static_library)

# ---------------------------------------------------------------------------
# Function ...: macro_declare_shared_library
# Purpose ....: Deprecated, removed in Areg 3.0. Use addSharedLib, which takes the same arguments.
# Usage ......: macro_declare_shared_library(<lib-name> <sources-targets-resources>)
# ---------------------------------------------------------------------------
function(macro_declare_shared_library lib_name)
    message(DEPRECATION "Areg: >>> 'macro_declare_shared_library' is deprecated and is removed in Areg 3.0. Use 'addSharedLib' with the same arguments.")
    addSharedLib(${lib_name} ${ARGN})
endfunction(macro_declare_shared_library)

# ---------------------------------------------------------------------------
# Function ...: macro_declare_executable
# Purpose ....: Deprecated, removed in Areg 3.0. Use addExecutable, which takes the same arguments.
# Usage ......: macro_declare_executable(<executable-name> <sources-targets-resources>)
# ---------------------------------------------------------------------------
function(macro_declare_executable exe_name)
    message(DEPRECATION "Areg: >>> 'macro_declare_executable' is deprecated and is removed in Areg 3.0. Use 'addExecutable' with the same arguments.")
    addExecutable(${exe_name} ${ARGN})
endfunction(macro_declare_executable)

# ---------------------------------------------------------------------------
# Function ...: printAregConfigStatus
# Purpose ....: Prints a detailed status of Areg's CMake configuration, including details of the build environment.
# Parameters .: - ${var_make_print} -- Boolean flag indicating whether to print the status message (if FALSE, the function exits without printing).
#               - ${var_prefix}     -- A prefix added to each line of the status message (e.g., project name or custom label).
#               - ${var_header}     -- A custom header message displayed at the beginning of the status report.
#               - ${var_footer}     -- A custom footer message displayed at the end of the status report.
# Usage ......: printAregConfigStatus(<flag-to-print> <prefix> <header-output> <footer-output>)
# Example ....: printAregConfigStatus(
#                                   TRUE
#                                   "Areg"
#                                   "----------------------> Areg project CMake Status Report Begin <-----------------------"
#                                   "-----------------------> Areg project CMake Status Report End <------------------------"
#                                   )
# ---------------------------------------------------------------------------
function(printAregConfigStatus var_make_print var_prefix var_header var_footer)
    # If the flag is false, skip printing the status
    if (NOT ${var_make_print})
        return()
    endif()

    # Print the header section with separators
    message(STATUS "=======================================================================================")
    message(STATUS "${var_header}")
    message(STATUS "=======================================================================================")

    # Print detailed configuration status, each with the defined prefix
    get_property(_areg_multi_config GLOBAL PROPERTY GENERATOR_IS_MULTI_CONFIG)
    if (_areg_multi_config)
        set(_areg_build_types "configurations '${CMAKE_CONFIGURATION_TYPES}', chosen with 'cmake --build --config'")
    else()
        set(_areg_build_types "build type '${CMAKE_BUILD_TYPE}'")
    endif()
    message(STATUS "${var_prefix}: >>> CMAKE_SOURCE_DIR    = '${CMAKE_SOURCE_DIR}', ${_areg_build_types}")
    message(STATUS "${var_prefix}: >>> Build Environment ..: System '${CMAKE_SYSTEM_NAME}', ${AREG_BITNESS}-bit '${AREG_ARCH}' platform, Env '${AREG_DEVELOP_ENV}'")
    message(STATUS "${var_prefix}: >>> Used CXX-Compiler ..: '${CMAKE_CXX_COMPILER}'")
    message(STATUS "${var_prefix}: >>> Used C-Compiler ....: '${CMAKE_C_COMPILER}'")
    message(STATUS "${var_prefix}: >>> Compiler Version ...: C++ standard 'c++${CMAKE_CXX_STANDARD}', compiler family '${AREG_COMPILER_FAMILY}', target '${AREG_TARGET}'")
    message(STATUS "${var_prefix}: >>> Areg SDK Root ......: '${AREG_SDK_ROOT}'")
    message(STATUS "${var_prefix}: >>> CMake Build Dir ....: '${CMAKE_BINARY_DIR}'")
    string(REPLACE "$<LOWER_CASE:$<CONFIG>>" "<type>" _areg_bin_shown "${AREG_TYPE_BIN_DIR}")
    message(STATUS "${var_prefix}: >>> Binary Output Dir ..: '${_areg_bin_shown}'")
    message(STATUS "${var_prefix}: >>> Generated Files Dir : '${AREG_GENERATE_DIR}'")
    message(STATUS "${var_prefix}: >>> Packages Dir .......: '${FETCHCONTENT_BASE_DIR}'")
    message(STATUS "${var_prefix}: >>> Build Modules ......: areg = '${AREG_LIB_TYPE}', aregextend = static, areglogger = '${AREG_LOGGER_LIB_TYPE}', executable extension '${CMAKE_EXECUTABLE_SUFFIX}'")
    if (AREG_JAVA_FAST_OPT)
        set(_java_fast_state "on")
    elseif (Java_FOUND)
        set(_java_fast_state "off, this runtime does not accept them")
    else()
        set(_java_fast_state "off, no Java runtime")
    endif()
    message(STATUS "${var_prefix}: >>> Java Version .......: '${Java_VERSION_STRING}', Java executable = '${Java_JAVA_EXECUTABLE}', minimum version required = 17")
    message(STATUS "${var_prefix}: >>> Java Launch Options : fast start of the code generator = '${_java_fast_state}'")
    message(STATUS "${var_prefix}: >>> Packages Use .......: SQLite3 package use = '${AREG_SYSTEM_SQLITE}', GTest package use = '${AREG_SYSTEM_GTEST}'")
    message(STATUS "${var_prefix}: >>> Feature Options ....: Logs = '${AREG_LOGGING}', No exceptions = '${AREG_NO_EXCEPTIONS}'")
    message(STATUS "${var_prefix}: >>> Other Options ......: Examples = '${AREG_EXAMPLES}', Unit Tests = '${AREG_TESTS}', Benchmarks = '${AREG_BENCHMARKS}'")
    message(STATUS "${var_prefix}: >>> Installation .......: Enabled = '${AREG_INSTALL}', location = '${CMAKE_INSTALL_PREFIX}'")

    # Print the footer section with separators
    message(STATUS "=======================================================================================")
    message(STATUS "${var_footer}")
    message(STATUS "=======================================================================================")

endfunction(printAregConfigStatus)

