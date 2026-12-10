#pragma once

/************************************************************************
 * \file        pubclient/src/RateRecorder.hpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit examples
 * \author      Artak Avetyan
 * \brief       Collection of Areg SDK examples.
 *              Records the receive rates of the data rate client into CSV files:
 *              one row per second and one summary row per test.
 ************************************************************************/
/************************************************************************
 * Include files.
 ************************************************************************/

#include "areg/base/areg_global.h"
#include "areg/base/File.hpp"
#include "areg/base/String.hpp"

#include <chrono>
#include <string_view>
#include <vector>

//////////////////////////////////////////////////////////////////////////
// RateRecorder class declaration
//////////////////////////////////////////////////////////////////////////
/**
 * \brief   Collects the per second receive rates in memory and appends one row per test to a
 *          CSV file, and on request one row per second to a second file beside it. An existing
 *          file is never overwritten. A test is a stretch of time in which data arrives with unchanged settings.
 *          It starts with the first second that receives data, and it ends when the
 *          settings change, when no data arrives for some seconds, or when the recording
 *          stops. The summary leaves out the first and the last second with data of a test,
 *          because the stream starts or stops within them. The buffered rows are written
 *          when a test ends and when the buffer is full. All methods are called from one thread.
 **/
class RateRecorder
{
//////////////////////////////////////////////////////////////////////////
// Internal types and constants
//////////////////////////////////////////////////////////////////////////
public:
    using Clock = std::chrono::steady_clock;

    //!< Where the results are written.
    enum class FileMode : uint8_t
    {
          Off           //!< Nothing is written.
        , Single        //!< Every test is appended to one file.
        , PerSettings   //!< Every test is appended to the file of its settings.
    };

    //!< The settings of the image generator of the provider.
    struct Settings
    {
        uint32_t    width       { 0u }; //!< Image width in pixels.
        uint32_t    height      { 0u }; //!< Image height in pixels.
        uint32_t    lines       { 0u }; //!< Lines in one image block.
        uint32_t    pixelTime   { 0u }; //!< Time of one pixel in nanoseconds, 0 means full speed.
        uint32_t    channels    { 0u }; //!< Number of channels.
    };

    //!< The counters of one measuring window.
    struct Tick
    {
        Clock::time_point   end     { };    //!< The end of the window.
        uint64_t            windowNs{ 0u }; //!< The length of the window in nanoseconds.
        uint64_t            blocks  { 0u }; //!< Image blocks delivered to the client.
        uint64_t            bytes   { 0u }; //!< Bytes of the delivered image blocks.
        uint64_t            netMsgs { 0u }; //!< Messages received by the connection.
        uint64_t            netBytes{ 0u }; //!< Bytes received by the connection.
    };

    //!< The rates the settings produce when the provider keeps its schedule.
    struct Expected
    {
        uint32_t    blockBytes  { 0u };     //!< Size of a full image block in bytes.
        bool        limited     { false };  //!< False if the pixel time is 0, then there is no expected rate.
        double      msgPerSec   { 0.0 };    //!< Expected image blocks per second.
        double      bytesPerSec { 0.0 };    //!< Expected bytes of image blocks per second.
    };

    //!< The name of the files without the date and the extension.
    static constexpr std::string_view   FILE_TAG        { "datarate" };
    //!< The end of the name of the file with one row per test.
    static constexpr std::string_view   FILE_EXT        { ".csv" };
    //!< The end of the name of the file with one row per second.
    static constexpr std::string_view   SAMPLES_EXT     { "-samples.csv" };

    //!< The longest row of a file, the line end included.
    static constexpr uint32_t           MAX_ROW         { 512u };

    //!< The number of rows kept in memory before they are written.
    static constexpr uint32_t           SAMPLE_BUFFER   { 600u };

    //!< The number of seconds without data that ends a test.
    static constexpr uint32_t           IDLE_SECONDS    { 3u };

private:
    //!< The kind of a row. Normal rows, and Zero rows followed by data, count in the summary of a test.
    enum class Flag : uint8_t
    {
          Normal    //!< A complete second with data.
        , Start     //!< The first second of a test, partly without data.
        , Zero      //!< A second without data.
        , Edge      //!< A part of a second, measured when the test ended.
        , End       //!< The last second with data of a test, partly without data.
    };

