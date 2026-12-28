#ifndef AREG_TESTS_UNITS_SOCKETTESTSUPPORT_HPP
#define AREG_TESTS_UNITS_SOCKETTESTSUPPORT_HPP
/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        units/SocketTestSupport.hpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, the base of the tests that call the socket functions directly.
 ************************************************************************/

/************************************************************************
 * Include files.
 ************************************************************************/
#include "units/GUnitTest.hpp"
#include "areg/base/SocketDefs.hpp"

namespace socket_test
{
    //!< Keeps the socket library started while a test runs.
    class SocketTest : public testing::Test
    {
    protected:
        void SetUp() override
        {
            ASSERT_TRUE(areg::socket_initialize());
        }

        void TearDown() override
        {
            areg::socket_release();
        }
    };
}

#endif  // AREG_TESTS_UNITS_SOCKETTESTSUPPORT_HPP
