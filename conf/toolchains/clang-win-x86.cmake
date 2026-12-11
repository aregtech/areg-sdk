# Toolchain: Clang-CL for Windows x86 (32-bit)
# Requires: LLVM + Visual Studio Build Tools with the "Clang compiler for Windows" component
#
# Usage from areg-sdk root (Visual Studio generator - default on Windows):
#   cmake -B ./build -DCMAKE_TOOLCHAIN_FILE=./conf/toolchains/clang-win-x86.cmake
#   cmake --build ./build -j20 --config Release
#
# Usage with Ninja (run inside a Visual Studio Developer Command Prompt):
#   cmake -B ./build -G Ninja -DCMAKE_TOOLCHAIN_FILE=./conf/toolchains/clang-win-x86.cmake
#   cmake --build ./build -j20

# Cross-compiling only from another system. On Windows the compiler selects the processor.
if (NOT "${CMAKE_HOST_SYSTEM_NAME}" STREQUAL "Windows")
    set(CMAKE_SYSTEM_NAME      Windows)
    set(CMAKE_SYSTEM_PROCESSOR x86)
endif()

set(CMAKE_C_COMPILER   clang-cl)
set(CMAKE_CXX_COMPILER clang-cl)

# Tell areg-sdk to apply its LLVM/Clang compiler settings
set(AREG_COMPILER_FAMILY "llvm")

# Visual Studio generator: select 32-bit platform and ClangCL toolset. With Ninja the developer prompt selects it.
if ("${CMAKE_GENERATOR}" MATCHES "^Visual Studio")
    set(CMAKE_GENERATOR_PLATFORM Win32   CACHE INTERNAL "Target platform: 32-bit")
    set(CMAKE_GENERATOR_TOOLSET  ClangCL CACHE INTERNAL "Visual Studio toolset: Clang-CL")
endif()
