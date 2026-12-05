/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        aregextend/console/private/win32/ConsoleTerminalWin32.cpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, the Windows part of the console: virtual terminal modes,
 *              the terminal size and the reading of keys.
 ************************************************************************/

/************************************************************************
 * Include files.
 ************************************************************************/
#include "aregextend/console/private/ConsoleTerminal.hpp"

#ifdef _WIN32

#ifndef WIN32_LEAN_AND_MEAN
    #define WIN32_LEAN_AND_MEAN
#endif  // WIN32_LEAN_AND_MEAN
#ifndef NOMINMAX
    #define NOMINMAX
#endif // !NOMINMAX
#include <Windows.h>

#include <atomic>


#ifndef ENABLE_VIRTUAL_TERMINAL_PROCESSING
    #define ENABLE_VIRTUAL_TERMINAL_PROCESSING  0x0004
#endif  // ENABLE_VIRTUAL_TERMINAL_PROCESSING
#ifndef ENABLE_VIRTUAL_TERMINAL_INPUT
    #define ENABLE_VIRTUAL_TERMINAL_INPUT       0x0200
#endif  // ENABLE_VIRTUAL_TERMINAL_INPUT

namespace {

    using areg::ext::terminal::KeyRead;

    //!< The output mode of the console before the setup.
    DWORD       _outMode        { 0u };
    //!< True if the output mode was changed by the setup.
    bool        _outModeSet     { false };
    //!< The input mode of the console before the setup.
    DWORD       _inMode         { 0u };
    //!< True if the input is read key by key, without echo.
    bool        _keysMode       { false };
    //!< True if the control handler is installed.
    bool        _handlerSet     { false };
    //!< The auto reset event that wakes the thread waiting for input.
    HANDLE      _wakeEvent      { nullptr };
    //!< The number of input records read from the console at once.
    constexpr DWORD MAX_RECORDS { 16u };
    //!< The input records read from the console and not handled yet.
    INPUT_RECORD _records[MAX_RECORDS] { };
    uint32_t    _recordsUsed    { 0u };
    uint32_t    _recordsRead    { 0u };
    //!< The bytes of one key press not handled yet.
    char        _keys[4]        { };
    uint32_t    _keysUsed       { 0u };
    uint32_t    _keysRead       { 0u };

    //!< True if interrupt() was called while there is no wake event, and no read returned it yet.
    std::atomic<bool> _interrupted  { false };
    //!< The time in milliseconds between two checks of the input when the wake event or the pipe watcher is missing.
    constexpr DWORD WAKE_CHECK_MS   { 100u };

    //!< The kind of an input that is not read key by key.
    enum class InputKind : uint8_t
    {
          File  //!< A file or a device that never waits: read directly.
        , Pipe  //!< A pipe: the watcher waits for data.
        , Line  //!< The console in its line mode: the watcher reads one line.
    };

    //!< The kind of the input that is not read key by key.
    InputKind   _inputKind      { InputKind::File };
    //!< The bytes of the pipe that can be read without waiting.
    DWORD       _pipeReady      { 0u };

    //!< The size of the buffer for one line of the console in its line mode.
    constexpr DWORD LINE_BUFFER_SIZE { 256u };
    //!< The line read by the watcher from the console in its line mode.
    char        _line[LINE_BUFFER_SIZE] { };
    //!< The number of bytes the watcher put into the line.
    std::atomic<DWORD> _lineSize { 0u };
    //!< The end and the read position of the line being returned.
    DWORD       _lineEnd        { 0u };
    DWORD       _lineRead       { 0u };

    // The watcher is a thread that waits until a pipe has data without reading it,
    // or reads one line of the console. It is started once and kept for the life of the process.

