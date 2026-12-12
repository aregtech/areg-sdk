addServiceInterface(gen_tick_timer src/services/TickService.siml)
addExecutable(tick_timer gen_tick_timer main.cpp)
aregDeployConfig(tick_timer ../config/project.init)
