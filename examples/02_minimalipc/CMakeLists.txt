
# add service interface files.
addServiceInterface(02_generated examples/02_minimalipc/services/HelloService.siml)

# add projects
addExecutable(02_consumeripc 02_generated src/consumeripc.cpp)
addExecutable(02_provideripc 02_generated src/provideripc.cpp)
