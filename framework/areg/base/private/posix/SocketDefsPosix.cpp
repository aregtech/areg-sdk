/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        areg/base/private/posix/SocketDefsPosix.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform. Socket POSIX specific wrappers methods
 ************************************************************************/

#if defined(_POSIX) || defined(POSIX)

/************************************************************************
 * Includes
 ************************************************************************/
#include "areg/base/SocketDefs.hpp"
#include "areg/base/SyncPrimitives.hpp"
#include "areg/base/areg_macros.h"
#include "areg/base/MemoryDefs.hpp"
#include "areg/base/private/SocketLiveness.hpp"
#include "areg/base/private/posix/SocketSendPosix.hpp"
#include "areg/logging/areg_log.h"
#include "areg/ipc/private/ConnectionDefs.hpp"

#include <unistd.h>
#include <sys/socket.h>
#include <sys/select.h>
#include <sys/ioctl.h>
#include <sys/uio.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#if defined(__APPLE__)
#include <netinet/tcp_fsm.h>
#endif  // defined(__APPLE__)
#include <netdb.h>
#include <errno.h>
#include <arpa/inet.h>
#include <ctype.h>      // IEEE Std 1003.1-2001
#include <fcntl.h>
#include <poll.h>
#include <climits>

namespace {

#if defined(__CYGWIN__)
    //!< On Cygwin a send on a full socket returns EAGAIN instead of waiting for space itself.
    constexpr int   SEND_NOWAIT     { MSG_DONTWAIT };
    //!< The longest wait for space in a full socket before the send is tried again.
    constexpr int   SEND_RECHECK_MS { 50 };
    //!< On Cygwin a receive with MSG_WAITALL spins forever once the peer has closed its side.
    constexpr int   RECV_WAITALL    { 0 };
#else   // defined(__CYGWIN__)
    constexpr int   SEND_NOWAIT     { 0 };
    #if defined(MSG_WAITALL)
    constexpr int   RECV_WAITALL    { MSG_WAITALL };
    #else   // defined(MSG_WAITALL)
    constexpr int   RECV_WAITALL    { 0 };
    #endif  // defined(MSG_WAITALL)
#endif  // defined(__CYGWIN__)

    //!< Returns the timeout in socket option \a timeoutName in milliseconds, or -1 if none is set.
    int _option_timeout_ms(SOCKETHANDLE hSocket, int timeoutName) noexcept
    {
        int timeoutMs{ -1 };
        struct timeval tv { };
        socklen_t len{ sizeof(tv) };
        if ((::getsockopt(static_cast<int>(hSocket), SOL_SOCKET, timeoutName, &tv, &len) == 0) && ((tv.tv_sec != 0) || (tv.tv_usec != 0)))
        {
            const int64_t ms{ static_cast<int64_t>(tv.tv_sec) * 1000 + (static_cast<int64_t>(tv.tv_usec) + 999) / 1000 };
            timeoutMs = static_cast<int>(ms < static_cast<int64_t>(INT_MAX) ? ms : static_cast<int64_t>(INT_MAX));
        }

        return timeoutMs;
    }

    /**
     * \brief   After a call failed with EAGAIN on a non-blocking socket, waits until the socket is
     *          ready for \a events or the timeout in socket option \a timeoutName expires.
     * \return  Returns true if the call may be repeated; false for a blocking socket, another
     *          error, or an expired timeout.
     **/
    bool _wait_would_block(SOCKETHANDLE hSocket, short events, int timeoutName) noexcept
    {
        if ((errno != EAGAIN) && (errno != EWOULDBLOCK))
            return false;

        const int flags{ ::fcntl(static_cast<int>(hSocket), F_GETFL, 0) };
        if ((flags == -1) || ((flags & O_NONBLOCK) == 0))
            return false;

        const int timeoutMs{ _option_timeout_ms(hSocket, timeoutName) };
        struct pollfd ready { };
        ready.fd     = static_cast<int>(hSocket);
        ready.events = events;
        int result{ 0 };
        do
        {
            result = ::poll(&ready, 1, timeoutMs);
        } while ((result < 0) && (errno == EINTR));

        return (result > 0);
    }

    //!< The live handle of the connection the calling thread receives on, see areg::set_receive_live_handle().
    thread_local const std::atomic<SOCKETHANDLE> * _recvLiveHandle{ nullptr };

