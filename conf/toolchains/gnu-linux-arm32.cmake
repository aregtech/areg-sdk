# Toolchain: GCC cross-compiler for Linux ARM 32-bit (armhf)
# Requires: arm-linux-gnueabihf-gcc/g++  (apt: gcc-arm-linux-gnueabihf g++-arm-linux-gnueabihf)
#
# Usage from areg-sdk root:
#   cmake -B ./build -DCMAKE_TOOLCHAIN_FILE=./conf/toolchains/gnu-linux-arm32.cmake
#   cmake --build ./build -j$(nproc)
#
# For a proper cross-build with target headers and libraries, also pass:
#   -DCMAKE_SYSROOT=/path/to/arm-sysroot

# Cross-compiling only when the build machine cannot run the binaries.
if (NOT "${CMAKE_HOST_SYSTEM_NAME}" STREQUAL "Linux" OR NOT "${CMAKE_HOST_SYSTEM_PROCESSOR}" MATCHES "^(armv7.*|arm)$")
    set(CMAKE_SYSTEM_NAME      Linux)
    set(CMAKE_SYSTEM_PROCESSOR arm)
endif()

# GCC cross-compilers encode the target triple in the binary name;
# CMAKE_C*_COMPILER_TARGET is a Clang concept and is not used here.
set(CMAKE_C_COMPILER   arm-linux-gnueabihf-gcc)
set(CMAKE_CXX_COMPILER arm-linux-gnueabihf-g++)

# Tell areg-sdk to apply its GNU compiler settings
set(AREG_COMPILER_FAMILY "gnu")

# Restrict search paths to the target sysroot (set CMAKE_SYSROOT to override /usr)
set(CMAKE_FIND_ROOT_PATH              /usr)
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)

set(CMAKE_LIBRARY_ARCHITECTURE arm-linux-gnueabihf)
