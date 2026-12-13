addServiceInterface(gen_monitored_workers src/services/WorkerService.siml)
addServiceInterface(gen_monitored_workers src/services/MonitorService.siml)
addExecutable(monitored_workers gen_monitored_workers main.cpp)
aregDeployConfig(monitored_workers ../config/project.init)