    /**
     * \brief   After a receive failed, decides whether it may be repeated. A blocking socket whose
     *          receive timeout expired waits again while the live handle of the calling thread is
     *          the socket. A non-blocking socket waits as _wait_would_block().
     **/
    bool _wait_receive(SOCKETHANDLE hSocket) noexcept
    {
        const int error{ errno };
        const std::atomic<SOCKETHANDLE> * live{ _recvLiveHandle };
        if ((live != nullptr) && ((error == EAGAIN) || (error == EWOULDBLOCK)))
        {
            const int flags{ ::fcntl(static_cast<int>(hSocket), F_GETFL, 0) };
            if ((flags != -1) && ((flags & O_NONBLOCK) == 0))
                return (live->load(std::memory_order_acquire) == hSocket);

            errno = error;
        }

        return _wait_would_block(hSocket, POLLIN, SO_RCVTIMEO);
    }

    /**
     * \brief   After a send failed, waits until it may be repeated. On Cygwin it waits for space
     *          at most SEND_RECHECK_MS at a time, until the socket send timeout passes with no byte
     *          written. Elsewhere it is _wait_would_block().
     * \param   hSocket     The socket of the failed send.
     * \param   waitedMs    [in, out] Milliseconds waited since the last byte was written.
     * \return  Returns true if the send may be repeated.
     **/
    bool _wait_send(SOCKETHANDLE hSocket, [[maybe_unused]] int32_t & waitedMs) noexcept
    {
#if defined(__CYGWIN__)
        if ((errno != EAGAIN) && (errno != EWOULDBLOCK))
            return false;

        const int timeoutMs{ _option_timeout_ms(hSocket, SO_SNDTIMEO) };
        int sliceMs{ SEND_RECHECK_MS };
        if (timeoutMs >= 0)
        {
            if (waitedMs >= timeoutMs)
                return false;

            sliceMs = (timeoutMs - waitedMs) < sliceMs ? (timeoutMs - waitedMs) : sliceMs;
        }

        struct pollfd ready { };
        ready.fd     = static_cast<int>(hSocket);
        ready.events = POLLOUT;
        const int result{ ::poll(&ready, 1, sliceMs) };
        if (result == 0)
        {
            waitedMs += sliceMs;
        }

        return (result >= 0) || (errno == EINTR);
#else   // defined(__CYGWIN__)
        return _wait_would_block(hSocket, POLLOUT, SO_SNDTIMEO);
#endif  // defined(__CYGWIN__)
    }

} // namespace