    //!< One row of the rate file.
    struct Sample
    {
        Tick        tick    { };            //!< The counters of the window.
        Settings    settings{ };            //!< The settings of the test.
        uint32_t    test    { 0u };         //!< The number of the test.
        Flag        flag    { Flag::Normal };
    };

    //!< Mean, variance and range of a value, updated one value at a time.
    struct Stats
    {
        uint32_t    count   { 0u };
        double      mean    { 0.0 };
        double      m2      { 0.0 };
        double      minimum { 0.0 };
        double      maximum { 0.0 };

        inline void add(double value);
        [[nodiscard]]
        inline double stddev() const;
        [[nodiscard]]
        inline double cv_percent() const;
    };

    //!< The state of the running test.
    struct Test
    {
        uint32_t            id          { 0u };
        bool                active      { false };
        char                stamp[24]   { };        //!< The local date and time the test started, YYYY-MM-DD HH:MM:SS.mmm.
        Settings            settings    { };
        Expected            expected    { };
        Clock::time_point   begin       { };
        Clock::time_point   end         { };
        uint32_t            idleLimit   { IDLE_SECONDS };
        uint32_t            zeroRun     { 0u };     //!< Seconds without data since the last data.
        uint32_t            stalls      { 0u };     //!< Seconds without data followed by data again.
        bool                pending     { false };  //!< True if the last second with data is not counted yet.
        double              pendingMsg  { 0.0 };    //!< Image blocks per second of the pending second.
        double              pendingBytes{ 0.0 };    //!< Bytes per second of the pending second.
        Stats               msgRate     { };
        Stats               byteRate    { };
    };

//////////////////////////////////////////////////////////////////////////
// Constructor / destructor
//////////////////////////////////////////////////////////////////////////
public:
    RateRecorder();
    ~RateRecorder();

//////////////////////////////////////////////////////////////////////////
// Attributes and operations
//////////////////////////////////////////////////////////////////////////
public:

    /**
     * \brief   Returns the path of the files without the extension.
     * \param   mode    Single or PerSettings. With PerSettings the settings are added to it.
     * \param   name    The name given by the user, empty for the default name with the date.
     **/
    [[nodiscard]]
    static areg::String make_base(FileMode mode, const areg::String & name);

    /**
     * \brief   Starts recording. With Single the files are opened at once, with PerSettings
     *          when the first test of new settings begins.
     * \param   mode    Single or PerSettings.
     * \param   base    The path of the files without the extension, see make_base().
     * \return  Returns true if recording started. Returns false if it was already
     *          recording, or if a file could not be opened.
     **/
    bool start(FileMode mode, const areg::String & base);

    /**
     * \brief   Ends the test, writes the buffered rows and closes the files.
     *          Does nothing if it is not recording.
     * \param   tick    The counters since the last second, written as the last row of the test.
     **/
    void stop(const Tick & tick);

    /**
     * \brief   Switches the file with one row per second on or off.
     * \param   enable  True to write a row per second as well.
     * \return  Returns false if the file could not be opened.
     **/
    bool set_samples(bool enable);

    /**
     * \brief   Ends the test, because the settings changed.
     * \param   tick    The counters since the last second, written as the last row of the test.
     **/
    void end_test(const Tick & tick);

    /**
     * \brief   Sets the settings of the next test.
     * \param   settings    The settings of the image generator.
     **/
    void set_settings(const Settings & settings);

    /**
     * \brief   Adds the counters of one second.
     * \param   tick    The counters of the second.
     **/
    void add_tick(const Tick & tick);

    /**
     * \brief   Returns true if it is recording.
     **/
    [[nodiscard]]
    inline bool is_recording() const;

    /**
     * \brief   Returns true if a test is running.
     **/
    [[nodiscard]]
    inline bool is_test_active() const;

    /**
     * \brief   Returns the number of the last test, 0 if no test started yet.
     **/
    [[nodiscard]]
    inline uint32_t test_id() const;

