# ###########################################################################
# Areg SDK functions for projects that use Areg
# Copyright 2022-2027 Aregtech (Artak Avetyan)
# ###########################################################################
#
# Loaded by 'find_package(areg)', by 'FetchContent_MakeAvailable(areg)' and by the Areg
# build itself. A project includes nothing else.
#
#   addExecutable(<name> <sources and libraries>...)
#   addStaticLib(<name> <sources and libraries>...)
#   addSharedLib(<name> <sources and libraries>...)
#   addServiceInterface(<library> <document.siml>)
#   addStateMachine(<library> <document.fsml>)
#   addDataType(<library> <document.dtml>)
#   aregDeployRuntime(<target>)
#   aregDeployConfig(<target> <files>...)
#
# The functions add no compiler or linker option: a target built with them gets the
# project's own settings plus the usage requirements of 'areg::areg'. Every target links
# 'areg::aregextend', which brings 'areg::areg'. An executable gets the Areg shared
# libraries it loads and 'config/areg.init' copied beside it after each build.
#
# The generated code goes under AREG_GENERATE_DIR, '<build>/generate' when not set.
# The code generator needs Java 17 or newer.
# ###########################################################################

include_guard(GLOBAL)

if (CMAKE_VERSION VERSION_LESS 3.25)
    message(FATAL_ERROR "Areg: CMake 3.25 or newer is required, this is CMake ${CMAKE_VERSION}.")
endif()

# The loader names where the SDK files are, before including this file.
foreach(_areg_prop AREG_SDK_ROOT AREG_SDK_HEADERS AREG_SDK_AGENT_DIR AREG_SDK_CODEGEN AREG_SDK_CONFIG_FILE)
    get_property(_areg_set GLOBAL PROPERTY ${_areg_prop} SET)
    if (NOT _areg_set)
        message(FATAL_ERROR "Areg: the global property '${_areg_prop}' is not set before loading 'areg-functions.cmake'.")
    endif()
endforeach()
unset(_areg_prop)
unset(_areg_set)
set_property(GLOBAL PROPERTY AREG_SDK_DEPLOY_SCRIPT "${CMAKE_CURRENT_LIST_DIR}/areg-deploy.cmake")

# Tells a tool or an agent where the SDK is, for this build tree.
get_property(_areg_root    GLOBAL PROPERTY AREG_SDK_ROOT)
get_property(_areg_headers GLOBAL PROPERTY AREG_SDK_HEADERS)
get_property(_areg_agent   GLOBAL PROPERTY AREG_SDK_AGENT_DIR)
get_property(_areg_codegen GLOBAL PROPERTY AREG_SDK_CODEGEN)
cmake_path(GET _areg_codegen PARENT_PATH _areg_schema)
file(WRITE "${CMAKE_BINARY_DIR}/areg-sdk.paths"
"# Where the Areg SDK is, resolved for this build tree.\n\
sdk_root   = ${_areg_root}\n\
headers    = ${_areg_headers}\n\
agent_docs = ${_areg_agent}/docs/agent\n\
agents_md  = ${_areg_agent}/AGENTS.md\n\
codegen    = ${_areg_codegen}\n\
schema     = ${_areg_schema}/schema\n")
unset(_areg_root)
unset(_areg_headers)
unset(_areg_agent)
unset(_areg_codegen)
unset(_areg_schema)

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
# Function ...: aregFindJava
# Purpose ....: Finds a Java 17 or newer runtime for the code generator, once per build tree.
#               Sets the global properties AREG_JAVA (the executable, empty when not found)
#               and AREG_JAVA_OPTIONS (the options that start the generator faster).
# Parameters .: ${var_found} [out] -- Name of the variable set to TRUE or FALSE.
# Usage ......: aregFindJava(<found-var>)
# ---------------------------------------------------------------------------
function(aregFindJava var_found)
    get_property(_known GLOBAL PROPERTY AREG_JAVA SET)
    if (NOT _known)
        find_package(Java 17 QUIET COMPONENTS Runtime)
        set(_java "")
        set(_options "")
        if (Java_FOUND)
            set(_java "${Java_JAVA_EXECUTABLE}")
            execute_process(COMMAND "${_java}" -XX:TieredStopAtLevel=1 -XX:+UseSerialGC -version
                            OUTPUT_QUIET ERROR_QUIET RESULT_VARIABLE _fast)
            if (_fast EQUAL 0)
                set(_options -XX:TieredStopAtLevel=1 -XX:+UseSerialGC)
            endif()
        endif()
        set_property(GLOBAL PROPERTY AREG_JAVA "${_java}")
        set_property(GLOBAL PROPERTY AREG_JAVA_OPTIONS "${_options}")
    endif()

    get_property(_java GLOBAL PROPERTY AREG_JAVA)
    if ("${_java}" STREQUAL "")
        set(${var_found} FALSE PARENT_SCOPE)
    else()
        set(${var_found} TRUE PARENT_SCOPE)
    endif()
