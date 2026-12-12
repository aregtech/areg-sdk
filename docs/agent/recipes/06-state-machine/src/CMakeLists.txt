addServiceInterface(gen_gate_fsm src/services/GateService.siml)
addStateMachine(gen_gate_fsm src/services/Gate.fsml)
addExecutable(gate_fsm gen_gate_fsm main.cpp)
aregDeployConfig(gate_fsm ../config/project.init)
