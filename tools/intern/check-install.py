#!/usr/bin/env python3
# -*- coding: ascii -*-
# ===========================================================================
#  This file is part of the Areg SDK
#  Copyright (c) 2017-2026, Aregtech (Artak Avetyan)
#  Contact: info[at]areg.tech
#  Website: https://www.areg.tech
# ===========================================================================
"""
Checks an installed Areg package the way a user meets it.

1. The installed files: package config, headers, libraries, tools, service files,
   agent documents and the code generator.
2. The example shipped in 'share/areg/example' is configured with find_package(areg),
   built and run. With '--build-dir', the example uses the generator, platform, toolset
   and compiler of that Areg build, so that the consumer matches the installed binaries.
3. 'mtrouter' and 'logcollector' start from the installation and stop on '--quit'.

Usage:
    python3 tools/intern/check-install.py --prefix <install dir> [--config Release]
                                          [--build-dir <areg build dir>] [--work <dir>]

Exit code 0 when every check passes, 1 otherwise.
"""

import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time

PASSED = []
FAILED = []


def report(ok, text):
    (PASSED if ok else FAILED).append(text)
    print(("PASS  " if ok else "FAIL  ") + text, flush=True)


def tool_suffix():
    system = platform.system()
    if system == "Windows" or system.startswith("CYGWIN") or system.startswith("MINGW"):
        return ".exe"
    return ""


def read_cache(build_dir):
    """Returns the CMake cache entries of a build directory as a dictionary."""
    entries = {}
    path = os.path.join(build_dir, "CMakeCache.txt")
    if not os.path.isfile(path):
        return entries
    with open(path, encoding="utf-8", errors="replace") as cache:
        for line in cache:
            match = re.match(r"^([A-Za-z0-9_]+):[A-Z]+=(.*)$", line.rstrip("\r\n"))
            if match:
                entries[match.group(1)] = match.group(2)
    return entries


def consumer_arguments(build_dir):
    """The configure arguments that give the example the toolchain of the Areg build."""
    if not build_dir:
        return []
    cache = read_cache(build_dir)
    args = []
    generator = cache.get("CMAKE_GENERATOR", "")
    if generator:
        args += ["-G", generator]
    if generator.startswith("Visual Studio"):
        if cache.get("CMAKE_GENERATOR_PLATFORM"):
            args += ["-A", cache["CMAKE_GENERATOR_PLATFORM"]]
        if cache.get("CMAKE_GENERATOR_TOOLSET"):
            args += ["-T", cache["CMAKE_GENERATOR_TOOLSET"]]
    else:
        for key in ("CMAKE_CXX_COMPILER", "CMAKE_C_COMPILER", "CMAKE_TOOLCHAIN_FILE"):
            if cache.get(key):
                args.append("-D%s=%s" % (key, cache[key]))
    return args


def check_files(prefix, suffix):
    share = os.path.join(prefix, "share", "areg")
    expected = [
        os.path.join(share, "areg-config.cmake"),
        os.path.join(share, "areg-config-version.cmake"),
        os.path.join(share, "areg-targets.cmake"),
        os.path.join(share, "areg.init"),
        os.path.join(share, "example", "CMakeLists.txt"),
        os.path.join(share, "sdk", "AGENTS.md"),
        os.path.join(share, "sdk", "docs", "agent"),
        os.path.join(share, "sdk", "tools", "schema"),
        os.path.join(prefix, "include", "areg", "base", "String.hpp"),
        os.path.join(prefix, "tools", "areg", "codegen.jar"),
        os.path.join(prefix, "tools", "areg", "config", "areg.init"),
        os.path.join(prefix, "tools", "areg", "mtrouter" + suffix),
        os.path.join(prefix, "tools", "areg", "logcollector" + suffix),
        os.path.join(prefix, "tools", "areg", "logobserver" + suffix),
    ]
    for path in expected:
        report(os.path.exists(path), "installed: " + os.path.relpath(path, prefix))

    empty = [os.path.relpath(path, prefix) for path, dirs, files in os.walk(prefix) if not dirs and not files]
    report(not empty, "no empty folder in the installation%s" % ((": " + ", ".join(empty[:5])) if empty else ""))

    service = os.path.join(share, "service")
    names = sorted(os.listdir(service)) if os.path.isdir(service) else []
    report(len(names) > 0, "service files installed: " + ", ".join(names))
    root = prefix.replace("\\", "/")
    for name in names:
        with open(os.path.join(service, name), encoding="utf-8", errors="replace") as text:
            content = text.read().replace("\\", "/")
        quoted = re.findall(r'"([^"]+)"', content) + re.findall(r"<string>([^<]+)</string>", content)
        named = [path for path in quoted if os.path.normcase(path).startswith(os.path.normcase(root))]
        missing = [path for path in named if not os.path.exists(path)]
        # A macOS uninstall script removes the launchd entry only and names no installed file.
        required = not (name.endswith(".sh") and ".uninstall." in name)
        report((len(named) > 0 or not required) and not missing,
               "service file %s names existing paths of the installation%s"
               % (name, (": missing " + ", ".join(missing)) if missing else ""))


