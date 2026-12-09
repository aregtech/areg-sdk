# Agentic Coding: Measured Results
## What coding agents built on Areg and on gRPC, how it was checked, and what it cost

> **Scope:** dated results of the agentic coding benchmark, newest round first. How the agent
> layer works and the summary of every comparison with gRPC: [Agentic Coding](./09a-agentic-coding.md).
> How to run the benchmark yourself: [the benchmark README](./../../examples/ai-benchmark/README.md).
> The layer is tuned between rounds, so each round describes the tree and the models of its date.

---

## Round of 2026-12-08: Areg against gRPC, all twelve applications, checked down to the threads

### At a glance

gRPC is in every model's training data; Areg barely is. This round asks whether a framework the
model hardly knows, with the agent layer, does better than one it was trained on. One agent, one
model, the same twelve prompts on both frameworks: GitHub Copilot CLI with GPT-6.1 Terra at medium
effort, **72 cold runs**: the last three runs of every task on each side, 36 on Areg and 36 on
gRPC. Every program was then checked twice: by the
benchmark's hidden probes, and by a deeper pass that rebuilt it under sanitizers and ran it on a
CPU with every core busy.

| | Areg + agent layer | gRPC + training data |
|---|---|---|
| runs that do everything their prompt asks, every check | **36 of 36** | 34 of 36 |
| memory errors, undefined behaviour (AddressSanitizer, UndefinedBehaviorSanitizer) | **none** | none |
| data races (ThreadSanitizer) | **none, framework included: the whole program was checked** | could not be checked: 137-2,367 warnings per run from the packaged library, none of them actionable |
| 10 more runs each, every CPU core busy | **360 of 360 passed** | 357 of 360 passed |
| state machines, in the 7 tasks that ask for one | **declared once and generated, in 21 of 21 runs**; Lusan draws them | written by hand in 21 of 21 runs: enums, transitions, locks and threads |
| locks and condition variables the agent wrote | **none, in 36 runs** | 36 runs of 36 |
| fix cycles per run, mean | **1.6** | 5.4 |
| runs that compiled on the first build | **30 of 36** | 0 of 36 |
| C++ written by hand, median | **290 lines** | 579 lines, plus 33 of `.proto` |
| agent requests per run, median | **8** | 13 |
| cost of all twelve tasks (sum of medians) | $2.03 | $2.01 |
| wall time per run, median | 7.6 min | **5.0 min** |

**Same price, and every Areg program did what its prompt asked, in every run and every check.** The
gRPC programs that did not failed in code the agent wrote by hand, around its own threads and
connections: code the Areg agents did not have to write at all.

### What was built

The twelve prompts of [`examples/ai-benchmark/`](./../../examples/ai-benchmark/), from a
temperature alarm with one provider and one consumer to a charge point and an order desk of
three programs each. Every task is two or three programs that talk to each other, with a scenario
that proves it end to end. The prompts name no framework and were byte for byte the same on both
sides.

### How each run was checked

**The hidden probes**, the same on both sides and never shown to the agent: the scenario 10
times in a row, either start order, a program left alone, a peer killed at 25, 50 and 75% of
the run, CPU use, the number of programs, and every step line the task asks for.

**The deeper pass**, added for this round, on every one of the 72 programs:

| Check | How | What it finds |
|---|---|---|
| AddressSanitizer + UndefinedBehaviorSanitizer | rebuild, the normal run and one peer loss | use after free, overflows, leaks at exit, undefined behaviour |
| ThreadSanitizer | rebuild, two normal runs and one peer loss | data races and lock-order problems |
| full CPU load | 10 normal runs of the agent's own build, one busy loop on each of the 20 hardware threads | races that only show when a thread is late |

A failure counts as a defect only when the program does not do what its prompt asks.

### Correctness and stability

**Areg: nothing found.** No sanitizer finding in 36 programs, no data race in the framework or in
the agent's code, and all 360 runs under full load passed.

**gRPC: two runs failed their prompt, and three more show flaws in the agent's threading code.**

| Task | Found by | What went wrong | Defect? |
|---|---|---|---|
| coffee machine | the start-order probe | the user program gave up after 3 seconds when the machine started late, where the prompt says it must survive that and wait up to 20. The agent's own report claimed every item passed | **yes** |
| charge point | full load, 1 of 10 | the driver opened its event stream on a new thread and sent its requests at once, without waiting for the stream. The manager does not replay older events, so on a busy CPU the driver missed both reservations, waited 20 seconds and failed | **yes** |
| charge point, another run | reading the code | the same send-before-subscribe pattern; it passed only because its stream was never late | latent |
| coffee machine, order desk | full load, 1 of 10 each | two threads printed to the console without a common lock, and two lines merged into one. The prompt accepts a step line at the end of a line, so the required output survived | flaw |
| camera | the peer-loss probe | the program did what the prompt asks; the probe also judged a helper program the agent added, which had finished before the camera was killed | no |

