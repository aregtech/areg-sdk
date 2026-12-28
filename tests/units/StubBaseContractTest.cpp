/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Copyright (c) 2017-2026 Aregtech (Artak Avetyan).
 * Areg SDK is dual-licensed under Apache 2.0 and commercial licenses.
 ************************************************************************/
#include "units/GUnitTest.hpp"
#include "units/EventTestSupport.hpp"
#include "units/TestMessageTable.hpp"
#include "areg/base/SharedBuffer.hpp"
#include "areg/component/Component.hpp"
#include "areg/component/ComponentThread.hpp"
#include "areg/component/RequestEvents.hpp"
#include "areg/component/ResponseEvents.hpp"
#include "areg/component/StubBase.hpp"
#include "areg/logging/CallLog.hpp"

#include <limits>
#include <string>
#include <utility>
#include <vector>

namespace
{
    using namespace areg;

    constexpr uint32_t REQUESTS[]{ areg::crc32_calculate("request_first"), areg::crc32_calculate("request_second") };
    constexpr uint32_t RESPONSES[]{ areg::crc32_calculate("response_first"), areg::crc32_calculate("response_second") };
    constexpr uint32_t ATTRIBUTES[]{ areg::crc32_calculate("attribute_First"), areg::crc32_calculate("attribute_Second") };
    constexpr uint16_t RESPONSE_MAP[]{ 0u, 1u };
    constexpr uint32_t PARAM_COUNTS[]{ 1, 0 };
    constexpr uint32_t BROADCAST{ areg::crc32_calculate("broadcast_third") };
    constexpr uint32_t BROADCASTS[]{ BROADCAST };

    const areg_test::TestMessageTable CONTRACT_REQUESTS{ REQUESTS, 2u };
    const areg_test::TestMessageTable CONTRACT_RESPONSES{ RESPONSES, 2u };
    const areg_test::TestMessageTable CONTRACT_BROADCASTS{ BROADCASTS, 1u };
    const areg_test::TestMessageTable CONTRACT_ATTRIBUTES{ ATTRIBUTES, 2u };

    const InterfaceData INTERFACE
    {
        areg_test::make_interface( "StubContractService", Version(1, 2, 3), ServiceType::Local
                                 , CONTRACT_REQUESTS.table(), CONTRACT_RESPONSES.table(), MessageTable{ }, CONTRACT_ATTRIBUTES.table()
                                 , RESPONSE_MAP, PARAM_COUNTS )
    };

    constexpr uint32_t BROADCAST_PARAM_COUNTS[]{ 1, 0, 0 };
    const InterfaceData BROADCAST_INTERFACE
    {
        areg_test::make_interface( "StubContractBroadcastService", Version(1, 0, 0), ServiceType::Local
                                 , CONTRACT_REQUESTS.table(), CONTRACT_RESPONSES.table(), CONTRACT_BROADCASTS.table(), CONTRACT_ATTRIBUTES.table()
                                 , RESPONSE_MAP, BROADCAST_PARAM_COUNTS )
    };

    ProxyAddress consumer_address(const ServiceAddress& service, const char* threadName)
    {
        const ThreadAddress thread{ String(threadName) };
        const UniqueNumber threadNumber = static_cast<uint32_t>(thread);
        ProxyAddress result(static_cast<const ServiceItem&>(service), static_cast<uint32_t>(service)
                            , threadNumber, threadNumber);
        result.set_channel(Channel(threadNumber, 0, COOKIE_LOCAL));
        return result;
    }

    class ContractStub final : public StubBase
    {
    public:
        explicit ContractStub(Component& component, const InterfaceData& data = INTERFACE)
            : StubBase(component, data)
            , mErrors()
            , mResponseAttempts()
        {
        }

        using StubBase::Listener;
        using StubBase::ListenerSlotList;
        using StubBase::StubListenerList;

        //!< The number of listeners a listener list holds without a heap allocation.
        static constexpr uint32_t LIST_INLINE_COUNT{ StubListenerList::INLINE_COUNT };

        using StubBase::attribute_ids;
        using StubBase::broadcast_ids;
        using StubBase::cancel_current_request;
        using StubBase::cancel_sessions;
        using StubBase::clear_all_listeners;
        using StubBase::impl_version;
        using StubBase::number_of_attributes;
        using StubBase::number_of_broadcasts;
        using StubBase::number_of_requests;
        using StubBase::number_of_responses;
        using StubBase::prepare_request;
        using StubBase::remove_notification_listeners;
        using StubBase::request_ids;
        using StubBase::response_ids;
        using StubBase::send_error_notification;
        using StubBase::send_response_notification;
        using StubBase::send_update_notification;
        using StubBase::mSessionId;

        //!< The kind and the index of an entry of the interface of the stub.
        struct Entry
        {
            CallType    kind;
            uint32_t    index;
        };

        //!< Returns the kind and the index of a message ID of the interface of the stub.
        Entry entry(uint32_t msgId) const noexcept
        {
            constexpr CallType kinds[]{ CallType::Request, CallType::Response, CallType::Broadcast, CallType::Attribute };
            for (const CallType kind : kinds)
            {
                const uint32_t index{ mInterface.find(kind, msgId) };
                if (index != INVALID_MESSAGE_INDEX)
                    return Entry{ kind, index };
            }

            return Entry{ CallType::Undefined, INVALID_MESSAGE_INDEX };
        }

        bool exist(uint32_t msgId, const ProxyAddress& source) const noexcept
        {
            const Entry found{ entry(msgId) };
            return StubBase::exist(found.kind, found.index, source);
        }

        bool add_notification_listener(uint32_t msgId, const ProxyAddress& source)
        {
            const Entry found{ entry(msgId) };
            return StubBase::add_notification_listener(found.kind, found.index, source);
        }

        bool remove_notification_listener(uint32_t msgId, const ProxyAddress& source) noexcept
        {
            const Entry found{ entry(msgId) };
            return StubBase::remove_notification_listener(found.kind, found.index, source);
        }

        bool is_busy(uint32_t msgId) const noexcept
        {
            return StubBase::is_busy(mInterface.find(CallType::Response, msgId));
        }

        //!< Returns the listeners of a response, broadcast or attribute; none for any other ID.
        uint32_t find_listeners(uint32_t msgId, StubListenerList& listeners) const
        {
            const Entry found{ entry(msgId) };
            return (found.kind == CallType::Request ? listeners.size() : StubBase::find_listeners(found.kind, found.index, listeners));
        }

        ServiceResponseEvent prepare_response_event(uint32_t msgId, CallType kind, ResultType result, uint32_t reserve, StubListenerList& listeners)
        {
            return StubBase::prepare_response_event(kind, mInterface.find(kind, msgId), result, reserve, listeners);
        }

        void send_response_event(uint32_t msgId, const SharedBuffer& data)
        {
            StubBase::send_response_event(mInterface.find(CallType::Response, msgId), data);
        }

        void invalidate_attribute(uint32_t msgId)
        {
            StubBase::invalidate_attribute(mInterface.find(CallType::Attribute, msgId));
        }

        //!< Starts the request of the interface that the response answers.
        bool begin_request(const ProxyAddress& proxy, SequenceNumber sequence, uint32_t response = RESPONSES[0])
        {
            Listener listener(response == RESPONSES[1] ? REQUESTS[1] : REQUESTS[0], sequence, proxy);
            return can_execute_request(listener, mInterface.find(CallType::Response, response), sequence);
        }

        ServiceResponseEvent default_response(const ProxyAddress& proxy) const
        {
            return StubBase::create_response(proxy, RESPONSES[0], CallType::Response, ResultType::RequestOK, SharedBuffer{});
        }

        ServiceResponseEvent default_response_event(const ProxyAddress& proxy) const
        {
            return StubBase::create_response_event(proxy, RESPONSES[0], CallType::Response, ResultType::RequestOK, 64);
        }

        //!< Returns the targets of the next response or broadcast; empty when it is dropped.
        StubListenerList respond(uint32_t response = RESPONSES[0])
        {
            StubListenerList targets;
            const Entry found{ entry(response) };
            const ServiceResponseEvent event{ StubBase::prepare_response_event(found.kind, found.index, ResultType::RequestOK, 0, targets) };
            EXPECT_EQ(event.is_valid(), !targets.is_empty());
            return targets;
        }

        //!< Sends the error of a request the way a generated error_request() does.
        void fail_request(ResultType result, uint32_t request = REQUESTS[0], uint32_t response = RESPONSES[0])
        {
            StubListenerList listeners;
            if (find_listeners(response, listeners) > 0)
                send_error_notification(listeners, LocalResponseEvent(listeners[0].proxy(), result, request, CallType::Request, SEQUENCE_NUMBER_NOTIFY, 0));
            else if (result == ResultType::RequestCanceled)
                cancel_sessions(mInterface.find(CallType::Request, request));
        }

