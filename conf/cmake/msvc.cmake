# ###########################################################################
# MSVC compiler and linker options for Win32 API
# Copyright 2022-2026 Aregtech (Artak Avetyan)
# ###########################################################################

message(STATUS "Areg: >>> Preparing settings for MSVC compiler under \'${CMAKE_SYSTEM_NAME}\' platform, WIN32 = \'${WIN32}\'")

# Visual Studio C++, Windows / Win32 API

add_definitions(-DWINDOWS -D_WINDOWS -DWIN32 -D_WIN32)

# Match the conformance mode of the Visual Studio projects, so that both build systems
# accept and reject the same code.
list(APPEND AREG_COMPILER_OPTIONS /permissive-)

# MSBuild compiles the sources of one project one by one, unless the compiler gets /MP.
# A /MP option in the caller's own flags is kept.
if ((CMAKE_GENERATOR MATCHES "^Visual Studio") AND NOT ("${CMAKE_CXX_FLAGS}" MATCHES "(^| )[-/]MP"))
    list(APPEND AREG_COMPILER_OPTIONS /MP)
endif()

get_property(_areg_multi_config GLOBAL PROPERTY GENERATOR_IS_MULTI_CONFIG)
# Debug is the only unoptimized configuration. MinSizeRel and RelWithDebInfo keep the code
# generation and link time settings of Release, and take their own optimization level.
if (_areg_multi_config)
    # Multi-config generator (Visual Studio): scope flags per-configuration using
    # generator expressions so an optimization level never bleeds into a Debug build.
    foreach(_areg_cfg IN ITEMS Release RelWithDebInfo MinSizeRel Debug)
        aregOptimizationOption("${_areg_cfg}" _areg_cfg_opt)
        if (NOT "${_areg_cfg_opt}" STREQUAL "")
            list(APPEND AREG_COMPILER_OPTIONS $<$<CONFIG:${_areg_cfg}>:${_areg_cfg_opt}>)
        endif()
        string(TOUPPER "${_areg_cfg}" _areg_cfg_name)
        if (NOT "${_areg_cfg}" STREQUAL "Debug")
            set(CMAKE_INTERPROCEDURAL_OPTIMIZATION_${_areg_cfg_name} TRUE)
            set(CMAKE_EXE_LINKER_FLAGS_${_areg_cfg_name}    "${CMAKE_EXE_LINKER_FLAGS_${_areg_cfg_name}} /OPT:REF /OPT:ICF")
            set(CMAKE_SHARED_LINKER_FLAGS_${_areg_cfg_name} "${CMAKE_SHARED_LINKER_FLAGS_${_areg_cfg_name}} /OPT:REF /OPT:ICF")
        endif()
    endforeach()
    unset(_areg_cfg)
    unset(_areg_cfg_opt)
    unset(_areg_cfg_name)
    list(APPEND AREG_COMPILER_OPTIONS
        $<$<NOT:$<CONFIG:Debug>>:/Gy>
        $<$<NOT:$<CONFIG:Debug>>:/fp:fast>
        $<$<CONFIG:Debug>:/RTC1>
    )
else()
    # Single-config generator (Ninja, NMake): CMAKE_BUILD_TYPE is reliable.
    string(TOUPPER "${CMAKE_BUILD_TYPE}" _areg_cfg_name)
    if (AREG_BUILD_OPTIMIZED)
        list(APPEND AREG_COMPILER_OPTIONS ${AREG_OPTIMIZATION} /Gy /fp:fast)
        set(CMAKE_INTERPROCEDURAL_OPTIMIZATION TRUE)
        set(CMAKE_EXE_LINKER_FLAGS_${_areg_cfg_name}    "${CMAKE_EXE_LINKER_FLAGS_${_areg_cfg_name}} /OPT:REF /OPT:ICF")
        set(CMAKE_SHARED_LINKER_FLAGS_${_areg_cfg_name} "${CMAKE_SHARED_LINKER_FLAGS_${_areg_cfg_name}} /OPT:REF /OPT:ICF")
    else()
        list(APPEND AREG_COMPILER_OPTIONS ${AREG_OPTIMIZATION} /RTC1)
    endif()
    unset(_areg_cfg_name)
endif()

# Linker flags (-l is not necessary)
list(APPEND AREG_LDFLAGS advapi32   psapi   shell32   ws2_32   Synchronization)
set(AREG_LDFLAGS_STR  "-ladvapi32 -lpsapi -lshell32 -lws2_32 -lSynchronization")
