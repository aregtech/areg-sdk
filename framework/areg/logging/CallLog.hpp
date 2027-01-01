#ifndef AREG_LOGGING_CALLLOG_HPP
#define AREG_LOGGING_CALLLOG_HPP
/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2026-2027 Aregtech (Artak Avetyan)
 * \file        areg/logging/CallLog.hpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, the texts of the log records of service calls.
 *
 ************************************************************************/
/************************************************************************
 * Include files.
 ************************************************************************/
#include "areg/base/areg_global.h"

#if AREG_LOGGING

#include "areg/component/EventDefs.hpp"

namespace areg {

class ProxyAddress;

//////////////////////////////////////////////////////////////////////////
// CallText class declaration
//////////////////////////////////////////////////////////////////////////
/**
 * \brief   The short text that identifies a consumer or a call in the logs.
 *          It has its own buffer and allocates no memory.
 **/
class AREG_API CallText
{
public:
    /**
     * \brief   Creates the text of a missing call, "no call".
     **/
    CallText() noexcept;

    /**
     * \brief   Creates the text of a consumer: the cookie and the number of the proxy.
     **/
    CallText( uint32_t cookie, uint32_t number ) noexcept;

    /**
     * \brief   Creates the text of a call: the consumer and the sequence number of the call.
     *          The text is "no call" if the sequence number is not of a call.
     **/
    CallText( uint32_t cookie, uint32_t number, const SequenceNumber & seqNr ) noexcept;

    /**
     * \brief   Returns the null-terminated text.
     **/
    [[nodiscard]]
    inline const char * as_string() const noexcept;

private:
    //!< The size of the longest text, two 32-bit and one 64-bit number with separators.
    AREG_API_CONST static constexpr uint32_t    TEXT_SIZE   { 48u };

    char    mText[TEXT_SIZE];
};

//////////////////////////////////////////////////////////////////////////
// Texts of the log records of service calls
//////////////////////////////////////////////////////////////////////////

/**
 * \brief   Returns the text that identifies a consumer in the logs.
 **/
[[nodiscard]]
inline CallText consumer_text( const Endpoint & consumer ) noexcept;

[[nodiscard]]
AREG_API CallText consumer_text( const ProxyAddress & consumer ) noexcept;

/**
 * \brief   Returns the text that identifies a call in the logs of the consumer and of the provider.
 **/
[[nodiscard]]
inline CallText call_text( const Endpoint & consumer, const SequenceNumber & seqNr ) noexcept;

/**
 * \brief   Returns the part of the name after the last scope operator.
 *          For example, returns "RequestBusy" for "areg::ResultType::RequestBusy".
 *
 * \param   name    The null-terminated name.
 **/
[[nodiscard]]
inline constexpr const char * unscoped_name( const char * name ) noexcept
{
    const char * result{ name };
    for (const char * pos = name; *pos != '\0'; ++pos)
    {
        if (*pos == ':')
            result = pos + 1;
    }

    return result;
}

/**
 * \brief   Returns the lower case word of the kind of a service interface entry.
 *
 * \param   kind    The kind of the entry.
 **/
[[nodiscard]]
inline constexpr const char * kind_text( areg::CallType kind ) noexcept
{
    switch (kind)
    {
    case areg::CallType::Request:
        return "request";
    case areg::CallType::Response:
        return "response";
    case areg::CallType::Broadcast:
        return "broadcast";
    case areg::CallType::Attribute:
        return "attribute";
    default:
        return "message";
    }
}

//////////////////////////////////////////////////////////////////////////
// Inline methods
//////////////////////////////////////////////////////////////////////////

inline const char * CallText::as_string() const noexcept
{
    return mText;
}

inline CallText consumer_text( const Endpoint & consumer ) noexcept
{
    return CallText(consumer.id, consumer.number);
}

inline CallText call_text( const Endpoint & consumer, const SequenceNumber & seqNr ) noexcept
{
    return CallText(consumer.id, consumer.number, seqNr);
}

} // namespace areg

#endif  // AREG_LOGGING
#endif  // AREG_LOGGING_CALLLOG_HPP
