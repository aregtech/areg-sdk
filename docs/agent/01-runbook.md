# Runbook: building an application on areg

Follow this page in order. Its four names:

- `<areg-sdk>`: the path of the SDK checkout. Read only.
- the **task**: what the software must do.
- `<project>`: the project name, a C identifier.
- `<mode>`: where the components run. `local`: all in one process. `ipc`: two or more
  processes, connected through the router `mtrouter`.

---

## 1. Where you work

The project root is the directory this session started in. Run every command there,
and resolve every relative path against it. Never create a directory for the project
and never `cd`. The scaffold command (section 2) refuses a root inside areg-sdk or one
that already holds a project: then **stop and report it**, and write nothing.

## 2. Scaffold first

Run it in one request with section 3's calls; none waits for it. **Give it a command
timeout of 10 minutes (600000 ms): `--compile` compiles the framework.** Timed out, go
on: section 5 finishes the build; moved to the background, wait for it.

```
python3 <areg-sdk>/tools/agent/setup_project.py --name <project> --root . --mode <mode> --sdk-root <areg-sdk> --features <list> --compile
```

`<list>` is comma-separated, or `""` for none. A feature is a part of the design beyond
services and data types: `machine` (an answer depends on what came before), `timers` (a
provider's delayed or periodic work), `workers` (a provider's own thread: slow, periodic
or many tasks, or one started on request), `steps` (a program that drives a sequence and
exits), `sources` (files of your own: a class no feature writes). `design.json` gets a
block for each listed feature only; `gen_docs.py --rules <name>` prints the rules of one
left out.

In `ipc` mode the scaffold writes:

| File | What it is |
|---|---|
| `CMakeLists.txt` | finds or fetches areg; never rewrite |
| `src/CMakeLists.txt` | declares the service and the programs |
| `src/services/*.siml` | an example contract; the documents written from `design.json` replace it |
| `src/provider.cpp`, `src/consumer.cpp` | placeholders that section 5 replaces; `local` mode writes one `src/main.cpp` instead |
| `design.json` | your design, empty; section 4 fills it |
| `areg-project.json` | the spec files and features a later build reuses |
| `config/project.init` | router and log settings; `main()` reads it |
| `scenarios.json` | what a run starts, and the lines that prove it |
| `run.sh`, `run.bat` | for a person: start the router and the programs; not in `local` |
| `AGENTS.md` | the guide of a later session in this project; it repeats this page, so skip it |

## 3. Design

Decide the requests, responses, broadcasts, attributes and data types. Request-reply:
a request is answered by its response. Publish-subscribe: a consumer subscribes to an
attribute (each value), a broadcast (each event) or a response (each answer, whoever
asked). Both work alike in `local` and `ipc`.

Run these in one request, the scaffold's, each a call of its own: a harness cuts
chained output.

1. `gen_docs.py --template - --features <list>`: the empty `design.json`, printed.
2. `gen_docs.py --example service`, adding `programs` when the task has more than two
   programs, more than one service or parts on threads of their own, `worker` for a
   worker thread, and `submachine` when a machine hosts another (`service` holds a
   machine). One call prints them.
3. `22-state-machine.md`, when an answer depends on what came before.
4. `05-design.md`, only for a doubt that the rules in `design.json` leave.

Open nothing else before `design.json` is written.

**A provider reads its own attributes back.** An attribute gives the provider a getter
as well as a setter, so state the service already carries needs no shadow member. Decide
it now: changing the spec after it was generated is the most expensive edit a run makes.

**An attribute publishes only the values it declares.** When a state machine drives the
work, every phase a peer must tell apart -- suspended and waiting phases included -- is
a value of the enum the peer subscribes to; a phase with no value is invisible to the
peer. Under the default `Notify="OnChange"`, a phase left and entered again sets the
value already held, no update is sent, and a step waiting for it waits for ever: declare
such an attribute `Always`. Decide both now; `gen_docs.py` reports them only after
generating.

**A provider's messages arrive in the order sent**: a `set_` before a `response_`
delivers the update first. A check sees only what arrived before the message its step
awaits, so a step awaits the message sent last.

**What is sent just before `quit_with()` may never leave the process.** A provider whose
last message must reach its consumers quits in `consumer_left` once `mConsumers` is
empty, each consumer ending on that message; an interface's `"consumers"` block with a
value not 0 generates `consumer_left` and `mConsumers`; the quit is your body.

## 4. The documents

The build writes every document from `design.json`: you write no XML, no `ID` and no
`To`. The scaffold wrote `design.json` with every key present and empty, and a `#|` note
in each section on the values it takes. Fill the values and keep the keys. A sample left
as written is skipped and an empty value counts as absent, so delete only a section the
task does not need. The generator refuses, by name, a key it does not read.

`gen_docs.py --example` prints a finished design of another application, 196 lines read
in one call: never page it. It shows the shape, and the `#|` notes are the rules. With
both read, write `design.json` whole and build it in one call: section 5's command with
`--write design.json`. `gen_docs.py` ignores the notes.