    //!< The auto reset event that asks the watcher to wait or to read once.
    HANDLE      _watchRequest   { nullptr };
    //!< The auto reset event that the watcher sets when it has data or the input ended.
    HANDLE      _watchDone      { nullptr };
    //!< True if the watcher is asked to read a line, false to wait for data in a pipe.
    std::atomic<bool> _watchLine { false };
    //!< True if the watcher thread runs.
    bool        _watchRunning   { false };
    //!< True if the watcher was asked to wait and its answer was not taken yet.
    bool        _watchPending   { false };
    //!< The input the watcher waits on.
    std::atomic<HANDLE> _watchInput { nullptr };
    //!< The input that ended in the last wait of the watcher, null if it had data.
    std::atomic<HANDLE> _watchEnded { nullptr };
    //!< The stack size of the watcher thread.
    constexpr SIZE_T WATCH_STACK_SIZE { 64u * 1024u };

    inline bool _is_valid(HANDLE handle) noexcept
    {
        return (handle != nullptr) && (handle != INVALID_HANDLE_VALUE);
    }

    //!< Returns true if a wake was requested, and clears the request.
    bool _take_wake() noexcept
    {
        if (_wakeEvent != nullptr)
            return (::WaitForSingleObject(_wakeEvent, 0u) == WAIT_OBJECT_0);

        return _interrupted.exchange(false);
    }

    //!< Each time it is asked to, waits for data in a pipe with a read of zero bytes, or reads one line of the console.
    DWORD WINAPI _watch_input(LPVOID /*arg*/)
    {
        while (::WaitForSingleObject(_watchRequest, INFINITE) == WAIT_OBJECT_0)
        {
            HANDLE input{ _watchInput.load(std::memory_order_acquire) };
            DWORD count{ 0u };
            bool ready{ false };
            if (_watchLine.load(std::memory_order_acquire))
            {
                ready = (::ReadFile(input, _line, LINE_BUFFER_SIZE, &count, nullptr) != FALSE) && (count != 0u);
                _lineSize.store(ready ? count : 0u, std::memory_order_release);
            }
            else
            {
                char none{ 0 };
                ready = (::ReadFile(input, &none, 0u, &count, nullptr) != FALSE) || (::GetLastError() == ERROR_MORE_DATA);
            }

            _watchEnded.store(ready ? nullptr : input, std::memory_order_release);
            ::SetEvent(_watchDone);
        }

        return 0u;
    }

    //!< Starts the watcher if it does not run yet. Returns true if it runs.
    bool _start_watcher() noexcept
    {
        if (_watchRunning)
            return true;

        if (_watchRequest == nullptr)
            _watchRequest = ::CreateEventW(nullptr, FALSE, FALSE, nullptr);
        if (_watchDone == nullptr)
            _watchDone = ::CreateEventW(nullptr, FALSE, FALSE, nullptr);

        if ((_watchRequest != nullptr) && (_watchDone != nullptr))
        {
            HANDLE thread{ ::CreateThread(nullptr, WATCH_STACK_SIZE, &_watch_input, nullptr, STACK_SIZE_PARAM_IS_A_RESERVATION, nullptr) };
            if (thread != nullptr)
            {
                ::CloseHandle(thread);
                _watchRunning = true;
            }
        }

        return _watchRunning;
    }

