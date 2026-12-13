# add service interface
addServiceInterface(30_generated examples/30_publatency/services/Latency.siml)

addExecutable(30_pubprovider 30_generated
    pubprovider/src/main.cpp
    pubprovider/src/LatencyProvider.cpp
)

addExecutable(30_pubconsumer 30_generated
    pubconsumer/src/main.cpp
    pubconsumer/src/LatencyConsumer.cpp
)

if (WIN32)
    target_link_libraries(30_pubprovider PRIVATE winmm)
    target_link_libraries(30_pubconsumer PRIVATE winmm)
endif()