endfunction(aregFindJava)

# ---------------------------------------------------------------------------
# Function ...: aregSetupTarget
# Purpose ....: Links a target made by addExecutable, addStaticLib or addSharedLib with
#               Areg and the given libraries, and adds the directory of the calling
#               CMakeLists.txt to its include path. A static library is compiled as
#               position independent code, unless CMAKE_POSITION_INDEPENDENT_CODE is set.
# Parameters .: ${target_name}   -- The target.
#               ${link_scope}    -- PUBLIC for a library, PRIVATE for an executable.
#               ${library_list}  -- Libraries to link.
#               ${resource_list} -- Windows resource files among the sources.
# Usage ......: Not called directly.
# ---------------------------------------------------------------------------
function(aregSetupTarget target_name link_scope library_list resource_list)
    target_link_libraries(${target_name} ${link_scope} ${library_list} areg::aregextend)
    target_include_directories(${target_name} BEFORE PRIVATE "${CMAKE_CURRENT_LIST_DIR}")

    get_target_property(_type ${target_name} TYPE)
    if ("${_type}" STREQUAL "STATIC_LIBRARY" AND NOT DEFINED CMAKE_POSITION_INDEPENDENT_CODE)
        set_target_properties(${target_name} PROPERTIES POSITION_INDEPENDENT_CODE ON)
    endif()

    if (WIN32 AND NOT MINGW AND NOT "${resource_list}" STREQUAL "")
        set_source_files_properties(${resource_list} PROPERTIES LANGUAGE RC)
    endif()
endfunction(aregSetupTarget)

# ---------------------------------------------------------------------------
# Function ...: addExecutable
# Purpose ....: Creates an executable that uses Areg. The arguments are sources and
#               libraries in any order: a CMake target or a library file is linked, any
#               other file is compiled. The Areg shared libraries and 'config/areg.init'
#               are copied beside the executable after each build.
# Parameters .: ${target_name} -- The name of the executable.
#               ${ARGN}        -- Sources, '.rc' resources and libraries.
# Usage ......: addExecutable(<name> <sources and libraries>...)
# Example ....: addExecutable(hello hello_generated src/main.cpp src/HelloService.cpp)
# ---------------------------------------------------------------------------
function(addExecutable target_name)
    set(_sources "")
    set(_libs "")
    set(_resources "")
    aregParseArguments(_sources _libs _resources ${ARGN})
    if (NOT _sources)
        message(FATAL_ERROR "Areg: the executable '${target_name}' has no source file.")
    endif()

    add_executable(${target_name} ${_sources})
    aregSetupTarget(${target_name} PRIVATE "${_libs}" "${_resources}")
    aregDeployRuntime(${target_name})
endfunction(addExecutable)

# ---------------------------------------------------------------------------
# Function ...: addStaticLib
# Purpose ....: Creates a static library that uses Areg. The arguments are sources and
#               libraries in any order, as in addExecutable. The libraries and Areg are
#               linked PUBLIC, so whatever links this library gets them too.
# Parameters .: ${target_name} -- The name of the library.
#               ${ARGN}        -- Sources, '.rc' resources and libraries.
# Usage ......: addStaticLib(<name> <sources and libraries>...)
# Example ....: addStaticLib(hello_common src/common/Utility.cpp)
# ---------------------------------------------------------------------------
function(addStaticLib target_name)
    set(_sources "")
    set(_libs "")
    set(_resources "")
    aregParseArguments(_sources _libs _resources ${ARGN})
    if (NOT _sources)
        message(FATAL_ERROR "Areg: the static library '${target_name}' has no source file.")
    endif()

    add_library(${target_name} STATIC ${_sources})
    aregSetupTarget(${target_name} PUBLIC "${_libs}" "${_resources}")
