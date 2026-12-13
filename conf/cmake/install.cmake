# ###########################################################################
# Configuration file to install Areg SDK modules.
# Copyright 2022-2026 Aregtech (Artak Avetyan)
# ###########################################################################
#
# As the top level project, Areg installs the SDK: libraries, headers, tools, the CMake
# package and the agent documentation. As a subproject it installs only what the programs
# of the including project load at run time: the shared libraries, the tools and
# 'config/areg.init', beside the programs in CMAKE_INSTALL_BINDIR.
# ###########################################################################

include(GNUInstallDirs)

if (NOT PROJECT_IS_TOP_LEVEL)
    set(_areg_runtime mtrouter logcollector logobserver)
    if (AREG_LIB_TYPE STREQUAL "shared")
        list(APPEND _areg_runtime areg)
    endif()
    if (AREG_LOGGER_LIB_TYPE STREQUAL "shared")
        list(APPEND _areg_runtime areglogger)
    endif()
    # The installed tools load the libraries from the library folder, unless the project sets its own path.
    if (NOT DEFINED CMAKE_INSTALL_RPATH)
        file(RELATIVE_PATH _areg_rpath "/${CMAKE_INSTALL_BINDIR}" "/${CMAKE_INSTALL_LIBDIR}")
        if (APPLE)
            set_target_properties(mtrouter logcollector logobserver PROPERTIES INSTALL_RPATH "@loader_path/${_areg_rpath}")
        elseif (UNIX)
            set_target_properties(mtrouter logcollector logobserver PROPERTIES INSTALL_RPATH "$ORIGIN/${_areg_rpath}")
        endif()
        unset(_areg_rpath)
    endif()
    install(TARGETS ${_areg_runtime}
        RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR}  COMPONENT Runtime
        LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR}  COMPONENT Runtime  NAMELINK_SKIP
    )
    install(FILES "${AREG_FRAMEWORK}/areg/resources/areg.init"
            DESTINATION ${CMAKE_INSTALL_BINDIR}/config
            COMPONENT Runtime
    )
    unset(_areg_runtime)
    return()
endif()

# On 64-bit Windows the default location is the 64-bit 'Program Files', also without '-A x64'.
if (CMAKE_INSTALL_PREFIX_INITIALIZED_TO_DEFAULT
    AND WIN32 AND NOT CYGWIN AND CMAKE_SIZEOF_VOID_P EQUAL 8 AND NOT "$ENV{ProgramW6432}" STREQUAL "")
    file(TO_CMAKE_PATH "$ENV{ProgramW6432}/${PROJECT_NAME}" _areg_prefix)
    set(CMAKE_INSTALL_PREFIX "${_areg_prefix}" CACHE PATH "Install path prefix, prepended onto install directories." FORCE)
    unset(_areg_prefix)
endif()

message(STATUS "Areg: >>> Preparing Areg SDK installation settings, Package name = '${AREG_PACKAGE_NAME}', Destination = '${CMAKE_INSTALL_PREFIX}'")

include(CMakePackageConfigHelpers)
set(AREG_EXPORTS_DIR "${AREG_SDK_ROOT}/conf/exports")

# With the MSVC runtime, a Debug and a Release build install libraries of different names.
if (MSVC)
    set(AREG_MSVC_RUNTIME TRUE)
else()
    set(AREG_MSVC_RUNTIME FALSE)
endif()

# The libraries are found by the installed headers.
target_include_directories(areg         PUBLIC $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>)
target_include_directories(aregextend   PUBLIC $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>)
target_include_directories(areglogger   PUBLIC $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>)

# The public headers, and the private headers they include directly or through other headers.
set(_areg_headers)
foreach(_areg_lib areg aregextend areglogger)
    file(GLOB_RECURSE _areg_found RELATIVE "${AREG_FRAMEWORK}" "${AREG_FRAMEWORK}/${_areg_lib}/*.h" "${AREG_FRAMEWORK}/${_areg_lib}/*.hpp")
    list(APPEND _areg_headers ${_areg_found})
endforeach()
set(_areg_install_headers)
set(_areg_private_headers)
foreach(_areg_header IN LISTS _areg_headers)
    if ("${_areg_header}" MATCHES "/private/")
        list(APPEND _areg_private_headers "${_areg_header}")
    else()
        list(APPEND _areg_install_headers "${_areg_header}")
    endif()
