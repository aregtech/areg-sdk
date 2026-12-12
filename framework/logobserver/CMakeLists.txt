set(logobserver_SRC)

include("${AREG_FRAMEWORK}/logobserver/app/private/CMakeLists.txt")

if (WIN32 AND NOT MINGW)
    list(APPEND logobserver_SRC "${AREG_FRAMEWORK}/logobserver/resources/logobserver.rc")
endif()

if (AREG_LOGGER_LIB_TYPE STREQUAL "shared")
    addExecutable(logobserver ${logobserver_SRC} areglogger)
else()
    addExecutable(logobserver ${logobserver_SRC} areglogger ${AREG_SQLITE_LIB_REF})
endif()
add_executable(areg::logobserver ALIAS logobserver)
target_compile_options(logobserver PRIVATE "${AREG_OPT_DISABLE_WARN_TOOLS}")