A consumer that drives a scenario and then exits lists its sequence as `"steps"`,
branching included, and when it gives up as `"driver"`. The generator writes them as
plain consumer code, no `.fsml`, and declares `stay()`, `go_to(Step::Name)` and
`fail("why")` for each check; the template notes say what makes a step and what each one
awaits. Writing that by hand is the largest avoidable cost.

The spec holds `"datatypes"` (one `.dtml`, when two documents share a type),
`"interfaces"` (one `.siml` each) and `"machines"` (one `.fsml` each). Everything refers
by name: a transition names its target state, a guard an attribute, a parameter its
type, and the generator refuses a name that was never declared. A large project splits
the spec into several files and passes each with its own `--spec`.

- **A service interface, a `.siml`. Always.** The interface between the programs.
- **A state machine, a `.fsml`, only if** behaviour depends on what happened before
  and a chain of `if` cannot express it cleanly: pausing and resuming mid-sequence, a
  retry count with a limit, a mode that changes what the same input means. If the
  task says the logic must be a state machine, write one. If it rules one out, or
  plain code is enough, write none. Behaviour reached from more than one place in a
  machine is one machine, hosted by a `"submachine"` state in each place, never
  duplicated states.

**Ask the grammar only after the generator refused a document over a name**; until
then `gen_docs.py` writes every name. `<areg-sdk>/tools/schema_help.py` answers one name
from the schemas -- an element, an attribute (`State/@Kind`), a type (`tStateKind`) or a
bare attribute name -- in a few lines:

```
python3 <areg-sdk>/tools/schema_help.py EventList --document fsml
python3 <areg-sdk>/tools/schema_help.py --list --document siml
```

`--full` on a type name adds what its values mean; `--search <word>` finds a name.
Never open a `.xsd`: each is 20-50 KB, re-sent with every later request.

## 5. Documents, application and build -- one command

**Give this call the same timeout.** Timed out, run it again; moved to the background,
wait for it and never start a second build.

```
python3 <areg-sdk>/tools/agent/build_project.py --spec design.json --write design.json <<'AREG_EOF'
{ ...the whole design... }
AREG_EOF
```

`--write <file>` saves standard input to that file and builds, in one call, even when
the harness offers its own editor. With no here-document, write the file and run the
command without `--write` in one message.
The same input, or `--edit`, changes lines of a file: `== <file>`, `<<<<<<< SEARCH`,
the old lines, `=======`, the new lines, `>>>>>>> REPLACE`.

The command runs these steps and stops at the first failure, which it names:
`documents` (from the spec), `application` (from the documents), `worksheet`
(`bodies.txt` applied), `contract` (mistakes that compile and fail later), `configure`,
`build`, and with `--run` the `scenarios`. Every later build is this command, in
seconds.
`src/` is written again only after a `design.json` change; `--regenerate` writes it
again anyway, **discarding what `bodies.txt` does not carry**.

**A state machine is folded into the provider** when the spec declares one: the action
handler is a base, every action is declared, and there is no separate host component to
write, merge or delete.

The application is the whole of `src/`: each component in a `.hpp` and `.cpp` named
after its class, and a `main.cpp` holding the model and `main()`. In `ipc` each
program has a folder (`src/provider/`, `src/consumer/`, or the names of `"programs"`);
in `local` the files are flat. The mode is read from `scenarios.json`, so no later
command repeats it.

**It compiles and runs as written.** The model, `main()`, the connection test and
every `notify_on_*` subscription are already correct and need no page; `scenarios.json`
names the generated programs.

Each place your logic goes is one marker line, `// TODO(you) <name>: <what>`. The
command prints every marker; `gen_skeleton.py --todos` reprints those left, each as its
`bodies.txt` section.

**Two kinds of code.** Generated code, `codegen.jar`'s output in `build/generate/`, is
rewritten on every build: never edit it. `src/` is yours: change it only through
`bodies.txt` and `fix.txt`, which fill its markers. Code the tool writes no shape for --
a consumer's worker thread -- is a file of your own, registered in `main.cpp` (`37-threads.md`,
`32-model.md`, `10-new-project.md`): a `"sources"` entry of `design.json`, compiled, its
code one worksheet section. `--regenerate` drops what is outside the markers.

`gen_skeleton.py --doc <document> --contract` prints every signature and every
generated data type in a few hundred tokens and writes no file: read that instead of a
generated header. Never invent a method name on a generated base class: the names
follow a fixed rule, and the tool has applied it.

## 6. Implement

**The worksheet is already written.** The section 5 command wrote `worksheet.txt`: one
section per open marker, in file order, each naming its function, the names its class
carries, and the contract the body is written against. **No generated file has to be
opened to write a body.** Read the worksheet whole, then write `bodies.txt` -- each
`== <marker>` line with its code under it -- and send it in one call: section 7's
command applies it before it compiles. An edit per body, or a rewritten file, costs
the most.

A line tagged `// placeholder(you)` -- a default `response_`, a `return false;` --
stands until the marker above it is filled, which removes it. An untagged line under a
marker is real code and stays.

