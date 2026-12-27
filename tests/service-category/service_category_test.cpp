/************************************************************************
 * The generated service type is the category that the service interface document states,
 * in every document format the code generator reads.
 ************************************************************************/
#include "areg/base/areg_global.h"
#include "areg/component/ServiceDefs.hpp"
#include "tests/service-category/services/PrivateFormat110.hpp"
#include "tests/service-category/services/PrivateFormat120.hpp"
#include "tests/service-category/services/PublicFormat100.hpp"
#include "tests/service-category/services/PublicFormat110.hpp"
#include "tests/service-category/services/PublicFormat120.hpp"

#include <gtest/gtest.h>

#ifdef _MSC_VER
    #pragma comment(lib, "areg")
#endif // _MSC_VER

// Reproduces the defect: a public service in an older document format was generated as local,
// so its consumers in other processes never connected.
TEST( ServiceCategoryTest, public_service_is_public_in_every_document_format )
{
    EXPECT_EQ( PublicFormat100::interface_data( ).idServiceType, areg::ServiceType::Public );
    EXPECT_EQ( PublicFormat110::interface_data( ).idServiceType, areg::ServiceType::Public );
    EXPECT_EQ( PublicFormat120::interface_data( ).idServiceType, areg::ServiceType::Public );
}

TEST( ServiceCategoryTest, private_service_is_local_in_every_document_format )
{
    EXPECT_EQ( PrivateFormat110::interface_data( ).idServiceType, areg::ServiceType::Local );
    EXPECT_EQ( PrivateFormat120::interface_data( ).idServiceType, areg::ServiceType::Local );
}