    //!< Waits until the pipe has data, or a line of the console was read, or a wake is requested.
    KeyRead _wait_input(HANDLE hIn) noexcept
    {
        const bool line{ _inputKind == InputKind::Line };
        bool recheck{ false };
        while (line ? (_lineRead == _lineEnd) : (_pipeReady == 0u))
        {
            if (_watchPending && (_watchInput.load(std::memory_order_relaxed) != hIn) && (::WaitForSingleObject(_watchDone, 0u) == WAIT_OBJECT_0))
                _watchPending = false;

            const bool watched{ _watchRunning && (recheck == false) && ((_watchPending == false) || (_watchInput.load(std::memory_order_relaxed) == hIn)) };
            if (line && (watched == false))
            {
                if ((_wakeEvent == nullptr) && _interrupted.exchange(false))
                    return KeyRead::Interrupted;

                DWORD count{ 0u };
                if ((::ReadFile(hIn, _line, LINE_BUFFER_SIZE, &count, nullptr) == FALSE) || (count == 0u))
                    return KeyRead::Closed;

                _lineEnd = count;
                _lineRead = 0u;
                break;
            }

            if (watched && (_watchPending == false))
            {
                _watchLine.store(line, std::memory_order_relaxed);
                _watchInput.store(hIn, std::memory_order_release);
                _watchPending = true;
                ::SetEvent(_watchRequest);
            }

            HANDLE handles[2]{ _wakeEvent, _watchDone };
            const DWORD count{ (_wakeEvent != nullptr ? 1u : 0u) + (watched ? 1u : 0u) };
            const DWORD timeout{ ((_wakeEvent != nullptr) && watched) ? INFINITE : WAKE_CHECK_MS };
            if ((_wakeEvent == nullptr) && _interrupted.exchange(false))
                return KeyRead::Interrupted;

            DWORD waited{ WAIT_TIMEOUT };
            if (count != 0u)
                waited = ::WaitForMultipleObjects(count, handles + (_wakeEvent != nullptr ? 0u : 1u), FALSE, timeout);
            else
                ::Sleep(timeout);

            if (waited == WAIT_TIMEOUT)
            {
                if (watched)
                    continue;
            }
            else if ((_wakeEvent != nullptr) && (waited == WAIT_OBJECT_0))
            {
                return KeyRead::Interrupted;
            }
            else if (watched && (waited == (WAIT_OBJECT_0 + count - 1u)))
            {
                _watchPending = false;
                if (_watchEnded.load(std::memory_order_acquire) == hIn)
                    return KeyRead::Closed;

                if (line)
                {
                    _lineEnd = _lineSize.load(std::memory_order_acquire);
                    _lineRead = 0u;
                    continue;
                }
            }
            else
            {
                return KeyRead::Closed;
            }

            DWORD available{ 0u };
            if (::PeekNamedPipe(hIn, nullptr, 0u, nullptr, &available, nullptr) == FALSE)
            {
                if (::GetLastError() == ERROR_BROKEN_PIPE)
                    return KeyRead::Closed;

                available = (watched ? 1u : 0u);
            }

            _pipeReady = available;
            recheck = (available == 0u) && watched;
        }

        return KeyRead::Byte;
    }

    //!< Reads one byte of an input that is not read key by key: a pipe, a file or the console in its line mode.
    KeyRead _read_redirected(HANDLE hIn, char& ch) noexcept
    {
        if (_take_wake())
            return KeyRead::Interrupted;

        if (_inputKind != InputKind::File)
        {
            const KeyRead ready{ _wait_input(hIn) };
            if (ready != KeyRead::Byte)
                return ready;

            if (_inputKind == InputKind::Line)
            {
                ch = _line[_lineRead++];
                return KeyRead::Byte;
            }
        }

        DWORD count{ 0u };
        const BOOL read{ ::ReadFile(hIn, &ch, 1u, &count, nullptr) };
        if (((read == FALSE) && (::GetLastError() != ERROR_MORE_DATA)) || (count != 1u))
        {
            _pipeReady = 0u;
            return KeyRead::Closed;
        }

        if (_pipeReady != 0u)
            --_pipeReady;

        return KeyRead::Byte;
    }

    //!< Restores the console modes and shows the cursor.
    void _restore_modes() noexcept
    {
        if (_keysMode)
        {
            ::SetConsoleMode(::GetStdHandle(STD_INPUT_HANDLE), _inMode);
            _keysMode = false;
        }

        if (_outModeSet)
        {
            HANDLE hOut{ ::GetStdHandle(STD_OUTPUT_HANDLE) };
            constexpr char show[]{ "\x1B[?25h" };
            DWORD written{ 0u };
            ::WriteConsoleA(hOut, show, static_cast<DWORD>(sizeof(show) - 1u), &written, nullptr);
            ::SetConsoleMode(hOut, _outMode);
            _outModeSet = false;
        }
    }