A latent race that passes every test is what a long-lived project pays for later. No Areg run had
one to find: the threads, the event delivery and the reconnection are the framework's.

### Checked down to the threads, on Areg only

**An Areg program can be checked completely.** The framework builds with the application, so one
compiler flag puts every line, Areg's own event queues and threads included, under
ThreadSanitizer, the tool that finds data races and lock-order problems. It found none in 36
programs.

**A gRPC program built on the packaged library cannot.** The sanitizer does not see inside the
installed gRPC and protobuf libraries, so every hand-over through gRPC's completion queue or
callback threads looks like a race: 137 to 2,367 warnings per run. Reading the 138 distinct
reports that touch the agent's code, none can be confirmed or ruled out, so none is counted
above, and a real race among them would drown in the noise. Checking a gRPC program the way
the Areg programs were checked means rebuilding gRPC, Abseil and protobuf with the sanitizer
first.

### State machines: declared and generated, or written by hand

Seven of the twelve prompts ask for a state machine (the ATM with a declared session, the charge
point, the coffee machine, the elevator, print and scan, the sensor gateway, the washer); two forbid
one (the plain ATM, the temperature alarm); three leave it open. The prompts name no framework and
say, for a framework that cannot declare one, to write it explicitly as a state enumeration with a
transition table.

- **Areg: declared once, generated, running.** In all 21 runs of the seven tasks the agent
  declared the states, transitions and guards, the generator wrote the `.fsml` document and the
  C++ machine, and the agent wrote only the actions. Lusan opens the `.fsml` as a diagram. The
  agent declared none where the prompt forbids one or leaves it open.
- **gRPC: written by hand, every time.** `.proto` describes messages and calls, nothing about
  behaviour. In all 21 runs of the seven tasks the agent wrote the state enumeration, the
  transitions and the dispatch by hand, and around them a mutex in 21 runs, condition variables in
  20 and threads of its own in 18.

