/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        units/SocketMultiplexerTest.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, unit tests for SocketMultiplexer.
 *              Covers the readiness that wait() has already taken out of the
 *              kernel: it is held in the batch cache and must reach the caller,
 *              with and without a wakeup() arriving in the same batch.
 ************************************************************************/

/************************************************************************
 * Include files.
 ************************************************************************/
#include "units/GUnitTest.hpp"
#include "units/SocketTestSupport.hpp"
#include "areg/base/SocketMultiplexer.hpp"

#include "areg/base/SocketDefs.hpp"

#if defined(_POSIX)
    #include <fcntl.h>
    #include <sys/ioctl.h>
    #include <sys/socket.h>
    #include <unistd.h>
#elif defined(_WIN32)
    #ifndef NOMINMAX
        #define NOMINMAX
    #endif  // NOMINMAX
    #include <WinSock2.h>
#endif  // defined(_POSIX)

#if defined(_POSIX) || defined(_WIN32)

#include <cstring>
#include <chrono>
#include <future>
#include <set>
#include <vector>

namespace
{
    using SocketMultiplexerCoverageTest = socket_test::SocketTest;

    using areg::SocketMultiplexer;

    //!< How many sockets are made readable at the same moment.
    constexpr uint32_t  PAIR_COUNT      { 8u };

    //!< Upper bound on the wait() calls a collection loop makes.
    constexpr uint32_t  MAX_WAIT_CALLS  { 64u };

    //!< How many silent wait() calls in a row end a collection loop.
    constexpr uint32_t  SILENT_LIMIT    { 2u };

    //!< Milliseconds the first wait() of a test may block.
    constexpr int32_t   WAIT_MS         { 500 };

#if defined(_WIN32)
    using Native = SOCKET;
    constexpr Native    NO_SOCKET       { INVALID_SOCKET };

    void close_native( Native sock )
    {
        ::closesocket( sock );
    }
#else   // defined(_WIN32)
    using Native = int;
    constexpr Native    NO_SOCKET       { -1 };

    void close_native( Native sock )
    {
        ::close( sock );
    }
#endif  // defined(_WIN32)

    //!< A connected socket pair. 'sock' is registered, 'peer' makes it readable.
    struct Pair
    {
        Native sock { NO_SOCKET };
        Native peer { NO_SOCKET };
    };

    //!< Opens a connected socket pair. Returns false when the system refuses.
    bool open_pair( Pair & pair )
    {
#if defined(_WIN32)
        static const bool started{ areg::socket_initialize( ) };
        static_cast<void>(started);

        const Native listener{ ::socket( AF_INET, SOCK_STREAM, IPPROTO_TCP ) };
        if ( listener == NO_SOCKET )
            return false;

        sockaddr_in addr{ };
        addr.sin_family      = AF_INET;
        addr.sin_addr.s_addr = htonl( INADDR_LOOPBACK );
        int len{ static_cast<int>(sizeof( addr )) };
        bool result{ false };
        if ( ( ::bind( listener, reinterpret_cast<sockaddr *>(&addr), sizeof( addr ) ) == 0 )
          && ( ::listen( listener, 1 ) == 0 )
          && ( ::getsockname( listener, reinterpret_cast<sockaddr *>(&addr), &len ) == 0 ) )
        {
            pair.peer = ::socket( AF_INET, SOCK_STREAM, IPPROTO_TCP );
            if ( ( pair.peer != NO_SOCKET ) && ( ::connect( pair.peer, reinterpret_cast<sockaddr *>(&addr), sizeof( addr ) ) == 0 ) )
            {
                pair.sock = ::accept( listener, nullptr, nullptr );
                result = ( pair.sock != NO_SOCKET );
            }
        }

        close_native( listener );
        return result;
#else   // defined(_WIN32)
        int fds[2]{ -1, -1 };
        if ( ::socketpair( AF_UNIX, SOCK_STREAM, 0, fds ) != 0 )
            return false;

        pair.sock = fds[0];
        pair.peer = fds[1];
        return true;
#endif  // defined(_WIN32)
    }

