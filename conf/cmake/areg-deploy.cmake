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
# own and then renamed into place.
#
# A file of the project always replaces the file of the same name. The default file
# replaces only a copy of an earlier default: 'config/.areg.default' keeps the hash of
# the last default copied, so a project file or a file edited by hand stays.
# ###########################################################################

if ("${AREG_DEST}" STREQUAL "" OR "${AREG_TOKEN}" STREQUAL "")
    message(FATAL_ERROR "Areg: the deployment directory or the target name is not given.")
endif()

# Sets ${var_same} to TRUE if both files exist and have the same content.
function(aregSameFile var_same file_a file_b)
    set(_same FALSE)
    if (EXISTS "${file_b}")
        file(SIZE "${file_a}" _size_a)
        file(SIZE "${file_b}" _size_b)
        if (_size_a EQUAL _size_b)
            file(SHA1 "${file_a}" _hash_a)
            file(SHA1 "${file_b}" _hash_b)
            if ("${_hash_a}" STREQUAL "${_hash_b}")
                set(_same TRUE)
            endif()
        endif()
    endif()
    set(${var_same} ${_same} PARENT_SCOPE)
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
    file(RENAME "${_temp}" "${_target}" RESULT _result)
    if (NOT _result EQUAL 0)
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
    set(_stamp  "${AREG_DEST}/config/.areg.default")
    set(_replace TRUE)
    file(SHA1 "${AREG_DEFAULT}" _hash_default)
    if (EXISTS "${_target}")
        file(SHA1 "${_target}" _hash_target)
        set(_hash_stamp "")
        if (EXISTS "${_stamp}")
            file(READ "${_stamp}" _hash_stamp)
            string(STRIP "${_hash_stamp}" _hash_stamp)
        endif()
        if (NOT "${_hash_target}" STREQUAL "${_hash_stamp}" AND NOT "${_hash_target}" STREQUAL "${_hash_default}")
            set(_replace FALSE)
        endif()
    endif()
    if (_replace)
        aregDeployFile("${AREG_DEFAULT}" "${AREG_DEST}/config")
        file(WRITE "${_stamp}.${AREG_TOKEN}.tmp" "${_hash_default}\n")
        file(RENAME "${_stamp}.${AREG_TOKEN}.tmp" "${_stamp}" RESULT _result)
        if (NOT _result EQUAL 0)
            file(REMOVE "${_stamp}.${AREG_TOKEN}.tmp")
        endif()
    endif()
endif()

foreach(_file IN LISTS AREG_CONFIG)
    aregDeployFile("${_file}" "${AREG_DEST}/config")
endforeach()
