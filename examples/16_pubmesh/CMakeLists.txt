# add service interfaces
addServiceInterface(16_generated examples/16_pubmesh/services/LocalHelloWorld.siml)
addServiceInterface(16_generated examples/16_pubmesh/services/PublicHelloWorld.siml)
addServiceInterface(16_generated examples/16_pubmesh/services/SystemShutdown.siml)

# add projects

# add static library
addStaticLib(16_common 16_generated
    common/src/LocalHelloWorldClient.cpp
    common/src/LocalHelloWorldService.cpp
    common/src/PublicHelloWorldClient.cpp
    common/src/PublicHelloWorldService.cpp
)

# add examples
addExecutable(16_pubclients 16_common 16_generated
    pubclients/src/main.cpp
)

addExecutable(16_pubservice 16_common 16_generated
    pubservice/src/main.cpp
    pubservice/src/PublicServiceComponent.cpp
)

addExecutable(16_pubsvcmesh 16_common 16_generated
    pubsvcmesh/src/main.cpp
)