    void close_pair( Pair & pair )
    {
        if ( pair.peer != NO_SOCKET )
            close_native( pair.peer );

        if ( pair.sock != NO_SOCKET )
            close_native( pair.sock );

        pair.peer = pair.sock = NO_SOCKET;
    }

    //!< Sends one byte, which makes the registered end readable.
    bool feed( const Pair & pair )
    {
        const char one{ 'x' };
        return ::send( pair.peer, &one, static_cast<int>(sizeof( one )), 0 ) == static_cast<int>(sizeof( one ));
    }

    //!< Reads every buffered byte out of the registered end.
    void drain( const Pair & pair )
    {
        char buf[64];
#if defined(_WIN32)
        u_long pending{ 0u };
        while ( ( ::ioctlsocket( pair.sock, static_cast<long>(FIONREAD), &pending ) == 0 ) && ( pending != 0u ) )
        {
            if ( ::recv( pair.sock, buf, static_cast<int>(sizeof( buf )), 0 ) <= 0 )
                break;
        }
#else   // defined(_WIN32)
        while ( ::recv( pair.sock, buf, sizeof( buf ), MSG_DONTWAIT ) > 0 )
        {
        }
#endif  // defined(_WIN32)
    }

    inline bool is_handle( SOCKETHANDLE handle )
    {
        return (handle != areg::InvalidSocketHandle) && (handle != areg::FailedSocketHandle);
    }

    //!< Calls wait() without blocking until it stays silent, recording every handle.
    void collect( const SocketMultiplexer & mux, std::set<SOCKETHANDLE> & seen )
    {
        uint32_t silent{ 0u };
        for ( uint32_t i = 0u; (i < MAX_WAIT_CALLS) && (silent < SILENT_LIMIT); ++ i )
        {
            const SOCKETHANDLE ready{ mux.wait( 0 ) };
            if ( is_handle( ready ) )
            {
                silent = 0u;
                seen.insert( ready );
            }
            else
            {
                ++ silent;
            }
        }
    }
}

/**
 * \brief   The control. No wakeup is involved, so nothing may interfere with the
 *          batch, and every socket of the burst must be reported.
 **/
TEST( SocketMultiplexerTest, batch_survives_kernel_drain )
{
    SocketMultiplexer mux;
    Pair pairs[PAIR_COUNT];

    for ( uint32_t i = 0u; i < PAIR_COUNT; ++ i )
    {
        ASSERT_TRUE( open_pair( pairs[i] ) );
        ASSERT_TRUE( mux.register_socket( static_cast<SOCKETHANDLE>(pairs[i].sock), true ) );
        ASSERT_TRUE( feed( pairs[i] ) );
    }

    // One wait() takes the whole ready set out of the kernel and caches it.
    const SOCKETHANDLE first{ mux.wait( WAIT_MS ) };
    EXPECT_NE( first, areg::FailedSocketHandle );

    // Empty every receive buffer. What wait() reports from here on can only come
    // from the batch it has already taken.
    for ( uint32_t i = 0u; i < PAIR_COUNT; ++ i )
        drain( pairs[i] );

    std::set<SOCKETHANDLE> seen;
    if ( is_handle( first ) )
        seen.insert( first );

    collect( mux, seen );

    for ( uint32_t i = 0u; i < PAIR_COUNT; ++ i )
    {
        EXPECT_EQ( seen.count( static_cast<SOCKETHANDLE>(pairs[i].sock) ), 1u )
            << "socket " << i << " was never reported";
    }

    EXPECT_EQ( static_cast<uint32_t>(seen.size()), PAIR_COUNT );

    mux.reset();
    for ( uint32_t i = 0u; i < PAIR_COUNT; ++ i )
        close_pair( pairs[i] );
}

/**
 * \brief   The same burst with a wakeup() in the same batch. wait() takes the
 *          readiness of every socket out of the kernel before it sees the wakeup,
 *          so serving the wakeup may not drop what was taken with it.
 *
 *          Where the wakeup lands in the batch is the system's choice. Ahead of the
 *          sockets it costs the whole batch, behind them it costs the remainder, and
 *          the sockets are reported either way only while the batch is kept.
 **/