        //!< Returns how many times a response with the result was created for the message.
        uint32_t attempts(uint32_t message, ResultType result) const
        {
            uint32_t count = 0;
            for (const auto& attempt : mResponseAttempts)
                count += ((attempt.first == message) && (attempt.second == result)) ? 1u : 0u;
            return count;
        }

        void send_notification(uint32_t) override
        {
        }

        //!< Records the message ID of the entry.
        void error_request(CallType kind, uint32_t index, bool cancel) override
        {
            mErrors.emplace_back(mInterface.message_id(kind, index), cancel);
        }

#if AREG_LOGGING
        //!< A reported step of a call, with the sequence numbers of the calls; zero if there is none.
        struct Step
        {
            CallStep        step;
            uint32_t        response;
            SequenceNumber  call;
            SequenceNumber  blocker;
            SessionID       session;

            bool operator == (const Step& other) const
            {
                return (step == other.step) && (response == other.response) && (call == other.call) && (blocker == other.blocker) && (session == other.session);
            }
        };

        using StubBase::CallStep;

        std::vector<Step> mSteps;
#endif  // AREG_LOGGING
        std::vector<std::pair<uint32_t, bool>> mErrors;
        uint32_t mProcessedRequests{ 0u };
        mutable std::vector<std::pair<uint32_t, ResultType>> mResponseAttempts;

    protected:
        ServiceResponseEvent create_response(const ProxyAddress& proxy, uint32_t message, CallType kind
                                            , ResultType result, const SharedBuffer& data) const override
        {
            mResponseAttempts.emplace_back(message, result);
            return StubBase::create_response(proxy, message, kind, result, data);
        }

        ServiceResponseEvent create_response_event(const ProxyAddress& proxy, uint32_t message, CallType kind
                                                  , ResultType result, uint32_t reserve) const override
        {
            return LocalResponseEvent(proxy, result, message, kind, SEQUENCE_NUMBER_NOTIFY, reserve);
        }

#if AREG_LOGGING
        //!< Records the step.
        void on_call_step(CallStep step, uint32_t respIndex, const Listener* call, const Listener* blocker, SessionID sessionId) noexcept override
        {
            mSteps.push_back(Step{ step, respIndex, call != nullptr ? call->mSequenceNr : 0u, blocker != nullptr ? blocker->mSequenceNr : 0u, sessionId });
        }
#endif  // AREG_LOGGING

        void process_request_event(ServiceRequestEvent&) override
        {
            ++mProcessedRequests;
        }

        void process_attribute_event(ServiceRequestEvent&) override
        {
        }
    };

    //!< A running dispatcher named as the component thread, so that the stubs of the test get a valid address.
    class RunningThread final : public EventTestDispatcher
    {
    public:
        explicit RunningThread(const String & name)
            : EventTestDispatcher(name)
            , mStarted(start_ready())
        {
        }

        const bool  mStarted;
    };

    class StubBaseContractTest : public testing::Test
    {
    protected:
        StubBaseContractTest()
            : mRunning(String("StubContractThread"))
            , mThread(String("StubContractThread"))
            , mComponent(String("StubContractProvider"), mThread)
            , mStub(mComponent)
            , mFirst(consumer_address(mStub.address(), "StubContractConsumerA"))
            , mSecond(consumer_address(mStub.address(), "StubContractConsumerB"))
        {
        }

        void SetUp() override
        {
            ASSERT_TRUE(mRunning.mStarted);
            ASSERT_TRUE(mStub.address().is_valid());
            ASSERT_TRUE(mFirst.is_valid());
            ASSERT_TRUE(mSecond.is_valid());
            ASSERT_TRUE(mStub.address().is_proxy_compatible(mFirst));
            ASSERT_TRUE(mStub.address().is_proxy_compatible(mSecond));
            ASSERT_NE(static_cast<uint32_t>(mFirst), static_cast<uint32_t>(mSecond));
        }

        RunningThread mRunning;
        ComponentThread mThread;
        Component mComponent;
        ContractStub mStub;
        ProxyAddress mFirst;
        ProxyAddress mSecond;
    };
}

TEST_F(StubBaseContractTest, metadata_and_registry_follow_component_ownership)
{
    EXPECT_EQ(&mComponent, &mStub.component());
    EXPECT_EQ(&mThread, &mStub.component_thread());
    EXPECT_EQ(mComponent.role_name(), mStub.service_role());
    EXPECT_EQ(String(INTERFACE.idServiceName), mStub.service_name());
    EXPECT_EQ(Version(1, 2, 3), mStub.impl_version());
    EXPECT_EQ(2u, mStub.number_of_requests());
    EXPECT_EQ(2u, mStub.number_of_responses());
    EXPECT_EQ(2u, mStub.number_of_attributes());
    EXPECT_EQ(REQUESTS, mStub.request_ids());
    EXPECT_EQ(RESPONSES, mStub.response_ids());
    EXPECT_EQ(ATTRIBUTES, mStub.attribute_ids());
    EXPECT_EQ(&mStub, StubBase::find_stub(mStub.address()));
    EXPECT_EQ(&mStub, StubBase::find_stub(static_cast<UniqueNumber>(mStub.address())));
    EXPECT_EQ(mStub.address(), StubBase::registered_address(mStub.address()));
    EXPECT_EQ(&mStub, mComponent.find_provider(String(INTERFACE.idServiceName)));
    EXPECT_EQ(nullptr, mComponent.find_provider(String("UnknownContractService")));
    EXPECT_EQ(&mComponent, Component::find_by_name(mComponent.role_name()));
    EXPECT_EQ(&mComponent, Component::find_by_address(mComponent.address()));
    EXPECT_TRUE(Component::exist(mComponent.role_name()));
    EXPECT_EQ(nullptr, mComponent.find_event_consumer(0x12345678));
    EXPECT_EQ(1u, mComponent.extract_service_addresses().size());
}

//!< A response that lost its block while it was written is dropped, for every listener.
TEST_F(StubBaseContractTest, invalid_response_is_dropped)
{
    ContractStub::StubListenerList listeners;
    listeners.add(ContractStub::Listener(REQUESTS[0], 1u, mFirst));
    listeners.add(ContractStub::Listener(REQUESTS[0], 2u, mSecond));

    ServiceResponseEvent invalid{ MessageEnvelope{} };
    mStub.send_response_notification(listeners, invalid);
    mStub.send_update_notification(listeners, invalid);
    EXPECT_FALSE(invalid.is_valid());
}

TEST_F(StubBaseContractTest, deleting_stub_removes_only_its_registry_entry)
{
    StubAddress removed;
    {
        Component other(String("StubContractOtherProvider"), mThread);
        ContractStub stub(other);
        removed = stub.address();
        ASSERT_TRUE(removed.is_valid());
        ASSERT_NE(static_cast<uint32_t>(mStub.address()), static_cast<uint32_t>(removed));
        ASSERT_EQ(&stub, StubBase::find_stub(removed));
    }

    EXPECT_EQ(nullptr, StubBase::find_stub(removed));
    EXPECT_EQ(removed, StubBase::registered_address(removed));
    EXPECT_EQ(&mStub, StubBase::find_stub(mStub.address()));
}

TEST_F(StubBaseContractTest, notification_registration_is_unique_per_message_and_proxy)
{
    EXPECT_FALSE(mStub.exist(ATTRIBUTES[0], mFirst));
    EXPECT_FALSE(mStub.add_notification_listener(ATTRIBUTES[0], ProxyAddress{}));
    EXPECT_FALSE(mStub.exist(ATTRIBUTES[0], ProxyAddress{}));
    EXPECT_TRUE(mStub.add_notification_listener(ATTRIBUTES[0], mFirst));
    EXPECT_FALSE(mStub.add_notification_listener(ATTRIBUTES[0], mFirst));
    EXPECT_TRUE(mStub.add_notification_listener(ATTRIBUTES[0], mSecond));
    EXPECT_TRUE(mStub.add_notification_listener(ATTRIBUTES[1], mFirst));
    EXPECT_TRUE(mStub.exist(ATTRIBUTES[0], mFirst));
    EXPECT_FALSE(mStub.is_busy(ATTRIBUTES[0]));
    ContractStub::StubListenerList listeners;
    ASSERT_EQ(2u, mStub.find_listeners(ATTRIBUTES[0], listeners));
    EXPECT_TRUE(listeners[0].proxy_matches(mFirst));
    EXPECT_TRUE(listeners[1].proxy_matches(mSecond));
    EXPECT_EQ(mFirst, listeners[0].proxy());
}