namespace areg::os {

// Per-thread receive cache used by Cached receive mode.
// Exact receive mode never speculatively reads beyond the caller request.
// On socket switch the cache is always invalidated.
bool _os_init_socket()
{
    return true;
}

void _os_configure_connected_socket(SOCKETHANDLE hSocket, int32_t keepIdle, int32_t keepInterval, int32_t keepCount) noexcept
{
    ASSERT(areg::is_valid_socket(hSocket));

    // Keepalive probes of an idle connection declare a silent peer lost after keepIdle + keepInterval * keepCount seconds.
    constexpr int32_t keepAlive { 1 };
    ::setsockopt(hSocket, SOL_SOCKET , SO_KEEPALIVE, reinterpret_cast<const char *>(&keepAlive), sizeof(keepAlive));
#if defined(__APPLE__)
    ::setsockopt(hSocket, IPPROTO_TCP, TCP_KEEPALIVE, reinterpret_cast<const char *>(&keepIdle), sizeof(keepIdle));
#elif defined(TCP_KEEPIDLE)
    ::setsockopt(hSocket, IPPROTO_TCP, TCP_KEEPIDLE, reinterpret_cast<const char *>(&keepIdle), sizeof(keepIdle));
#endif  // __APPLE__ / TCP_KEEPIDLE
#if defined(TCP_KEEPINTVL)
    ::setsockopt(hSocket, IPPROTO_TCP, TCP_KEEPINTVL, reinterpret_cast<const char *>(&keepInterval), sizeof(keepInterval));
#endif  // TCP_KEEPINTVL
#if defined(TCP_KEEPCNT)
    ::setsockopt(hSocket, IPPROTO_TCP, TCP_KEEPCNT, reinterpret_cast<const char *>(&keepCount), sizeof(keepCount));
#endif  // TCP_KEEPCNT

#if defined(TCP_RXT_CONNDROPTIME)
    // Sent data that stays unacknowledged declares the peer lost after the same seconds.
    const int32_t lostAfter{ keepIdle + keepInterval * keepCount };
    ::setsockopt(hSocket, IPPROTO_TCP, TCP_RXT_CONNDROPTIME, reinterpret_cast<const char *>(&lostAfter), sizeof(lostAfter));
#endif  // TCP_RXT_CONNDROPTIME

#if defined(__linux__)
    // TCP_QUICKACK: Suppress the 200 ms delayed-ACK for the initial message burst.
    //               The kernel resets this flag after each receive, but setting it 
    //               at connection time ensures low-rate periods and connection startup
    //               are ACKed promptly rather than stalling the sender for up to 200 ms.
    constexpr int32_t quickAck  { 1 };
    ::setsockopt(hSocket, IPPROTO_TCP, TCP_QUICKACK, reinterpret_cast<const char *>(&quickAck), sizeof(quickAck));
#elif defined(SO_NOSIGPIPE)
    // SO_NOSIGPIPE suppresses SIGPIPE on broken peers.
    constexpr int32_t noSigPipe { 1 };
    ::setsockopt(hSocket, SOL_SOCKET , SO_NOSIGPIPE, reinterpret_cast<const char *>(&noSigPipe), sizeof(noSigPipe));
#endif  // __linux__ / SO_NOSIGPIPE
}

void _os_configure_accepted_socket(SOCKETHANDLE hSocket) noexcept
{
    ASSERT(areg::is_valid_socket(hSocket));

#if defined(__APPLE__)
    // A send on the accepted socket returns EAGAIN instead of waiting for buffer space.
    const int flags{ ::fcntl(static_cast<int>(hSocket), F_GETFL, 0) };
    if (flags != -1)
    {
        ::fcntl(static_cast<int>(hSocket), F_SETFL, flags | O_NONBLOCK);
    }
#else   // defined(__APPLE__)
    static_cast<void>(hSocket);
#endif  // defined(__APPLE__)
}

SOCKETHANDLE _os_create_socket() noexcept
{
#if defined(SOCK_CLOEXEC)
    return static_cast<SOCKETHANDLE>(::socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, IPPROTO_TCP));
#else   // defined(SOCK_CLOEXEC)
    const int fd{ ::socket(AF_INET, SOCK_STREAM, IPPROTO_TCP) };
    if (fd != -1)
    {
        ::fcntl(fd, F_SETFD, FD_CLOEXEC);
    }

    return static_cast<SOCKETHANDLE>(fd);
#endif  // defined(SOCK_CLOEXEC)
}

SOCKETHANDLE _os_accept_socket(SOCKETHANDLE serverSocket, struct sockaddr_in& acceptAddr) noexcept
{
    socklen_t len{ static_cast<socklen_t>(sizeof(sockaddr_in)) };
#if defined(__linux__)
    return static_cast<SOCKETHANDLE>(::accept4(static_cast<int>(serverSocket), reinterpret_cast<sockaddr *>(&acceptAddr), &len, SOCK_CLOEXEC));
#else   // defined(__linux__)
    const int fd{ ::accept(static_cast<int>(serverSocket), reinterpret_cast<sockaddr *>(&acceptAddr), &len) };
    if (fd != -1)
    {
        ::fcntl(fd, F_SETFD, FD_CLOEXEC);
    }

    return static_cast<SOCKETHANDLE>(fd);
#endif  // defined(__linux__)
}

void _os_release_socket()
{
}

bool _os_host_name(char* name, uint32_t length) noexcept
{
    return (::gethostname(name, length) == areg::RETURNED_OK);
}

int32_t _os_socket_last_error() noexcept
{
    return static_cast<int32_t>(errno);
}

void _os_set_socket_last_error(int32_t error) noexcept
{
    errno = static_cast<int>(error);
}

void _os_close_socket(SOCKETHANDLE hSocket)
{
    ASSERT(areg::is_valid_socket(hSocket));
    ::shutdown(hSocket, SHUT_RDWR);
    ::close(hSocket);

    areg::thread_rx_cache_release(hSocket);
}

