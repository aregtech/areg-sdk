# ###########################################################################
# Router connection I/O test
# Copyright 2022-2026 Aregtech (Artak Avetyan)
# ###########################################################################
#
# Runs the message router service in the test process and drives it with raw
# TCP clients. One executable, one test per case and pool size.
# ###########################################################################

set(AREG_ROUTER_IO_PROJECT "areg-router-io-test")

addExecutableEx(${AREG_ROUTER_IO_PROJECT} ""
    "${AREG_TESTS_DIR}/router-io/router_io_test.cpp;${AREG_FRAMEWORK}/mtrouter/service/private/ListServiceProxies.cpp;${AREG_FRAMEWORK}/mtrouter/service/private/RouterServerService.cpp;${AREG_FRAMEWORK}/mtrouter/service/private/ServiceProxy.cpp;${AREG_FRAMEWORK}/mtrouter/service/private/ServiceRegistry.cpp;${AREG_FRAMEWORK}/mtrouter/service/private/ServiceStub.cpp"
    "")
target_compile_options(${AREG_ROUTER_IO_PROJECT} PRIVATE "${AREG_OPT_DISABLE_WARN_TOOLS}")

foreach(_io_case stale-cache wrong-client partial-header partial-body invalid-type oversize slow-reader stop-while-flooding)
    foreach(_io_pairs 0 4)
        add_test(NAME ${AREG_ROUTER_IO_PROJECT}.${_io_case}.${_io_pairs} COMMAND ${AREG_ROUTER_IO_PROJECT} ${_io_case} ${_io_pairs} $<TARGET_FILE_DIR:${AREG_ROUTER_IO_PROJECT}>)
        set_tests_properties(${AREG_ROUTER_IO_PROJECT}.${_io_case}.${_io_pairs} PROPERTIES TIMEOUT 300 RUN_SERIAL TRUE)
    endforeach()
endforeach()

foreach(_registration_case
        registration-provider-first-provider-out
        registration-provider-first-consumer-out
        registration-consumer-first-provider-out
        registration-consumer-first-consumer-out
        registration-two-proxies
        registration-two-proxies-one-source
        registration-truncated-provider
        registration-truncated-consumer
        registration-provider-disconnect
        registration-consumer-disconnect
        registration-same-source
        duplicate-role
        name-collision-provider
        name-collision-consumer-provider-first
        name-collision-consumer-consumer-first
        held-provider-takeover
        held-provider-cancel
        held-provider-disconnect
        router-stop-registered)
    foreach(_io_pairs 0 4)
        add_test(NAME ${AREG_ROUTER_IO_PROJECT}.${_registration_case}.${_io_pairs}
            COMMAND ${AREG_ROUTER_IO_PROJECT} ${_registration_case} ${_io_pairs} $<TARGET_FILE_DIR:${AREG_ROUTER_IO_PROJECT}>)
        set_tests_properties(${AREG_ROUTER_IO_PROJECT}.${_registration_case}.${_io_pairs} PROPERTIES TIMEOUT 300 RUN_SERIAL TRUE)
    endforeach()

    # The same case with the router scopes logged to a file, which the case then reads.
    if (AREG_LOGGING)
        add_test(NAME ${AREG_ROUTER_IO_PROJECT}.${_registration_case}.log
            COMMAND ${AREG_ROUTER_IO_PROJECT} ${_registration_case} 0 $<TARGET_FILE_DIR:${AREG_ROUTER_IO_PROJECT}> log)
        set_tests_properties(${AREG_ROUTER_IO_PROJECT}.${_registration_case}.log PROPERTIES TIMEOUT 300 RUN_SERIAL TRUE)
    endif()
endforeach()
