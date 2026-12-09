# Agentic Coding with Areg SDK
## How a coding agent builds correctly on a framework it has never seen

> **Scope:** this page is for developers and decision-makers who want to know what an AI
> coding agent can do with Areg, how it works, and what was measured. An agent building
> an application starts at [`AGENTS.md`](./../../AGENTS.md), not here. The latest dated
> rounds, with every agent and model tested: [Measured Results](./09b-agentic-coding-results.md).

---

## 1. Why it exists

A coding agent knows a popular framework from its training data and pays nothing to use
that knowledge. For anything else it guesses, builds, fails and guesses again, and that
fix loop is where the time and the money go. Areg adds a second problem: models remember
an older version of it. Asked without any help, a current model recalls the Areg API of
2022 -- the `NE*`, `TE*` and `IE*` prefixes, the old method names -- and every one of those
names is wrong today.

Areg therefore ships its knowledge with the framework, and tools that write and check
the code, so the agent declares what it wants instead of learning the API by trial.

## 2. How it works

| Part | What it gives the agent |
|---|---|
| [`AGENTS.md`](./../../AGENTS.md) | the entry: routes each task to the one page it needs |
| [`docs/agent/`](./../agent/) | short task pages and a runbook (the golden path), each fact where it is used |
| [`docs/agent/api.json`](./../agent/api.json) | the API as data: names, signatures, removed names and their replacements |
| [`tools/agent/`](./../../tools/agent/) | setup, the generator wrapper, one-call build-and-run, API lookup, a contract checker |
| CI | keeps the pages, the API contract and the framework saying the same thing on every commit |

The golden path, in [`docs/agent/01-runbook.md`](./../agent/01-runbook.md):

1. **Declare.** The agent fills one `design.json`: services, attributes, requests,
   broadcasts, state machines, which program hosts what.
2. **Generate.** One command validates the declaration, writes the `.siml`, `.fsml` and
   `.dtml` documents and a compiling, running application: components, the model,
   `main()`, CMake and a scenario driver. A refused declaration writes nothing and names
   the rule and its fix.
3. **Write the behaviour.** A generated worksheet lists every method body the
   application still needs, with the names and spellings that apply to it. The agent
   writes only those bodies.
4. **Prove.** One command builds, runs every program and checks each printed line against
   the scenario.

## 3. What a developer gets

