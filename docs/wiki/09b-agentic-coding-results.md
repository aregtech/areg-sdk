# Agentic Coding: Measured Results
## Three coding agents, two model families, one guide: what they built on Areg and what it cost

> **Scope:** dated results of the agentic coding benchmark, newest round first. How the agent
> layer works and how Areg compares with gRPC: [Agentic Coding](./09a-agentic-coding.md). How to
> run the benchmark yourself: [the benchmark README](./../../examples/ai-benchmark/README.md).
> The layer is tuned between rounds, so each round describes the tree and the models of its date.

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
  0.01-0.03 cores; the camera, which streams 2.6 MiB frames, 0.18-0.42;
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
| Areg tree | commit `e7e0f65` (2026-11-27), the agent layer as it ships |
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