TEST( SocketMultiplexerTest, wakeup_does_not_discard_ready_sockets )
{
    SocketMultiplexer mux;
    Pair pairs[PAIR_COUNT];

    for ( uint32_t i = 0u; i < PAIR_COUNT; ++ i )
    {
        ASSERT_TRUE( open_pair( pairs[i] ) );
        ASSERT_TRUE( mux.register_socket( static_cast<SOCKETHANDLE>(pairs[i].sock), true ) );
    }

    // A new connection in the pool receive thread raises the wakeup exactly like this,
    // next to sockets that are already readable.
    mux.wakeup();

    for ( uint32_t i = 0u; i < PAIR_COUNT; ++ i )
        ASSERT_TRUE( feed( pairs[i] ) );

    const SOCKETHANDLE first{ mux.wait( WAIT_MS ) };
    EXPECT_NE( first, areg::FailedSocketHandle );

    for ( uint32_t i = 0u; i < PAIR_COUNT; ++ i )
        drain( pairs[i] );

    std::set<SOCKETHANDLE> seen;
    if ( is_handle( first ) )
        seen.insert( first );

    collect( mux, seen );

    for ( uint32_t i = 0u; i < PAIR_COUNT; ++ i )
    {
        EXPECT_EQ( seen.count( static_cast<SOCKETHANDLE>(pairs[i].sock) ), 1u )
            << "socket " << i << " was dropped with the wakeup";
    }

    EXPECT_EQ( static_cast<uint32_t>(seen.size()), PAIR_COUNT );

    mux.reset();
    for ( uint32_t i = 0u; i < PAIR_COUNT; ++ i )
        close_pair( pairs[i] );
}

/**
 * \brief   A disconnect in the middle of a batch. Unregistering one socket takes that
 *          socket out of the batch and leaves the readiness of the others in place.
 **/
TEST( SocketMultiplexerTest, unregister_keeps_the_other_sockets )
{
    SocketMultiplexer mux;
    Pair pairs[PAIR_COUNT];

    for ( uint32_t i = 0u; i < PAIR_COUNT; ++ i )
    {
        ASSERT_TRUE( open_pair( pairs[i] ) );
        ASSERT_TRUE( mux.register_socket( static_cast<SOCKETHANDLE>(pairs[i].sock), true ) );
        ASSERT_TRUE( feed( pairs[i] ) );
    }

    const SOCKETHANDLE first{ mux.wait( WAIT_MS ) };
    EXPECT_NE( first, areg::FailedSocketHandle );

    // The first pair leaves, exactly as a closing connection does.
    EXPECT_TRUE( mux.unregister_socket( static_cast<SOCKETHANDLE>(pairs[0].sock) ) );

    for ( uint32_t i = 1u; i < PAIR_COUNT; ++ i )
        drain( pairs[i] );

    std::set<SOCKETHANDLE> seen;
    if ( is_handle( first ) )
        seen.insert( first );

    collect( mux, seen );

    for ( uint32_t i = 1u; i < PAIR_COUNT; ++ i )
    {
        EXPECT_EQ( seen.count( static_cast<SOCKETHANDLE>(pairs[i].sock) ), 1u )
            << "socket " << i << " was dropped with the unregistered one";
    }

    mux.reset();
    for ( uint32_t i = 0u; i < PAIR_COUNT; ++ i )
        close_pair( pairs[i] );
}

#if defined(_POSIX)

/**
 * \brief   The read-ahead cache against the multiplexer. One cached receive moves the
 *          whole kernel buffer into user space, so a peer that goes silent without
 *          closing leaves the multiplexer with nothing to report while the cache is
 *          still full. A receive loop that waits for readiness never comes back for it.
 **/