// GCOVR_EXCL_START: no caller on POSIX, only SocketDefsWin32.cpp calls it
int32_t _os_send_data_window(SOCKETHANDLE hSocket, const uint8_t* dataBuffer, int32_t dataLength)
{
    ASSERT(areg::is_valid_socket(hSocket));
    ASSERT((dataBuffer != nullptr) && (dataLength > 0));

#if defined(MSG_NOSIGNAL)
    constexpr int sendFlags = MSG_NOSIGNAL | SEND_NOWAIT;
#else
    constexpr int sendFlags = SEND_NOWAIT;
#endif

    constexpr int32_t WINDOW{ static_cast<int32_t>(areg::DEFAULT_THREAD_CACHE) };

    int32_t total{ 0 };
    int32_t waitedMs{ 0 };
    do
    {
        const int32_t remaining = dataLength - total;
        const int32_t chunk = remaining < WINDOW ? remaining : WINDOW;
        const ssize_t written = _os_socket_send(static_cast<int>(hSocket), reinterpret_cast<const char*>(dataBuffer + total), static_cast<size_t>(chunk), sendFlags);
        if (written > 0)
        {
            total += static_cast<int32_t>(written);
            waitedMs = 0;
        }
        else if ((errno != EINTR) && (_wait_send(hSocket, waitedMs) == false))
        {
            return -1;
        }
    } while (total < dataLength);

    return total;
}
// GCOVR_EXCL_STOP

int32_t _os_send_data(SOCKETHANDLE hSocket, const uint8_t* dataBuffer, int32_t dataLength)
{
    ASSERT(areg::is_valid_socket(hSocket));
    ASSERT((dataBuffer != nullptr) && (dataLength > 0));

#if defined(MSG_NOSIGNAL)
    constexpr int sendFlags = MSG_NOSIGNAL | SEND_NOWAIT;
#else
    constexpr int sendFlags = SEND_NOWAIT;
#endif

    int32_t total = 0;
    int32_t waitedMs{ 0 };
    do
    {
        const ssize_t written = _os_socket_send(static_cast<int>(hSocket), reinterpret_cast<const char*>(dataBuffer + total), static_cast<size_t>(dataLength - total), sendFlags);
        if (written > 0)
        {
            total += static_cast<int32_t>(written);
            waitedMs = 0;
        }
        else if ((errno != EINTR) && (_wait_send(hSocket, waitedMs) == false))
        {
            return -1;
        }
    } while (total < dataLength);

    return total;
}

int32_t _os_try_send_data_v(SOCKETHANDLE hSocket, const areg::IoBuffer* buffers, uint32_t count, uint32_t totalSize)
{
    ASSERT(count <= areg::DEFAULT_DRAIN_LIMIT);

#if defined(MSG_NOSIGNAL)
    constexpr int sendFlags = MSG_NOSIGNAL | MSG_DONTWAIT;
#else
    constexpr int sendFlags = MSG_DONTWAIT;
#endif

#if defined(__APPLE__)
    // Returns 0 at once when the socket cannot take any data now.
    struct pollfd ready { };
    ready.fd     = static_cast<int>(hSocket);
    ready.events = POLLOUT;
    if (::poll(&ready, 1, 0) == 0)
        return 0;
#endif  // defined(__APPLE__)

    struct iovec iov[areg::DEFAULT_DRAIN_LIMIT];
    size_t wanted{ static_cast<size_t>(totalSize) };
    for (uint32_t i = 0u; i < count; ++i)
    {
        iov[i].iov_base = const_cast<uint8_t*>(buffers[i].data);
        iov[i].iov_len  = buffers[i].size;
        if (totalSize == 0u)
            wanted += buffers[i].size;
    }

    struct msghdr msg { };
    msg.msg_iov     = iov;
    msg.msg_iovlen  = count;

    ssize_t written{ 0 };
    do
    {
        written = _os_socket_send_v(static_cast<int>(hSocket), msg, sendFlags);
    } while ((written < 0) && (errno == EINTR));

    if (written < 0)
        return ((errno == EAGAIN) || (errno == EWOULDBLOCK)) ? 0 : -1;

    if (static_cast<size_t>(written) >= wanted)
        return static_cast<int32_t>(written);

    // A part of the message is already on the wire and cannot be taken back.
    int32_t result{ static_cast<int32_t>(written) };
    size_t advance{ static_cast<size_t>(written) };
    uint32_t idx{ 0u };
    while ((idx < count) && (advance >= iov[idx].iov_len))
    {
        advance -= iov[idx].iov_len;
        ++idx;
    }

    if ((idx < count) && (advance > 0u))
    {
        const int32_t sent = _os_send_data(hSocket, static_cast<const uint8_t*>(iov[idx].iov_base) + advance
                                          , static_cast<int32_t>(iov[idx].iov_len - advance));
        if (sent < 0)
            return -1;

        result += sent;
        ++idx;
    }

    for (; idx < count; ++idx)
    {
        const int32_t sent = _os_send_data(hSocket, static_cast<const uint8_t*>(iov[idx].iov_base)
                                          , static_cast<int32_t>(iov[idx].iov_len));
        if (sent < 0)
            return -1;

        result += sent;
    }

    return result;
}

