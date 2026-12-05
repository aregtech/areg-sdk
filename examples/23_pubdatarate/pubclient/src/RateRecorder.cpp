/************************************************************************
 * \file        pubclient/src/RateRecorder.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit examples
 * \author      Artak Avetyan
 * \brief       Collection of Areg SDK examples.
 *              Records the receive rates of the data rate client into CSV files.
 ************************************************************************/
/************************************************************************
 * Include files.
 ************************************************************************/
#include "pubclient/src/RateRecorder.hpp"
#include "areg/base/DateTime.hpp"
#include "common/SimpleBitmap.hpp"

#include <algorithm>
#include <cmath>
#include <cstdio>

namespace
{
    constexpr double    NS_PER_SEC  { 1'000'000'000.0 };

    constexpr std::string_view  RATE_HEADER
    {
        "time_s,test,flag,window_ms,msg_s,bytes_s,net_msg_s,net_bytes_s,exp_msg_s,exp_bytes_s,"
        "msg_pct,bytes_pct,block_bytes,width,height,lines,pixel_ns,channels"
    };

    constexpr std::string_view  SUMMARY_HEADER
    {
        "test,start_s,end_s,seconds,width,height,lines,pixel_ns,channels,block_bytes,exp_msg_s,exp_bytes_s,"
        "msg_s_mean,msg_s_min,msg_s_max,msg_s_stddev,msg_cv_pct,"
        "bytes_s_mean,bytes_s_min,bytes_s_max,bytes_s_stddev,bytes_cv_pct,"
        "worst_pct,msg_pct,bytes_pct,stall_s,stability"
    };

    //!< Coefficient of variation in percent up to which a test is stable or variable.
    constexpr double    STABLE_CV_PCT   { 5.0 };
    constexpr double    VARIABLE_CV_PCT { 15.0 };

    //!< Fewer seconds than this give no stability verdict.
    constexpr uint32_t  MIN_SECONDS     { 3u };

    inline double _per_second(uint64_t value, uint64_t windowNs)
    {
        return (windowNs != 0u ? (static_cast<double>(value) * NS_PER_SEC / static_cast<double>(windowNs)) : 0.0);
    }

    inline const char * _flag_name(uint8_t flag)
    {
        static constexpr const char * _names[]{ "", "start", "zero", "edge", "end" };
        return (flag < 5u ? _names[flag] : "");
    }
}

//////////////////////////////////////////////////////////////////////////
// RateRecorder::Stats inline methods
//////////////////////////////////////////////////////////////////////////

inline void RateRecorder::Stats::add(double value)
{
    ++count;
    const double delta{ value - mean };
    mean += delta / static_cast<double>(count);
    m2   += delta * (value - mean);
    minimum = (count == 1u) ? value : std::min(minimum, value);
    maximum = (count == 1u) ? value : std::max(maximum, value);
}

inline double RateRecorder::Stats::stddev() const
{
    return (count > 1u ? std::sqrt(m2 / static_cast<double>(count - 1u)) : 0.0);
}

inline double RateRecorder::Stats::cv_percent() const
{
    return (mean > 0.0 ? (stddev() * 100.0 / mean) : 0.0);
}

//////////////////////////////////////////////////////////////////////////
// RateRecorder class implementation
//////////////////////////////////////////////////////////////////////////

RateRecorder::RateRecorder()
    : mRecording    ( false )
    , mStarted      ( )
    , mSettings     ( )
    , mTest         ( )
    , mSamples      ( )
    , mRateFile     ( )
    , mSummaryFile  ( )
    , mRatePath     ( )
    , mSummaryPath  ( )
{
}

RateRecorder::~RateRecorder()
{
    if (mRecording)
    {
        _flush(false);
        mRateFile.close();
        mSummaryFile.close();
    }
}

RateRecorder::Expected RateRecorder::expected(const Settings & settings)
{
    Expected result;
    if ((settings.width == 0u) || (settings.height == 0u) || (settings.lines == 0u))
        return result;

    // The last block of a frame is shorter if the height is not a multiple of the lines.
    const uint32_t lines    { std::min(settings.lines, settings.height) };
    const uint32_t rowBytes { SimpleBitmap::raw_size(settings.width) };
    result.blockBytes = rowBytes * lines + static_cast<uint32_t>(sizeof(LargeData::RawImageBlock));

    if ((settings.pixelTime == 0u) || (settings.channels == 0u))
        return result;

    // The provider gives every block of a frame the time of a full block.
    const uint32_t blocks   { (settings.height + lines - 1u) / lines };
    const double blockNs    { static_cast<double>(settings.pixelTime) * settings.width * settings.lines };
    const double frameBytes { static_cast<double>(rowBytes) * settings.height
                            + static_cast<double>(blocks) * sizeof(LargeData::RawImageBlock) };

    result.limited     = true;
    result.msgPerSec   = static_cast<double>(settings.channels) * NS_PER_SEC / blockNs;
    result.bytesPerSec = static_cast<double>(settings.channels) * frameBytes * NS_PER_SEC / (static_cast<double>(blocks) * blockNs);
    return result;
}

bool RateRecorder::start()
{
    if (mRecording)
        return false;

    const areg::String stamp{ areg::DateTime::now().format_time("%Y%m%d_%H%M%S") };
    areg::String base{ areg::File::current_dir() };
    base += areg::File::PATH_SEPARATOR;
    base += FILE_PREFIX.data();
    base += "_";
    base += stamp;

    // A second recording started within the same second gets a numbered name.
    areg::String name{ base };
    for (uint32_t i = 2u; areg::File::has_file(name + ".csv"); ++i)
    {
        char suffix[16]{ 0 };
        std::snprintf(suffix, sizeof(suffix), "_%u", i);
        name = base + suffix;
    }

    mRatePath    = name + ".csv";
    mSummaryPath = name + "_summary.csv";

    const uint32_t mode = static_cast<uint32_t>(areg::FileBase::OpenMode::Write)
                        | static_cast<uint32_t>(areg::FileBase::OpenMode::Text)
                        | static_cast<uint32_t>(areg::FileBase::OpenMode::Create);

    if (!mRateFile.open(mRatePath, mode) || !mSummaryFile.open(mSummaryPath, mode))
    {
        mRateFile.close();
        mSummaryFile.close();
        return false;
    }

    mRateFile.write_line(RATE_HEADER.data());
    mSummaryFile.write_line(SUMMARY_HEADER.data());

    mSamples.clear();
    mSamples.reserve(SAMPLE_BUFFER);
    mTest       = Test();
    mStarted    = Clock::now();
    mRecording  = true;
    return true;
}

void RateRecorder::stop(const Tick & tick)
{
    if (!mRecording)
        return;

    end_test(tick);
    _flush(false);
    mRateFile.close();
    mSummaryFile.close();
    mRecording = false;
}

void RateRecorder::end_test(const Tick & tick)
{
    if (!mRecording || !mTest.active)
        return;

    if (tick.windowNs != 0u)
    {
        _push(tick, Flag::Edge);
        if (tick.blocks != 0u)
            mTest.end = tick.end;
    }

    _finish_test();
}

void RateRecorder::set_settings(const Settings & settings)
{
    mSettings = settings;
}

void RateRecorder::add_tick(const Tick & tick)
{
    if (!mRecording)
        return;

    if (!mTest.active)
    {
        if (tick.blocks != 0u)
        {
            _begin_test(tick);
            _push(tick, Flag::Start);
        }

        return;
    }

    if (tick.blocks == 0u)
    {
        _push(tick, Flag::Zero);
        if (++mTest.zeroRun >= mTest.idleLimit)
            _finish_test();

        return;
    }

    // A second with data counts once the next one arrives, so the last one of a test does not.
    if (mTest.pending)
    {
        mTest.msgRate.add(mTest.pendingMsg);
        mTest.byteRate.add(mTest.pendingBytes);
    }

    // Seconds without data between seconds with data are stalls and count in the summary.
    for (; mTest.zeroRun != 0u; --mTest.zeroRun)
    {
        mTest.msgRate.add(0.0);
        mTest.byteRate.add(0.0);
        ++mTest.stalls;
    }

    mTest.end           = tick.end;
    mTest.pending       = true;
    mTest.pendingMsg    = _per_second(tick.blocks, tick.windowNs);
    mTest.pendingBytes  = _per_second(tick.bytes, tick.windowNs);
    _push(tick, Flag::Normal);
}

void RateRecorder::_begin_test(const Tick & tick)
{
    const uint32_t id{ mTest.id + 1u };
    mTest           = Test();
    mTest.id        = id;
    mTest.active    = true;
    mTest.settings  = mSettings;
    mTest.expected  = expected(mSettings);
    mTest.begin     = tick.end - std::chrono::nanoseconds(tick.windowNs);
    mTest.end       = tick.end;

    // A slow stream may leave whole seconds without a block.
    if (mTest.expected.limited && (mTest.expected.msgPerSec < 1.0))
    {
        mTest.idleLimit += static_cast<uint32_t>(std::ceil(1.0 / mTest.expected.msgPerSec));
    }
}

void RateRecorder::_finish_test()
{
    if (mTest.pending)
    {
        for (auto it = mSamples.rbegin(); it != mSamples.rend(); ++it)
        {
            if ((it->test == mTest.id) && (it->flag == Flag::Normal))
            {
                it->flag = Flag::End;
                break;
            }
        }

        mTest.pending = false;
    }

    _write_summary();
    mTest.active = false;
    _flush(false);
}

void RateRecorder::_push(const Tick & tick, Flag flag)
{
    mSamples.push_back(Sample{ tick, mTest.settings, mTest.id, flag });
    if (mSamples.size() >= SAMPLE_BUFFER)
    {
        // The newest row stays, it may still become the last second of the test.
        _flush(true);
    }
}

void RateRecorder::_flush(bool keepLast)
{
    const size_t count{ (keepLast && (mSamples.empty() == false)) ? mSamples.size() - 1u : mSamples.size() };
    char expMsg[32]{ 0 };
    char expBytes[32]{ 0 };
    char pctMsg[16]{ 0 };
    char pctBytes[16]{ 0 };
    char line[512]{ 0 };

    for (size_t i = 0u; i < count; ++i)
    {
        const Sample & sample{ mSamples[i] };
        const Tick & tick{ sample.tick };
        const Settings & set{ sample.settings };
        const Expected exp{ expected(set) };
        const double msgRate { _per_second(tick.blocks, tick.windowNs) };
        const double byteRate{ _per_second(tick.bytes, tick.windowNs) };

        if (exp.limited)
        {
            std::snprintf(expMsg  , sizeof(expMsg)  , "%.1f", exp.msgPerSec);
            std::snprintf(expBytes, sizeof(expBytes), "%.0f", exp.bytesPerSec);
            std::snprintf(pctMsg  , sizeof(pctMsg)  , "%.2f", msgRate * 100.0 / exp.msgPerSec);
            std::snprintf(pctBytes, sizeof(pctBytes), "%.2f", byteRate * 100.0 / exp.bytesPerSec);
        }
        else
        {
            expMsg[0] = expBytes[0] = pctMsg[0] = pctBytes[0] = '\0';
        }

        std::snprintf(line, sizeof(line), "%.3f,%u,%s,%.3f,%.1f,%.0f,%.1f,%.0f,%s,%s,%s,%s,%u,%u,%u,%u,%u,%u"
                    , _seconds(tick.end)
                    , sample.test
                    , _flag_name(static_cast<uint8_t>(sample.flag))
                    , static_cast<double>(tick.windowNs) / 1'000'000.0
                    , msgRate
                    , byteRate
                    , _per_second(tick.netMsgs, tick.windowNs)
                    , _per_second(tick.netBytes, tick.windowNs)
                    , expMsg
                    , expBytes
                    , pctMsg
                    , pctBytes
                    , exp.blockBytes
                    , set.width
                    , set.height
                    , set.lines
                    , set.pixelTime
                    , set.channels);

        mRateFile.write_line(line);
    }

    mSamples.erase(mSamples.begin(), mSamples.begin() + static_cast<std::ptrdiff_t>(count));
}

void RateRecorder::_write_summary()
{
    const Test & test{ mTest };
    const Settings & set{ test.settings };
    const Expected & exp{ test.expected };
    const Stats & msg{ test.msgRate };
    const Stats & bytes{ test.byteRate };

    char expected[64]{ 0 };
    char stats[320]{ 0 };
    char ratio[96]{ 0 };
    char line[640]{ 0 };

    if (exp.limited)
    {
        std::snprintf(expected, sizeof(expected), "%.1f,%.0f", exp.msgPerSec, exp.bytesPerSec);
    }
    else
    {
        std::snprintf(expected, sizeof(expected), ",");
    }

    const char * stability{ "short" };
    if (msg.count != 0u)
    {
        std::snprintf(stats, sizeof(stats), "%.1f,%.1f,%.1f,%.1f,%.2f,%.0f,%.0f,%.0f,%.0f,%.2f"
                    , msg.mean, msg.minimum, msg.maximum, msg.stddev(), msg.cv_percent()
                    , bytes.mean, bytes.minimum, bytes.maximum, bytes.stddev(), bytes.cv_percent());

        const double worst{ msg.mean > 0.0 ? (msg.minimum * 100.0 / msg.mean) : 0.0 };
        if (exp.limited)
        {
            std::snprintf(ratio, sizeof(ratio), "%.2f,%.2f,%.2f"
                        , worst, msg.mean * 100.0 / exp.msgPerSec, bytes.mean * 100.0 / exp.bytesPerSec);
        }
        else
        {
            std::snprintf(ratio, sizeof(ratio), "%.2f,,", worst);
        }

        const double cv{ std::max(msg.cv_percent(), bytes.cv_percent()) };
        if (msg.count < MIN_SECONDS)
            stability = "short";
        else if (test.stalls != 0u)
            stability = "stalled";
        else if (cv <= STABLE_CV_PCT)
            stability = "stable";
        else if (cv <= VARIABLE_CV_PCT)
            stability = "variable";
        else
            stability = "unstable";
    }
    else
    {
        std::snprintf(stats, sizeof(stats), ",,,,,,,,,");
        std::snprintf(ratio, sizeof(ratio), ",,");
    }

    std::snprintf(line, sizeof(line), "%u,%.3f,%.3f,%u,%u,%u,%u,%u,%u,%u,%s,%s,%s,%u,%s"
                , test.id
                , _seconds(test.begin)
                , _seconds(test.end)
                , msg.count
                , set.width
                , set.height
                , set.lines
                , set.pixelTime
                , set.channels
                , exp.blockBytes
                , expected
                , stats
                , ratio
                , test.stalls
                , stability);

    mSummaryFile.write_line(line);
}

double RateRecorder::_seconds(const Clock::time_point & when) const
{
    return static_cast<double>(std::chrono::duration_cast<std::chrono::nanoseconds>(when - mStarted).count()) / NS_PER_SEC;
}
