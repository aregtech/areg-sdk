/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        areg/base/private/win32/SocketDefsWin32.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform. Socket Win32 specific wrappers methods
 ************************************************************************/

#ifdef  _WIN32

/************************************************************************
 * Includes
 ************************************************************************/
#include "areg/base/SocketDefs.hpp"
#include "areg/base/SyncPrimitives.hpp"
#include "areg/base/areg_macros.h"
#include "areg/base/MemoryDefs.hpp"
#include "areg/base/private/SocketLiveness.hpp"

#ifndef WIN32_LEAN_AND_MEAN
    #define WIN32_LEAN_AND_MEAN
#endif  // WIN32_LEAN_AND_MEAN
#include <WinSock2.h>
#include <mstcpip.h>
#include <WS2tcpip.h>

#include <atomic>

//////////////////////////////////////////////////////////////////////////
// Local static members
//////////////////////////////////////////////////////////////////////////

//////////////////////////////////////////////////////////////////////////
// OS specific socket namespace functions implementation
//////////////////////////////////////////////////////////////////////////
namespace areg::os {
    //!< Global socket initialize / release counter.
    static std::atomic_uint _instanceCount(0u);


bool _os_init_socket()
{
    bool result = true;
    if (_instanceCount.fetch_add(1) == 0)
    {
        WSADATA wsaData;
        ::memset(&wsaData, 0, sizeof(WSADATA));
        if (::WSAStartup(MAKEWORD(2, 2), &wsaData) != 0)
        {
            result = false;
            _instanceCount.fetch_sub(1);
        }
    }

    return result;
}

void _os_configure_accepted_socket(SOCKETHANDLE hSocket) noexcept
{
    ASSERT(areg::is_valid_socket(hSocket));
    static_cast<void>(hSocket);
}

SOCKETHANDLE _os_create_socket() noexcept
{
    const SOCKET result{ ::socket(AF_INET, SOCK_STREAM, IPPROTO_TCP) };
    if (result != INVALID_SOCKET)
    {
        ::SetHandleInformation(reinterpret_cast<HANDLE>(result), HANDLE_FLAG_INHERIT, 0);
    }

    return static_cast<SOCKETHANDLE>(result);
}

SOCKETHANDLE _os_accept_socket(SOCKETHANDLE serverSocket, struct sockaddr_in& acceptAddr) noexcept
{
    int len{ static_cast<int>(sizeof(sockaddr_in)) };
    const SOCKET result{ ::accept(static_cast<SOCKET>(serverSocket), reinterpret_cast<sockaddr *>(&acceptAddr), &len) };
    if (result != INVALID_SOCKET)
    {
        ::SetHandleInformation(reinterpret_cast<HANDLE>(result), HANDLE_FLAG_INHERIT, 0);
    }

    return static_cast<SOCKETHANDLE>(result);
}

void _os_configure_connected_socket(SOCKETHANDLE hSocket, int32_t keepIdle, int32_t keepInterval, int32_t keepCount) noexcept
{
    ASSERT(areg::is_valid_socket(hSocket));

    // Keepalive probes of an idle connection declare a silent peer lost after keepIdle + keepInterval * keepCount seconds.
    constexpr int32_t keepAlive{ 1 };
    ::setsockopt(hSocket, SOL_SOCKET, SO_KEEPALIVE, reinterpret_cast<const char *>(&keepAlive), sizeof(keepAlive));

    tcp_keepalive keepAliveValues{ };
    keepAliveValues.onoff             = 1u;
    keepAliveValues.keepalivetime     = static_cast<ULONG>(keepIdle) * 1'000u;
    keepAliveValues.keepaliveinterval = static_cast<ULONG>(keepInterval) * 1'000u;

    DWORD bytesReturned{ 0u };
    ::WSAIoctl(hSocket, SIO_KEEPALIVE_VALS, &keepAliveValues, static_cast<DWORD>(sizeof(keepAliveValues)), nullptr, 0u, &bytesReturned, nullptr, nullptr);

#ifdef TCP_KEEPCNT
    const DWORD probeCount{ static_cast<DWORD>(keepCount) };
    ::setsockopt(hSocket, IPPROTO_TCP, TCP_KEEPCNT, reinterpret_cast<const char *>(&probeCount), sizeof(probeCount));
#endif  // TCP_KEEPCNT

#ifdef TCP_MAXRT
    // Sent data that stays unacknowledged declares the peer lost after the same seconds.
    const DWORD maxRetransmit{ static_cast<DWORD>(keepIdle + keepInterval * keepCount) };
    ::setsockopt(hSocket, IPPROTO_TCP, TCP_MAXRT, reinterpret_cast<const char *>(&maxRetransmit), sizeof(maxRetransmit));
#endif  // TCP_MAXRT

#ifdef SIO_TCP_SET_ACK_FREQUENCY
    DWORD ackFreq{ 2u };   // ACK every segment
    DWORD outBytes{ 0u };
    ::WSAIoctl(hSocket, SIO_TCP_SET_ACK_FREQUENCY, &ackFreq, static_cast<DWORD>(sizeof(ackFreq)), nullptr, 0u, &outBytes, nullptr, nullptr);
#endif  // SIO_TCP_SET_ACK_FREQUENCY
}

void _os_release_socket()
{
    if (_instanceCount.fetch_sub(1) == 1)
    {
        ::WSACleanup();
    }
}

bool _os_host_name(char* name, uint32_t length) noexcept
{
    WSADATA wsaData{};
    if (::WSAStartup(MAKEWORD(2, 2), &wsaData) != 0)
        return false;

    const bool result{ ::gethostname(name, static_cast<int32_t>(length)) == areg::RETURNED_OK };
    ::WSACleanup();
    return result;
}

int32_t _os_socket_last_error() noexcept
{
    return static_cast<int32_t>(::WSAGetLastError());
}

void _os_set_socket_last_error(int32_t error) noexcept
{
    ::WSASetLastError(static_cast<int>(error));
}

void _os_close_socket(SOCKETHANDLE hSocket)
{
    ASSERT(areg::is_valid_socket(hSocket));
    ::shutdown(hSocket, SD_BOTH);
    ::closesocket(hSocket);

    if (areg::receive_mode() == ReceiveMode::MultiCache)
    {
        areg::thread_rx_cache_release(hSocket);
    }
}

int32_t _os_send_data_window(SOCKETHANDLE hSocket, const uint8_t* dataBuffer, int32_t dataLength)
{
    ASSERT(areg::is_valid_socket(hSocket));
    ASSERT((dataBuffer != nullptr) && (dataLength > 0));

    constexpr int32_t WINDOW{ static_cast<int32_t>(areg::DEFAULT_THREAD_CACHE) };
    int32_t total{ 0 };
    do
    {
        const int32_t remaining = dataLength - total;
        const int32_t chunk = remaining < WINDOW ? remaining : WINDOW;
        const int32_t written = ::send(hSocket, reinterpret_cast<const char*>(dataBuffer + total), chunk, 0);
        if (written > 0)
            total += written;
        else if (::WSAGetLastError() != WSAEINTR)
            return -1;
    } while (total < dataLength);

    return total;
}

int32_t _os_send_data(SOCKETHANDLE hSocket, const uint8_t* dataBuffer, int32_t dataLength)
{
    ASSERT(areg::is_valid_socket(hSocket));
    ASSERT((dataBuffer != nullptr) && (dataLength > 0));

    int32_t total{ 0 };
    do
    {
        const int32_t written = ::send(hSocket, reinterpret_cast<const char*>(dataBuffer + total), (dataLength - total), 0);
        if (written > 0)
            total += written;
        else if (::WSAGetLastError() != WSAEINTR)
            return -1;
    } while (total < dataLength);

    return total;
}

int32_t _os_try_send_data_v(SOCKETHANDLE hSocket, const areg::IoBuffer* buffers, uint32_t count, uint32_t totalSize)
{
    ASSERT(count <= areg::DEFAULT_DRAIN_LIMIT);

    // Windows sockets stay in blocking mode, so writability is asked for first.
    fd_set writeSet;
    FD_ZERO(&writeSet);
    FD_SET(hSocket, &writeSet);
    timeval noWait{ 0, 0 };
    const int ready{ ::select(0, nullptr, &writeSet, nullptr, &noWait) };
    if (ready == 0)
        return 0;
    else if (ready < 0)
        return -1;

    WSABUF wsaBuffers[areg::DEFAULT_DRAIN_LIMIT];
    for (uint32_t i = 0u; i < count; ++i)
    {
        wsaBuffers[i].buf = reinterpret_cast<CHAR *>(const_cast<uint8_t *>(buffers[i].data));
        wsaBuffers[i].len = static_cast<ULONG>(buffers[i].size);
    }

    DWORD sent{ 0u };
    if (::WSASend(hSocket, wsaBuffers, static_cast<DWORD>(count), &sent, 0, nullptr, nullptr) != 0)
    {
        const int error{ ::WSAGetLastError() };
        return ((error == WSAEWOULDBLOCK) && (sent == 0u)) ? 0 : -1;
    }

    static_cast<void>(totalSize);
    return static_cast<int32_t>(sent);
}

// Batch write: small messages are joined in the per-thread staging cache and leave in one
// send(), blocks of MIN_BIG_BLOCK and more go one by one through _os_send_data_window().
int32_t _os_send_data_v(SOCKETHANDLE hSocket, const areg::IoBuffer* buffers, uint32_t count, uint32_t totalSize)
{
    // Single buffer, bypass setup entirely.
    if (count == 1u)
    {
        return _os_send_data(hSocket, buffers->data, static_cast<int32_t>(buffers->size));
    }

    ASSERT(count <= areg::DEFAULT_DRAIN_LIMIT);
    int32_t result = 0;
    areg::ThreadCache& tc = areg::thread_tx_cache();
    uint8_t* const staging = tc.cache();
    if (((totalSize / count) >= areg::MIN_BIG_BLOCK) || (staging == nullptr))
    {
        for (uint32_t i = 0; i < count; ++i)
        {
            const int32_t written = _os_send_data_window(hSocket, buffers[i].data, static_cast<int32_t>(buffers[i].size));
            if (written < 0)
                return -1;

            result += written;
        }
    }
    else
    {
        uint32_t copied = 0u;
        for (uint32_t i = 0; i < count; ++i, ++buffers)
        {
            const uint32_t bsize = static_cast<uint32_t>(buffers->size);
            if (bsize > tc.space)
            {
                if (copied != 0u)
                {
                    const int32_t written = _os_send_data(hSocket, staging, static_cast<int32_t>(copied));
                    if (written < 0)
                        return -1;
                    result += written;
                    copied = 0u;
                }

                const int32_t written = _os_send_data_window(hSocket, buffers->data, static_cast<int32_t>(bsize));
                if (written < 0)
                    return -1;
                result += written;
                continue;
            }

            if ((copied + bsize) > tc.space)
            {
                const int32_t written = _os_send_data(hSocket, staging, static_cast<int32_t>(copied));
                if (written < 0)
                    return -1;
                result += written;
                copied = 0u;
            }

            ::memcpy(staging + copied, buffers->data, bsize);
            copied += bsize;
        }

        if (copied != 0)
        {
            const int32_t written = _os_send_data(hSocket, staging, static_cast<int32_t>(copied));
            if (written < 0)
                return -1;

            result += written;
        }
    }

    return result;
}

int32_t _os_recv_data_window(SOCKETHANDLE hSocket, uint8_t* dataBuffer, int32_t dataLength)
{
    ASSERT(areg::is_valid_socket(hSocket));
    ASSERT((dataBuffer != nullptr) && (dataLength > 0));

    constexpr int32_t WINDOW{ static_cast<int32_t>(areg::DEFAULT_THREAD_CACHE) };
    int32_t total{ 0 };
    do
    {
        const int32_t remaining = dataLength - total;
        const int32_t chunk = remaining < WINDOW ? remaining : WINDOW;
        const int32_t received = ::recv(hSocket, reinterpret_cast<char*>(dataBuffer + total), chunk, MSG_WAITALL);
        if (received > 0)
            total += received;
        else if (received == 0 || ::WSAGetLastError() != WSAEINTR)
            return -1;
    } while (total < dataLength);

    return total;
}

// Blocking exact read -- MSG_WAITALL, no speculative buffering, no cache access.
static inline int32_t _recv_exact(SOCKETHANDLE hSocket, uint8_t* dataBuffer, int32_t dataLength)
{
    int32_t total = 0;
    do
    {
        const int32_t received = ::recv(hSocket, reinterpret_cast<char*>(dataBuffer + total), dataLength - total, MSG_WAITALL);
        if (received > 0)
            total += received;
        else if (received == 0)
            return (total == 0 ? 0 : -1);
        else if (::WSAGetLastError() != WSAEINTR)
            return -1;
    } while (total < dataLength);

    return total;
}

// Greedy cached read -- 3-phase strategy.
static inline int32_t _recv_cached(SOCKETHANDLE hSocket, areg::ThreadCache& tc, uint8_t* dataBuffer, int32_t dataLength)
{
    uint8_t* const cache = tc.cache();
    if (cache == nullptr)
    {
        return _recv_exact(hSocket, dataBuffer, dataLength);
    }

    uint32_t needed = static_cast<uint32_t>(dataLength);
    uint32_t total  = 0u;

    // Phase 1: serve from cache, zero kernel cost.
    if (tc.unread > 0u)
    {
        const uint32_t take = (tc.unread < needed) ? tc.unread : needed;
        ::memcpy(dataBuffer, cache + tc.head, take);
        tc.head   += take;
        tc.unread -= take;
        total     += take;
        if (total == needed)
            return static_cast<int32_t>(total);

        needed -= take;
    }

    // Phase 2: large request, bypass cache, read directly into the caller's buffer.
    if (needed >= static_cast<uint32_t>(tc.space))
    {
        while (needed > 0u)
        {
            const int32_t received = ::recv(hSocket, reinterpret_cast<char*>(dataBuffer + total), static_cast<int32_t>(needed), MSG_WAITALL);
            if (received > 0)
            {
                total  += static_cast<uint32_t>(received);
                needed -= static_cast<uint32_t>(received);
            }
            else if (received == 0)
            {
                return (total == 0u ? 0 : -1);
            }
            else if (::WSAGetLastError() != WSAEINTR)
            {
                return -1;
            }
        }

        return static_cast<int32_t>(total);
    }

    // Phase 3: small request, fill cache greedily, serve needed bytes, keep surplus.
    // Reset to the start of the buffer (tc.head may be non-zero after a Phase 1 drain).
    tc.head   = 0u;
    tc.unread = 0u;
    while (tc.unread < needed)
    {
        const int32_t filled = ::recv(hSocket, reinterpret_cast<char*>(cache + tc.unread), static_cast<int>(tc.space - tc.unread), 0);
        if (filled > 0)
            tc.unread += static_cast<uint32_t>(filled);
        else if (filled == 0 || ::WSAGetLastError() != WSAEINTR)
        {
            const bool endOfStream{ (filled == 0) && (total == 0u) && (tc.unread == 0u) };
            tc.head   = 0u;
            tc.unread = 0u;
            return (endOfStream ? 0 : -1);
        }
    }

    // Cache holds >= needed bytes; copy needed and retain the rest.
    ::memcpy(dataBuffer + total, cache, needed);
    tc.head    = needed;
    tc.unread -= needed;
    total     += needed;
    return static_cast<int32_t>(total);
}

int32_t _os_recv_nowait(SOCKETHANDLE hSocket, uint8_t* dataBuffer, uint32_t dataLength)
{
    ASSERT(areg::is_valid_socket(hSocket));
    ASSERT((dataBuffer != nullptr) && (dataLength > 0u));

    // A blocking socket is read only for what it holds: the pending count, or the end of stream
    // or an error the zero-timeout poll reports.
    u_long pending{ 0u };
    if (::ioctlsocket(hSocket, static_cast<long>(FIONREAD), &pending) != RETURNED_OK)
        return -1;

    if (pending == 0u)
    {
        WSAPOLLFD entry{ };
        entry.fd     = hSocket;
        entry.events = POLLRDNORM;
        const int ready{ ::WSAPoll(&entry, 1u, 0) };
        if (ready < 0)
            return -1;
        else if ((ready == 0) || ((entry.revents & (POLLRDNORM | POLLHUP | POLLERR | POLLNVAL)) == 0))
            return 0;

        pending = static_cast<u_long>(dataLength);
    }

    const int32_t length{ static_cast<int32_t>(pending < static_cast<u_long>(dataLength) ? pending : dataLength) };
    const int32_t received{ ::recv(hSocket, reinterpret_cast<char*>(dataBuffer), length, 0) };
    if (received > 0)
        return received;
    else if (received == 0)
        return -1;

    const int error{ ::WSAGetLastError() };
    return ((error == WSAEWOULDBLOCK) || (error == WSAEINTR)) ? 0 : -1;
}

int32_t _os_recv_data(SOCKETHANDLE hSocket, areg::ThreadCache* rxCache, uint8_t* dataBuffer, int32_t dataLength)
{
    ASSERT(areg::is_valid_socket(hSocket));
    ASSERT((dataBuffer != nullptr) && (dataLength > 0));

    return (rxCache == nullptr)
             ? _recv_exact(hSocket, dataBuffer, dataLength)
             : _recv_cached(hSocket, *rxCache, dataBuffer, dataLength);
}

bool _os_connect_socket(SOCKETHANDLE hSocket, const void* addr, uint32_t addrLen, uint32_t timeoutMs)
{
    ASSERT(areg::is_valid_socket(hSocket));
    ASSERT(addr != nullptr);

    u_long mode{ 1u };
    if (::ioctlsocket(hSocket, static_cast<long>(FIONBIO), &mode) != RETURNED_OK)
        return false;

    bool connected{ ::connect(hSocket, static_cast<const sockaddr*>(addr), static_cast<int>(addrLen)) == RETURNED_OK };
    if ((connected == false) && (::WSAGetLastError() == WSAEWOULDBLOCK))
    {
        // Wait up to timeoutMs for the connection to complete.
        fd_set writeSet;
        fd_set exceptSet;
        FD_ZERO(&writeSet);
        FD_ZERO(&exceptSet);
        FD_SET(hSocket, &writeSet);
        FD_SET(hSocket, &exceptSet);

        struct timeval tv;
        tv.tv_sec  = static_cast<decltype(tv.tv_sec)>(timeoutMs / 1000u);
        tv.tv_usec = static_cast<decltype(tv.tv_usec)>((timeoutMs % 1000u) * 1000u);
        const int selectResult = ::select(0, nullptr, &writeSet, &exceptSet, &tv);  // First arg ignored on Windows

        int connError{ 0 };
        int errLen{ static_cast<int>(sizeof(connError)) };
        connected = (selectResult > 0)
                 && (FD_ISSET(hSocket, &exceptSet) == 0)
                 && (::getsockopt(hSocket, static_cast<int>(SOL_SOCKET), static_cast<int>(SO_ERROR), reinterpret_cast<char*>(&connError), &errLen) == RETURNED_OK)
                 && (connError == 0);
    }

    // Restores blocking mode on every path.
    mode = 0u;
    ::ioctlsocket(hSocket, static_cast<long>(FIONBIO), &mode);
    return connected;
}

bool _os_control(SOCKETHANDLE hSocket, int32_t cmd, unsigned long& arg)
{
    ASSERT(areg::is_valid_socket(hSocket));
    return (RETURNED_OK == ::ioctlsocket(hSocket, cmd, &arg));
}

bool _os_get_option(SOCKETHANDLE hSocket, int32_t level, int32_t name, unsigned long& value)
{
    ASSERT(areg::is_valid_socket(hSocket));
    int32_t len{ sizeof(unsigned long) };
    return (RETURNED_OK == ::getsockopt(static_cast<SOCKET>(hSocket), level, name, reinterpret_cast<char*>(&value), &len));
}

bool _os_is_listening(SOCKETHANDLE hSocket) noexcept
{
    ASSERT(areg::is_valid_socket(hSocket));
    BOOL listening{ FALSE };
    int32_t len{ sizeof(listening) };
    return (RETURNED_OK == ::getsockopt(static_cast<SOCKET>(hSocket), SOL_SOCKET, SO_ACCEPTCONN, reinterpret_cast<char*>(&listening), &len)) && (listening != FALSE);
}

bool _os_socket_alive(SOCKETHANDLE hSocket) noexcept
{
    ASSERT(areg::is_valid_socket(hSocket));

    WSAPOLLFD entry{ };
    entry.fd     = hSocket;
    entry.events = POLLRDNORM;
    const int ready{ ::WSAPoll(&entry, 1u, 0) };
    if ((ready < 0) || ((entry.revents & (POLLERR | POLLNVAL)) != 0))
        return false;
    else if ((entry.revents & (POLLRDNORM | POLLHUP)) == 0)
        return true;

    // Readable: a peeked byte is unread data, 0 is the end of stream.
    char peek{ 0 };
    const int received{ ::recv(hSocket, &peek, 1, MSG_PEEK) };
    return (received > 0) || ((received < 0) && (::WSAGetLastError() == WSAEWOULDBLOCK));
}

} // namespace areg::os

AREG_API_IMPL void areg::set_receive_recheck(SOCKETHANDLE /*hSocket*/, uint32_t /*timeoutMs*/) noexcept
{
}

AREG_API_IMPL void areg::set_receive_live_handle(const std::atomic<SOCKETHANDLE> * /*liveHandle*/) noexcept
{
}

#endif  // _WIN32