endfunction(addStaticLib)

# ---------------------------------------------------------------------------
# Function ...: addSharedLib
# Purpose ....: Creates a shared library that uses Areg. The arguments are sources and
#               libraries in any order, as in addExecutable. The libraries and Areg are
#               linked PUBLIC. Exporting the symbols is the library's own business.
# Parameters .: ${target_name} -- The name of the library.
#               ${ARGN}        -- Sources, '.rc' resources and libraries.
# Usage ......: addSharedLib(<name> <sources and libraries>...)
# Example ....: addSharedLib(hello_plugin src/plugin/Plugin.cpp)
# ---------------------------------------------------------------------------
function(addSharedLib target_name)
    set(_sources "")
    set(_libs "")
    set(_resources "")
    aregParseArguments(_sources _libs _resources ${ARGN})
    if (NOT _sources)
        message(FATAL_ERROR "Areg: the shared library '${target_name}' has no source file.")
    endif()

    add_library(${target_name} SHARED ${_sources})
    aregSetupTarget(${target_name} PUBLIC "${_libs}" "${_resources}")
endfunction(addSharedLib)

# ---------------------------------------------------------------------------
# Function ...: aregDeployRuntime
# Purpose ....: After each build of ${target_name}, copies beside it the shared libraries
#               it loads (on Windows and Cygwin) and 'config/areg.init'. An existing file
#               is replaced only when it differs. addExecutable calls it; call it for an
#               executable made with add_executable().
# Parameters .: ${target_name} -- An executable target.
# Usage ......: aregDeployRuntime(<target>)
# ---------------------------------------------------------------------------
function(aregDeployRuntime target_name)
    get_property(_script GLOBAL PROPERTY AREG_SDK_DEPLOY_SCRIPT)
    get_property(_init   GLOBAL PROPERTY AREG_SDK_CONFIG_FILE)
    add_custom_command(TARGET ${target_name} POST_BUILD
                       COMMAND "${CMAKE_COMMAND}"
                               "-DAREG_DEST=$<TARGET_FILE_DIR:${target_name}>"
                               "-DAREG_TOKEN=${target_name}"
                               "-DAREG_DLLS=$<TARGET_RUNTIME_DLLS:${target_name}>"
                               "-DAREG_DEFAULT=${_init}"
                               -P "${_script}"
                       VERBATIM)
    set_property(TARGET ${target_name} APPEND PROPERTY LINK_DEPENDS "${_init}")
endfunction(aregDeployRuntime)

# ---------------------------------------------------------------------------
# Function ...: aregDeployConfig
# Purpose ....: After each build of ${target_name}, copies the given files into the
#               'config' folder beside it, where an Areg application reads its
#               configuration. A file named 'areg.init' replaces the default one.
# Parameters .: ${target_name} -- An executable target.
#               ${ARGN}        -- Files, absolute or relative to the current source directory.
# Usage ......: aregDeployConfig(<target> <files>...)
# Example ....: aregDeployConfig(hello config/hello.init)
# ---------------------------------------------------------------------------
function(aregDeployConfig target_name)
    set(_files "")
    foreach(_file IN LISTS ARGN)
        aregAbsolutePath(_path "${_file}" "${CMAKE_CURRENT_SOURCE_DIR}")
        if (NOT EXISTS "${_path}")
            message(FATAL_ERROR "Areg: the configuration file '${_file}' of '${target_name}' does not exist.")
        endif()
        list(APPEND _files "${_path}")
    endforeach()

    get_property(_script GLOBAL PROPERTY AREG_SDK_DEPLOY_SCRIPT)
    add_custom_command(TARGET ${target_name} POST_BUILD
                       COMMAND "${CMAKE_COMMAND}"
                               "-DAREG_DEST=$<TARGET_FILE_DIR:${target_name}>"
                               "-DAREG_TOKEN=${target_name}"
                               "-DAREG_CONFIG=${_files}"
                               -P "${_script}"
                       VERBATIM)
    set_property(TARGET ${target_name} APPEND PROPERTY LINK_DEPENDS ${_files})