TEST( SocketMultiplexerTest, cached_data_is_invisible_to_the_multiplexer )
{
    constexpr uint32_t  BURST_SIZE  { 4096u };
    constexpr uint32_t  CHUNK       { 64u };

    SocketMultiplexer mux;
    Pair pair;

    ASSERT_TRUE( open_pair( pair ) );
    ASSERT_TRUE( mux.register_socket( static_cast<SOCKETHANDLE>(pair.sock), true ) );

    // The peer bursts as much as it can without blocking, then stays silent with the
    // connection open. The peer is non-blocking, so the burst ends when its buffer is full.
    const int peerFlags{ ::fcntl( pair.peer, F_GETFL, 0 ) };
    ASSERT_NE( peerFlags, -1 );
    ASSERT_NE( ::fcntl( pair.peer, F_SETFL, peerFlags | O_NONBLOCK ), -1 );

    char block[CHUNK];
    ::memset( block, 'x', sizeof( block ) );
    uint32_t written{ 0u };
    for ( uint32_t i = 0u; i < BURST_SIZE; ++ i )
    {
        if ( ::send( pair.peer, block, sizeof( block ), 0 ) != static_cast<ssize_t>(sizeof( block )) )
            break;

        written += CHUNK;
    }

    ASSERT_GT( written, CHUNK );

    EXPECT_NE( mux.wait( WAIT_MS ), areg::FailedSocketHandle );

    // One small cached receive. Phase 3 of the cached read asks the kernel for the whole
    // cache capacity, so it takes far more than the caller asked for.
    areg::set_receive_mode( areg::ReceiveMode::MultiCache );
    char one[CHUNK];
    const int32_t got{ areg::receive_data( static_cast<SOCKETHANDLE>(pair.sock), reinterpret_cast<uint8_t *>(one), sizeof( one ) ) };
    EXPECT_EQ( got, static_cast<int32_t>(sizeof( one )) );

    // What the kernel still holds for this socket. The multiplexer can see this and
    // nothing else.
    int pending{ -1 };
    ASSERT_EQ( ::ioctl( pair.sock, FIONREAD, &pending ), 0 );

    const uint32_t consumed{ CHUNK };

    // The premise, stated so that it fails loudly if a platform behaves otherwise.
    ASSERT_GT( written, consumed ) << "the burst was too small to outlive one read";
    ASSERT_EQ( pending, 0 ) << "the cached read left " << pending << " bytes in the kernel";

    // The caller has taken one chunk, the kernel has nothing left, and the rest of the
    // burst is in user space. Nothing has been sent since, so the multiplexer is the only
    // way back to it -- and it cannot see a user-space buffer.
    std::set<SOCKETHANDLE> seen;
    collect( mux, seen );

    EXPECT_EQ( seen.count( static_cast<SOCKETHANDLE>(pair.sock) ), 0u )
        << "the multiplexer reported a socket whose unread data is only in the cache";

    mux.reset();
    close_pair( pair );
}

/**
 * \brief   A reset forgets every socket of the previous cycle. The socket is closed while a
 *          duplicate keeps it open, as a child process does, and its number goes to a new socket.
 **/
TEST( SocketMultiplexerTest, reset_forgets_socket_held_open_elsewhere )
{
    SocketMultiplexer mux;
    Pair stale;
    ASSERT_TRUE( open_pair( stale ) );
    const int number{ stale.sock };
    const int held{ ::dup( stale.sock ) };
    ASSERT_NE( held, -1 );
    ASSERT_TRUE( mux.register_socket( static_cast<SOCKETHANDLE>(number), true ) );

    mux.reset();
    ::close( stale.sock );
    stale.sock = -1;

    Pair fresh;
    ASSERT_TRUE( open_pair( fresh ) );
    if ( fresh.sock != number )
    {
        ASSERT_EQ( ::dup2( fresh.sock, number ), number );
        ::close( fresh.sock );
        fresh.sock = number;
    }
    ASSERT_TRUE( mux.register_socket( static_cast<SOCKETHANDLE>(number), true ) );

    // The peer of the old socket leaves; the new socket has nothing to read.
    ::close( stale.peer );
    stale.peer = -1;
    const SOCKETHANDLE ready{ mux.wait( 100 ) };
    EXPECT_FALSE( is_handle( ready ) ) << "an event of the closed socket was reported as socket " << ready;

    ASSERT_TRUE( feed( fresh ) );
    EXPECT_EQ( mux.wait( WAIT_MS ), static_cast<SOCKETHANDLE>(number) );

    mux.reset();
    ::close( held );
    close_pair( fresh );
}