TEST_F(StubBaseContractTest, unsubscribe_compacts_without_removing_other_subscribers)
{
    ASSERT_TRUE(mStub.add_notification_listener(ATTRIBUTES[0], mFirst));
    ASSERT_TRUE(mStub.add_notification_listener(ATTRIBUTES[0], mSecond));
    mStub.remove_notification_listener(ATTRIBUTES[0], mFirst);
    mStub.remove_notification_listener(ATTRIBUTES[0], mFirst);
    mStub.remove_notification_listener(ATTRIBUTES[1], mFirst);
    EXPECT_FALSE(mStub.exist(ATTRIBUTES[0], mFirst));
    EXPECT_TRUE(mStub.exist(ATTRIBUTES[0], mSecond));
    ContractStub::StubListenerList remaining;
    ASSERT_EQ(1u, mStub.find_listeners(ATTRIBUTES[0], remaining));
    EXPECT_TRUE(remaining[0].proxy_matches(mSecond));
    mStub.remove_notification_listener(ATTRIBUTES[0], mSecond);
    EXPECT_TRUE(mStub.add_notification_listener(ATTRIBUTES[0], mFirst));
    EXPECT_TRUE(mStub.exist(ATTRIBUTES[0], mFirst));
}

//!< Every subscriber is a target, also when there are more than the listener list holds inline.
TEST_F(StubBaseContractTest, every_subscriber_is_found_past_the_inline_storage)
{
    constexpr uint32_t inlineCount{ ContractStub::LIST_INLINE_COUNT };
    for (const uint32_t count : { inlineCount, inlineCount + 1u, inlineCount * 2u + 1u })
    {
        Component other(String("StubContractFanoutProvider"), mThread);
        ContractStub stub(other);
        std::vector<ProxyAddress> subscribers;
        for (uint32_t i = 0u; i < count; ++i)
        {
            const std::string name{ "StubContractFanout" + std::to_string(i) };
            subscribers.push_back(consumer_address(stub.address(), name.c_str()));
            ASSERT_TRUE(stub.add_notification_listener(ATTRIBUTES[0], subscribers.back()));
        }

        ContractStub::StubListenerList listeners;
        ASSERT_EQ(count, stub.find_listeners(ATTRIBUTES[0], listeners));
        for (uint32_t i = 0u; i < count; ++i)
        {
            EXPECT_TRUE(listeners[i].proxy_matches(subscribers[i]));
        }
    }
}

/**
 * \brief   Removing all subscriptions of a consumer equals removing each of them: the
 *          subscriptions of other consumers stay, and the waiting request of the consumer
 *          is still answered to it.
 **/
TEST_F(StubBaseContractTest, removing_all_notifications_of_a_proxy_keeps_its_request_answered)
{
    ASSERT_TRUE(mStub.add_notification_listener(ATTRIBUTES[0], mFirst));
    ASSERT_TRUE(mStub.add_notification_listener(ATTRIBUTES[0], mSecond));
    ASSERT_TRUE(mStub.add_notification_listener(ATTRIBUTES[1], mFirst));
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mFirst));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    mStub.remove_notification_listeners(mFirst);
    EXPECT_FALSE(mStub.exist(ATTRIBUTES[0], mFirst));
    EXPECT_FALSE(mStub.exist(ATTRIBUTES[1], mFirst));
    EXPECT_FALSE(mStub.exist(RESPONSES[0], mFirst));
    EXPECT_TRUE(mStub.exist(ATTRIBUTES[0], mSecond));
    EXPECT_TRUE(mStub.is_busy(RESPONSES[0]));

    mStub.remove_notification_listeners(mFirst);
    EXPECT_TRUE(mStub.exist(ATTRIBUTES[0], mSecond));
    EXPECT_TRUE(mStub.is_busy(RESPONSES[0]));

    const ContractStub::StubListenerList targets{ mStub.respond(RESPONSES[0]) };
    ASSERT_EQ(1u, targets.size());
    EXPECT_TRUE(targets[0].proxy_matches(mFirst));
    EXPECT_EQ(41u, targets[0].mSequenceNr);
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
}

TEST_F(StubBaseContractTest, disconnect_clears_only_the_matching_service_consumer)
{
    ASSERT_TRUE(mStub.add_notification_listener(ATTRIBUTES[0], mFirst));
    ASSERT_TRUE(mStub.add_notification_listener(ATTRIBUTES[0], mSecond));
    const ServiceAddress other(String(INTERFACE.idServiceName), INTERFACE.idVersion, INTERFACE.idServiceType, String("OtherStubContractRole"));
    ProxyAddress wrong = consumer_address(other, "StubContractOtherConsumer");
    ASSERT_TRUE(wrong.is_valid());
    EXPECT_FALSE(mStub.consumer_connected(wrong, ServiceConnectionState::Disconnected));
    EXPECT_TRUE(mStub.exist(ATTRIBUTES[0], mFirst));
    EXPECT_TRUE(mStub.consumer_connected(mFirst, ServiceConnectionState::Connected));
    EXPECT_TRUE(mStub.exist(ATTRIBUTES[0], mFirst));
    EXPECT_TRUE(mStub.consumer_connected(mFirst, ServiceConnectionState::Disconnected));
    EXPECT_FALSE(mStub.exist(ATTRIBUTES[0], mFirst));
    EXPECT_TRUE(mStub.exist(ATTRIBUTES[0], mSecond));
}

/**
 * \brief   A consumer whose connection is lost loses its subscriptions exactly like one that disconnected,
 *          and the other consumer keeps its own.
 **/
TEST_F(StubBaseContractTest, lost_consumer_clears_only_its_own_subscriptions)
{
    ASSERT_TRUE(mStub.add_notification_listener(ATTRIBUTES[0], mFirst));
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mFirst));
    ASSERT_TRUE(mStub.add_notification_listener(ATTRIBUTES[0], mSecond));
    EXPECT_TRUE(mStub.consumer_connected(mFirst, ServiceConnectionState::ConnectionLost));
    EXPECT_FALSE(mStub.exist(ATTRIBUTES[0], mFirst));
    EXPECT_FALSE(mStub.exist(RESPONSES[0], mFirst));
    EXPECT_TRUE(mStub.exist(ATTRIBUTES[0], mSecond));
}

TEST_F(StubBaseContractTest, busy_request_is_refused_without_replacing_the_pending_caller)
{
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    EXPECT_TRUE(mStub.is_busy(RESPONSES[0]));
    EXPECT_FALSE(mStub.begin_request(mSecond, 42));
    ASSERT_EQ(1u, mStub.mResponseAttempts.size());
    EXPECT_EQ(REQUESTS[0], mStub.mResponseAttempts[0].first);
    EXPECT_EQ(ResultType::RequestBusy, mStub.mResponseAttempts[0].second);
    ContractStub::StubListenerList listeners;
    ASSERT_EQ(1u, mStub.find_listeners(RESPONSES[0], listeners));
    EXPECT_TRUE(listeners[0].proxy_matches(mFirst));
    EXPECT_EQ(41u, listeners[0].mSequenceNr);
}

// Reproduces the defect: a request with sequence SEQUENCE_NUMBER_NOTIFY or SEQUENCE_NUMBER_ANY was
// stored as a subscription or a wildcard, and the stub did not become busy.
TEST_F(StubBaseContractTest, request_with_notify_or_any_sequence_is_dropped)
{
    EXPECT_FALSE(mStub.begin_request(mFirst, SEQUENCE_NUMBER_NOTIFY));
    EXPECT_FALSE(mStub.begin_request(mSecond, SEQUENCE_NUMBER_ANY));
    EXPECT_TRUE(mStub.mResponseAttempts.empty());
    ContractStub::StubListenerList listeners;
    EXPECT_EQ(0u, mStub.find_listeners(RESPONSES[0], listeners));
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));

    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    EXPECT_TRUE(mStub.is_busy(RESPONSES[0]));
}

TEST_F(StubBaseContractTest, unblock_sessions_are_unique_consumed_once_and_restorable_out_of_order)
{
    EXPECT_EQ(std::numeric_limits<SessionID>::max(), mStub.unblock_current_request());
    EXPECT_FALSE(mStub.prepare_response(999));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID first = mStub.unblock_current_request();
    EXPECT_NE(std::numeric_limits<SessionID>::max(), first);
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
    ASSERT_TRUE(mStub.begin_request(mSecond, 42));
    const SessionID second = mStub.unblock_current_request();
    EXPECT_NE(first, second);
    ASSERT_TRUE(mStub.prepare_response(second));
    EXPECT_FALSE(mStub.prepare_response(second));
    ContractStub::StubListenerList listeners;
    auto response = mStub.prepare_response_event(RESPONSES[0], CallType::Response, ResultType::RequestOK, 64, listeners);
    ASSERT_TRUE(response.is_valid());
    ASSERT_EQ(1u, listeners.size());
    EXPECT_TRUE(listeners[0].proxy_matches(mSecond));
    EXPECT_EQ(42u, listeners[0].mSequenceNr);
    EXPECT_EQ(RESPONSES[0], response.response_id());
    EXPECT_EQ(static_cast<uint32_t>(mSecond), response.target_proxy());
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
    ASSERT_TRUE(mStub.prepare_response(first));
    listeners.clear();
    const auto firstResponse = mStub.prepare_response_event(RESPONSES[0], CallType::Response, ResultType::RequestOK, 0, listeners);
    ASSERT_TRUE(firstResponse.is_valid());
    ASSERT_EQ(1u, listeners.size());
    EXPECT_TRUE(listeners[0].proxy_matches(mFirst));
    EXPECT_EQ(41u, listeners[0].mSequenceNr);
    EXPECT_FALSE(mStub.prepare_response(first));
}

