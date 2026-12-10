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
#include "areg/base/File.hpp"
#include "common/SimpleBitmap.hpp"

#include <algorithm>
#include <cmath>
#include <cstdio>

namespace
{
    constexpr double    NS_PER_SEC  { 1'000'000'000.0 };

    constexpr std::string_view  RATE_HEADER
    {
        "time_s,test,timestamp,flag,window_ms,msg_s,bytes_s,net_msg_s,net_bytes_s,exp_msg_s,exp_bytes_s,"
        "msg_pct,bytes_pct,block_bytes,width,height,lines,pixel_ns,channels\n"
    };

    constexpr std::string_view  SUMMARY_HEADER
    {
        "test,timestamp,start_s,end_s,seconds,width,height,lines,pixel_ns,channels,block_bytes,exp_msg_s,exp_bytes_s,"
        "msg_s_mean,msg_s_min,msg_s_max,msg_s_stddev,msg_cv_pct,"
        "bytes_s_mean,bytes_s_min,bytes_s_max,bytes_s_stddev,bytes_cv_pct,"
        "worst_pct,msg_pct,bytes_pct,stall_s,stability\n"
    };

    //!< Size of the buffer the rows per second are formatted into before they are written.
    constexpr uint32_t  TEXT_BUFFER { 128u * 1024u };

    //!< The format of the timestamp column, local time with milliseconds.
    constexpr std::string_view  TIMESTAMP_FORMAT{ "%Y-%m-%d %H:%M:%S.%l" };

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
    , mFileMode     ( FileMode::Off )
    , mSamplesOn    ( false )
    , mBase         ( )
    , mFailedPath   ( )
    , mOpenBase     ( )
    , mStarted      ( )
    , mSettings     ( )
    , mTest         ( )
    , mSamples      ( )
    , mText         ( )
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
        _close_files();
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

areg::String RateRecorder::make_base(FileMode mode, const areg::String & name)
{
    areg::String base;
    if (name.is_empty() || (mode == FileMode::PerSettings))
    {
        // The default name carries the date only.
        base  = areg::File::current_dir();
        base += areg::File::PATH_SEPARATOR;
        base += areg::DateTime::now().format_time("%Y%m%d");
        base += "-";
        base += FILE_TAG.data();
    }
    else
    {
        base = areg::File::file_full_path(name);
        if (base.ends_with(FILE_EXT.data(), false))
            base.substring(0, base.length() - static_cast<areg::CharCount>(FILE_EXT.size()));
    }

    return base;
}

bool RateRecorder::start(FileMode mode, const areg::String & base)
{
    if (mRecording || (mode == FileMode::Off))
        return false;

    mFileMode = mode;
    mBase     = base;
    mFailedPath.clear();
    mOpenBase.clear();
    mSummaryPath.clear();
    mRatePath.clear();

    if ((mode == FileMode::Single) && !_open_files(base))
    {
        _close_files();
        mFileMode = FileMode::Off;
        return false;
    }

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
    _close_files();
    mRecording = false;
    mFileMode  = FileMode::Off;
}

bool RateRecorder::set_samples(bool enable)
{
    if (enable == mSamplesOn)
        return true;

    if (!enable)
    {
        _flush(false);
        mRateFile.close();
        mSamplesOn = false;
        return true;
    }

    mSamplesOn = true;
    if (mRecording && mSummaryFile.is_opened() && !_open_files(mOpenBase))
    {
        mSamplesOn = false;
        return false;
    }

    return true;
}

bool RateRecorder::_open_files(const areg::String & base)
{
    if ((base != mOpenBase) || !mSummaryFile.is_opened())
    {
        _close_files();
        mOpenBase    = base;
        mSummaryPath = base + FILE_EXT.data();
        mRatePath.clear();
        if (!_open_append(mSummaryFile, mSummaryPath, SUMMARY_HEADER))
        {
            mFailedPath = mSummaryPath;
            mOpenBase.clear();
            return false;
        }
    }

    if (mSamplesOn && !mRateFile.is_opened())
    {
        if (mText.size() < TEXT_BUFFER)
            mText.resize(TEXT_BUFFER);

        mRatePath = base + SAMPLES_EXT.data();
        if (!_open_append(mRateFile, mRatePath, RATE_HEADER))
        {
            mFailedPath = mRatePath;
            mRatePath.clear();
            return false;
        }
    }

    return true;
}

void RateRecorder::_close_files()
{
    _flush(false);
    mRateFile.close();
    mSummaryFile.close();
}

bool RateRecorder::_open_append(areg::File & file, const areg::String & path, std::string_view header)
{
    const uint32_t mode = static_cast<uint32_t>(areg::FileBase::OpenMode::Write)
                        | static_cast<uint32_t>(areg::FileBase::OpenMode::Text)
                        | static_cast<uint32_t>(areg::FileBase::OpenMode::OpenAlways);

    if (!file.open(path, mode))
        return false;

    if (file.length() == 0u)
    {
        const uint32_t size = static_cast<uint32_t>(header.size());
        if (file.write(reinterpret_cast<const uint8_t *>(header.data()), size) != size)
        {
            file.close();
            return false;
        }
    }
    else if (!file.move_to_end())
    {
        file.close();
        return false;
    }

    return true;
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
        if ((tick.blocks != 0u) && _begin_test(tick))
        {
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

bool RateRecorder::_begin_test(const Tick & tick)
{
    if (mFileMode == FileMode::PerSettings)
    {
        char suffix[96]{ 0 };
        std::snprintf(suffix, sizeof(suffix), "-%ux%u-l%u-t%u-c%u"
                    , mSettings.width, mSettings.height, mSettings.lines, mSettings.pixelTime, mSettings.channels);
        if (!_open_files(mBase + suffix))
        {
            _close_files();
            mRecording = false;
            mFileMode  = FileMode::Off;
            return false;
        }
    }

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

    const areg::String stamp{ areg::DateTime::now().format_time(TIMESTAMP_FORMAT) };
    std::snprintf(mTest.stamp, sizeof(mTest.stamp), "%s", stamp.as_string());
    return true;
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
    if (!mSamplesOn)
        return;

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
    if (!mRateFile.is_opened() || (count == 0u))
    {
        mSamples.erase(mSamples.begin(), mSamples.begin() + static_cast<std::ptrdiff_t>(count));
        return;
    }

    char expMsg[32]{ 0 };
    char expBytes[32]{ 0 };
    char pctMsg[16]{ 0 };
    char pctBytes[16]{ 0 };
    char * const buffer{ mText.data() };
    const uint32_t space{ static_cast<uint32_t>(mText.size()) };
    uint32_t used{ 0u };

    for (size_t i = 0u; i < count; ++i)
    {
        if ((space - used) < MAX_ROW)
        {
            mRateFile.write(reinterpret_cast<const uint8_t *>(buffer), used);
            used = 0u;
        }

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

        const int len = std::snprintf(buffer + used, MAX_ROW, "%.3f,%u,%s,%s,%.3f,%.1f,%.0f,%.1f,%.0f,%s,%s,%s,%s,%u,%u,%u,%u,%u,%u\n"
                    , _seconds(tick.end)
                    , sample.test
                    , mTest.stamp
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

        if (len > 0)
            used += std::min(static_cast<uint32_t>(len), MAX_ROW - 1u);
    }

    if (used != 0u)
        mRateFile.write(reinterpret_cast<const uint8_t *>(buffer), used);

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
    char line[768]{ 0 };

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

    if (!mSummaryFile.is_opened())
        return;

    const int len = std::snprintf(line, sizeof(line), "%u,%s,%.3f,%.3f,%u,%u,%u,%u,%u,%u,%u,%s,%s,%s,%u,%s\n"
                , test.id
                , test.stamp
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

    if (len > 0)
        mSummaryFile.write(reinterpret_cast<const uint8_t *>(line), std::min(static_cast<uint32_t>(len), static_cast<uint32_t>(sizeof(line) - 1u)));
}

double RateRecorder::_seconds(const Clock::time_point & when) const
{
    return static_cast<double>(std::chrono::duration_cast<std::chrono::nanoseconds>(when - mStarted).count()) / NS_PER_SEC;
}
