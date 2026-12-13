
# add service interface
addServiceInterface(26_generated examples/26_pubsubmix/services/PubSubMix.siml)

# add projects

# add static library
addStaticLib(26_common 26_generated
    common/src/Publisher.cpp
    common/src/PubSubDefs.cpp
    common/src/PubSubMixed.cpp
    common/src/Subscriber.cpp
)

# add examples
addExecutable(26_pubsubctrl 26_common 26_generated
    pubsubctrl/src/main.cpp
    pubsubctrl/src/PubSubController.cpp
)

addExecutable(26_pubsubdyn 26_common 26_generated
    pubsubdyn/src/main.cpp
)
