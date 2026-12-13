# ###########################################################################
# Either build 'aregsqlite3' static library or use system available 'sqlite3' build
# ###########################################################################

set(AREG_SQLITE_FOUND FALSE)
if (AREG_SYSTEM_SQLITE)
    aregFindSQLitePackage(AREG_SQLITE_FOUND)
endif()

if (AREG_SQLITE_FOUND)
    message(STATUS "Areg: uses the installed SQLite3 package")
    set(AREG_SQLITE_LIB_REF SQLite::SQLite3)
    set(AREG_SQLITE_LIB     sqlite3)
    add_compile_definitions(USE_SQLITE_PACKAGE=1)
else()
    if (AREG_SYSTEM_SQLITE)
        message(STATUS "Areg: could not find SQLite3, builds the 'aregsqlite3' library from the bundled sources.")
    else()
        message(STATUS "Areg: builds the 'aregsqlite3' library from the bundled sources.")
    endif()

    set(AREG_SQLITE_LIB_REF areg::aregsqlite3)
    set(AREG_SQLITE_LIB     aregsqlite3)
    include_directories("${AREG_THIRDPARTY}/sqlite3")
    add_library(aregsqlite3 STATIC "${AREG_THIRDPARTY}/sqlite3/amalgamation/sqlite3.c")
    add_library(areg::aregsqlite3 ALIAS aregsqlite3)
    target_compile_definitions(aregsqlite3 PRIVATE _LIB)
    target_link_libraries(aregsqlite3 PRIVATE ${AREG_LINK_LIBRARIES})
    if (NOT WIN32 OR MINGW)
        target_compile_options(aregsqlite3 PRIVATE "-Bstatic" -fPIC)
    endif()
    target_compile_options(aregsqlite3 PRIVATE -DUSE_SQLITE_PACKAGE=0 "${AREG_OPT_DISABLE_WARN_THIRDPARTY}")
endif()