    //!< Sets the bytes of one press of a key. Arrows, Home, End and Delete become escape sequences.
    void _set_key(const KEY_EVENT_RECORD& key) noexcept
    {
        const WCHAR wch{ key.uChar.UnicodeChar };
        if (wch != 0)
        {
            if (wch < 0x80)
                _keys[_keysUsed++] = static_cast<char>(wch);

            return;
        }

        char final{ 0 };
        switch (key.wVirtualKeyCode)
        {
        case VK_UP:     final = 'A'; break;
        case VK_DOWN:   final = 'B'; break;
        case VK_RIGHT:  final = 'C'; break;
        case VK_LEFT:   final = 'D'; break;
        case VK_HOME:   final = 'H'; break;
        case VK_END:    final = 'F'; break;
        case VK_DELETE: final = '~'; break;
        default:        return;
        }

        _keys[_keysUsed++] = '\x1B';
        _keys[_keysUsed++] = '[';
        if (final == '~')
            _keys[_keysUsed++] = '3';
        _keys[_keysUsed++] = final;
    }

    //!< Takes one press of the next read key. A key repeated several times stays for the next press.
    void _take_key() noexcept
    {
        _keysUsed = 0u;
        _keysRead = 0u;
        INPUT_RECORD& record{ _records[_recordsRead] };
        if ((record.EventType == KEY_EVENT) && (record.Event.KeyEvent.bKeyDown != FALSE))
        {
            _set_key(record.Event.KeyEvent);
            if (record.Event.KeyEvent.wRepeatCount > 1u)
            {
                --record.Event.KeyEvent.wRepeatCount;
                return;
            }
        }

        ++_recordsRead;
    }

    //!< Restores the console before Ctrl+C, Ctrl+Break or closing ends the process.
    BOOL WINAPI _on_control(DWORD /*type*/)
    {
        _restore_modes();
        return FALSE;
    }

} // namespace