//!< A session is valid from unblock_current_request() until it is prepared or cancelled; a cleared consumer keeps it.
TEST_F(StubBaseContractTest, session_is_valid_until_prepared_or_cancelled)
{
    EXPECT_EQ(StubBase::INVALID_SESSION_ID, mStub.unblock_current_request());
    EXPECT_FALSE(mStub.is_valid_session(StubBase::INVALID_SESSION_ID));
    EXPECT_FALSE(mStub.is_valid_session(999));

    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID prepared = mStub.unblock_current_request();
    ASSERT_NE(StubBase::INVALID_SESSION_ID, prepared);
    EXPECT_TRUE(mStub.is_valid_session(prepared));
    mStub.clear_all_listeners(mFirst);
    EXPECT_TRUE(mStub.is_valid_session(prepared));
    ASSERT_TRUE(mStub.prepare_response(prepared));
    EXPECT_FALSE(mStub.is_valid_session(prepared));

    ContractStub::StubListenerList listeners;
    static_cast<void>(mStub.prepare_response_event(RESPONSES[0], CallType::Response, ResultType::RequestOK, 0, listeners));
    ASSERT_TRUE(mStub.begin_request(mSecond, 42));
    const SessionID cancelled = mStub.unblock_current_request();
    EXPECT_TRUE(mStub.is_valid_session(cancelled));
    mStub.cancel_all_requests();
    EXPECT_FALSE(mStub.is_valid_session(cancelled));
}

/**
 * \brief   The response of an unblocked request whose consumer was cleared reaches only the
 *          subscribers of the response, not the consumer that asked.
 **/
TEST_F(StubBaseContractTest, unblocked_request_of_a_cleared_consumer_answers_only_the_subscribers)
{
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID session = mStub.unblock_current_request();
    ASSERT_NE(std::numeric_limits<SessionID>::max(), session);

    mStub.clear_all_listeners(mFirst);
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mSecond));

    ASSERT_TRUE(mStub.prepare_response(session));
    ContractStub::StubListenerList listeners;
    const auto response = mStub.prepare_response_event(RESPONSES[0], CallType::Response, ResultType::RequestOK, 0, listeners);
    ASSERT_TRUE(response.is_valid());
    ASSERT_EQ(1u, listeners.size());
    EXPECT_TRUE(listeners[0].proxy_matches(mSecond));
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mSecond));
}

TEST_F(StubBaseContractTest, unblocking_one_request_preserves_subscriptions_and_other_responses)
{
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID session = mStub.unblock_current_request();
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mSecond));
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
    EXPECT_EQ(std::numeric_limits<SessionID>::max(), mStub.unblock_current_request());
    ASSERT_TRUE(mStub.begin_request(mSecond, 42, RESPONSES[1]));
    EXPECT_TRUE(mStub.prepare_response(session));
    EXPECT_TRUE(mStub.is_busy(RESPONSES[0]));
    EXPECT_TRUE(mStub.is_busy(RESPONSES[1]));
}

TEST_F(StubBaseContractTest, preparing_response_strips_one_shot_listeners_but_keeps_subscriptions)
{
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mFirst));
    ContractStub::StubListenerList listeners;
    EXPECT_FALSE(mStub.prepare_response_event(RESPONSES[0], CallType::Response, ResultType::RequestOK, 0, listeners).is_valid());
    EXPECT_TRUE(listeners.is_empty());
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mFirst));
    listeners.clear();
    EXPECT_FALSE(mStub.prepare_response_event(RESPONSES[1], CallType::Response, ResultType::RequestOK, 0, listeners).is_valid());
    EXPECT_TRUE(listeners.is_empty());
    ASSERT_TRUE(mStub.begin_request(mSecond, 71, RESPONSES[1]));
    EXPECT_TRUE(mStub.prepare_response_event(RESPONSES[1], CallType::Response, ResultType::RequestOK, 0, listeners).is_valid());
    EXPECT_EQ(1u, listeners.size());
    EXPECT_FALSE(mStub.is_busy(RESPONSES[1]));
    listeners.clear();
    EXPECT_FALSE(mStub.prepare_response_event(RESPONSES[1], CallType::Response, ResultType::RequestOK, 0, listeners).is_valid());
}

TEST_F(StubBaseContractTest, response_event_reaches_only_a_waiting_caller_and_frees_the_request)
{
    mStub.send_response_event(RESPONSES[1], SharedBuffer{});
    EXPECT_EQ(0u, mStub.attempts(RESPONSES[1], ResultType::RequestOK));
    ASSERT_TRUE(mStub.begin_request(mSecond, 71, RESPONSES[1]));
    EXPECT_TRUE(mStub.is_busy(RESPONSES[1]));
    mStub.send_response_event(RESPONSES[1], SharedBuffer{});
    EXPECT_EQ(1u, mStub.attempts(RESPONSES[1], ResultType::RequestOK));
    EXPECT_FALSE(mStub.is_busy(RESPONSES[1]));
}

TEST_F(StubBaseContractTest, request_to_a_stub_not_started_is_answered_undelivered_and_not_processed)
{
    LocalRequestEvent request(mFirst, mStub.address(), REQUESTS[0]);
    request.set_sequence_number(81);
    static_cast<EventConsumer&>(mStub).start_event_processing(request);
    EXPECT_EQ(0u, mStub.mProcessedRequests);
    EXPECT_EQ(1u, mStub.attempts(REQUESTS[0], ResultType::MessageUndelivered));
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
}

TEST_F(StubBaseContractTest, error_all_visits_attributes_responses_then_requests_exactly_once)
{
    mStub.error_all_requests();
    const std::vector<std::pair<uint32_t, bool>> expected
    {
          { ATTRIBUTES[0], false }, { ATTRIBUTES[1], false }
        , { RESPONSES[0], false }, { RESPONSES[1], false }
        , { REQUESTS[0], false }, { REQUESTS[1], false }
    };
    EXPECT_EQ(expected, mStub.mErrors);
}

TEST_F(StubBaseContractTest, cancel_all_visits_only_requests_and_marks_cancellation)
{
    mStub.cancel_all_requests();
    const std::vector<std::pair<uint32_t, bool>> expected{ { REQUESTS[0], true }, { REQUESTS[1], true } };
    EXPECT_EQ(expected, mStub.mErrors);
}

TEST_F(StubBaseContractTest, invalidate_attribute_ignores_request_response_and_invalid_ids)
{
    mStub.invalidate_attribute(REQUESTS[0]);
    mStub.invalidate_attribute(RESPONSES[0]);
    mStub.invalidate_attribute(0);
    EXPECT_TRUE(mStub.mErrors.empty());
    mStub.invalidate_attribute(ATTRIBUTES[0]);
    ASSERT_EQ(1u, mStub.mErrors.size());
    EXPECT_EQ(ATTRIBUTES[0], mStub.mErrors[0].first);
    EXPECT_FALSE(mStub.mErrors[0].second);
}

TEST_F(StubBaseContractTest, base_response_factories_explicitly_return_invalid_events)
{
    EXPECT_FALSE(mStub.default_response(mFirst).is_valid());
    EXPECT_FALSE(mStub.default_response_event(mFirst).is_valid());
}

TEST_F(StubBaseContractTest, listener_equal_sequences_self_and_explicit_wildcard)
{
    ContractStub::Listener first(RESPONSES[0], 41, mFirst);
    const ContractStub::Listener same(RESPONSES[0], 41, mFirst);
    const ContractStub::Listener other(RESPONSES[0], 42, mFirst);
    const ContractStub::Listener any(RESPONSES[0], SEQUENCE_NUMBER_ANY);
    EXPECT_TRUE(first == first);
    EXPECT_TRUE(first == same);
    EXPECT_FALSE(first == other);
    EXPECT_TRUE(first == any);
}

TEST_F(StubBaseContractTest, notification_sequence_is_not_a_pending_request)
{
    const ContractStub::Listener notification(RESPONSES[0], SEQUENCE_NUMBER_NOTIFY, mFirst);
    const ContractStub::Listener pending(RESPONSES[0], 17, mFirst);
    EXPECT_FALSE(notification == pending);
    EXPECT_FALSE(pending == notification);
}

