# ###########################################################################
# Areg SDK post-build deployment script
# Copyright 2022-2026 Aregtech (Artak Avetyan)
# ###########################################################################
#
# Run by the post-build step of aregDeployRuntime and aregDeployConfig:
#   cmake -DAREG_DEST=<dir> -DAREG_TOKEN=<target> [-DAREG_DLLS=<files>] [-DAREG_DEFAULT=<file>]
#         [-DAREG_CONFIG=<files>] -P areg-deploy.cmake
#
#   AREG_DEST    -- The directory of the executable.
#   AREG_TOKEN   -- The name of the executable target, unique among the build steps.
#   AREG_DLLS    -- Shared libraries to copy into AREG_DEST.
#   AREG_DEFAULT -- The default configuration file of the SDK, copied into AREG_DEST/config.
#   AREG_CONFIG  -- Files of the project, copied into AREG_DEST/config.
#
# A file is copied only when the target is missing or differs. Several executables may
# deploy into one directory at the same time, so a file is written under a name of its
# own and then renamed into place, and a file that may be replaced meanwhile is read by
# a separate process, whose failure only means "not known".
#
# A file of the project always replaces the file of the same name. The default file
# replaces only a copy of an earlier default: 'config/.areg.default.<sha1>' marks the
# content of each default copied, so a project file or a file edited by hand stays.
# ###########################################################################

if ("${AREG_DEST}" STREQUAL "" OR "${AREG_TOKEN}" STREQUAL "")
    message(FATAL_ERROR "Areg: the deployment directory or the target name is not given.")
endif()

# Sets ${var_same} to TRUE if both files exist and have the same content.
function(aregSameFile var_same file_a file_b)
    set(_same FALSE)
    if (EXISTS "${file_b}")
        execute_process(COMMAND "${CMAKE_COMMAND}" -E compare_files "${file_a}" "${file_b}"
                        RESULT_VARIABLE _result OUTPUT_QUIET ERROR_QUIET)
        if ("${_result}" STREQUAL "0")
            set(_same TRUE)
        endif()
    endif()
    set(${var_same} ${_same} PARENT_SCOPE)
endfunction()

# Sets ${var_hash} to the SHA1 of the file, or to an empty string if it cannot be read.
function(aregFileHash var_hash file_name)
    execute_process(COMMAND "${CMAKE_COMMAND}" -E sha1sum "${file_name}"
                    RESULT_VARIABLE _result OUTPUT_VARIABLE _output ERROR_QUIET)
    set(_hash "")
    if ("${_result}" STREQUAL "0")
        string(REGEX MATCH "^[0-9a-f]+" _hash "${_output}")
    endif()
    set(${var_hash} "${_hash}" PARENT_SCOPE)
endfunction()

# Renames the file into place; a few retries while another build step holds the target.
function(aregRenameInto var_result temp_file target_file)
    foreach(_attempt RANGE 20)
        file(RENAME "${temp_file}" "${target_file}" RESULT _result)
        if ("${_result}" STREQUAL "0")
            break()
        endif()
        execute_process(COMMAND "${CMAKE_COMMAND}" -E sleep 0.05)
    endforeach()
    set(${var_result} "${_result}" PARENT_SCOPE)
endfunction()

function(aregDeployFile source_file target_dir)
    cmake_path(GET source_file FILENAME _name)
    set(_target "${target_dir}/${_name}")
    cmake_path(COMPARE "${source_file}" EQUAL "${_target}" _is_self)
    if (_is_self)
        return()
    endif()

    aregSameFile(_same "${source_file}" "${_target}")
    if (_same)
        return()
    endif()

    set(_temp "${_target}.${AREG_TOKEN}.tmp")
    file(MAKE_DIRECTORY "${target_dir}")
    file(COPY_FILE "${source_file}" "${_temp}")
    aregRenameInto(_result "${_temp}" "${_target}")
    if (NOT "${_result}" STREQUAL "0")
        file(REMOVE "${_temp}")
        aregSameFile(_same "${source_file}" "${_target}")
        if (NOT _same)
            message(FATAL_ERROR "Areg: cannot replace '${_target}': ${_result}")
        endif()
    endif()
endfunction()

foreach(_file IN LISTS AREG_DLLS)
    aregDeployFile("${_file}" "${AREG_DEST}")
endforeach()

if (NOT "${AREG_DEFAULT}" STREQUAL "")
    cmake_path(GET AREG_DEFAULT FILENAME _name)
    set(_target "${AREG_DEST}/config/${_name}")
    file(SHA1 "${AREG_DEFAULT}" _hash_default)
    set(_replace TRUE)
    if (EXISTS "${_target}")
        aregFileHash(_hash_target "${_target}")
        if (NOT "${_hash_target}" STREQUAL "${_hash_default}" AND NOT EXISTS "${AREG_DEST}/config/.areg.default.${_hash_target}")
            set(_replace FALSE)
        endif()
    endif()
    if (_replace)
        aregDeployFile("${AREG_DEFAULT}" "${AREG_DEST}/config")
        set(_stamp "${AREG_DEST}/config/.areg.default.${_hash_default}")
        if (NOT EXISTS "${_stamp}")
            file(WRITE "${_stamp}.${AREG_TOKEN}.tmp" "")
            file(RENAME "${_stamp}.${AREG_TOKEN}.tmp" "${_stamp}" RESULT _result)
            if (NOT "${_result}" STREQUAL "0")
                file(REMOVE "${_stamp}.${AREG_TOKEN}.tmp")
            endif()
        endif()
    endif()
endif()

foreach(_file IN LISTS AREG_CONFIG)
    aregDeployFile("${_file}" "${AREG_DEST}/config")
endforeach()