namespace areg::ext::terminal {

bool open(int (&pipe)[2]) noexcept
{
    pipe[0] = -1;
    pipe[1] = -1;

    HANDLE hOut{ ::GetStdHandle(STD_OUTPUT_HANDLE) };
    DWORD mode{ 0u };
    if (_is_valid(hOut) && (::GetConsoleMode(hOut, &mode) != FALSE))
    {
        _outMode    = mode;
        _outModeSet = (::SetConsoleMode(hOut, mode | ENABLE_PROCESSED_OUTPUT | ENABLE_VIRTUAL_TERMINAL_PROCESSING) != FALSE);
    }

    HANDLE hIn{ ::GetStdHandle(STD_INPUT_HANDLE) };
    if (_outModeSet && _is_valid(hIn) && (::GetConsoleMode(hIn, &_inMode) != FALSE))
    {
        const DWORD keysMode{ (_inMode & ~static_cast<DWORD>(ENABLE_LINE_INPUT | ENABLE_ECHO_INPUT)) | ENABLE_PROCESSED_INPUT };
        _keysMode = (::SetConsoleMode(hIn, keysMode | ENABLE_VIRTUAL_TERMINAL_INPUT) != FALSE) || (::SetConsoleMode(hIn, keysMode) != FALSE);
    }

    if (_outModeSet)
    {
        _handlerSet = (::SetConsoleCtrlHandler(&_on_control, TRUE) != FALSE);
    }

    _wakeEvent = ::CreateEventW(nullptr, FALSE, FALSE, nullptr);
    _inputKind = InputKind::File;
    if ((_keysMode == false) && _is_valid(hIn))
    {
        const DWORD type{ ::GetFileType(hIn) };
        DWORD inMode{ 0u };
        if (type == FILE_TYPE_PIPE)
            _inputKind = InputKind::Pipe;
        else if ((type == FILE_TYPE_CHAR) && (::GetConsoleMode(hIn, &inMode) != FALSE))
            _inputKind = InputKind::Line;
    }

    if (_inputKind != InputKind::File)
    {
        static_cast<void>(_start_watcher());
    }

    _interrupted.store(false);
    _pipeReady = 0u;
    _recordsUsed = 0u;
    _recordsRead = 0u;
    _keysUsed = 0u;
    _keysRead = 0u;
    return _outModeSet;
}

void close(int (&pipe)[2]) noexcept
{
    if (_handlerSet)
    {
        ::SetConsoleCtrlHandler(&_on_control, FALSE);
        _handlerSet = false;
    }

    _restore_modes();
    if (_wakeEvent != nullptr)
    {
        ::CloseHandle(_wakeEvent);
        _wakeEvent = nullptr;
    }

    _interrupted.store(false);
    _inputKind = InputKind::File;
    _pipeReady = 0u;
    _recordsUsed = 0u;
    _recordsRead = 0u;
    _keysUsed = 0u;
    _keysRead = 0u;
    pipe[0] = -1;
    pipe[1] = -1;
}

areg::Coord screen_size() noexcept
{
    CONSOLE_SCREEN_BUFFER_INFO info{};
    if (::GetConsoleScreenBufferInfo(::GetStdHandle(STD_OUTPUT_HANDLE), &info) == FALSE)
    {
        return areg::Coord{ 0, 0 };
    }

    return areg::Coord{ info.srWindow.Right - info.srWindow.Left + 1, info.srWindow.Bottom - info.srWindow.Top + 1 };
}

bool is_key_mode() noexcept
{
    return _keysMode;
}

KeyRead read_byte(int /*pipeFd*/, int timeoutMs, char& ch) noexcept
{
    HANDLE hIn{ ::GetStdHandle(STD_INPUT_HANDLE) };
    if (_keysMode == false)
    {
        return (timeoutMs >= 0 ? KeyRead::Timeout : _read_redirected(hIn, ch));
    }

    while (_keysRead == _keysUsed)
    {
        if (_recordsRead != _recordsUsed)
        {
            _take_key();
            continue;
        }

        HANDLE handles[2]{ _wakeEvent, hIn };
        const DWORD count{ _wakeEvent != nullptr ? 2u : 1u };
        const bool recheck{ (count == 1u) && (timeoutMs < 0) };
        if (recheck && _interrupted.exchange(false))
        {
            return KeyRead::Interrupted;
        }

        const DWORD timeout{ recheck ? WAKE_CHECK_MS : (timeoutMs >= 0 ? static_cast<DWORD>(timeoutMs) : INFINITE) };
        const DWORD waited{ ::WaitForMultipleObjects(count, handles + (2u - count), FALSE, timeout) };
        if (waited == WAIT_TIMEOUT)
        {
            if (recheck)
                continue;

            return KeyRead::Timeout;
        }
        else if ((count == 2u) && (waited == WAIT_OBJECT_0))
        {
            return KeyRead::Interrupted;
        }
        else if (waited != (WAIT_OBJECT_0 + count - 1u))
        {
            return KeyRead::Closed;
        }

        DWORD read{ 0u };
        if ((::ReadConsoleInputW(hIn, _records, MAX_RECORDS, &read) == FALSE) || (read == 0u))
        {
            return KeyRead::Closed;
        }

        _recordsUsed = static_cast<uint32_t>(read);
        _recordsRead = 0u;
    }

    ch = _keys[_keysRead++];
    return KeyRead::Byte;
}

void interrupt(const int (& /*pipe*/)[2]) noexcept
{
    if (_wakeEvent != nullptr)
    {
        ::SetEvent(_wakeEvent);
    }
    else
    {
        _interrupted.store(true);
    }
}

void clear_interrupt(const int (& /*pipe*/)[2]) noexcept
{
    _interrupted.store(false);
    if (_wakeEvent != nullptr)
    {
        ::ResetEvent(_wakeEvent);
    }
}

} // namespace areg::ext::terminal

#endif  // _WIN32