    /**
     * \brief   Returns the path of the file with one row per test, empty while no file is open.
     **/
    [[nodiscard]]
    inline const areg::String & summary_path() const;

    /**
     * \brief   Returns the path of the file with one row per second, empty while no file is open.
     **/
    [[nodiscard]]
    inline const areg::String & samples_path() const;

    /**
     * \brief   Returns true if a row per second is written as well.
     **/
    [[nodiscard]]
    inline bool samples_enabled() const;

    /**
     * \brief   Returns the way the files are chosen.
     **/
    [[nodiscard]]
    inline FileMode file_mode() const;

    /**
     * \brief   Returns the path of the files without the extension, as given to start().
     **/
    [[nodiscard]]
    inline const areg::String & base() const;

    /**
     * \brief   Returns the path of the last file that could not be opened, empty if none.
     **/
    [[nodiscard]]
    inline const areg::String & failed_path() const;

    /**
     * \brief   Returns the rates the settings produce.
     * \param   settings    The settings of the image generator.
     **/
    [[nodiscard]]
    static Expected expected(const Settings & settings);

//////////////////////////////////////////////////////////////////////////
// Hidden methods
//////////////////////////////////////////////////////////////////////////
private:

    //!< Starts a test, with PerSettings opens the files of the settings first. Returns false if that failed.
    bool _begin_test(const Tick & tick);

    //!< Opens the files of the given base. Files that are open already stay open.
    bool _open_files(const areg::String & base);

    //!< Writes the buffered rows and closes the files.
    void _close_files();

    //!< Opens a file for appending, a new or empty file gets the header first.
    static bool _open_append(areg::File & file, const areg::String & path, std::string_view header);

    void _finish_test();

    void _push(const Tick & tick, Flag flag);

    void _flush(bool keepLast);

    void _write_summary();

    [[nodiscard]]
    double _seconds(const Clock::time_point & when) const;

//////////////////////////////////////////////////////////////////////////
// Member variables
//////////////////////////////////////////////////////////////////////////
private:
    bool                mRecording;     //!< True while recording.
    FileMode            mFileMode;      //!< The way the files are chosen.
    bool                mSamplesOn;     //!< True if a row per second is written.
    areg::String        mBase;          //!< The path of the files without the extension.
    areg::String        mFailedPath;    //!< The last file that could not be opened.
    areg::String        mOpenBase;      //!< The path without the extension of the open files.
    Clock::time_point   mStarted;       //!< The time the recording started.
    Settings            mSettings;      //!< The settings for the next test.
    Test                mTest;          //!< The running or the last test.
    std::vector<Sample> mSamples;       //!< The rows not written yet.
    std::vector<char>   mText;          //!< The rows are formatted here and written at once.
    areg::File          mRateFile;      //!< The file with one row per second.
    areg::File          mSummaryFile;   //!< The file with one row per test.
    areg::String        mRatePath;      //!< The path of the rate file.
    areg::String        mSummaryPath;   //!< The path of the summary file.

//////////////////////////////////////////////////////////////////////////
// Forbidden calls
//////////////////////////////////////////////////////////////////////////
private:
    AREG_NOCOPY_NOMOVE(RateRecorder);
};

//////////////////////////////////////////////////////////////////////////
// RateRecorder class inline methods
//////////////////////////////////////////////////////////////////////////

inline bool RateRecorder::is_recording() const
{
    return mRecording;
}

inline bool RateRecorder::is_test_active() const
{
    return mTest.active;
}

inline uint32_t RateRecorder::test_id() const
{
    return mTest.id;
}

inline const areg::String & RateRecorder::summary_path() const
{
    return mSummaryPath;
}

inline const areg::String & RateRecorder::samples_path() const
{
    return mRatePath;
}

inline bool RateRecorder::samples_enabled() const
{
    return mSamplesOn;
}

inline RateRecorder::FileMode RateRecorder::file_mode() const
{
    return mFileMode;
}

inline const areg::String & RateRecorder::base() const
{
    return mBase;
}

inline const areg::String & RateRecorder::failed_path() const
{
    return mFailedPath;
}