int32_t _os_send_data_v(SOCKETHANDLE hSocket, const areg::IoBuffer* buffers, uint32_t count, uint32_t totalSize)
{
    // Single buffer -- bypass setup entirely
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
        struct iovec iov[areg::DEFAULT_DRAIN_LIMIT];
        for (uint32_t i = 0u; i < count; ++i)
        {
            iov[i].iov_base = const_cast<uint8_t*>(buffers[i].data);
            iov[i].iov_len  = buffers[i].size;
        }

#if defined(MSG_NOSIGNAL)
        constexpr int sendFlags = MSG_NOSIGNAL | SEND_NOWAIT;
#else
        constexpr int sendFlags = SEND_NOWAIT;
#endif

        uint32_t idx = 0u;  // first region not yet fully sent
        int32_t waitedMs{ 0 };
        while (idx < count)
        {
            struct msghdr msg { };
            msg.msg_iov     = &iov[idx];
            msg.msg_iovlen  = count - idx;
            const ssize_t written = _os_socket_send_v(static_cast<int>(hSocket), msg, sendFlags);
            if (written < 0)
            {
                if ((errno == EINTR) || _wait_send(hSocket, waitedMs))
                    continue;
                return -1;
            }

            result += static_cast<int32_t>(written);
            waitedMs = 0;

            size_t advance = static_cast<size_t>(written);
            while ((idx < count) && (advance >= iov[idx].iov_len))
            {
                advance -= iov[idx].iov_len;
                ++idx;
            }
            if ((idx < count) && (advance > 0u))
            {
                iov[idx].iov_base = static_cast<uint8_t*>(iov[idx].iov_base) + advance;
                iov[idx].iov_len -= advance;
            }
        }
    }
    else
    {
        // AAvetyan:
        //      I've noticed that in case of small buffers `writev()` performs a little slower.
        //      Copying in one buffer is faster than sending a list.
        //      the condition above `(tc.space / 3)` must be tuned.
        uint32_t copied = 0u;
        for (uint32_t i = 0u; i < count; ++i, ++buffers)
        {
            const uint32_t bsize = static_cast<uint32_t>(buffers->size);
            if (bsize > tc.space)
            {
                if (copied != 0u)
                {
                    const int32_t written = _os_send_data(hSocket, staging, copied);
                    if (written < 0)
                        return -1;
                    result += written;
                    copied = 0u;
                }

                const int32_t written = _os_send_data(hSocket, buffers->data, static_cast<int32_t>(bsize));
                if (written < 0)
                    return -1;
                result += written;
                continue;
            }

            if ((copied + bsize) > tc.space)
            {
                const int32_t written = _os_send_data(hSocket, staging, copied);
                if (written < 0)
                    return -1;
                result += written;
                copied = 0u;
            }

            ::memcpy(staging + copied, buffers->data, bsize);
            copied += bsize;
        }

        if (copied != 0u)
        {
            const int32_t written = _os_send_data(hSocket, staging, copied);
            if (written < 0)
                return -1;

            result += written;
        }
    }

    return result;
}

// Blocking exact read
// MSG_WAITALL, no speculative buffering, no cache access.
static int32_t _recv_exact(SOCKETHANDLE hSocket, uint8_t* dataBuffer, int32_t dataLength)
{
    int32_t total = 0;
    do
    {
        const ssize_t received = ::recv(hSocket, reinterpret_cast<char*>(dataBuffer + total), static_cast<size_t>(dataLength - total), RECV_WAITALL);
        if (received > 0)
            total += static_cast<int32_t>(received);
        else if (received == 0)
            return (total == 0 ? 0 : -1);
        else if ((errno != EINTR) && (_wait_receive(hSocket) == false))
            return -1;
    } while (total < dataLength);
    return total;
}

