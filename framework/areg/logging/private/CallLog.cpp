/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2026-2027 Aregtech (Artak Avetyan)
 * \file        areg/logging/private/CallLog.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, the texts of the log records of service calls.
 *
 ************************************************************************/
#include "areg/logging/CallLog.hpp"

#if AREG_LOGGING

#include "areg/component/ProxyAddress.hpp"

#include <charconv>
#include <cstring>

namespace areg {

namespace
{
    constexpr char NO_CALL[]{ "no call" };

    //!< Writes the cookie and the number, returns the position after them.
    inline char * _write_consumer( char * begin, char * end, uint32_t cookie, uint32_t number ) noexcept
    {
        char * pos{ std::to_chars(begin, end, cookie).ptr };
        *pos++ = '.';
        return std::to_chars(pos, end, number).ptr;
    }
}

//////////////////////////////////////////////////////////////////////////
// CallText class implementation
//////////////////////////////////////////////////////////////////////////

CallText::CallText() noexcept
{
    std::memcpy(mText, NO_CALL, sizeof(NO_CALL));
}

CallText::CallText( uint32_t cookie, uint32_t number ) noexcept
{
    *_write_consumer(mText, mText + TEXT_SIZE, cookie, number) = '\0';
}

CallText::CallText( uint32_t cookie, uint32_t number, const SequenceNumber & seqNr ) noexcept
{
    if ((seqNr == areg::SEQUENCE_NUMBER_NOTIFY) || (seqNr == areg::SEQUENCE_NUMBER_ANY))
    {
        std::memcpy(mText, NO_CALL, sizeof(NO_CALL));
        return;
    }

    char * pos{ _write_consumer(mText, mText + TEXT_SIZE, cookie, number) };
    *pos++ = ':';
    *std::to_chars(pos, mText + TEXT_SIZE, seqNr).ptr = '\0';
}

CallText consumer_text( const ProxyAddress & consumer ) noexcept
{
    return CallText(consumer.cookie(), static_cast<uint32_t>(consumer));
}

} // namespace areg

#endif  // AREG_LOGGING
