set(logobserver_SRC)

include("${AREG_FRAMEWORK}/logobserver/app/private/CMakeLists.txt")

if ((${AREG_DEVELOP_ENV} MATCHES "Win32") AND (NOT MINGW))
    set_source_files_properties("${AREG_FRAMEWORK}/logobserver/resources/logobserver.rc" PROPERTIES LANGUAGE RC)
    list(APPEND logobserver_SRC "${AREG_FRAMEWORK}/logobserver/resources/logobserver.rc")
endif()

# ##################################################################
# build log observer console application
# ##################################################################
if (AREG_LOGGER_LIB_TYPE MATCHES "shared")
    addExecutableEx(logobserver ${AREG_PACKAGE_NAME} "${logobserver_SRC}" areglogger)
else ()
    addExecutableEx(logobserver ${AREG_PACKAGE_NAME} "${logobserver_SRC}" areglogger ${AREG_SQLITE_LIB_REF})
endif()

target_compile_options(logobserver PRIVATE "${AREG_OPT_DISABLE_WARN_TOOLS}")
