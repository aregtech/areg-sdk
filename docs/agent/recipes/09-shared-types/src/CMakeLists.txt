addServiceInterface(gen_shared_types src/services/MeterService.siml)
addServiceInterface(gen_shared_types src/services/ReportService.siml)
addExecutable(shared_types gen_shared_types main.cpp)
aregDeployConfig(shared_types ../config/project.init)
