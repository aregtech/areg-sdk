set(logobserver_SRC)

include("${AREG_FRAMEWORK}/logobserver/app/private/CMakeLists.txt")

if (WIN32 AND NOT MINGW)
    list(APPEND logobserver_SRC "${AREG_FRAMEWORK}/logobserver/resources/logobserver.rc")
endif()

addExecutable(logobserver ${logobserver_SRC} areglogger)
add_executable(areg::logobserver ALIAS logobserver)
target_compile_options(logobserver PRIVATE "${AREG_OPT_DISABLE_WARN_TOOLS}")