TEST_F(StubBaseContractTest, response_answers_the_caller_and_keeps_an_earlier_subscription)
{
    const ProxyAddress third{ consumer_address(mStub.address(), "StubContractConsumerC") };
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    EXPECT_FALSE(mStub.begin_request(third, 7));
    EXPECT_EQ(1u, mStub.attempts(REQUESTS[0], ResultType::RequestBusy));
    const auto targets = mStub.respond();
    ASSERT_EQ(2u, targets.size());
    EXPECT_TRUE(targets[0].proxy_matches(mFirst));
    EXPECT_EQ(41u, targets[0].mSequenceNr);
    EXPECT_TRUE(targets[1].proxy_matches(mSecond));
    EXPECT_EQ(SEQUENCE_NUMBER_NOTIFY, targets[1].mSequenceNr);
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mSecond));
    EXPECT_TRUE(mStub.begin_request(mFirst, 42));
}

TEST_F(StubBaseContractTest, response_answers_the_caller_and_keeps_a_later_subscription)
{
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    const auto targets = mStub.respond();
    ASSERT_EQ(2u, targets.size());
    EXPECT_TRUE(targets[0].proxy_matches(mFirst));
    EXPECT_EQ(41u, targets[0].mSequenceNr);
    EXPECT_TRUE(targets[1].proxy_matches(mSecond));
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mSecond));
}

TEST_F(StubBaseContractTest, prepared_session_is_answered_before_a_waiting_request)
{
    const ProxyAddress third{ consumer_address(mStub.address(), "StubContractConsumerC") };
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID session = mStub.unblock_current_request();
    ASSERT_NE(std::numeric_limits<SessionID>::max(), session);
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    ASSERT_TRUE(mStub.begin_request(third, 7));
    ASSERT_TRUE(mStub.prepare_response(session));
    auto targets = mStub.respond();
    ASSERT_EQ(2u, targets.size());
    EXPECT_TRUE(targets[0].proxy_matches(mFirst));
    EXPECT_EQ(41u, targets[0].mSequenceNr);
    EXPECT_TRUE(targets[1].proxy_matches(mSecond));
    EXPECT_TRUE(mStub.is_busy(RESPONSES[0]));
    targets = mStub.respond();
    ASSERT_EQ(2u, targets.size());
    EXPECT_TRUE(targets[0].proxy_matches(third));
    EXPECT_EQ(7u, targets[0].mSequenceNr);
    EXPECT_TRUE(targets[1].proxy_matches(mSecond));
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mSecond));
}

TEST_F(StubBaseContractTest, subscribed_caller_receives_one_response_with_its_sequence)
{
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mFirst));
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const auto targets = mStub.respond();
    ASSERT_EQ(2u, targets.size());
    EXPECT_TRUE(targets[0].proxy_matches(mFirst));
    EXPECT_EQ(41u, targets[0].mSequenceNr);
    EXPECT_TRUE(targets[1].proxy_matches(mSecond));
    EXPECT_EQ(SEQUENCE_NUMBER_NOTIFY, targets[1].mSequenceNr);
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mFirst));
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mSecond));
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
}

TEST_F(StubBaseContractTest, response_without_a_waiting_request_is_dropped_and_answers_once)
{
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mFirst));
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    EXPECT_TRUE(mStub.respond().is_empty());
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    EXPECT_EQ(2u, mStub.respond().size());
    EXPECT_TRUE(mStub.respond().is_empty());
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mFirst));
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mSecond));
}

TEST_F(StubBaseContractTest, broadcast_reaches_every_subscriber_without_a_request)
{
    Component other(String("StubContractBroadcastProvider"), mThread);
    ContractStub stub(other, BROADCAST_INTERFACE);
    const ProxyAddress first{ consumer_address(stub.address(), "StubContractBroadcastA") };
    const ProxyAddress second{ consumer_address(stub.address(), "StubContractBroadcastB") };
    ASSERT_TRUE(stub.add_notification_listener(BROADCAST, first));
    ASSERT_TRUE(stub.add_notification_listener(BROADCAST, second));
    EXPECT_EQ(2u, stub.respond(BROADCAST).size());
    EXPECT_EQ(2u, stub.respond(BROADCAST).size());
    EXPECT_TRUE(stub.exist(BROADCAST, first));
    EXPECT_TRUE(stub.exist(BROADCAST, second));
}

/**
 * \brief   The stub lists the broadcasts of its interface; an interface without broadcasts lists none.
 **/
TEST_F(StubBaseContractTest, broadcast_metadata_follows_the_interface)
{
    EXPECT_EQ(0u, mStub.number_of_broadcasts());
    Component other(String("StubContractBroadcastMeta"), mThread);
    ContractStub stub(other, BROADCAST_INTERFACE);
    ASSERT_EQ(1u, stub.number_of_broadcasts());
    ASSERT_NE(nullptr, stub.broadcast_ids());
    EXPECT_EQ(BROADCAST, stub.broadcast_ids()[0]);
}

/**
 * \brief   A message the interface does not have has no listeners: it never exists, is not added,
 *          and removing it leaves the other listeners.
 **/
TEST_F(StubBaseContractTest, unknown_message_has_no_listener_slot)
{
    constexpr uint32_t UNKNOWN{ areg::crc32_calculate("unknown_message") };
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mFirst));
    EXPECT_FALSE(mStub.add_notification_listener(UNKNOWN, mFirst));
    EXPECT_FALSE(mStub.exist(UNKNOWN, mFirst));
    mStub.remove_notification_listener(UNKNOWN, mFirst);
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mFirst));
}

/**
 * \brief   Unsubscribing a consumer while a request is processed moves the request entry;
 *          unblocking still releases that request.
 **/
TEST_F(StubBaseContractTest, unblock_finds_the_request_moved_by_an_unsubscribe)
{
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    mStub.remove_notification_listener(RESPONSES[0], mSecond);
    EXPECT_FALSE(mStub.exist(RESPONSES[0], mSecond));

    const SessionID session = mStub.unblock_current_request();
    ASSERT_NE(std::numeric_limits<SessionID>::max(), session);
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
    ASSERT_TRUE(mStub.prepare_response(session));
    const ContractStub::StubListenerList targets{ mStub.respond() };
    ASSERT_EQ(1u, targets.size());
    EXPECT_TRUE(targets[0].proxy_matches(mFirst));
    EXPECT_EQ(41u, targets[0].mSequenceNr);
}

/**
 * \brief   The error of a request whose caller is gone frees the request and answers nobody;
 *          an error without listeners changes nothing.
 **/
TEST_F(StubBaseContractTest, request_error_of_a_cleared_caller_frees_the_request)
{
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    mStub.clear_all_listeners(mFirst);
    EXPECT_TRUE(mStub.is_busy(RESPONSES[0]));
    mStub.fail_request(ResultType::RequestError);
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));

    ContractStub::StubListenerList none;
    mStub.send_error_notification(none, LocalResponseEvent(mSecond, ResultType::RequestError, REQUESTS[0], CallType::Request, SEQUENCE_NUMBER_NOTIFY, 0));
    EXPECT_TRUE(mStub.mResponseAttempts.empty());
    EXPECT_TRUE(mStub.begin_request(mSecond, 42));
}

TEST_F(StubBaseContractTest, one_prepared_session_per_response_and_requests_wait_for_it)
{
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID firstA = mStub.unblock_current_request();
    ASSERT_TRUE(mStub.begin_request(mSecond, 42));
    const SessionID secondA = mStub.unblock_current_request();
    ASSERT_TRUE(mStub.begin_request(mFirst, 43, RESPONSES[1]));
    const SessionID firstB = mStub.unblock_current_request();
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
    ASSERT_TRUE(mStub.prepare_response(firstA));
    EXPECT_TRUE(mStub.is_busy(RESPONSES[0]));
    EXPECT_FALSE(mStub.prepare_response(secondA));
    EXPECT_TRUE(mStub.prepare_response(firstB));
    EXPECT_FALSE(mStub.begin_request(mSecond, 44));
    EXPECT_EQ(1u, mStub.attempts(REQUESTS[0], ResultType::RequestBusy));
    auto targets = mStub.respond();
    ASSERT_EQ(1u, targets.size());
    EXPECT_EQ(41u, targets[0].mSequenceNr);
    targets = mStub.respond(RESPONSES[1]);
    ASSERT_EQ(1u, targets.size());
    EXPECT_EQ(43u, targets[0].mSequenceNr);
    ASSERT_TRUE(mStub.prepare_response(secondA));
    targets = mStub.respond();
    ASSERT_EQ(1u, targets.size());
    EXPECT_EQ(42u, targets[0].mSequenceNr);
    EXPECT_FALSE(mStub.prepare_response(firstA));
}

TEST_F(StubBaseContractTest, request_error_reaches_only_the_target_and_leaves_subscriptions)
{
    const ProxyAddress third{ consumer_address(mStub.address(), "StubContractConsumerC") };
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID session = mStub.unblock_current_request();
    ASSERT_TRUE(mStub.begin_request(third, 7));
    mStub.fail_request(ResultType::RequestError);
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mSecond));
    mStub.fail_request(ResultType::RequestError);
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mSecond));
    ASSERT_TRUE(mStub.prepare_response(session));
    const auto targets = mStub.respond();
    ASSERT_EQ(2u, targets.size());
    EXPECT_EQ(41u, targets[0].mSequenceNr);
}

