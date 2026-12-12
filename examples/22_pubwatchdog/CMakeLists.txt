
# add service interface
addServiceInterface(22_generated examples/22_pubwatchdog/services/HelloWatchdog.siml)

# add projects
addExecutable(22_pubclient   22_generated
    pubclient/src/main.cpp
    pubclient/src/ServiceClient.cpp
)

addExecutable(22_pubservice   22_generated
    pubservice/src/main.cpp
    pubservice/src/ServicingComponent.cpp
)
