set(mtrouter_SRC)

include("${AREG_FRAMEWORK}/mtrouter/app/private/CMakeLists.txt")
include("${AREG_FRAMEWORK}/mtrouter/service/private/CMakeLists.txt")

set(_resources "${AREG_FRAMEWORK}/mtrouter/resources")
if (WIN32 AND NOT MINGW)
    list(APPEND mtrouter_SRC "${_resources}/mtrouter.rc")
endif()

addExecutable(mtrouter ${mtrouter_SRC})
add_executable(areg::mtrouter ALIAS mtrouter)
target_compile_options(mtrouter PRIVATE "${AREG_OPT_DISABLE_WARN_TOOLS}")

# The scripts that register the router as a system service.
if (WIN32 OR CYGWIN)
    aregDeployConfig(mtrouter "${_resources}/mtrouter.service.install.bat" "${_resources}/mtrouter.service.uninstall.bat")
else()
    aregDeployConfig(mtrouter "${_resources}/mtrouter.service")
endif()
unset(_resources)