**In one line: for the same money as gRPC, the agent on Areg delivers more.** In the current
comparison, GitHub Copilot CLI with GPT-6.1 Terra built all twelve benchmark
applications on both frameworks from the same prompts, the last three runs of every task on
each side, 72 cold runs (December 2026). The cost was the same, $2.03 against gRPC's $2.01 for
the twelve tasks. For that money the Areg agent **passed every hidden check in every run (36 of
36, gRPC 34 of 36)**, sent **38% fewer requests**, went through **3x fewer fix cycles**, wrote **half the C++ by hand**, and
**ran a generated state machine** where the gRPC agent hand-wrote enums, threads and condition
variables. A deeper check rebuilt every program under sanitizers and ran it ten more times on a
fully loaded CPU: **every Areg program did what its prompt asks, in every check; two gRPC programs
did not**, both failing in threading and connection code the gRPC agent wrote by hand ([the full check](./09b-agentic-coding-results.md#round-of-2026-12-08-areg-against-grpc-all-twelve-applications-checked-down-to-the-threads)).

- **Correct with any current agent.** Claude Code with Sonnet 5.5, GitHub Copilot CLI with
  Sonnet 5.5 and with GPT-6.1 Terra built all twelve applications: in the last three runs of
  every task, **106 of 106 runs passed every hidden check**
  ([per agent](#every-current-agent-every-task)).
- **Correct on the first build.** With GPT-6.1 Terra on twelve tasks, the last three runs of
  each: **1.6 fix cycles per Areg run, 5.4 per gRPC run. 30 of 36 Areg runs compiled
  on the first build; every gRPC run needed 1-6 build fixes.** Every fix to hand-written code
  is one more place for a new mistake.
- **Predictable.** An Areg run takes the same steps every time: declare, generate, write
  the bodies, prove. With GPT-6.1 Terra an Areg run took **7-12 agent requests, a gRPC run
  6-24**, and the runs of one task were a median of **11% apart in cost on Areg, 20% on
  gRPC**: a gRPC run costs what its fix loop happens to cost.
- **Sturdier programs.** Threading, reconnection, start-order independence and
  distributed logging come from the framework, not from code the agent writes. One gRPC
  coffee-machine user gave up after 3 seconds when the machine started late, where the task
  allows 20, and the agent's own report still claimed every item passed: **the hidden checks
  caught what the agent's report missed.** The deeper check found more: rebuilt under
  AddressSanitizer, UndefinedBehaviorSanitizer and ThreadSanitizer, and run ten times with every CPU core busy, **all 36 Areg programs stayed
  clean: ThreadSanitizer reported no data race in the framework or the agent's code, and they
  passed 360 of 360 loaded runs.** Under load, a gRPC charge-point driver failed its task: it
  sent its requests before its event stream was ready and missed the events. Two other gRPC
  programs printed from two threads without a common lock and merged console lines.
- **A real state machine, not a hand-rolled one.** The agent declares states and
  transitions in `.fsml` and runs the generated machine: an elevator's door sequence as a
  composite state with deep history, a printer's print and scan as nested pieces entered
  from two places. Lusan draws it, so a reviewer checks the logic as a diagram. The gRPC
  agents wrote enum tables, worker threads and condition variables for the same behaviour.
  With GPT-6.1 Terra, seven of the twelve prompts asked for a state machine, in the same
  words on both sides. **In all 21 Areg runs of those tasks the agent declared it and ran the
  generated machine.** In all 21 gRPC runs the agent wrote the state enum, the transitions and
  the dispatch by hand, and around them a mutex in 21 runs, condition variables in 20 and
  threads of its own in 18: the same logic, by hand, in every run, checked by no generator.
  `.proto` describes messages and calls, nothing about behaviour.
- **Less code to review.** The generator writes the plumbing; the agent writes **about half
  the C++ by hand**: with GPT-6.1 Terra a median of 290 lines against gRPC's 579, 1.5-2.1x
  less per task.
- **Fewer scans of the code.** The pages and the generated worksheet carry what a task
  needs, so the agent does not search the framework to learn it. **Everything the Areg
  agents needed was in the checkout**: they ran without web access and needed none, while the gRPC agents, with web access, fetched 2-6
  pages per run. A real project still needs searches in its own code; the framework's
  part no longer does.
- **Time: longer, because each run compiles the framework.** The Areg runs took a median of
  7.6 minutes against 5.0. Nearly all of the difference lies outside the model, where the
  Areg arm compiles the framework from source inside every run (3.5 minutes against 1.6); the model's own time was about the same (+3%), in fewer but
  larger requests.
- **The current API, not a remembered one.** The guide, the API contract and the tools
  ship with each release, and CI keeps them equal to the code.
- **Any agent, no server.** Plain pages and Python tools in the repository: Claude Code,
  GitHub Copilot CLI and other agents with a shell use the same files, offline too.

### Every current agent, every task

Three agent-and-model pairs built all twelve benchmark applications on the current guide. The
last three runs of each task per pair:

| Agent | Model | Runs | Passed every hidden check |
|---|---|---:|---:|
| Claude Code | Sonnet 5.5 | 36 | **36** |
| GitHub Copilot CLI | Sonnet 5.5 | 34 | **34** |
| GitHub Copilot CLI | GPT-6.1 Terra | 36 | **36** |
| **all** | | **106** | **106** |

Runs of 27 November to 8 December 2026, all at medium effort; Copilot with Sonnet 5.5 ran the
ATM and the greenhouse twice. Each run was scored by the same hidden probes for its task.
Earlier runs were made on earlier versions of the guide and are not counted. The GPT-6.1 Terra
runs were also rebuilt under sanitizers and run under full load (section 4).

## 4. Measured against gRPC

gRPC is the comparison because the models already know it from training. **The question
is whether a guide shipped with the framework beats what the model learned in training.**
Same task, agent, model and effort for both arms; each run is scored afterwards by hidden
probes the agent never sees.

GitHub Copilot CLI with GPT-6.1 Terra at medium effort, all twelve tasks, the last three runs
of each on both sides: **the same agent and model, a framework it barely knows plus the guide,
against the framework it was trained on.**

| | Areg + agent layer | gRPC + training data | What it means |
|---|---|---|---|
| runs that do everything their prompt asks, every check | **36 of 36** | 34 of 36 | the program works, not only the demo |
| 10 runs each on a fully loaded CPU | **360 of 360** | 357 of 360 | no timing race waiting for a slow day |
| data races (ThreadSanitizer) | **none, the whole program checked, framework included** | not checkable: 137-2,367 unactionable warnings per run from the packaged library | the race you cannot see is the one that ships |
| memory errors, undefined behaviour | **none** | none | |
| state machine, where the prompt asks for one | **declared and generated, 21 of 21 runs**; Lusan draws it | hand-written, 21 of 21 runs | a reviewer reads a diagram, not a `switch` |
| locks and condition variables the agent wrote | **none** | every run | the code where long-lived bugs come from |
| C++ written by hand, median | **290 lines** | 579 lines, plus 33 of `.proto` | half the code to review and maintain |
| build-and-fix + run-and-fix cycles, mean | **0.3 + 1.3** | 2.9 + 2.4 | every fix is a new chance for a mistake |
| runs that compiled on the first build | **30 of 36** | 0 of 36 | the generated code is right the first time |
| agent requests, median (range) | **8 (7-12)** | 13 (6-24) | the same steps every time: predictable |
| web pages fetched | 0, web off: the guide is in the checkout | 2-6 per run, web on | works offline and on a closed network |
| cost, mean | $0.17 | $0.17 | the same price |
| wall time, median | 7.6 min | **5.0 min** | the Areg runs compile the framework inside each run |

- **What does not hold is a fixed cost ratio.** It ranges from 26% below gRPC to 32%
  above per task and evens out over the twelve: +1%. The three runs of one task were 4-38%
  apart in cost on Areg and 8-43% on gRPC, so no single task's difference is significant.
- **Where the money goes is opposite in the two arms.** Areg pays to load its knowledge
  into the context (a median of 58K tokens written to the cache against 35K); gRPC pays in
  more requests, more tokens read (448K against 344K), code written by hand and fix cycles.

How it was counted: cost is Copilot's billed AI credits (1 credit =
$0.01); a fix cycle is the agent's own count; C++ written by hand is, for Areg, every line
of the project's sources that a regeneration of its own documents does not produce, and for
gRPC every non-blank C++ line outside the build directory. Both arms ran with
`--attempts 8 --debrief`, the gRPC runs on 2026-12-08, the Areg runs between 2026-12-01 and
2026-12-08; each framework's documentation where it lives, so web access was off for Areg and on
for gRPC. Afterwards every program was rebuilt under AddressSanitizer with
UndefinedBehaviorSanitizer and under ThreadSanitizer, and run 10 more times with a busy loop on
each of the 20 hardware threads; the Areg builds compile the framework, so the sanitizers saw
inside it too. Details, every defect and the per-task table:
[the round of 2026-12-08](./09b-agentic-coding-results.md#round-of-2026-12-08-areg-against-grpc-all-twelve-applications-checked-down-to-the-threads).

Earlier rounds were made on earlier versions of the agent layer and are kept as dated
records only: [Measured Results](./09b-agentic-coding-results.md) and the `baseline-*.md`
files in [`examples/ai-benchmark/`](./../../examples/ai-benchmark/).

## 5. Try it, or reproduce it

Point your agent at one of the ready prompts in
[`examples/ai-benchmark/`](./../../examples/ai-benchmark/), or let the harness run it and
score the result:

```bash
mkdir -p ~/runs && cd ~/runs
/path/to/areg-sdk/examples/ai-benchmark/run-benchmark.sh --task examples/ai-benchmark/prompt-tempalarm.md
/path/to/areg-sdk/examples/ai-benchmark/run-benchmark.sh --task examples/ai-benchmark/prompt-tempalarm.md --framework grpc
```

The [benchmark README](./../../examples/ai-benchmark/README.md) covers every option, the
agents it drives, and how to read a run.

**Without the agent layer.** To see what the layer itself buys, run the same task on Areg
as a plain checkout gives it: `--layer off` removes everything written for a coding agent
and the two examples an agent built from these tasks, and keeps the framework, its
documentation, its examples and the code generator.

```bash
/path/to/areg-sdk/examples/ai-benchmark/run-benchmark.sh --layer off --task examples/ai-benchmark/prompt-tempalarm.md
```

> [!CAUTION]
> **A run without the layer can cost several dollars instead of tens of cents, and it may
> never finish.** The agent learns the framework by trial, and every failed build is paid
> for. Keep `--attempts` bounded and watch the spend while it runs.

Measured with GPT-5.6 Terra, one run per task: the temperature alarm cost $0.61 without
the layer against $0.23-0.34 with it, and both were correct. The coffee machine, which
has a state machine, cost $2.09 against $0.32-0.46. It went past the bound of 15
build-and-fix cycles (31 fix cycles in all), stopped, and the program did not work: 1 of
6 hidden probes passed, where every run with the layer passed all of them. Where would it
have ended? Nobody knows. If you run it with a higher bound, share what you got in the
discussion below.

**Share what you got.** Post your run, your prompt and your model in
[Agentic coding with Areg: try it, break it, send me the run](https://github.com/aregtech/areg-sdk/discussions/800),
passed or failed. A failed run is worth the most: every failure points at a page, a
generator or a framework path that gets fixed. A prompt of your own is just as welcome:
the prompts name no framework, so the same task runs on Areg and on gRPC.

## 6. Limits

- The tasks were written by the Areg side: multi-process services, several with a state
  machine. That is Areg's target domain, not every gRPC user's.
- Three runs per task on each side. Differences smaller than the ranges are not results.
- The prompts are identical; 25 of the Areg runs are from the same day as the gRPC runs, 11
  from 5 or 7 days before.
- A failure counts as a defect only when the program does not do what its prompt asks. One gRPC
  camera run failed a hidden check that also judged a helper program the agent added, and two
  gRPC programs merged console lines under load where the prompt accepts the result: none of
  them is counted. Zero defects in 36 runs against two in 36 is not proof on its own (a gap
  that size comes from luck about one time in two); the weight is in where the gRPC failures
  sit, in hand-written threading code the Areg agents did not write.
- The ThreadSanitizer result covers Areg built from source, as the generated project does. An
  Areg installed as a prebuilt package is as opaque to the sanitizer as the packaged gRPC: build
  it from source with the same flag to check a program completely. The gRPC data-race reports
  are not counted either way.
- Without the agent layer, Areg was measured on two tasks only, one run each (section 5);
  the larger tasks were not run without it.
- Results are per model and per agent harness, and both change every few months.
