# add service interface
addServiceInterface(25_generated examples/25_pubsub/services/PubSub.siml)

# add projects
addExecutable(25_publisher   25_generated
    publisher/src/main.cpp
    publisher/src/Publisher.cpp
)

addExecutable(25_subscriber   25_generated
    subscriber/src/main.cpp
    subscriber/src/Subscriber.cpp
)
