cmake_minimum_required(VERSION 3.25)

# Release unless a build type is given.
if (NOT CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE Release CACHE STRING "The build type")
endif()

project(monitored_workers VERSION 1.0.0 LANGUAGES C CXX)

# Every program is built into build/bin, with every generator: the generator expression
# keeps out a per-configuration folder.
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "$<1:${CMAKE_BINARY_DIR}/bin>")

# The Areg SDK: its libraries, its tools and its CMake functions.
include(FetchContent)
FetchContent_Declare(areg
    GIT_REPOSITORY https://github.com/aregtech/areg-sdk.git
    GIT_TAG "master"
    FIND_PACKAGE_ARGS CONFIG)
FetchContent_MakeAvailable(areg)

add_subdirectory(src)
