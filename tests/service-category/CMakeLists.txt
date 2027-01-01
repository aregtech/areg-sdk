# ###########################################################################
# Service category test
# Copyright 2022-2027 Aregtech (Artak Avetyan)
# ###########################################################################
#
# areg-service-category-test: the generated service type is the category that the service
# interface document states, in every document format the code generator reads.
# ###########################################################################

set(AREG_SERVICE_CATEGORY "areg-service-category-test")
set(_category_libs)

foreach(_category_doc PublicFormat100 PublicFormat110 PublicFormat120 PrivateFormat110 PrivateFormat120)
    addServiceInterface(service_category_${_category_doc} tests/service-category/services/${_category_doc}.siml)
    list(APPEND _category_libs service_category_${_category_doc})
endforeach()

addExecutable(${AREG_SERVICE_CATEGORY}
    "${AREG_TESTS_DIR}/service-category/service_category_test.cpp"
    "${_category_libs};GTest::gtest_main;GTest::gtest")
gtest_discover_tests(${AREG_SERVICE_CATEGORY} DISCOVERY_TIMEOUT 60 DISCOVERY_MODE PRE_TEST)
