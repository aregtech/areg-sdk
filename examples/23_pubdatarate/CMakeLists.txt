# add service interface
addServiceInterface(23_generated examples/23_pubdatarate/services/LargeData.siml)

# add projects
addExecutable(23_pubclient   23_generated
    pubclient/src/main.cpp
    pubclient/src/RateRecorder.cpp
    pubclient/src/ServiceClient.cpp
)

addExecutable(23_pubservice   23_generated
    pubservice/src/main.cpp
    pubservice/src/UtilityDefs.cpp
    pubservice/src/ServicingComponent.cpp
)