TEST_F(StubBaseContractTest, cancel_frees_the_response_cancels_sessions_and_keeps_subscriptions)
{
    const ProxyAddress third{ consumer_address(mStub.address(), "StubContractConsumerC") };
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID session = mStub.unblock_current_request();
    ASSERT_TRUE(mStub.begin_request(third, 7));
    mStub.fail_request(ResultType::RequestCanceled);
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mSecond));
    EXPECT_EQ(1u, mStub.attempts(REQUESTS[0], ResultType::RequestCanceled));
    EXPECT_FALSE(mStub.prepare_response(session));
    EXPECT_TRUE(mStub.respond().is_empty());
    EXPECT_TRUE(mStub.begin_request(mFirst, 42));
}

TEST_F(StubBaseContractTest, cancel_all_requests_cancels_sessions_without_waiting_listeners)
{
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID session = mStub.unblock_current_request();
    ASSERT_TRUE(mStub.begin_request(mSecond, 43, RESPONSES[1]));
    const SessionID other = mStub.unblock_current_request();
    mStub.cancel_all_requests();
    EXPECT_EQ(1u, mStub.attempts(REQUESTS[0], ResultType::RequestCanceled));
    EXPECT_EQ(1u, mStub.attempts(REQUESTS[1], ResultType::RequestCanceled));
    EXPECT_FALSE(mStub.prepare_response(session));
    EXPECT_FALSE(mStub.prepare_response(other));
}

//!< A cancel of one request with nothing left in its response slot cancels the released sessions of that request only.
TEST_F(StubBaseContractTest, request_cancel_cancels_released_sessions_without_waiting_listeners)
{
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID session = mStub.unblock_current_request();
    ASSERT_TRUE(mStub.begin_request(mSecond, 43, RESPONSES[1]));
    const SessionID other = mStub.unblock_current_request();
    mStub.fail_request(ResultType::RequestCanceled);
    EXPECT_EQ(1u, mStub.attempts(REQUESTS[0], ResultType::RequestCanceled));
    EXPECT_EQ(0u, mStub.attempts(REQUESTS[1], ResultType::RequestCanceled));
    EXPECT_FALSE(mStub.prepare_response(session));
    EXPECT_TRUE(mStub.begin_request(mFirst, 42));
    EXPECT_TRUE(mStub.prepare_response(other));
}

//!< A response sent with its data answers the waiting caller, frees the response and keeps the subscription; with no waiting caller it is dropped.
TEST_F(StubBaseContractTest, response_event_answers_the_waiting_caller_and_keeps_subscriptions)
{
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    ASSERT_TRUE(mStub.is_busy(RESPONSES[0]));
    mStub.send_response_event(RESPONSES[0], SharedBuffer{});
    EXPECT_EQ(1u, mStub.attempts(RESPONSES[0], ResultType::RequestOK));
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mSecond));
    mStub.send_response_event(RESPONSES[0], SharedBuffer{});
    EXPECT_EQ(1u, mStub.attempts(RESPONSES[0], ResultType::RequestOK));
}

//!< An index past the requests cancels nothing.
TEST_F(StubBaseContractTest, cancel_sessions_ignores_an_unknown_request_index)
{
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID session = mStub.unblock_current_request();
    mStub.cancel_sessions(mStub.number_of_requests());
    EXPECT_EQ(0u, mStub.attempts(REQUESTS[0], ResultType::RequestCanceled));
    EXPECT_TRUE(mStub.prepare_response(session));
}

//!< Cancelling the sessions of a request answers them and keeps the sessions of the other requests.
TEST_F(StubBaseContractTest, cancel_sessions_ends_only_the_sessions_of_its_request)
{
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID first{ mStub.unblock_current_request() };
    ASSERT_TRUE(mStub.is_valid_session(first));
    ASSERT_TRUE(mStub.begin_request(mSecond, 42, RESPONSES[1]));
    const SessionID second{ mStub.unblock_current_request() };
    ASSERT_TRUE(mStub.is_valid_session(second));

    mStub.cancel_sessions(0u);
    EXPECT_FALSE(mStub.is_valid_session(first));
    EXPECT_TRUE(mStub.is_valid_session(second));
    EXPECT_EQ(1u, mStub.attempts(REQUESTS[0], ResultType::RequestCanceled));
    EXPECT_EQ(0u, mStub.attempts(REQUESTS[1], ResultType::RequestCanceled));

    mStub.cancel_sessions(1u);
    EXPECT_FALSE(mStub.is_valid_session(second));
    EXPECT_EQ(1u, mStub.attempts(REQUESTS[1], ResultType::RequestCanceled));
}

TEST_F(StubBaseContractTest, response_error_fails_waiting_callers_and_spares_subscribers)
{
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    ContractStub::StubListenerList listeners;
    ASSERT_EQ(2u, mStub.find_listeners(RESPONSES[0], listeners));
    mStub.send_error_notification(listeners, LocalResponseEvent(mFirst, ResultType::DataInvalid, RESPONSES[0], CallType::Response, SEQUENCE_NUMBER_NOTIFY, 0));
    EXPECT_EQ(1u, mStub.attempts(REQUESTS[0], ResultType::RequestError));
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mSecond));
}

TEST_F(StubBaseContractTest, request_error_without_a_waiting_caller_sends_nothing_and_keeps_subscriptions)
{
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    mStub.fail_request(ResultType::RequestError);
    mStub.fail_request(ResultType::RequestCanceled);
    EXPECT_EQ(0u, mStub.attempts(REQUESTS[0], ResultType::RequestError));
    EXPECT_EQ(0u, mStub.attempts(REQUESTS[0], ResultType::RequestCanceled));
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mSecond));
    EXPECT_TRUE(mStub.begin_request(mFirst, 41));
}

TEST_F(StubBaseContractTest, response_error_without_a_waiting_caller_sends_nothing_and_keeps_subscriptions)
{
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    ContractStub::StubListenerList listeners;
    ASSERT_EQ(1u, mStub.find_listeners(RESPONSES[0], listeners));
    mStub.send_error_notification(listeners, LocalResponseEvent(mSecond, ResultType::DataInvalid, RESPONSES[0], CallType::Response, SEQUENCE_NUMBER_NOTIFY, 0));
    EXPECT_EQ(0u, mStub.attempts(REQUESTS[0], ResultType::RequestError));
    EXPECT_EQ(0u, mStub.attempts(RESPONSES[0], ResultType::RequestError));
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mSecond));
}

TEST_F(StubBaseContractTest, broadcast_error_reaches_every_subscriber_as_invalid_data)
{
    Component other(String("StubContractBroadcastErrorProvider"), mThread);
    ContractStub stub(other, BROADCAST_INTERFACE);
    const ProxyAddress first{ consumer_address(stub.address(), "StubContractBroadcastErrorA") };
    const ProxyAddress second{ consumer_address(stub.address(), "StubContractBroadcastErrorB") };
    ASSERT_TRUE(stub.add_notification_listener(BROADCAST, first));
    ASSERT_TRUE(stub.add_notification_listener(BROADCAST, second));
    ContractStub::StubListenerList listeners;
    ASSERT_EQ(2u, stub.find_listeners(BROADCAST, listeners));
    stub.send_error_notification(listeners, LocalResponseEvent(first, ResultType::DataInvalid, BROADCAST, CallType::Broadcast, SEQUENCE_NUMBER_NOTIFY, 0));
    EXPECT_EQ(2u, stub.attempts(BROADCAST, ResultType::DataInvalid));
    EXPECT_EQ(0u, stub.attempts(BROADCAST, ResultType::RequestError));
    EXPECT_TRUE(stub.exist(BROADCAST, first));
    EXPECT_TRUE(stub.exist(BROADCAST, second));
}

TEST_F(StubBaseContractTest, response_error_fails_the_pending_caller_and_keeps_a_released_session)
{
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID session = mStub.unblock_current_request();
    ASSERT_TRUE(mStub.begin_request(mSecond, 42));
    ContractStub::StubListenerList listeners;
    ASSERT_EQ(1u, mStub.find_listeners(RESPONSES[0], listeners));
    mStub.send_error_notification(listeners, LocalResponseEvent(mSecond, ResultType::DataInvalid, RESPONSES[0], CallType::Response, SEQUENCE_NUMBER_NOTIFY, 0));
    EXPECT_EQ(1u, mStub.attempts(REQUESTS[0], ResultType::RequestError));
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
    ASSERT_TRUE(mStub.prepare_response(session));
    const auto targets = mStub.respond();
    ASSERT_EQ(1u, targets.size());
    EXPECT_EQ(41u, targets[0].mSequenceNr);
}

