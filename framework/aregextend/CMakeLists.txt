set(aregextend_SRC)

include("${AREG_FRAMEWORK}/aregextend/console/private/CMakeLists.txt")
include("${AREG_FRAMEWORK}/aregextend/service/private/CMakeLists.txt")

if (WIN32 AND NOT MINGW)
    set_source_files_properties("${AREG_FRAMEWORK}/aregextend/resources/aregextend.rc" PROPERTIES LANGUAGE RC)
    list(APPEND aregextend_SRC "${AREG_FRAMEWORK}/aregextend/resources/aregextend.rc")
endif()

add_library(aregextend STATIC ${aregextend_SRC})
add_library(areg::aregextend ALIAS aregextend)
target_compile_definitions(aregextend PRIVATE _LIB)
if (NOT WIN32 OR MINGW)
    target_compile_options(aregextend PRIVATE -fPIC)
endif()
target_compile_options(aregextend PRIVATE "${AREG_OPT_DISABLE_WARN_TOOLS}")
target_link_libraries(aregextend PUBLIC areg::areg)
target_include_directories(aregextend BEFORE PRIVATE "${CMAKE_CURRENT_LIST_DIR}")
