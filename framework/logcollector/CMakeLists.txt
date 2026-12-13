set(logger_SRC)

include("${AREG_FRAMEWORK}/logcollector/app/private/CMakeLists.txt")
include("${AREG_FRAMEWORK}/logcollector/service/private/CMakeLists.txt")

set(_resources "${AREG_FRAMEWORK}/logcollector/resources")
if (WIN32 AND NOT MINGW)
    list(APPEND logger_SRC "${_resources}/logcollector.rc")
endif()

addExecutable(logcollector ${logger_SRC} ${AREG_SQLITE_LIB_REF})
add_executable(areg::logcollector ALIAS logcollector)
target_compile_options(logcollector PRIVATE "${AREG_OPT_DISABLE_WARN_TOOLS}")

# The scripts that register the log collector as a system service.
if (WIN32 OR CYGWIN)
    aregDeployConfig(logcollector "${_resources}/logcollector.service.install.bat" "${_resources}/logcollector.service.uninstall.bat")
else()
    aregDeployConfig(logcollector "${_resources}/logcollector.service")
endif()
unset(_resources)