TEST_F(StubBaseContractTest, disconnected_caller_keeps_the_request_busy_and_only_subscribers_get_the_response)
{
    const ProxyAddress third{ consumer_address(mStub.address(), "StubContractConsumerC") };
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mFirst));
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    EXPECT_TRUE(mStub.consumer_connected(mFirst, ServiceConnectionState::Disconnected));
    EXPECT_FALSE(mStub.exist(RESPONSES[0], mFirst));
    EXPECT_TRUE(mStub.is_busy(RESPONSES[0]));
    EXPECT_FALSE(mStub.begin_request(third, 7));
    const auto targets = mStub.respond();
    ASSERT_EQ(1u, targets.size());
    EXPECT_TRUE(targets[0].proxy_matches(mSecond));
    EXPECT_EQ(SEQUENCE_NUMBER_NOTIFY, targets[0].mSequenceNr);
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
}

TEST_F(StubBaseContractTest, cancelled_sessions_of_disconnected_callers_send_nothing_and_become_invalid)
{
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID session = mStub.unblock_current_request();
    ASSERT_TRUE(mStub.begin_request(mSecond, 43, RESPONSES[1]));
    const SessionID gone = mStub.unblock_current_request();
    mStub.clear_all_listeners(mFirst);
    mStub.clear_all_listeners(mSecond);
    mStub.cancel_all_requests();
    EXPECT_EQ(0u, mStub.attempts(REQUESTS[0], ResultType::RequestCanceled));
    EXPECT_EQ(0u, mStub.attempts(REQUESTS[1], ResultType::RequestCanceled));
    EXPECT_FALSE(mStub.prepare_response(gone));
    EXPECT_FALSE(mStub.prepare_response(session));
}

TEST_F(StubBaseContractTest, disconnected_session_response_reaches_only_the_subscribers)
{
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID session = mStub.unblock_current_request();
    mStub.clear_all_listeners(mFirst);
    ASSERT_TRUE(mStub.prepare_response(session));
    const auto targets = mStub.respond();
    ASSERT_EQ(1u, targets.size());
    EXPECT_TRUE(targets[0].proxy_matches(mSecond));
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
}

#if AREG_LOGGING

// The steps are reported only when Areg is compiled with logs.
namespace
{
    using Step      = ContractStub::Step;
    using CallStep  = ContractStub::CallStep;

    constexpr uint32_t  NO_RESPONSE{ RESPONSE_INDEX_NONE };
    constexpr SessionID NO_SESSION { StubBase::INVALID_SESSION_ID };
}

TEST_F(StubBaseContractTest, refused_request_reports_the_call_that_blocks_it)
{
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    EXPECT_TRUE(mStub.mSteps.empty());
    ASSERT_FALSE(mStub.begin_request(mSecond, 42));
    EXPECT_EQ((std::vector<Step>{ { CallStep::Refused, NO_RESPONSE, 42, 41, NO_SESSION } }), mStub.mSteps);
}

TEST_F(StubBaseContractTest, unblock_and_resume_report_the_call_and_the_session)
{
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID session{ mStub.unblock_current_request() };
    EXPECT_EQ(NO_SESSION, mStub.unblock_current_request());
    ASSERT_TRUE(mStub.prepare_response(session));
    EXPECT_FALSE(mStub.prepare_response(session));
    EXPECT_EQ((std::vector<Step>{ { CallStep::Unblocked, NO_RESPONSE, 41, 0, session }, { CallStep::Resumed, NO_RESPONSE, 41, 0, session } }), mStub.mSteps);
}

TEST_F(StubBaseContractTest, response_event_reports_the_answered_call)
{
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[1], mSecond));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41, RESPONSES[1]));
    mStub.send_response_event(RESPONSES[1], SharedBuffer{});
    EXPECT_EQ((std::vector<Step>{ { CallStep::Answered, 1, 41, 0, NO_SESSION } }), mStub.mSteps);
}

TEST_F(StubBaseContractTest, response_without_a_request_is_reported_dropped)
{
    static_cast<void>(mStub.respond(RESPONSES[1]));
    EXPECT_EQ((std::vector<Step>{ { CallStep::Dropped, 1, 0, 0, NO_SESSION } }), mStub.mSteps);
}

TEST_F(StubBaseContractTest, rejected_and_cancelled_calls_are_reported_once)
{
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    mStub.fail_request(ResultType::RequestError);
    ASSERT_TRUE(mStub.begin_request(mFirst, 42));
    static_cast<void>(mStub.unblock_current_request());
    ASSERT_TRUE(mStub.begin_request(mSecond, 43));
    mStub.mSteps.clear();
    mStub.fail_request(ResultType::RequestCanceled);
    EXPECT_EQ((std::vector<Step>{ { CallStep::Cancelled, NO_RESPONSE, 43, 0, NO_SESSION }, { CallStep::Cancelled, NO_RESPONSE, 42, 0, NO_SESSION } }), mStub.mSteps);

    mStub.mSteps.clear();
    ASSERT_TRUE(mStub.begin_request(mFirst, 44));
    mStub.fail_request(ResultType::RequestError);
    EXPECT_EQ((std::vector<Step>{ { CallStep::Rejected, NO_RESPONSE, 44, 0, NO_SESSION } }), mStub.mSteps);
}

TEST_F(StubBaseContractTest, calls_of_a_gone_consumer_are_abandoned_once_and_their_response_is_dropped)
{
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mFirst));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    const SessionID session{ mStub.unblock_current_request() };
    ASSERT_TRUE(mStub.begin_request(mFirst, 42));
    mStub.mSteps.clear();
    mStub.clear_all_listeners(mFirst);
    mStub.clear_all_listeners(mFirst);
    EXPECT_EQ((std::vector<Step>{ { CallStep::Abandoned, NO_RESPONSE, 42, 0, NO_SESSION }, { CallStep::Abandoned, NO_RESPONSE, 41, 0, NO_SESSION } }), mStub.mSteps);

    mStub.mSteps.clear();
    EXPECT_TRUE(mStub.respond().is_empty());
    ASSERT_TRUE(mStub.prepare_response(session));
    EXPECT_TRUE(mStub.respond().is_empty());
    EXPECT_EQ((std::vector<Step>{ { CallStep::Dropped, 0, 42, 0, NO_SESSION }, { CallStep::Resumed, NO_RESPONSE, 41, 0, session }, { CallStep::Dropped, 0, 41, 0, NO_SESSION } }), mStub.mSteps);
}

TEST_F(StubBaseContractTest, the_log_text_of_a_call_is_the_same_for_the_consumer_and_the_provider)
{
    const ContractStub::Listener listener(REQUESTS[0], 17, mFirst);
    const std::string consumer{ std::to_string(COOKIE_LOCAL) + "." + std::to_string(static_cast<uint32_t>(mFirst)) };
    EXPECT_STREQ(consumer.c_str(), consumer_text(mFirst).as_string());
    EXPECT_STREQ(consumer.c_str(), consumer_text(listener.mConsumer).as_string());
    EXPECT_STREQ((consumer + ":17").c_str(), CallText(COOKIE_LOCAL, static_cast<uint32_t>(mFirst), 17).as_string());
    EXPECT_STREQ((consumer + ":17").c_str(), call_text(listener.mConsumer, listener.mSequenceNr).as_string());
    EXPECT_STREQ("4294967295.4294967295:18446744073709551614", CallText(0xFFFFFFFFu, 0xFFFFFFFFu, SEQUENCE_NUMBER_ANY - 1u).as_string());
    EXPECT_STREQ("no call", call_text(listener.mConsumer, SEQUENCE_NUMBER_NOTIFY).as_string());
    EXPECT_STREQ("no call", call_text(listener.mConsumer, SEQUENCE_NUMBER_ANY).as_string());
}

TEST_F(StubBaseContractTest, the_log_name_has_no_scope)
{
    EXPECT_STREQ("RequestBusy", unscoped_name(areg::as_string(ResultType::RequestBusy)));
    EXPECT_STREQ("plain", unscoped_name("plain"));
    EXPECT_STREQ("", unscoped_name(""));
}

#endif  // AREG_LOGGING

TEST_F(StubBaseContractTest, a_removed_subscription_is_told_only_if_it_existed)
{
    ASSERT_TRUE(mStub.add_notification_listener(ATTRIBUTES[0], mFirst));
    EXPECT_FALSE(mStub.remove_notification_listener(ATTRIBUTES[0], mSecond));
    EXPECT_TRUE(mStub.remove_notification_listener(ATTRIBUTES[0], mFirst));
    EXPECT_FALSE(mStub.remove_notification_listener(ATTRIBUTES[0], mFirst));
}

