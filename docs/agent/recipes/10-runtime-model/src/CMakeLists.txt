addServiceInterface(gen_runtime_model src/services/HelloService.siml)
addExecutable(runtime_model gen_runtime_model main.cpp)
aregDeployConfig(runtime_model ../config/project.init)