#endif  // defined(_POSIX)

namespace
{
    struct ScopedMuxPair : Pair
    {
        ~ScopedMuxPair()
        {
            close_pair(*this);
        }
    };
}

// The multiplexer rejects invalid handles, duplicate registrations, and unknown removals.
TEST_F(SocketMultiplexerCoverageTest, rejects_invalid_duplicate_and_unknown_registrations)
{
    SocketMultiplexer mux;
    ScopedMuxPair pair;
    ASSERT_TRUE(open_pair(pair));
    EXPECT_FALSE(mux.register_socket(areg::InvalidSocketHandle, true));
    EXPECT_FALSE(mux.register_socket(areg::FailedSocketHandle, false));
    EXPECT_FALSE(mux.unregister_socket(pair.sock));
    EXPECT_FALSE(mux.is_registered(pair.sock));
    ASSERT_TRUE(mux.register_socket(pair.sock, true));
    EXPECT_TRUE(mux.is_registered(pair.sock));
    EXPECT_FALSE(mux.register_socket(pair.sock, true));
    EXPECT_FALSE(mux.has_ready());
    EXPECT_EQ(mux.wait(0), areg::InvalidSocketHandle);
    ASSERT_TRUE(mux.unregister_socket(pair.sock));
    EXPECT_FALSE(mux.is_registered(pair.sock));
    EXPECT_FALSE(mux.unregister_socket(pair.sock));
    ASSERT_TRUE(feed(pair));
    EXPECT_EQ(mux.wait(0), areg::InvalidSocketHandle);
}

