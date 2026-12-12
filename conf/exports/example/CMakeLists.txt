# An executable that links 'areg::areg' from the installed package.
cmake_minimum_required(VERSION 3.25)

project(example LANGUAGES CXX)

find_package(areg CONFIG REQUIRED)

add_executable(example example.cpp)
target_link_libraries(example PRIVATE areg::areg)
# Copies the Areg shared libraries and 'config/areg.init' beside the executable.
aregDeployRuntime(example)
