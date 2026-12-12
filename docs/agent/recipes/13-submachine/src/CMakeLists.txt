addStateMachine(gen_lamp_fsm src/services/Lamp.fsml)
addExecutable(lamp_fsm gen_lamp_fsm main.cpp)
aregDeployConfig(lamp_fsm ../config/project.init)