**What the agents wrote.** Counted on the lines the agent wrote (for Areg, every line a
regeneration of the agent's own documents does not produce):

| | Areg, 36 runs | gRPC, 36 runs |
|---|---|---|
| mutexes | **none** | 36 runs, 526 uses |
| condition variables | **none** | 34 runs, 150 uses |
| threads of its own, besides the console reader | **none** | 32 runs, 141 |
| atomics | **none** | 15 runs |

Every Areg program started one thread by hand, the console reader that the task's own quit
command needs, and nothing else.

### Results per task

Medians per task. Cost is Copilot's billed AI credits at USD 0.01 each; a fix cycle is the agent's
own count of build-and-fix plus run-and-fix cycles.

| Task | Runs, Areg / gRPC | Hidden checks, Areg / gRPC | Cost, Areg / gRPC | Requests | Fix cycles | C++ by hand |
|---|---|---|---|---|---|---|
| temperature alarm | 3 / 3 | **3 of 3** / 3 of 3 | $0.11 / $0.12 | **8** / 11 | **1** / 4 | **190** / 399 |
| coffee machine | 3 / 3 | **3 of 3** / 2 of 3 | $0.15 / $0.15 | **7** / 12 | **1** / 5 | **292** / 583 |
| ATM | 3 / 3 | **3 of 3** / 3 of 3 | $0.12 / $0.15 | **8** / 13 | **1** / 7 | **260** / 449 |
| ATM with a state machine | 3 / 3 | **3 of 3** / 3 of 3 | $0.16 / $0.14 | **8** / 11 | **2** / 5 | **229** / 453 |
| print and scan | 3 / 3 | **3 of 3** / 3 of 3 | $0.17 / $0.17 | **8** / 15 | **2** / 5 | **260** / 551 |
| camera | 3 / 3 | **3 of 3** / 2 of 3 | $0.20 / $0.22 | **8** / 20 | **2** / 9 | **410** / 863 |
| washer | 3 / 3 | **3 of 3** / 3 of 3 | $0.20 / $0.17 | **10** / 14 | **3** / 5 | **330** / 609 |
| greenhouse | 3 / 3 | **3 of 3** / 3 of 3 | $0.14 / $0.15 | **7** / 11 | **1** / 4 | **264** / 555 |
| charge point | 3 / 3 | **3 of 3** / 3 of 3 | $0.23 / $0.21 | **7** / 18 | **1** / 7 | **509** / 739 |
| sensor gateway | 3 / 3 | **3 of 3** / 3 of 3 | $0.17 / $0.13 | **8** / 9 | **2** / 3 | **285** / 535 |
| elevator | 3 / 3 | **3 of 3** / 3 of 3 | $0.23 / $0.18 | **10** / 12 | **3** / 5 | **374** / 586 |
| order desk | 3 / 3 | **3 of 3** / 3 of 3 | $0.16 / $0.21 | **8** / 21 | **1** / 7 | **373** / 735 |

Hidden checks as the probes scored them. The one camera failure was the probe's (see above); the
charge-point defect showed only under full load.

The cost evens out over the twelve tasks (+1%); per task it runs from 26% below gRPC to 32%
above, inside the spread between runs of one task: 4-38% on Areg, 8-43% on gRPC.

### Setup

| | |
|---|---|
| agent, model, effort | GitHub Copilot CLI, GPT-6.1 Terra, medium, on both sides |
| Areg tree | the last three runs of each task, the agent layer as it stood on the day of each run: from commit `240155b` (2026-12-01) through `69052eb` (2026-12-03) to the tree of 2026-12-08 on `26d9275` |
| gRPC | the system packages: gRPC 1.51.1, protobuf 3.21.12 |
| fix bound | 8 build-and-fix cycles, with the end-of-run documentation review on both sides |
| web | each framework's documentation where it lives: off for Areg (its guide is in the checkout), on for gRPC |
| prompts | identical; the gRPC runs on 2026-12-08, 25 of the Areg runs on the same day, 11 five or seven days earlier |
| deeper pass | GCC 15.2, `-O1 -g` for ThreadSanitizer, the benchmark's own sanitizer probe for the others |
| machine | Intel Core i7-13700H, 20 threads, Linux under WSL 2 |

### What these numbers do and do not say

- Three runs per task on each side. Zero defects in 36 runs against two in 36 is not proof on its
  own: a gap that size can come from luck about one time in two (2-sided Fisher test). The weight
  is in where the gRPC failures sit, in hand-written threading code the Areg agents did not write,
  and in how much of that code each side wrote.
- The ThreadSanitizer result covers Areg built from source, as the generated project does. An
  Areg installed as a prebuilt package is as opaque to the sanitizer as the packaged gRPC: build
  it from source with the same flag to check a program completely.
- Under the sanitizers, programs run 2-15 times slower. The camera task is real-time (a frame
  every 50 ms, a 200 ms stall watchdog), and every camera program on both sides missed those
  limits in a sanitizer build. That is the sanitizer's slowness, not a defect, and is not counted.
- The wall time is longer on Areg mostly because each Areg run compiles the framework from source
  inside the run; a project that installs Areg once does not pay it every build.
- The tasks were written by the Areg side and sit in its domain: multi-process services, several
  with a state machine.

---

## Round of 2026-11-27: three agents, four multi-process applications

### At a glance

| | |
|---|---|
| agents and models | **3**: GitHub Copilot CLI with Claude Sonnet 5.5, GitHub Copilot CLI with GPT-6.1 Terra, Claude Code with Claude Sonnet 5.5 |
| applications built | **24**: 4 tasks, 2 runs per task and agent, every run cold and isolated |
| every hidden check passed | **24 of 24 runs** (182 of 182 scored checks) |
| own scenario green on the first run | **19 of 24**; each of the other 5 after **one** fix |
| framework or example source opened by an agent | **0** in 24 runs: the guide and the generated worksheet answered |
| cost of one working application | **$0.15-0.28** (GPT-6.1 Terra), **$0.50-1.15** (Copilot, Sonnet 5.5), **$0.73-1.38** (Claude Code, Sonnet 5.5) |
| C++ the agent wrote | **92-704 lines** per application, about **8-14%** of the application's own sources; the tools generated the rest |

The same files served all three: [`AGENTS.md`](./../../AGENTS.md), the pages under
[`docs/agent/`](./../agent/) and the tools under [`tools/agent/`](./../../tools/agent/). No agent got
instructions of its own, and none needed a page outside the routed path.

### What was built

Each task is a small but complete system of two or three programs that talk to each other,
with a scenario that proves it end to end. The prompts name no framework.

| Task | Builds | Programs | What it exercises |
|---|---|---|---|
| [`prompt-atm-fsm.md`](./../../examples/ai-benchmark/prompt-atm-fsm.md) | an ATM and a simulated customer | 2 | a declared state machine: one PIN check reused from two states, a retry count that starts again on every visit |
| [`prompt-camera.md`](./../../examples/ai-benchmark/prompt-camera.md) | a camera and a viewer | 2 | 1280x720 RGB frames at a fixed rate and in a burst, a stuck capture thread replaced, part of a client stopped and restarted at run time |
| [`prompt-chargepoint.md`](./../../examples/ai-benchmark/prompt-chargepoint.md) | a charging station, a site manager and a driver | 3 | named instances, a reused handshake, deferred answers, a meter thread, suspend and resume, a late watcher |
| [`prompt-orderdesk.md`](./../../examples/ai-benchmark/prompt-orderdesk.md) | a warehouse, an order desk and a customer | 3 | two services in one program, deferred answers, three orders in flight, undo on failure |

### How each run was scored

After the agent finished, hidden probes it never saw checked the application:

- the scenario passes **10 times in a row**;
- either program may **start first**;
- a program left **alone** gives up within the task's 20-second limit;
- when one side is **killed mid-run**, the other exits non-zero;
- **no busy-waiting**: under half a CPU core over a normal run. Most applications used about
  0.01-0.03 cores; the camera, which streams 2.7 MB frames, 0.18-0.42;
- the task's **number of programs**, and **every step line** the task asks for printed.

### Results per agent and task

Cost and API requests of the two runs of each task. Copilot bills in AI credits, shown here at
USD 0.01 per credit; Claude Code at the API price with a one-hour prompt cache. Every run also
wrote a short documentation review at the end, and the cost includes it.

| Task | Copilot, Sonnet 5.5 | Copilot, GPT-6.1 Terra | Claude Code, Sonnet 5.5 |
|---|---|---|---|
| ATM | $0.50-0.52, 6-7 requests | $0.16-0.21, 7-10 requests | $0.73-0.78, 7-8 requests |
| camera | $0.64-0.68, 6-7 requests | $0.17-0.25, 7-11 requests | $0.99-1.21, 11-13 requests |
| charge point | $1.00-1.15, 6 requests | $0.25-0.28, 8-10 requests | $1.07-1.38, 7-13 requests |
| order desk | $0.56-0.57, 7 requests | $0.15-0.17, 8 requests | $0.78-0.80, 7-8 requests |
| hidden checks | 8 of 8 runs | 8 of 8 runs | 8 of 8 runs |

**Six requests are the whole path.** Read the guide; scaffold and read the design template;
write the design and build it; read the worksheet; write the bodies, build and run; report. With
Copilot and Sonnet 5.5, 4 of 8 runs took exactly that and the other 4 took one more. The other agents
spent their extra requests on proving more of the task after the first green run, which the tool
asks for once, and on their own checks.

### What the agents did not have to do

- **Learn the API by trial.** No run opened a framework or example source file to find a name:
  the generated worksheet names every method a body may call, with its spelling.
- **Write the plumbing.** Components, the model, `main()`, CMake, the connection handling, the
  state machines and the scenario driver were generated. The agent wrote the behaviour: 117 lines
  of C++ on the ATM, 340 on the order desk, 383 on the camera, 489 on the charge point (medians).
- **Debug a fix loop.** One run of 24 had a compile error to fix. Every first run that failed
  said what to change, and one fix call made it green.

### Tuning that shows

The agent layer is measured and tuned in rounds, each run against the same tasks. Over four
rounds on 2026-11-27 with Copilot and Sonnet 5.5, the sum of the four task medians fell from 308.7
to 280.8 AI credits (-9%) and the requests from 32.5 to 26.0 (-20%), with every hidden check passed
in each round. One change that round: the runbook stated that the template and example commands
need nothing from the scaffold, and Copilot then sent them together in 8 of 8 runs, against 9 of 24
before.

### Setup

| | |
|---|---|
| Areg tree | commit `e7e0f65` (2026-11-27), the agent layer as it stood on that date |
| harnesses | GitHub Copilot CLI 1.0.114, Claude Code 2.1.332 |
| effort | medium, for every agent |
| fix bound | 15 build-and-fix cycles |
| web | off: the agent reads only the Areg checkout and its own project |
| machine | Intel Core i7-13700H, 20 threads, Linux under WSL 2 |

### What these numbers do and do not say

- Two runs per task and agent: enough to show that every run worked, not a cost band. The same
  task on the same tree has varied by 12-50% in cost between runs, and more on some tasks.
- The three columns are three harnesses with their own prices and prompt caches. Compare an agent
  with itself across rounds, not one column with another.
- This round measured Areg only. Areg against gRPC on the same tasks: [Agentic Coding](./09a-agentic-coding.md),
  section 4.
- The tasks were written by the Areg side and sit in its domain: multi-process services, several
  with a state machine.

### Run it yourself

```bash
mkdir -p ~/runs && cd ~/runs
B=/path/to/areg-sdk/examples/ai-benchmark/run-benchmark.sh
for t in atm-fsm chargepoint orderdesk camera; do
  bash $B --agent claude --model sonnet --effort medium --attempts 15 --repeat 2 \
       --task /path/to/areg-sdk/examples/ai-benchmark/prompt-$t.md
done
```

`--agent copilot --model claude-sonnet-5.5` or `--model gpt-6.1-terra` runs the other two columns;
`--dry-run` prints the prompt and spends nothing. Share what you got, passed or failed, in
[the discussion](https://github.com/aregtech/areg-sdk/discussions/800).
