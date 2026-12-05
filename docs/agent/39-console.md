# A console application on areg

`areg` has no console: an application may be a service, a GUI, a library or a console
program. This page is for the last: reading a console command and
printing a result. Diagnostics stay in the log (`34-logging.md`).

---

## 1. Reading a quit command

A thread of its own reads the console; no component thread blocks on input. Both parts
are worksheet sections of the program's `main.cpp`, written in `bodies.txt`:

```text
== main_top_station
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <string>
#include <thread>

//! Reads the console: "quit" ends the program; end of input keeps it running.
void read_console()
{
    std::string line;
    while (std::getline(std::cin, line))
    {
        if (line == "quit")
        {
            quit_with(0);
            return;
        }
    }
}

== main_run_station
std::thread(read_console).detach();
std::atexit([]() { std::fflush(stdout); std::_Exit(areg::Application::stored_element(_exitCode).valInt.mElement); });
```

The command and its spellings are the application's choice; one program per section
pair. `quit_with()` and `_exitCode` come from the generated `main.cpp`.

- **End of input is not a quit request.** A process started without a terminal gets a
  stream nothing is written to, or one already at its end. A loop that quits when
  `getline` returns false ends the service within milliseconds; peers wait silently for a
  provider that is gone.
- **The `atexit` handler ends the process with its exit code** once `main()` returns.
  The reading thread is still blocked in `getline` and holds standard input; on Linux
  a normal exit and `std::fflush(nullptr)` wait for it forever. The handler flushes
  only `stdout`.

---

## 2. Printing a result

One line, one call. Each `<<` is a write of its own, so `std::cout << "bay " << n` from
two threads mixes their lines and a test matches neither; `std::printf("bay %u ready\n", n);`
is one.

`std::printf` needs no include in a component file the tools wrote: `areg/base/String.hpp` brings
`<cstdio>`. Output to a pipe is buffered; `std::fflush(stdout)` after a line a test waits for.
A `GLOBAL_INFO` line goes to the log file (`34-logging.md`), not to the console: what a
person reads is printed. A failure is logged with `GLOBAL_ERR` when the program
logs, otherwise printed as one line.

---

## 3. Testing it

A scenario writes the command with `stdin`, on the lead of a scenario of its own; any
other process reads it at once and quits before its peers are served. The scenario is
a block of the bodies call; a regeneration keeps it:

```text
== scenario quit
{"router": true, "timeout": 30, "procs": [{"binary": "myprovider", "lead": true, "stdin": ["quit"], "exit": 0}]}
```

`expect` matches what a process prints and what it logs. A process with no
`stdin` key gets its own standard input, which nothing writes to or closes.

---

## 4. A richer console: aregextend

`areg::ext::Console` (`aregextend/console/Console.hpp`, linked into every application)
prints at a 0-based position and reads a line with `wait_for_input(nullptr)`, thread safe;
without a terminal a print is a plain line. A reading thread stops on an empty string: end
of input, or `enable_console_input(false)`, which ends the waiting and every later read on
every platform; then join it. Call `uninitialize()` before exit.
