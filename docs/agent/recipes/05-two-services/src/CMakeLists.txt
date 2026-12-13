addServiceInterface(gen_meter_mesh src/services/MeterService.siml)
addServiceInterface(gen_meter_mesh src/services/ReportService.siml)
addExecutable(meter_mesh gen_meter_mesh main.cpp)
aregDeployConfig(meter_mesh ../config/project.init)
