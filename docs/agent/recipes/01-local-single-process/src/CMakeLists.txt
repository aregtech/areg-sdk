addServiceInterface(gen_hello_local src/services/HelloService.siml)
addExecutable(hello_local gen_hello_local main.cpp)
aregDeployConfig(hello_local ../config/project.init)
