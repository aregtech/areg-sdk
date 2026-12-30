#!/usr/bin/env python3
"""The name a printed command calls Python by.

The name differs per system: python3 on Linux and macOS, python or only the py launcher
on Windows, where python3 may open the Microsoft Store instead. PYTHON is a name that
starts the interpreter this tool runs in, or the path of that interpreter.

Nothing here has a command line.
"""
import os
import shlex
import shutil
import sys


def _same_file(found, own):
    """True when both paths lead to one file. A Store alias cannot be opened: False."""
    try:
        return os.path.samefile(found, own)
    except OSError:
        return False


def command_name(own=None, windows=None, which=shutil.which):
    """The word or path that starts the interpreter 'own' from a shell."""
    own = sys.executable if own is None else own
    windows = os.name == 'nt' if windows is None else windows
    names = ('python', 'python3') if windows else ('python3', 'python')
    if not own:
        return names[0]
    for name in names:
        found = which(name)
        if found and _same_file(found, own):
            return name
    if not windows:
        return shlex.quote(own)
    path = own.replace(chr(92), '/')
    if ' ' not in path:
        return path
    # PowerShell takes a quoted path as a text, not as a command.
    return 'py' if which('py') else '"{}"'.format(path)


PYTHON = command_name()