endfunction(aregDeployConfig)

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

    aregFindJava(_java_found)
    if (NOT _java_found)
        message(FATAL_ERROR "Areg: Java 17 or newer is not found, it runs the code generator for \'${model_doc}\'. Install Java 17 or newer, or name it with -DJava_JAVA_EXECUTABLE=<path>.")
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
        add_library(${lib_name} SHARED)
    else()
        message(STATUS "Areg Setup: Adding new generated static library ${lib_name}")
        add_library(${lib_name} STATIC)
        if (NOT DEFINED CMAKE_POSITION_INDEPENDENT_CODE)
            set_target_properties(${lib_name} PROPERTIES POSITION_INDEPENDENT_CODE ON)
        endif()
    endif()

    # Not set, the build type decides whether the generated code logs values.
    if (NOT "${AREG_LOG_VALUES}" STREQUAL "")
        target_compile_definitions(${lib_name} PRIVATE AREG_LOG_VALUES=$<BOOL:${AREG_LOG_VALUES}>)
    endif()

    # The generated headers include Areg and the headers of the declaring directory. The code that uses
    # them includes them from the generate root.
    target_link_libraries(${lib_name} PUBLIC areg::areg)
    target_include_directories(${lib_name} BEFORE PUBLIC "$<BUILD_INTERFACE:${CMAKE_CURRENT_LIST_DIR}>")
    target_include_directories(${lib_name} PUBLIC "$<BUILD_INTERFACE:${_gen_root}>")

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

    get_property(_java         GLOBAL PROPERTY AREG_JAVA)
    get_property(_java_options GLOBAL PROPERTY AREG_JAVA_OPTIONS)

    # Warnings the generated code may raise with the project's own warning level.
    set(_codegen_warnings "")
    if (CMAKE_CXX_COMPILER_ID MATCHES "Clang")
        set(_codegen_warnings -Wno-switch-enum -Wno-extra-semi-stmt -Wno-unused-parameter)
    endif()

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
        set(_grp_${_gid}_COMMAND  ${_java} ${_java_options} -jar ${_tool_jar} ${_codegen_args})

        # A rejected document reaches the compiler as a missing header, naming neither the
        # document nor the reason. The tool output names them, this only stops the configure.
        execute_process(COMMAND ${_java} ${_java_options} -jar ${_tool_jar} ${_codegen_args}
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
                                    PROPERTIES COMPILE_OPTIONS "${_codegen_warnings}")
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

    if ("${AREG_GENERATE_DIR}" STREQUAL "")
        set(_gen_root "${CMAKE_BINARY_DIR}/generate")
    else()
        set(_gen_root "${AREG_GENERATE_DIR}")
    endif()
    get_property(_codegen GLOBAL PROPERTY AREG_SDK_CODEGEN)

    aregAddGeneratedDocument(${lib_name}
                             "${_doc_full}"
                             "${_src_root}"
                             "${_gen_root}"
                             "${_gen_path}"
                             "${_codegen}"
                             ${ARGN})
endfunction(aregAddProjectDocument)

# ---------------------------------------------------------------------------
# Function ...: addServiceInterfaceEx
# Purpose ....: Generates the code of one Service Interface document (.siml) into a library.
#               The generated files are placed under ${AREG_GENERATE_DIR}, '<build>/generate'
#               when not set, in the folder the document's own path names under ${source_root}.
# Parameters .: ${lib_name}         -- The name of the library to receive the generated code.
#               ${source_root}      -- The root directory containing the project's source files.
#               ${siml_path}        -- Path to the Service Interface document (.siml), relative to ${source_root}.
#               ${lib_type}         -- Optional: 'static' (default) or 'shared'.
#               ${export_keyword}   -- Optional: the symbol export keyword. Empty by default for both library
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
#               addServiceInterfaceEx: only the document type differs, and the tool picks
#               its generator from the extension.
#
#               A document that imports other machines needs no more calls than one that does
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
#               addServiceInterfaceEx: only the document type differs.
#
#               A .dtml that is included by a service interface or a state machine needs no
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