// The multiplexer enforces its connection cap and reuses a removed slot.
TEST_F(SocketMultiplexerCoverageTest, connection_cap_is_enforced_and_a_removed_slot_can_be_reused)
{
    SocketMultiplexer mux(0u);
    std::vector<ScopedMuxPair> pairs(areg::MIN_CONNECTIONS + 1u);
    for (uint32_t i = 0u; i < pairs.size(); ++i)
    {
        ASSERT_TRUE(open_pair(pairs[i]));
        if (i < areg::MIN_CONNECTIONS)
        {
            ASSERT_TRUE(mux.register_socket(pairs[i].sock, false));
        }
    }

    EXPECT_FALSE(mux.register_socket(pairs.back().sock, false));
    EXPECT_FALSE(mux.is_registered(pairs.back().sock));
    ASSERT_TRUE(mux.unregister_socket(pairs.front().sock));
    ASSERT_TRUE(mux.register_socket(pairs.back().sock, true));
    ASSERT_TRUE(feed(pairs.back()));
    EXPECT_EQ(mux.wait(30'000), pairs.back().sock);
}

// A soft wake ends an infinite wait without unregistering sockets.
TEST_F(SocketMultiplexerCoverageTest, soft_wakeup_ends_an_infinite_wait_without_removing_sockets)
{
    SocketMultiplexer mux;
    ScopedMuxPair pair;
    ASSERT_TRUE(open_pair(pair));
    ASSERT_TRUE(mux.register_socket(pair.sock, true));
    std::promise<void> entered;
    std::future<void> started{ entered.get_future() };
    std::future<SOCKETHANDLE> waiter{ std::async(std::launch::async, [&]()
        {
            entered.set_value();
            return mux.wait(-1);
        }) };
    started.wait();
    mux.wakeup();
    const bool ready{ waiter.wait_for(std::chrono::seconds(30)) == std::future_status::ready };
    if (!ready)
        mux.reset();

    const SOCKETHANDLE result{ waiter.get() };
    EXPECT_TRUE(ready);
    EXPECT_EQ(result, areg::InvalidSocketHandle);
    EXPECT_TRUE(mux.is_registered(pair.sock));
    ASSERT_TRUE(feed(pair));
    EXPECT_EQ(mux.wait(30'000), pair.sock);
}

// Reset wakes a blocked waiter and permits a fresh registration cycle.
TEST_F(SocketMultiplexerCoverageTest, reset_ends_an_infinite_wait_and_starts_a_clean_registration_cycle)
{
    SocketMultiplexer mux;
    ScopedMuxPair pair;
    ASSERT_TRUE(open_pair(pair));
    ASSERT_TRUE(mux.register_socket(pair.sock, true));
    std::promise<void> entered;
    std::future<void> started{ entered.get_future() };
    std::future<SOCKETHANDLE> waiter{ std::async(std::launch::async, [&]()
        {
            entered.set_value();
            return mux.wait(-1);
        }) };
    started.wait();
    mux.reset();
    const bool ready{ waiter.wait_for(std::chrono::seconds(30)) == std::future_status::ready };
    if (!ready)
        mux.wakeup();

    const SOCKETHANDLE result{ waiter.get() };
    EXPECT_TRUE(ready);
    EXPECT_EQ(result, areg::FailedSocketHandle);
    EXPECT_EQ(mux.wait(0), areg::FailedSocketHandle);
    EXPECT_FALSE(mux.is_registered(pair.sock));
    EXPECT_FALSE(mux.has_ready());
    ASSERT_TRUE(mux.register_socket(pair.sock, true));
    EXPECT_EQ(mux.wait(0), areg::InvalidSocketHandle);
    ASSERT_TRUE(feed(pair));
    EXPECT_EQ(mux.wait(30'000), pair.sock);
}

// Closing a peer wakes the waiter with the matching registered socket.
TEST_F(SocketMultiplexerCoverageTest, peer_close_wakes_the_waiter_with_the_registered_socket)
{
    SocketMultiplexer mux;
    ScopedMuxPair pair;
    ASSERT_TRUE(open_pair(pair));
    ASSERT_TRUE(mux.register_socket(pair.sock, true));
    std::promise<void> entered;
    std::future<void> started{ entered.get_future() };
    std::future<SOCKETHANDLE> waiter{ std::async(std::launch::async, [&]()
        {
            entered.set_value();
            return mux.wait(-1);
        }) };
    started.wait();
    const Native peer{ pair.peer };
    pair.peer = NO_SOCKET;
    close_native(peer);
    const bool ready{ waiter.wait_for(std::chrono::seconds(30)) == std::future_status::ready };
    if (!ready)
        mux.reset();

    const SOCKETHANDLE result{ waiter.get() };
    EXPECT_TRUE(ready);
    EXPECT_EQ(result, pair.sock);
    char byte{};
    EXPECT_EQ(::recv(pair.sock, &byte, static_cast<int>(sizeof(byte)), 0), 0);
    EXPECT_TRUE(mux.unregister_socket(pair.sock));
}

// Stateless waits distinguish timeout, socket readiness, and an invalid listener.
TEST_F(SocketMultiplexerCoverageTest, stateless_wait_reports_timeout_readiness_and_invalid_server)
{
    SocketMultiplexer mux;
    ScopedMuxPair server;
    ScopedMuxPair client;
    ASSERT_TRUE(open_pair(server));
    ASSERT_TRUE(open_pair(client));
    EXPECT_EQ(mux.wait(areg::InvalidSocketHandle, nullptr, 0, 0), areg::FailedSocketHandle);
    EXPECT_EQ(mux.wait(server.sock, nullptr, 0, 0), areg::InvalidSocketHandle);
    std::vector<SOCKETHANDLE> clients(areg::DEFAULT_CONNECTIONS, areg::InvalidSocketHandle);
    clients.back() = client.sock;
    EXPECT_EQ(mux.wait(server.sock, clients.data(), static_cast<int32_t>(clients.size()), 0), areg::InvalidSocketHandle);
    ASSERT_TRUE(feed(client));
    EXPECT_EQ(mux.wait(server.sock, clients.data(), static_cast<int32_t>(clients.size()), 30'000), client.sock);
    drain(client);
    ASSERT_TRUE(feed(server));
    EXPECT_EQ(mux.wait(server.sock, nullptr, 0, 30'000), server.sock);
}

#endif  // defined(_POSIX) || defined(_WIN32)
