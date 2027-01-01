# ###########################################################################
# The Google test settings
# Copyright 2022-2027 Aregtech (Artak Avetyan)
# ###########################################################################

if (AREG_TESTS)

    # Test discovery runs before the tests, not after the build, where a test binary cannot or
    # should not run on the build machine: cross builds, ARM, Cygwin and macOS.
    if (CMAKE_CROSSCOMPILING OR CYGWIN OR APPLE OR CMAKE_SYSTEM_PROCESSOR MATCHES "^([Aa][Rr][Mm]|[Aa][Aa][Rr][Cc][Hh]64)" OR "${MSVC_CXX_ARCHITECTURE_ID}" MATCHES "^ARM")
        set(AREG_TEST_DISCOVERY PRE_TEST)
    else()
        set(AREG_TEST_DISCOVERY POST_BUILD)
    endif()
    set(CMAKE_GTEST_DISCOVER_TESTS_DISCOVERY_MODE ${AREG_TEST_DISCOVERY})

    enable_testing()

    set(AREG_GTEST_FOUND FALSE)
    if (AREG_SYSTEM_GTEST)
        aregFindGTestPackage(AREG_GTEST_FOUND)
    endif()

    if (AREG_GTEST_FOUND)
        message(STATUS "Areg: uses the installed GoogleTest package")
        # A shared GoogleTest outside the default search path, like Homebrew on macOS, is found at run time.
        if (APPLE)
            get_target_property(_gtest_lib_path GTest::gtest LOCATION)
            if (_gtest_lib_path AND EXISTS "${_gtest_lib_path}")
                get_filename_component(_gtest_dir "${_gtest_lib_path}" DIRECTORY)
                list(APPEND CMAKE_BUILD_RPATH "${_gtest_dir}")
            endif()
            unset(_gtest_lib_path)
            unset(_gtest_dir)
        endif()
    else()
        message(STATUS "Areg: fetches the 'googletest' sources to build the 'gtest' libraries")
        set(AREG_SYSTEM_GTEST OFF)
        include(FetchContent)
        # A release tag: newer sources may use C++20 attributes that GCC miscompiles in C++17 mode.
        FetchContent_Declare( googletest
                              GIT_REPOSITORY https://github.com/google/googletest.git
                              GIT_TAG        "v1.15.2")

        # The C runtime of the project, and no installation of GoogleTest.
        set(gtest_force_shared_crt ON CACHE BOOL "Use the shared C runtime of the project" FORCE)
        set(INSTALL_GTEST OFF CACHE BOOL "Do not install GoogleTest" FORCE)

        # Always build GTest as a static library.
        set(_areg_saved_build_shared_libs ${BUILD_SHARED_LIBS})
        set(BUILD_SHARED_LIBS OFF)
        FetchContent_MakeAvailable(googletest)
        set(BUILD_SHARED_LIBS ${_areg_saved_build_shared_libs})
        unset(_areg_saved_build_shared_libs)

        target_compile_options(gtest      PRIVATE "${AREG_OPT_DISABLE_WARN_THIRDPARTY}")
        target_compile_options(gtest_main PRIVATE "${AREG_OPT_DISABLE_WARN_THIRDPARTY}")
        target_compile_options(gmock      PRIVATE "${AREG_OPT_DISABLE_WARN_THIRDPARTY}")
        target_compile_options(gmock_main PRIVATE "${AREG_OPT_DISABLE_WARN_THIRDPARTY}")

        # GCC on Cygwin miscompiles the parameterized test registration of GoogleTest at -O3.
        if (CYGWIN AND CMAKE_BUILD_TYPE MATCHES "Release")
            target_compile_options(gtest      PRIVATE -O1)
            target_compile_options(gtest_main PRIVATE -O1)
            target_compile_options(gmock      PRIVATE -O1)
            target_compile_options(gmock_main PRIVATE -O1)
        endif()
    endif()

    # Defines gtest_discover_tests() in this directory, for the installed and the fetched GTest alike.
    include(GoogleTest)

    # Include Areg SDK unit test directory.
    set(AREG_UNIT_TEST_BASE "${AREG_TESTS_DIR}/units")
    set(AREG_UNIT_TEST_PROJECT "areg-unit-tests")
    include_directories(${AREG_TESTS_DIR})
    include(${AREG_UNIT_TEST_BASE}/CMakeLists.txt)

    # Drive the whole application lifecycle, so they run as their own executables.
    include(${AREG_TESTS_DIR}/release-unload/CMakeLists.txt)
    include(${AREG_TESTS_DIR}/timer-churn/CMakeLists.txt)
    include(${AREG_TESTS_DIR}/internal-events/CMakeLists.txt)
    include(${AREG_TESTS_DIR}/stub-teardown/CMakeLists.txt)
    include(${AREG_TESTS_DIR}/router-io/CMakeLists.txt)
    # Needs the log collector and the log observer library.
    if (AREG_LOGGING AND TARGET areglogger AND TARGET logcollector)
        include(${AREG_TESTS_DIR}/log-observer/CMakeLists.txt)
    endif()
    include(${AREG_TESTS_DIR}/client-stop/CMakeLists.txt)
    # Built only with a shared areg library.
    if (NOT "${AREG_LIB_TYPE}" STREQUAL "static")
        include(${AREG_TESTS_DIR}/client-link/CMakeLists.txt)
    endif()

    # Replaces pthread_mutex_init() of the C library, which only the Linux dynamic linker allows.
    if (CMAKE_SYSTEM_NAME STREQUAL "Linux")
        include(${AREG_TESTS_DIR}/fatal-create/CMakeLists.txt)
    endif()

    # Makes chosen system calls fail in a child process: Linux, macOS and Windows. No
    # replacement is written for Cygwin.
    if (NOT CYGWIN)
        include(${AREG_TESTS_DIR}/fault-inject/CMakeLists.txt)
    endif()

    # A 32-bit and a 64-bit build exchanging every data kind; driven by bitness.sh and bitness.ps1.
    include(${AREG_TESTS_DIR}/bitness/CMakeLists.txt)

    # Built, not registered with ctest: it needs root and a packet filter.
    include(${AREG_TESTS_DIR}/keepalive-probe/CMakeLists.txt)

    # Message ID cases and the measurement over a large interface; own generated interfaces.
    include(${AREG_TESTS_DIR}/message-id/CMakeLists.txt)

    # The generated service type in every document format; own generated interfaces.
    include(${AREG_TESTS_DIR}/service-category/CMakeLists.txt)

    # Reuses the generated service interface of example 01, so it needs the examples.
    if (AREG_EXAMPLES AND TARGET 01_generated)
        include(${AREG_TESTS_DIR}/proxy-churn/CMakeLists.txt)
        include(${AREG_TESTS_DIR}/proxy-attach/CMakeLists.txt)
    endif()

    # Reuses the generated service interface of example 02, so it needs the examples.
    if (AREG_EXAMPLES AND TARGET 02_generated)
        include(${AREG_TESTS_DIR}/request-failure/CMakeLists.txt)
        include(${AREG_TESTS_DIR}/same-thread/CMakeLists.txt)
        include(${AREG_TESTS_DIR}/system-lifecycle/CMakeLists.txt)
    endif()

    # Reuses the generated service interface of example 33, so it needs the examples.
    if (AREG_EXAMPLES AND TARGET 33_generated)
        include(${AREG_TESTS_DIR}/foreign-calls/CMakeLists.txt)
        include(${AREG_TESTS_DIR}/worker-proxy/CMakeLists.txt)
    endif()

    # Reuses the generated service interface of example 24, so it needs the examples.
    if (AREG_EXAMPLES AND TARGET 24_generated)
        include(${AREG_TESTS_DIR}/request-error/CMakeLists.txt)
    endif()

    # Reuses the generated service interface of example 25, so it needs the examples.
    if (AREG_EXAMPLES AND TARGET 25_generated)
        include(${AREG_TESTS_DIR}/consumer-delete/CMakeLists.txt)
    endif()

    # Reuses the generated service interfaces of examples 25 and 32; driven by conn_scenario.py.
    if (AREG_EXAMPLES AND TARGET 32_generated AND TARGET 25_generated)
        include(${AREG_TESTS_DIR}/conn-scenario/CMakeLists.txt)
    endif()

endif(AREG_TESTS)