// Cached read, 3-phase strategy:
//  - Phase 1:  serve from thread-local cache.
//  - Phase 2:  large request (needed >= cache capacity) -- reads directly into the
//              caller's buffer with MSG_WAITALL; the cache plays no role.
//  - Phase 3:  small request (needed < cache capacity) -- fills the cache greedily:
//              recv(flag=0) returns as soon as ANY bytes arrive in the kernel buffer
//              (not waiting for a full cache), so no idle-period block occurs.
static int32_t _recv_cached(SOCKETHANDLE hSocket, areg::ThreadCache& tc, uint8_t* dataBuffer, int32_t dataLength)
{
    uint8_t* const cache = tc.cache();
    if ((cache == nullptr) || (tc.space == 0u))
        return _recv_exact(hSocket, dataBuffer, dataLength);

    uint32_t needed = static_cast<uint32_t>(dataLength);
    uint32_t total  = 0u;

    // Phase 1: serve from cache, no kernel cost.
    if (tc.unread != 0u)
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
    if (dataLength >= static_cast<int32_t>(tc.space))
    {
        while (needed > 0u)
        {
            const ssize_t received = ::recv(hSocket, reinterpret_cast<char*>(dataBuffer + total), static_cast<size_t>(needed), RECV_WAITALL);
            if (received > 0)
            {
                total  += static_cast<uint32_t>(received);
                needed -= static_cast<uint32_t>(received);
            }
            else if (received == 0)
            {
                return (total == 0u ? 0 : -1);
            }
            else if ((errno != EINTR) && (_wait_receive(hSocket) == false))
            {
                return -1;
            }
        }

        return static_cast<int32_t>(total);
    }

    // Phase 3: small request -- fill cache, serve needed bytes, keep surplus.
    // Reset to the start of the buffer
    tc.head   = 0u;
    tc.unread = 0u;
    while (tc.unread < needed)
    {
        const ssize_t filled = ::recv(hSocket, reinterpret_cast<char*>(cache + tc.unread), static_cast<size_t>(tc.space - tc.unread), 0);
        if (filled > 0)
            tc.unread += static_cast<uint32_t>(filled);
        else if ((filled == 0) || ((errno != EINTR) && (_wait_receive(hSocket) == false)))
        {
            const bool endOfStream{ (filled == 0) && (total == 0u) && (tc.unread == 0u) };
            tc.head   = 0u;
            tc.unread = 0u;
            return (endOfStream ? 0 : -1);
        }
    }

    // Cache holds >= needed bytes from cache[0]; copy needed and retain the rest.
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

    for (;;)
    {
        const ssize_t received = ::recv(hSocket, reinterpret_cast<char*>(dataBuffer), static_cast<size_t>(dataLength), MSG_DONTWAIT);
        if (received > 0)
            return static_cast<int32_t>(received);
        else if (received == 0)
            return -1;
        else if (errno != EINTR)
            return ((errno == EAGAIN) || (errno == EWOULDBLOCK)) ? 0 : -1;
    }
}

int32_t _os_recv_data(SOCKETHANDLE hSocket, areg::ThreadCache* rxCache, uint8_t* dataBuffer, int32_t dataLength)
{
    ASSERT(areg::is_valid_socket(hSocket));
    ASSERT((dataBuffer != nullptr) && (dataLength > 0));

    return (rxCache == nullptr)
         ? _recv_exact(hSocket, dataBuffer, dataLength)
         : _recv_cached(hSocket, *rxCache, dataBuffer, dataLength);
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
        const ssize_t received = ::recv(hSocket, reinterpret_cast<char*>(dataBuffer + total), static_cast<size_t>(chunk), RECV_WAITALL);
        if (received > 0)
            total += static_cast<int32_t>(received);
        else if ((received == 0) || ((errno != EINTR) && (_wait_receive(hSocket) == false)))
            return -1;
    } while (total < dataLength);

    return total;
}