**After a build or a run, a changed body goes in `fix.txt`**: send every section you
change with `--write fix.txt` on section 7's command. It is folded into `bodies.txt`,
which keeps every body, so each is rewritten where it stands and `--regenerate` gets it
back. A failing check names its own section, and that is the section to change: the fix
is one call, and no generated file is opened.

`30-provider.md`, `31-consumer.md` and `32-model.md` describe code the tool already
wrote: open them only to add what it does not write, or for a numbered section
`51-debug.md` or `05-design.md` names -- that section, not the page.

The worksheet lists the `areg::String` calls bodies use: a floor, not a limit. Open
`40-base-api.md` only for a container or a call the list lacks. For one framework name
-- a signature, an overload, what a class declares -- ask instead of reading:

```
python3 <areg-sdk>/tools/agent/api_help.py start_timer
python3 <areg-sdk>/tools/agent/api_help.py Timer --class
```

**`scenarios.json` is in the worksheet too**, as its last sections, which say what
each expectation line is and which program prints it: write them in the same request.

## 7. Build and run -- one command

```
python3 <areg-sdk>/tools/agent/build_project.py --spec design.json --write bodies.txt --run <<'AREG_EOF'
== <marker>
<code>
AREG_EOF
```

Section 5's command with `--run`: once built, it starts the router and every program
and checks the lines each logs. Exit 0 is a pass. **After every fix, use it with
`--write fix.txt`**: applying, building and running are one request.

**The peer going away is a scenario too**: a scenario-level `"stop"`. The generator
writes it for a stepped consumer with a reconnect deadline; a trigger it cannot pick is
a worksheet section. The run prints the line each expectation matched: that output is
the evidence for the report.

**Never start the programs by hand** (`prog &`, `sleep`, `pkill`, `ps`): it is not
repeatable, it leaves processes behind, and a `pkill` or `grep` that matches nothing
exits non-zero, which a harness shows as a failed call with no output. `run.sh` is for
a person watching; you run a scenario.

**For the raw output of a run, ask the runner, not the shell.** The command prints
only what a fix needs, verdict last: read it unpiped, as a cut drops lines a later
scenario points back to. `--verbose` prints every line each program wrote, a temporary
diagnostic printout too; `--only <name>` runs one scenario. Together they are the whole
of ad-hoc debugging, and leave nothing running.

**Every request re-sends the whole conversation**, so the bill is the requests times
what each carries. Pipe a command of your own that can print hundreds of lines --
`find`, `ls -R`, a raw compiler run -- through `grep` or `head`.

## 8. Fix -- bounded, then stop

You are finished when it builds **and** every scenario passes, each requirement a run
can show printed by the check that compared it. One no run can show -- a long deadline,
a failure exit -- is implemented and reported as not shown; one the code lacks is a
fix. What areg does is relied on, never tested: subscribed while connected, an
attribute's handler gets its value at once (`DataIsInvalid` until the provider's
arrives), then every change, and a broadcast or response only those sent after the
subscription; a thread takes one provider's messages in the order sent; a consumer is
told its provider left, a provider that a consumer left. What the application does then
is shown; a requirement that is one of these is reported as areg's, even where a task
counts only what a run shows. Lines the first pass lacks are added once, in the next
pass; a failure is fixed until finished within:

- at most **3 build-and-fix cycles**
- at most **3 run-and-fix cycles**

Fix the cause, not the symptom. Widening a timeout, adding a sleep, retrying,
retiming the code under test, deleting an assertion or loosening what the scenario
expects is not a fix.

Failing after the third cycle of either kind: **stop and report** what fails, the
exact output, what you tried, the cause you suspect. "This did not converge" is a
useful result; a half-built application is not.

## 9. Never

- Never modify, add to or delete anything inside areg-sdk.
- Never search a filesystem for an areg file. A path a page names resolves under
  `<areg-sdk>/docs/agent/` or `<areg-sdk>/tools/agent/`. A `find`, `locate` or `ls -R`
  outside your project runs for minutes. Report a path that does not resolve and
  continue without it.
- Never edit generated code (section 5): change `design.json` instead.
- Never diagnose a refused document from a schema. Read the
  `error[<number>/<RULE_NAME>]` message, its `file:line:col:` prefix and its `fix:`
  line where it carries them, else run
  `python3 <areg-sdk>/tools/explain_rule.py <number> --at <Element>/@<Attribute>`, which
  always has the rule and its fix. A spelling question goes to `schema_help.py` (section 4).
- Never run a script under `<areg-sdk>/tools/` that this page does not name. The rest
  check the SDK's own corpus, tell you nothing about your application, and cost a
  request each.

## 10. Stop immediately if

The size of a task is never a reason to stop: markers, programs and steps are the
tools' job. Stop only for this:

- **A tool generates wrong or broken code from your `design.json`.** Its output can be
  defective: not every feature is exercised. Never edit generated code and never work
  around the defect by hand. Stop and report exactly:
  which generated file, which lines, what it produced, what it should have produced,
  and which part of your design triggered it. That report is worth more than a
  finished application.

## 11. Done

Finished is section 8's condition. Section 7's command ends on
`check_contract.py . --strict`, which allows no open marker: never run it again by hand.
Report what the scenarios proved, from their lines. Measure nothing for it.