endforeach()
set(_areg_scan ${_areg_install_headers})
while (_areg_scan)
    list(POP_FRONT _areg_scan _areg_header)
    file(STRINGS "${AREG_FRAMEWORK}/${_areg_header}" _areg_includes REGEX "^[ \t]*#[ \t]*include[ \t]*\"[^\"]+/private/[^\"]+\"")
    foreach(_areg_line IN LISTS _areg_includes)
        string(REGEX REPLACE "^[^\"]*\"([^\"]+)\".*$" "\\1" _areg_include "${_areg_line}")
        if ("${_areg_include}" IN_LIST _areg_private_headers AND NOT "${_areg_include}" IN_LIST _areg_install_headers)
            list(APPEND _areg_install_headers "${_areg_include}")
            list(APPEND _areg_scan "${_areg_include}")
        endif()
    endforeach()
endwhile()
foreach(_areg_header IN LISTS _areg_install_headers)
    get_filename_component(_areg_dir "${_areg_header}" DIRECTORY)
    install(FILES "${AREG_FRAMEWORK}/${_areg_header}" DESTINATION "${CMAKE_INSTALL_INCLUDEDIR}/${_areg_dir}" COMPONENT Development)
endforeach()
unset(_areg_lib)
unset(_areg_found)
unset(_areg_headers)
unset(_areg_install_headers)
unset(_areg_private_headers)
unset(_areg_scan)
unset(_areg_header)
unset(_areg_includes)
unset(_areg_line)
unset(_areg_include)
unset(_areg_dir)

# The libraries: shared libraries are the runtime, import and static libraries the development part.
set(AREG_INSTALL_LIBRARIES areg aregextend areglogger)
if (NOT AREG_SQLITE_FOUND)
    list(APPEND AREG_INSTALL_LIBRARIES aregsqlite3)
endif()
install(TARGETS ${AREG_INSTALL_LIBRARIES}
    EXPORT ${AREG_PACKAGE_NAME}
    RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR}  COMPONENT Runtime
            PERMISSIONS OWNER_READ OWNER_WRITE OWNER_EXECUTE GROUP_READ WORLD_READ GROUP_EXECUTE WORLD_EXECUTE
    LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR}  COMPONENT Runtime  NAMELINK_COMPONENT Development
            PERMISSIONS OWNER_READ OWNER_WRITE               GROUP_READ WORLD_READ
    ARCHIVE DESTINATION ${CMAKE_INSTALL_LIBDIR}  COMPONENT Development
            PERMISSIONS OWNER_READ OWNER_WRITE               GROUP_READ WORLD_READ
)

# Copy Areg configuration file
install(FILES "${AREG_FRAMEWORK}/areg/resources/areg.init"
            DESTINATION share/${AREG_PACKAGE_NAME}
            COMPONENT Runtime
            PERMISSIONS OWNER_READ OWNER_WRITE GROUP_READ GROUP_WRITE WORLD_READ
)

# Copy Areg SDK open source license
install(FILES LICENSE.txt
            DESTINATION share/${AREG_PACKAGE_NAME}
            COMPONENT Runtime
            RENAME copyright
            PERMISSIONS OWNER_READ OWNER_WRITE GROUP_READ WORLD_READ
)

# The functions for projects that use Areg, loaded by the package configuration.
install(FILES "${AREG_SDK_ROOT}/conf/cmake/areg-functions.cmake"
              "${AREG_SDK_ROOT}/conf/cmake/areg-deploy.cmake"
            DESTINATION share/${AREG_PACKAGE_NAME}
            COMPONENT Development
            PERMISSIONS OWNER_READ OWNER_WRITE GROUP_READ WORLD_READ
)

# The toolchain files, for a project that builds for another processor.
install(DIRECTORY "${AREG_SDK_ROOT}/conf/toolchains/"
            DESTINATION share/${AREG_PACKAGE_NAME}/toolchains
            COMPONENT Development
)

# Copy the tools a project built on areg uses. tools/intern/ holds the tools for
# developing areg itself, and is left out.
install(DIRECTORY tools/
            DESTINATION tools/${AREG_PACKAGE_NAME}
            COMPONENT Development
            DIRECTORY_PERMISSIONS OWNER_READ OWNER_WRITE OWNER_EXECUTE GROUP_READ WORLD_READ GROUP_EXECUTE WORLD_EXECUTE
            PATTERN "intern"    EXCLUDE
            PATTERN "__pycache__" EXCLUDE
)

