addServiceInterface(gen_hello_test src/services/HelloService.siml)
addExecutable(hello_test gen_hello_test main.cpp)
aregDeployConfig(hello_test ../config/project.init)
