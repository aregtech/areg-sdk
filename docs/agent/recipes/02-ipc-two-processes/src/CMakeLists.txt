addServiceInterface(gen_hello_ipc src/services/HelloService.siml)
addExecutable(hello_provider gen_hello_ipc provider.cpp)
addExecutable(hello_consumer gen_hello_ipc consumer.cpp)
configure_file("${CMAKE_CURRENT_SOURCE_DIR}/../config/project.init" "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/config/project.init" COPYONLY)