# With the MSVC runtime, the tools are installed from a Release configuration only.
set(AREG_TOOLS_CONFIGURATIONS)
if (AREG_MSVC_RUNTIME)
    set(AREG_TOOLS_CONFIGURATIONS CONFIGURATIONS Release RelWithDebInfo MinSizeRel)
endif()

# Copy compiled Areg SDK tools: logcollector, logobserver and mtrouter
install(TARGETS logcollector logobserver mtrouter
    EXPORT ${AREG_PACKAGE_NAME}
    ${AREG_TOOLS_CONFIGURATIONS}
    RUNTIME DESTINATION tools/${AREG_PACKAGE_NAME}
            COMPONENT Runtime
            PERMISSIONS OWNER_READ OWNER_WRITE OWNER_EXECUTE GROUP_READ WORLD_READ GROUP_EXECUTE WORLD_EXECUTE
)

# The installed tools load the libraries installed beside them.
if (APPLE)
    set_target_properties(logcollector logobserver mtrouter PROPERTIES INSTALL_RPATH "@loader_path")
elseif (UNIX)
    set_target_properties(logcollector logobserver mtrouter PROPERTIES INSTALL_RPATH "$ORIGIN")
endif()

# Copy additionally areg and areglogger dynamic libraries beside the tools
install(TARGETS areg areglogger
    ${AREG_TOOLS_CONFIGURATIONS}
    RUNTIME DESTINATION tools/${AREG_PACKAGE_NAME}
            COMPONENT Runtime
    LIBRARY DESTINATION tools/${AREG_PACKAGE_NAME}
            COMPONENT Runtime  NAMELINK_SKIP
)

# Copy Areg configuration file
install(FILES "${AREG_FRAMEWORK}/areg/resources/areg.init"
            DESTINATION tools/${AREG_PACKAGE_NAME}/config
            COMPONENT Runtime
            PERMISSIONS OWNER_READ OWNER_WRITE GROUP_READ GROUP_WRITE WORLD_READ
)

# Configure and install `pkg_config` files. Cflags carry the switches the libraries were built with.
set(AREG_PC_CFLAGS)
foreach(_areg_def IN LISTS AREG_USAGE_DEFINITIONS)
    string(APPEND AREG_PC_CFLAGS " -D${_areg_def}")
endforeach()
unset(_areg_def)
string(STRIP "${AREG_PC_CFLAGS}" AREG_PC_CFLAGS)
if (AREG_LOGGER_LIB_TYPE MATCHES "shared")
    set(AREG_PC_LOGGER_CFLAGS -DIMP_LOGGER_DLL)
else()
    set(AREG_PC_LOGGER_CFLAGS -DIMP_LOGGER_LIB)
endif()
configure_file("${AREG_EXPORTS_DIR}/areg.pc.in"         exports/areg.pc         @ONLY)
configure_file("${AREG_EXPORTS_DIR}/aregextend.pc.in"   exports/aregextend.pc   @ONLY)
configure_file("${AREG_EXPORTS_DIR}/areglogger.pc.in"   exports/areglogger.pc   @ONLY)

install(FILES
            "${CMAKE_CURRENT_BINARY_DIR}/exports/areg.pc"
            "${CMAKE_CURRENT_BINARY_DIR}/exports/aregextend.pc"
            "${CMAKE_CURRENT_BINARY_DIR}/exports/areglogger.pc"
            DESTINATION lib/pkgconfig
            COMPONENT Development
)

# The service files name the installed tools by full path. They are written at install time,
# so that the path is the final one, also when 'cmake --install --prefix' sets it. They are
# installed with the tools, from the same configurations.
if ((WIN32) OR (CYGWIN) OR (MINGW))
    set(AREG_SERVICE_FILES  logcollector.service.install.bat    logcollector.service.uninstall.bat
                            mtrouter.service.install.bat        mtrouter.service.uninstall.bat)
elseif(APPLE)
    set(AREG_SERVICE_FILES  tech.areg.logcollector.plist        tech.areg.mtrouter.plist
                            logcollector.service.install.sh     logcollector.service.uninstall.sh
                            mtrouter.service.install.sh         mtrouter.service.uninstall.sh)
else()
    set(AREG_SERVICE_FILES  logcollector.service                mtrouter.service)
endif()

