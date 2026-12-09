#ifndef AREG_AREGEXTEND_SERVICE_DATARATEHELPER_HPP
#define AREG_AREGEXTEND_SERVICE_DATARATEHELPER_HPP
/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        aregextend/service/DataRateHelper.hpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, Extended features.
 *              Data rate helper object
 ************************************************************************/

/************************************************************************
 * Include files.
 ************************************************************************/
#include "areg/base/areg_global.h"
#include "areg/base/CommonDefs.hpp"

#include <utility>
#include <string>

/************************************************************************
 * Dependencies.
 ************************************************************************/
namespace areg::ext {
    class ServiceCommunicationBase;
}

namespace areg::ext {

//////////////////////////////////////////////////////////////////////////
// DataRateHelper class declaration.
//////////////////////////////////////////////////////////////////////////
/**
 * \brief   A simple helper class to calculate data rate.
 **/
class DataRateHelper
{
//////////////////////////////////////////////////////////////////////////
// Internal types and constants.
//////////////////////////////////////////////////////////////////////////
public:
    //!< Bytes in 1 kilobyte, decimal.
    static constexpr uint32_t           ONE_KB          { areg::ONE_KB };
    //!< Bytes in 1 megabyte, decimal.
    static constexpr uint32_t           ONE_MB          { areg::ONE_MB };
    //!< Bytes in 1 gigabyte, decimal.
    static constexpr uint32_t           ONE_GB          { areg::ONE_GB };
    //!< String kilobytes per second
    static constexpr std::string_view   MSG_KILOBYTES   { "KB / sec." };
    //!< String megabytes per second
    static constexpr std::string_view   MSG_MEGABYTES   { "MB / sec." };
    //!< String gigabytes per second
    static constexpr std::string_view   MSG_GIGABYTES   { "GB / sec." };
    //!< String bytes per second
    static constexpr std::string_view   MSG_BYTES       { " B / sec." };

    //!< The type of data rate. Contains value and the associated literal.
    using DataRate  = std::pair<float, std::string>;

//////////////////////////////////////////////////////////////////////////
// Constructor / Destructor.
//////////////////////////////////////////////////////////////////////////
public:
    /**
     * \brief   Initializes the object, sets the service that the rate can be queried. If passed
     *          'verbose' parameter is 'false' on each query it returns zero. Otherwise, returns the
     *          actual value.
     *
     * \param   server              The service that can be queried the data size sent and received.
     * \param   verbose             The flag, indicating whether the actual size should be computed
     *                              or should return zero.
     **/
    DataRateHelper(ServiceCommunicationBase& server, bool verbose);

    ~DataRateHelper() = default;

//////////////////////////////////////////////////////////////////////////
// Attributes and actions.
//////////////////////////////////////////////////////////////////////////
public:

    /**
     * \brief   Sets the verbose flag, indicating whether the data send / receive computation is enabled.
     *          If verbose is false, the data rate queries will return zero.
     **/
    void set_verbose(bool verbose) noexcept;

    /**
     * \brief   Returns the verbose flag, indicating whether the data send / receive computation is enabled.
     **/
    [[nodiscard]]
    bool is_verbose() const noexcept;

    void query_data_sent(uint64_t& sizeSent, uint32_t& msgSent) noexcept;

    void query_data_received(uint64_t& sizeRecv, uint32_t& msgRecv) noexcept;

    /**
     * \brief   Outputs on the console the four rows of the data rate of the last interval.
     *          In silent mode it outputs nothing. The check and the output hold the console
     *          lock, the same lock a change of the mode holds to clear the rows.
     *
     * \return  Returns true if the rows were output.
     **/
    bool output_data_rate();

    /**
     * \brief   Converts byte size to a formatted DataRate with appropriate units, in decimal
     *          units: 1 KB is 1000 bytes, 1 MB is 1000 KB, 1 GB is 1000 MB.
     *
     * \param   sizeBytes       The size in bytes to convert.
     * \return  Returns a DataRate object with the converted value and appropriate unit.
     **/
    [[nodiscard]]
    static DataRate convert_data_rate_literals(uint64_t sizeBytes);

//////////////////////////////////////////////////////////////////////////
// Hidden member variables.
//////////////////////////////////////////////////////////////////////////
private:
    ServiceCommunicationBase& mServer;

//////////////////////////////////////////////////////////////////////////
// Forbidden calls.
//////////////////////////////////////////////////////////////////////////
private:
    DataRateHelper() = delete;
    AREG_NOCOPY_NOMOVE(DataRateHelper);
};

} // namespace areg::ext

#endif  // AREG_AREGEXTEND_SERVICE_DATARATEHELPER_HPP
