addServiceInterface(gen_worker_events src/services/ScanService.siml)
addExecutable(worker_events gen_worker_events main.cpp)
aregDeployConfig(worker_events ../config/areg.init)
