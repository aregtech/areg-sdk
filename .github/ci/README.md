# CI scheduling and caches

GitHub Actions has no job-priority setting. Matrix order controls job creation,
not guaranteed execution order when workflows share runner limits.

`cmake-matrix.json` remains the configuration source: pull requests and manual
runs select all 22 configurations; master selects the seven marked `master: true`.
The planner partitions them exactly once:

| Group | Selection | Maximum simultaneous jobs |
|---|---|---:|
| Test-running | `test: ON`, without `norun: ON` | 8 |
| Linux build-only | Remaining `ubuntu-latest` configurations | 2 |
| Windows build-only | Remaining `windows-latest` configurations | 2 |

These are resource caps, not a global priority guarantee. They limit CMake's
interference with Coverage, Sanitizers, CodeQL and agent integration builds,
without waiting for another workflow to finish. A cap can delay an individual
CMake configuration; compare total elapsed time across workflows, not only CMake.
The former admission pollers occupied two runners while waiting and coordinated
only CMake. They and their API permission are removed.

All actual build configurations, unit tests, examples, benchmarks, stress
repetitions, artifacts and existing check names remain. Only the two artificial
waiting jobs disappear. Build steps still share a YAML anchor; `CMake result`
covers every workload group. Unknown build-only runner labels fail planning
instead of silently dropping a configuration.

CodeQL cancels superseded pull-request runs; scheduled, manual and master scans
remain independent. Analysis has a 90-minute bound and still traces the complete
default build. No compiler cache is used in CodeQL.

## Compiler and download caches

The local `compiler-cache` action installs ccache for GCC/Clang Makefile and Ninja
builds on Linux and macOS: the release binary of a pinned version, checked by its
SHA-256, with apt or Homebrew only when the download fails. It is used by CMake's test-running configurations,
Coverage, Sanitizers, the x86/mixed-bitness build and Linux agent integrations.
Visual Studio builds and native Windows/Cygwin compiler outputs are not cached:
Visual Studio does not use CMake's compiler-launcher interface, and Cygwin's
packaged ccache is an older implementation not enabled for coverage.

Each workflow/configuration has a separate cache prefix including OS and runner
architecture, a 512 MB limit and a new snapshot key per run/attempt. An earlier
snapshot is restored on a subsequent run. ccache checks compiler content, flags
and headers; directory hashing remains enabled. No sloppiness, debug-path
rewriting or compiler masquerading is enabled. Existing instrumentation,
optimization flags and build generators are unchanged.

Only ccache's compiler outputs are saved, not CMake build trees, executables,
test results or `.gcda` execution counters. Coverage still starts in a fresh
tree and resets counters between unit tests and examples. Compilation cache
statistics are logged in CMake, Coverage, Sanitizers and Platforms jobs.
GitHub's repository-wide cache quota and eviction still apply; a miss performs
the normal complete build. A full Debug build with tests and examples compiles
610 objects, 913 MB raw and about 236 MB compressed, so the snapshots of one run
take roughly 5-6.5 GB of the 10 GB quota. Eviction is least recently used: the
latest snapshot of each configuration survives until the next run, while older
snapshots and CodeQL's TRAP caches are evicted first. Cold installation/transfer overhead and warm-hit
benefits must be measured on hosted runners, not assumed.

Cygwin packages are not cached. Most of the install time is extraction and
post-install scripts, which a cache of the archives does not shorten.

## Preinstalled tools

Java comes from the runner image, which carries every LTS JDK and sets `JAVA_HOME`
to its default; no workflow downloads one. The CMake leg marked `java: 17` switches
to the image's `JAVA_HOME_17_X64`, the code generator's minimum, and fails if the
image no longer has it.

## Host setup

Every job sets up its host through the local `setup-host` action, with only the
options it needs; configure, build and test commands stay in the job.

| Input | Effect |
|---|---|
| `python` | `actions/setup-python` with that version, taken from the image's tool cache |
| `apt-packages`, `apt-architecture` | Linux: adds the dpkg architecture, installs from the image's package lists and refreshes them only when that fails |
| `cygwin-packages` | Windows: Cygwin in `C:\cygwin`, `PATH` narrowed to Cygwin, the image's Java and Windows, the libuv1 and cygxml2-2 pins |
| `msvc-env` | Windows: the `vcvars64` environment of the installed Visual Studio, with its own LLVM first on `PATH` |

One Windows rule: every job compiles with the installed Visual Studio. Visual
Studio generator and MSBuild jobs get it from MSBuild; Ninja jobs (coverage,
sanitizers) get it from `msvc-env`. No job depends on the order of the image's
`PATH`, where a standalone LLVM comes first, and no Visual Studio version is
named. An input a runner cannot serve fails the step.

A planner whose workflow uses a local action re-runs on a change to that action;
`tests/units/test_ci_plans.py` checks it.

## Path decisions and failure evidence

All eight path planners call `tools/intern/ci-changes.sh`. It completes the Git
diff before matching paths, so an early match cannot make Git fail with SIGPIPE
under Bash `pipefail`. Diff and expression errors fail the planner, rather than
returning a successful skip. Agent integrations include root/nested CMake files
and third-party build dependencies. The agent-docs planner also sets `docs` when
any `.md` changes: a document-only change runs only the job that checks the
documented paths and commands.

Unit tests in CMake and Platforms run after a successful build even if the
examples fail. CMake benchmarks and Platforms' mixed-bitness check are also
independently guarded by their prerequisite builds. Failures still fail CI.
Tests remain serial and stress counts are unchanged; parallel execution requires
a separate shared-file/port isolation audit.

Run the planner regressions from the repository root:

```text
python tests/units/test_ci_plans.py
```

They execute the actual planner shell fragments against large relevant and
irrelevant diffs, failed diffs, invalid expressions and manual events. CMake's
invariant job runs them too.

## Coverage tool setup

Cygwin uses Python 3.12 and `python312-lxml=6.1.3-1`. The later `6.1.3-2` binary
imports `cygxml2-16.dll`, which the current stable libxml2 packages do not supply;
the pinned binary imports the available `cygxml2-2.dll`. The workflow verifies
the import, and the coverage regression suite checks XML/XSLT operations.
Revisit the pin only with a working, ABI-compatible package set.

gcovr remains pinned through `GCOVR_VERSION`. Pip's `--only-binary=lxml` accepts
the prebuilt Cygwin package or another platform's wheel, never a source build.
Python/libxml2/libxslt development headers are not requested.

The coverage driver converts Git Bash paths to native Windows drive paths before
passing them to Python, including history below `HOME`. Cygwin and other POSIX
paths remain unchanged. `tests/units/test_coverage_paths.py` checks default,
environment and explicit history directories. It is a local check of the driver;
no workflow runs it, so it can never stop a coverage job before the build.