TEST_F(StubBaseContractTest, session_ids_skip_the_invalid_id_and_open_sessions_after_a_wrap)
{
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    mStub.mSessionId = 0u;
    const SessionID open = mStub.unblock_current_request();
    ASSERT_EQ(1u, open);
    ASSERT_TRUE(mStub.begin_request(mSecond, 42));
    mStub.mSessionId = std::numeric_limits<SessionID>::max() - 2u;
    const SessionID last = mStub.unblock_current_request();
    EXPECT_EQ(std::numeric_limits<SessionID>::max() - 1u, last);
    ASSERT_TRUE(mStub.begin_request(mFirst, 43));
    const SessionID wrapped = mStub.unblock_current_request();
    EXPECT_EQ(0u, wrapped);
    ASSERT_TRUE(mStub.begin_request(mSecond, 44));
    const SessionID next = mStub.unblock_current_request();
    EXPECT_EQ(2u, next);
    ASSERT_TRUE(mStub.prepare_response(open));
    const auto targets = mStub.respond();
    ASSERT_EQ(1u, targets.size());
    EXPECT_EQ(41u, targets[0].mSequenceNr);
}

/**
 * \brief   A request marked as pending keeps its response busy, is answered with its sequence number
 *          and can be unblocked like a request that was admitted.
 **/
TEST_F(StubBaseContractTest, request_marked_as_pending_is_answered_and_can_be_unblocked)
{
    ContractStub::Listener pending(REQUESTS[0], 1u, mFirst);
    mStub.prepare_request(pending, 41u, 0u);
    EXPECT_EQ(41u, pending.mSequenceNr);
    EXPECT_TRUE(mStub.is_busy(RESPONSES[0]));
    EXPECT_FALSE(mStub.is_busy(RESPONSES[1]));
    EXPECT_FALSE(mStub.begin_request(mSecond, 42));

    const ContractStub::StubListenerList targets{ mStub.respond(RESPONSES[0]) };
    ASSERT_EQ(1u, targets.size());
    EXPECT_TRUE(targets[0].proxy_matches(mFirst));
    EXPECT_EQ(41u, targets[0].mSequenceNr);
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));

    ContractStub::Listener released(REQUESTS[0], 1u, mSecond);
    mStub.prepare_request(released, 43u, 0u);
    const SessionID session{ mStub.unblock_current_request() };
    ASSERT_NE(StubBase::INVALID_SESSION_ID, session);
    EXPECT_TRUE(mStub.is_valid_session(session));
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
}

//!< A request marked as pending for a response the interface does not have changes nothing.
TEST_F(StubBaseContractTest, request_marked_as_pending_for_an_unknown_response_is_ignored)
{
    ContractStub::Listener pending(REQUESTS[0], 7u, mFirst);
    mStub.prepare_request(pending, 41u, INVALID_MESSAGE_INDEX);
    EXPECT_EQ(7u, pending.mSequenceNr);
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
    EXPECT_FALSE(mStub.is_busy(RESPONSES[1]));
    EXPECT_EQ(StubBase::INVALID_SESSION_ID, mStub.unblock_current_request());
}

/**
 * \brief   A request that is already answered cannot be unblocked: no session is created and the
 *          subscriber of the response stays.
 **/
TEST_F(StubBaseContractTest, unblock_after_the_response_creates_no_session)
{
    ASSERT_TRUE(mStub.add_notification_listener(RESPONSES[0], mSecond));
    ASSERT_TRUE(mStub.begin_request(mFirst, 41));
    ASSERT_EQ(2u, mStub.respond(RESPONSES[0]).size());
    EXPECT_EQ(StubBase::INVALID_SESSION_ID, mStub.unblock_current_request());
    EXPECT_TRUE(mStub.exist(RESPONSES[0], mSecond));
    EXPECT_FALSE(mStub.is_busy(RESPONSES[0]));
}

//!< A component is found by its address only if both the role and the thread of the address are its own.
TEST_F(StubBaseContractTest, component_is_found_only_by_its_complete_address)
{
    const ComponentAddress own{ mComponent.address() };
    EXPECT_EQ(&mComponent, Component::find_by_address(own));
    EXPECT_EQ(nullptr, Component::find_by_address(ComponentAddress(own.thread_address(), String("StubContractNobody"))));
    EXPECT_EQ(nullptr, Component::find_by_address(ComponentAddress(ThreadAddress(String("StubContractOtherThread")), own.role_name())));
}

TEST(StubBaseListenerTest, listener_of_a_message_has_no_sequence_flags_or_consumer)
{
    const ContractStub::Listener listener(REQUESTS[0]);
    EXPECT_EQ(REQUESTS[0], listener.mMessageId);
    EXPECT_EQ(0u, listener.mFlags);
    EXPECT_EQ(0u, listener.mSequenceNr);

    const ContractStub::Listener sameSequence(REQUESTS[0], 0u);
    EXPECT_TRUE(listener == sameSequence);
    const ContractStub::Listener otherSequence(REQUESTS[0], 5u);
    EXPECT_FALSE(listener == otherSequence);
    const ContractStub::Listener anySequence(REQUESTS[0], SEQUENCE_NUMBER_ANY);
    EXPECT_TRUE(listener == anySequence);
}

TEST(StubBaseListenerTest, listener_list_keeps_the_order_past_the_inline_storage)
{
    constexpr uint32_t count{ ContractStub::LIST_INLINE_COUNT * 3u };
    ContractStub::StubListenerList list;
    EXPECT_TRUE(list.is_empty());
    for (uint32_t i = 0u; i < count; ++i)
    {
        ASSERT_TRUE(list.add(ContractStub::Listener(i, i + 100u)));
    }

    ASSERT_EQ(count, list.size());
    for (uint32_t i = 0u; i < count; ++i)
    {
        EXPECT_EQ(i, list[i].mMessageId);
        EXPECT_EQ(i + 100u, list.value_at(i).mSequenceNr);
    }

    EXPECT_EQ(0u, list.first_entry().mMessageId);
    list.clear();
    EXPECT_TRUE(list.is_empty());
    ASSERT_TRUE(list.add(ContractStub::Listener(7u)));
    EXPECT_EQ(7u, list.first_entry().mMessageId);
}

TEST(StubBaseListenerTest, moved_listener_list_keeps_its_listeners_and_leaves_the_source_empty)
{
    for (const uint32_t count : { ContractStub::LIST_INLINE_COUNT, ContractStub::LIST_INLINE_COUNT + 1u })
    {
        ContractStub::StubListenerList source;
        for (uint32_t i = 0u; i < count; ++i)
        {
            ASSERT_TRUE(source.add(ContractStub::Listener(i)));
        }

        ContractStub::StubListenerList moved{ std::move(source) };
        EXPECT_TRUE(source.is_empty());
        ASSERT_EQ(count, moved.size());

        ContractStub::StubListenerList assigned;
        ASSERT_TRUE(assigned.add(ContractStub::Listener(99u)));
        assigned = std::move(moved);
        EXPECT_TRUE(moved.is_empty());
        ASSERT_EQ(count, assigned.size());
        for (uint32_t i = 0u; i < count; ++i)
        {
            EXPECT_EQ(i, assigned[i].mMessageId);
        }

        ASSERT_TRUE(source.add(ContractStub::Listener(5u)));
        EXPECT_EQ(5u, source.first_entry().mMessageId);
    }
}

TEST(StubBaseListenerTest, listener_list_moved_to_itself_stays_usable)
{
    for (const uint32_t count : { ContractStub::LIST_INLINE_COUNT, ContractStub::LIST_INLINE_COUNT + 1u })
    {
        ContractStub::StubListenerList list;
        for (uint32_t i = 0u; i < count; ++i)
        {
            ASSERT_TRUE(list.add(ContractStub::Listener(i)));
        }

        ContractStub::StubListenerList& self{ list };
        list = std::move(self);
        list.clear();
        EXPECT_TRUE(list.is_empty());
        for (uint32_t i = 0u; i <= count; ++i)
        {
            ASSERT_TRUE(list.add(ContractStub::Listener(i + 20u)));
        }

        ASSERT_EQ(count + 1u, list.size());
        EXPECT_EQ(20u, list.first_entry().mMessageId);
        EXPECT_EQ(count + 20u, list[count].mMessageId);
    }
}

TEST(StubBaseListenerTest, listener_list_appends_a_slot_after_its_own_listeners)
{
    constexpr uint32_t slotCount{ ContractStub::LIST_INLINE_COUNT };
    ContractStub::ListenerSlotList slot(0u);
    for (uint32_t i = 0u; i < slotCount; ++i)
    {
        slot.add(ContractStub::Listener(i + 10u));
    }

    ContractStub::StubListenerList list;
    ASSERT_TRUE(list.add(ContractStub::Listener(1u)));
    ASSERT_TRUE(list.add(ContractStub::Listener(2u)));
    ASSERT_TRUE(list.append(slot));
    ASSERT_EQ(slotCount + 2u, list.size());
    EXPECT_EQ(1u, list[0].mMessageId);
    EXPECT_EQ(2u, list[1].mMessageId);
    for (uint32_t i = 0u; i < slotCount; ++i)
    {
        EXPECT_EQ(i + 10u, list[i + 2u].mMessageId);
    }

    ASSERT_TRUE(list.append(ContractStub::ListenerSlotList(0u)));
    EXPECT_EQ(slotCount + 2u, list.size());
}