bool _os_connect_socket(SOCKETHANDLE hSocket, const void* addr, uint32_t addrLen, uint32_t timeoutMs)
{
    ASSERT(areg::is_valid_socket(hSocket));
    ASSERT(addr != nullptr);

    // Save current socket flags and switch to non-blocking mode.
    const int savedFlags = ::fcntl(hSocket, F_GETFL, 0);
    if ((savedFlags == -1) || (::fcntl(hSocket, F_SETFL, savedFlags | O_NONBLOCK) == -1))
        return false;

    bool connected{ ::connect(hSocket, static_cast<const sockaddr*>(addr), static_cast<socklen_t>(addrLen)) == RETURNED_OK };
    if ((connected == false) && (errno == EINPROGRESS))
    {
        // Wait up to timeoutMs for the connection to complete.
        struct pollfd ready { };
        ready.fd     = static_cast<int>(hSocket);
        ready.events = POLLOUT;
        const int waitMs{ timeoutMs < static_cast<uint32_t>(INT_MAX) ? static_cast<int>(timeoutMs) : INT_MAX };
        int result{ 0 };
        do
        {
            result = ::poll(&ready, 1, waitMs);
        } while ((result < 0) && (errno == EINTR));

        int connError{ 0 };
        socklen_t errLen{ sizeof(connError) };
        connected = (result > 0)
                 && (::getsockopt(hSocket, SOL_SOCKET, SO_ERROR, &connError, &errLen) == RETURNED_OK)
                 && (connError == 0);
    }

    // Restores the original flags on every path.
    ::fcntl(hSocket, F_SETFL, savedFlags);
    return connected;
}

bool _os_control(SOCKETHANDLE hSocket, int32_t cmd, unsigned long& arg)
{
    ASSERT(areg::is_valid_socket(hSocket));
    return (RETURNED_OK == ::ioctl(hSocket, cmd, &arg));
}

bool _os_get_option(SOCKETHANDLE hSocket, int32_t level, int32_t name, unsigned long& value)
{
    ASSERT(areg::is_valid_socket(hSocket));
    socklen_t len{ sizeof(unsigned long) };
    return (RETURNED_OK == ::getsockopt(static_cast<int>(hSocket), level, name, reinterpret_cast<char*>(&value), &len));
}

bool _os_is_listening(SOCKETHANDLE hSocket) noexcept
{
    ASSERT(areg::is_valid_socket(hSocket));
#if defined(__APPLE__)
    // Darwin reports a listening socket through its TCP state.
    struct tcp_connection_info info { };
    socklen_t len{ sizeof(info) };
    return (RETURNED_OK == ::getsockopt(static_cast<int>(hSocket), IPPROTO_TCP, TCP_CONNECTION_INFO, &info, &len)) && (info.tcpi_state == TCPS_LISTEN);
#else   // defined(__APPLE__)
    int listening{ 0 };
    socklen_t len{ sizeof(listening) };
    return (RETURNED_OK == ::getsockopt(static_cast<int>(hSocket), SOL_SOCKET, SO_ACCEPTCONN, &listening, &len)) && (listening != 0);
#endif  // defined(__APPLE__)
}

bool _os_socket_alive(SOCKETHANDLE hSocket) noexcept
{
    ASSERT(areg::is_valid_socket(hSocket));

    struct pollfd ready { };
    ready.fd     = static_cast<int>(hSocket);
    ready.events = POLLIN;
    int result{ 0 };
    do
    {
        result = ::poll(&ready, 1, 0);
    } while ((result < 0) && (errno == EINTR));

    if ((result < 0) || ((ready.revents & (POLLERR | POLLNVAL)) != 0))
        return false;
    else if ((ready.revents & (POLLIN | POLLHUP)) == 0)
        return true;

    // Readable: a peeked byte is unread data, 0 is the end of stream.
    uint8_t peek{ 0u };
    ssize_t received{ 0 };
    do
    {
        received = ::recv(static_cast<int>(hSocket), &peek, 1u, MSG_PEEK | MSG_DONTWAIT);
    } while ((received < 0) && (errno == EINTR));

    return (received > 0) || ((received < 0) && ((errno == EAGAIN) || (errno == EWOULDBLOCK)));
}

} // namespace areg::os

AREG_API_IMPL void areg::set_receive_recheck(SOCKETHANDLE hSocket, uint32_t timeoutMs) noexcept
{
    if (areg::is_valid_socket(hSocket))
    {
        struct timeval tv { };
        tv.tv_sec  = static_cast<decltype(tv.tv_sec)>(timeoutMs / 1000u);
        tv.tv_usec = static_cast<decltype(tv.tv_usec)>((timeoutMs % 1000u) * 1000u);
        static_cast<void>(::setsockopt(static_cast<int>(hSocket), SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv)));
    }
}

AREG_API_IMPL void areg::set_receive_live_handle(const std::atomic<SOCKETHANDLE> * liveHandle) noexcept
{
    _recvLiveHandle = liveHandle;
}

#endif  // defined(_POSIX) || defined(POSIX)