def run_example(prefix, config, build_dir, work):
    source = os.path.join(work, "example")
    shutil.copytree(os.path.join(prefix, "share", "areg", "example"), source)
    build = os.path.join(source, "build")
    configure = ["cmake", "-S", source, "-B", build, "-DCMAKE_PREFIX_PATH=" + prefix,
                 "-DCMAKE_BUILD_TYPE=" + config] + consumer_arguments(build_dir)
    log = os.path.join(work, "example.log")
    with open(log, "w") as out:
        ok = subprocess.call(configure, stdout=out, stderr=subprocess.STDOUT) == 0
        ok = ok and subprocess.call(["cmake", "--build", build, "--config", config],
                                    stdout=out, stderr=subprocess.STDOUT) == 0
    if not ok:
        with open(log, encoding="utf-8", errors="replace") as text:
            print(text.read()[-4000:])
        report(False, "example: configure and build with find_package(areg), %s" % config)
        return
    report(True, "example: configure and build with find_package(areg), %s" % config)

    names = ("example.exe", "example")
    found = [os.path.join(root, name) for root, _, files in os.walk(build)
             for name in files if name in names and "CMakeFiles" not in root]
    if not found:
        report(False, "example: the binary is built")
        return
    env = dict(os.environ)
    env["PATH"] = os.path.join(prefix, "bin") + os.pathsep + env.get("PATH", "")
    result = subprocess.run([found[0]], env=env, capture_output=True, text=True, timeout=60)
    report(result.returncode == 0 and "Hello from Areg SDK" in result.stdout,
           "example: runs (exit %d)" % result.returncode)


def run_tool(prefix, name, suffix, work):
    tool = os.path.join(prefix, "tools", "areg", name + suffix)
    if not os.path.isfile(tool):
        report(False, "%s: start and stop with --quit (not installed)" % name)
        return
    with open(os.path.join(work, name + ".log"), "w") as out:
        process = subprocess.Popen([tool], cwd=os.path.dirname(tool), stdin=subprocess.PIPE,
                                   stdout=out, stderr=subprocess.STDOUT, text=True)
        time.sleep(3)
        running = process.poll() is None
        try:
            process.stdin.write("--quit\n")
            process.stdin.flush()
        except OSError:
            pass
        try:
            code = process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            code = None
    report(running and code == 0, "%s: started, stopped by --quit (exit %s)" % (name, code))


def main():
    parser = argparse.ArgumentParser(description="Checks an installed Areg package.")
    parser.add_argument("--prefix", required=True, help="the install directory")
    parser.add_argument("--config", default="Release", help="the configuration to build the example in")
    parser.add_argument("--build-dir", default="", help="the Areg build directory, to reuse its toolchain")
    parser.add_argument("--work", default="", help="the directory for the example build and logs")
    parser.add_argument("--no-tools", action="store_true", help="skip starting mtrouter and logcollector")
    args = parser.parse_args()

    prefix = os.path.abspath(args.prefix)
    build_dir = os.path.abspath(args.build_dir) if args.build_dir else ""
    work = os.path.abspath(args.work) if args.work else tempfile.mkdtemp(prefix="areg-install-check-")
    os.makedirs(work, exist_ok=True)
    suffix = tool_suffix()

    print("Areg package: %s, configuration %s, work directory %s" % (prefix, args.config, work), flush=True)
    check_files(prefix, suffix)
    run_example(prefix, args.config, build_dir, work)
    if not args.no_tools:
        run_tool(prefix, "mtrouter", suffix, work)
        run_tool(prefix, "logcollector", suffix, work)

    print("%d passed, %d failed" % (len(PASSED), len(FAILED)), flush=True)
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