# A relative prefix is made absolute against the directory of the install run, as file(INSTALL) does.
install(CODE "
    get_filename_component(AREG_INSTALL_DST \"\${CMAKE_INSTALL_PREFIX}\" ABSOLUTE BASE_DIR \"\${CMAKE_CURRENT_BINARY_DIR}\")
    set(AREG_PACKAGE_NAME   \"${AREG_PACKAGE_NAME}\")
    set(_files ${AREG_SERVICE_FILES})
    if ((\"${AREG_MSVC_RUNTIME}\" STREQUAL \"TRUE\") AND (\"\${CMAKE_INSTALL_CONFIG_NAME}\" MATCHES \"^[Dd][Ee][Bb][Uu][Gg]$\"))
        set(_files)
    endif()
    foreach(_file \${_files})
        set(_target \"\$ENV{DESTDIR}\${AREG_INSTALL_DST}/share/${AREG_PACKAGE_NAME}/service/\${_file}\")
        message(STATUS \"Installing: \${_target}\")
        if (_file MATCHES \"[.]sh$\")
            configure_file(\"${AREG_EXPORTS_DIR}/\${_file}.in\" \"\${_target}\" @ONLY
                           FILE_PERMISSIONS OWNER_READ OWNER_WRITE OWNER_EXECUTE GROUP_READ GROUP_EXECUTE WORLD_READ WORLD_EXECUTE)
        else()
            configure_file(\"${AREG_EXPORTS_DIR}/\${_file}.in\" \"\${_target}\" @ONLY
                           FILE_PERMISSIONS OWNER_READ OWNER_WRITE GROUP_READ WORLD_READ)
        endif()
        list(APPEND CMAKE_INSTALL_MANIFEST_FILES \"\${_target}\")
    endforeach()
    " COMPONENT Runtime)

# Create and export 'cmake' configuration and version files.
write_basic_package_version_file(exports/${AREG_PACKAGE_NAME}-config-version.cmake VERSION ${PROJECT_VERSION} COMPATIBILITY SameMajorVersion)
configure_package_config_file("${AREG_EXPORTS_DIR}/config.cmake.in"
                              "${CMAKE_CURRENT_BINARY_DIR}/exports/${AREG_PACKAGE_NAME}-config.cmake"
                              INSTALL_DESTINATION share/${AREG_PACKAGE_NAME}
                              PATH_VARS CMAKE_INSTALL_INCLUDEDIR)

export(TARGETS ${AREG_INSTALL_LIBRARIES}
            NAMESPACE ${AREG_PACKAGE_NAME}::
            FILE ${AREG_PACKAGE_NAME}-targets.cmake
            EXPORT_LINK_INTERFACE_LIBRARIES
)

install(FILES
            "${CMAKE_CURRENT_BINARY_DIR}/exports/${AREG_PACKAGE_NAME}-config-version.cmake"
            "${CMAKE_CURRENT_BINARY_DIR}/exports/${AREG_PACKAGE_NAME}-config.cmake"
            DESTINATION share/${AREG_PACKAGE_NAME}
            COMPONENT Development
)

install(EXPORT ${AREG_PACKAGE_NAME}
            DESTINATION share/${AREG_PACKAGE_NAME}
            COMPONENT Development
            NAMESPACE ${AREG_PACKAGE_NAME}::
            FILE ${AREG_PACKAGE_NAME}-targets.cmake
            EXPORT_LINK_INTERFACE_LIBRARIES
)

# Copy an example to create 'areg' based project.
install(DIRECTORY ${AREG_EXPORTS_DIR}/example
            DESTINATION share/${AREG_PACKAGE_NAME}
            COMPONENT Development
)

# Copy the agent documentation, its recipes and the document schemas. The set is
# installed with the same layout it has in the repository, so that every relative
# link inside it resolves from an installation as it does from a clone.
install(FILES ${AREG_SDK_ROOT}/AGENTS.md
              ${AREG_SDK_ROOT}/CODEBASE.md
            DESTINATION share/${AREG_PACKAGE_NAME}/sdk
            COMPONENT Development
)

install(DIRECTORY ${AREG_SDK_ROOT}/docs/agent
            DESTINATION share/${AREG_PACKAGE_NAME}/sdk/docs
            COMPONENT Development
            PATTERN "build" EXCLUDE
            PATTERN "generated" EXCLUDE
)

install(DIRECTORY ${AREG_SDK_ROOT}/tools/schema
            DESTINATION share/${AREG_PACKAGE_NAME}/sdk/tools
            COMPONENT Development
)

# The pages the agent documentation refers to outside its own directory.
install(DIRECTORY ${AREG_SDK_ROOT}/docs/wiki
            DESTINATION share/${AREG_PACKAGE_NAME}/sdk/docs
            COMPONENT Development
)
