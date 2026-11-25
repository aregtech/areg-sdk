# Runbook: building an application on areg

The procedure, start to finish. Four values run through it: `<areg-sdk>` is the SDK
checkout, read only; the **task** is what the software must do; `<project>` is a C
identifier naming the project; `<mode>` is `local` for one process or `ipc` for two;
`pubsub` is `local` whose interface adds attributes and broadcasts.

On Windows, read commands as `AGENTS.md` section 4 says. `build_project.py` passes
`-j8`, so no command here carries one.

---

## 1. Where you work

**The directory this session started in is the project root.** Work there, exactly
there. Do not create a directory for the project, do not `cd` anywhere, and do not
move the work under your home directory. Every command below runs from that
directory, and every relative path is relative to it. The scaffold command checks
it: if it refuses a root inside areg-sdk or one already holding a project, **stop
and say so** rather than writing into it.

## 2. Scaffold, before you open a documentation page

```
python3 <areg-sdk>/tools/agent/setup_project.py --name <project> --root . --mode <mode> --sdk-root <areg-sdk> --features <list>
```

`<list>`, comma-separated or `""`: what the design needs beyond services and data types,
`machine` (an answer depends on what came before), `timers` (a provider's delayed or
periodic work), `workers` (a provider's thread for slow, periodic or many tasks, or one started on
request), `steps` (a program that drives a sequence and exits), `sources` (files of your
own, a class no feature writes). `design.json` holds
only those; `gen_docs.py --rules <name>` prints the rules of one left out.

That writes a project that already builds and runs:

| File | What it is |
|---|---|
| `CMakeLists.txt` | finds or fetches areg -- do not rewrite it |
| `src/CMakeLists.txt` | the three lines declaring the service and the two apps |
| `src/services/*.siml` | an example contract; you replace its contents |
| `src/provider.cpp`, `src/consumer.cpp` | placeholders section 5 replaces |
| `design.json` | your design, empty: section 3 fills it |
| `areg-project.json` | the spec a later build reuses |
| `config/project.init` | router and log settings; `main()` reads it |
| `scenarios.json` | what to run, and the lines that prove it |
| `run.sh`, `run.bat` | starts the router and both applications |
| `AGENTS.md` | the guide of a later session that starts here |

It restates this page and the SDK's `AGENTS.md`: skip it.

## 3. Design

Decide the requests, responses, broadcasts, attributes and data types.
After the scaffold, in one request, each its own call, as chained output is cut: read
`design.json`, run `gen_docs.py --example service`, adding `programs` when the task has
more than two programs, more than one service or parts on threads of their own, and
`submachine` when a machine hosts another (the service example already holds a
machine), plus `22-state-machine.md` when an answer depends on what came before;
`05-design.md` only for a doubt the rules in `design.json` leave. Open nothing else
before it is written.

**A provider reads its own attributes back.** An attribute gives the provider a getter
as well as a setter, so state the service already carries needs no shadow member beside
it. Decide that here: adding one later means changing the spec after it has been
generated, which is the most expensive edit a run makes.

**An attribute publishes only the values it declares.** If a state machine drives the
work, every phase a peer must tell apart -- suspended and waiting phases included -- is
a value of the enum the peer subscribes to, or the peer cannot see that phase at all.
Under the default `Notify="OnChange"` it is worse: a phase left and re-entered re-sets
the value already held, and no update is sent, so a step waiting for one waits for ever:
declare such an attribute `Always`. Decide both here; `gen_docs.py` notes them only
after generating.

**A provider's messages arrive in the order sent**: a `set_` before a `response_`
delivers the update first. A check sees only what arrived before the message its step
awaits, so a step awaits the message sent last.

## 4. The documents

**Every document is written from `design.json`, which the scaffold already wrote**:
every key present and empty, each section with a `#|` note on what its values may be.
Fill the values and keep the keys; no XML, `ID` or `To` is written by hand. A sample
left as written is skipped and an empty value is absent, so delete only a section the
task does not need. A key the generator does not read is refused by name.
`gen_docs.py --example` prints a finished design of another application, 196 lines
read in one call: do not page it. It is the shape, and the `#|` notes are the rules:
with both read, write `design.json` whole and build it in one call: section 5's
command with `--write design.json`. `gen_docs.py` ignores the notes.
A consumer that drives a scenario and exits lists it as `"steps"`, branching included,
and what it gives up after as `"driver"`: the generator writes them as
plain consumer code, no `.fsml`, and declares `stay()`, `go_to(Step::Name)` and
`fail("why")` for each check. Its template notes say what makes a step and what each
awaits. Writing that by hand is the largest avoidable cost here.

The spec holds `"datatypes"` (one `.dtml`, when two documents share a type),
`"interfaces"` (a `.siml` each) and `"machines"` (a `.fsml` each). Everything is named:
a state names its target state, a guard names an attribute, a parameter names its type,
and the tool refuses a name that was never declared.
A large project splits the spec across files and passes each with its own `--spec`.

- **A service interface, a `.siml`. Always.** The interface between the programs.
- **A state machine, a `.fsml`, only if** behaviour depends on what happened before
  and a chain of `if` cannot express it cleanly: pausing and resuming mid-sequence, a
  retry count with a limit, a mode that changes what the same input means. If the
  task says the logic must be a state machine, write one. If it rules one out, or
  plain code is enough, do not. In a machine, behaviour reached from more than one
  place is one machine, hosted by a `"submachine"` state in each, never duplicated
  states.

**Only after the generator refuses a document over a name, ask the grammar**: until
then `gen_docs.py` writes every name of `design.json`. `<areg-sdk>/tools/schema_help.py`
answers one name out of the schemas the generator validates against -- an element, an
attribute (`State/@Kind`), a type (`tStateKind`) or a bare attribute name -- in a few
lines:

```
python3 <areg-sdk>/tools/schema_help.py EventList --document fsml
python3 <areg-sdk>/tools/schema_help.py --list --document siml
```

`--full` on a type name adds what its values mean and `--search <word>` finds a name.
Never open a `.xsd`: 20-50 KB each, re-sent with every later request.

## 5. Documents, application and build -- one command

**This call compiles the framework itself, so give it a command timeout of 10 minutes
(600000 ms).** A slower build returns a timeout or moves the call to the background,
and neither is a failure of the build. Moved to the background, wait for it to finish
and never start a second build; timed out, run the same command again.

```
python3 <areg-sdk>/tools/agent/build_project.py --spec design.json --write design.json <<'AREG_EOF'
{ ...the whole design... }
AREG_EOF
```

`--write <file>` makes this a bulk-edit tool: it saves standard input to that file
and builds in one call, even if a harness prefers its editor. A shell with no
here-document writes the file and runs this in one message.
That here-document, or `--edit`, changes lines of your files: `== <file>`,
`<<<<<<< SEARCH`, the old lines, `=======`, the new lines, `>>>>>>> REPLACE`.

Six steps, none a decision: the documents from the spec, the application from them,
`bodies.txt` applied, the contract checked (mistakes that compile cleanly and fail
later), configure, build. It stops at the first failure and names the step. Pass `--spec`
once per spec file. `--regenerate` writes the application again, **discarding what
`bodies.txt` does not carry**; without it a run rebuilds, and writes `src/` again only
after a `design.json` change. Every later build is this one, in seconds.

**A state machine is folded into the provider automatically** when the spec declares
one: the action handler is a base, every action is declared, and there is no separate
host component to write, merge or delete.

The application is the whole of `src/`: each component in a `.hpp` and `.cpp` named
after its class, and a `main.cpp` holding only the model and `main()`, in a folder per
process (`src/provider/`, `src/consumer/`) or flat for one. The mode comes from
`scenarios.json`, so it is never given twice.

**It compiles and runs as written.** The model, `main()`, the connection test and
every `notify_on_*` subscription are already correct, so none of them needs a page.
`scenarios.json` is pointed at what was generated.

Every place a rule of yours belongs is one line: `// TODO(you) <name>: <what>`, and
the command prints all of them; `gen_skeleton.py --todos` reprints whichever are
left, each as its `bodies.txt` section. **These files are yours, not generated:** `bodies.txt` fills their
markers and none is reread; add what the tool writes no shape for -- a consumer's worker
thread -- as files of your own, registered in `main.cpp` (`37`, `32`, `10`): no workaround. Each is a design.json `"sources"` entry, compiled, its
whole text one worksheet section. `--regenerate` drops what lies outside markers.

`gen_skeleton.py --doc <document> --contract` prints every signature and every
generated data type in a few hundred tokens and writes no file. Read that instead of
opening a generated header. Never invent a method name on a generated base class: the
names come from a fixed rule and the tool has applied it.

## 6. Implement

**The worksheet is already written.** `gen_skeleton.py` wrote `worksheet.txt`: one
section per open marker, in file order, each naming the function it sits in, the names
each generated class already carries, and the contract every body is written against.
**No generated file has to be opened to write a body.** Read it whole, then write
`bodies.txt` -- each `== <marker>` line with the code under it -- and run it in one
call: section 7's command with `--write bodies.txt` applies it before it compiles.

**The whole implementation is two requests.** One edit per body or a full rewrite
costs most.

A line tagged `// placeholder(you)` stands only until the marker above it is filled --
a default `response_`, a `return false;`. The filler takes it away with that marker. An
untagged line under a marker is real code and stays.

**A body changed after a build or a scenario run goes in `fix.txt`**: every section you
change, sent with `--write fix.txt` on section 7's command. It is folded into
`bodies.txt`, which keeps every body, so it is rewritten where it stands and
`--regenerate` gets it back. A failing check names its own section, so the section to
change is the one the failure printed: the fix is one call, and no generated file is
opened.

`30-provider.md`, `31-consumer.md` and `32-model.md` describe code the tool already
wrote: open them only to add what it does not write, or for a numbered section
`51-debug.md` or `05-design.md` names -- that section, not the page.

The worksheet lists the `areg::String` calls bodies use, a floor, not a limit. Open
`40-base-api.md` only for a container or a call it lacks, and for a single framework
name -- a signature, an overload, what a class declares -- ask instead of reading:

```
python3 <areg-sdk>/tools/agent/api_help.py start_timer
python3 <areg-sdk>/tools/agent/api_help.py Timer --class
```

**`scenarios.json` is in the worksheet too**, as its last sections, which say what
each expectation line is and who prints it: it is written in the same request.

## 7. Build and run -- one command

```
python3 <areg-sdk>/tools/agent/build_project.py --spec design.json --write bodies.txt --run <<'AREG_EOF'
== <marker>
<code>
AREG_EOF
```

The section 5 command with `--run`: it builds, then starts the router and every
process and checks the lines each one logs. Exit 0 is a pass. **Run it after
every fix too** -- worksheet, build and run are one request.

**The peer going away is a scenario too**, not terminal work: a scenario-level
`"stop"`. The generator writes it for a stepped project of programs; a trigger it cannot
pick is a worksheet section. One run then prints the line each expectation matched, and
that output is the evidence for the report.

**Never start the processes by hand** (`prog &`, `sleep`, `pkill`, `ps`): it is not
repeatable, it leaves processes behind, and a `pkill` or `grep` that matches nothing
exits non-zero, which a harness shows as a failed call with no output. `run.sh` is for
a human watching; a scenario is what you run.

**When you need the raw output of a run, ask the runner for it, not the shell.**
`--verbose` prints every line each process wrote, which is where a temporary
diagnostic printout comes back; `--only <name>` runs one scenario. Together they are
the whole of ad-hoc debugging, and they leave nothing running.

**Every request re-sends the whole conversation**, so the bill is the requests times
what each one carries. Never pour a log into it: anything that can print hundreds of
lines -- `find`, `ls -R`, a raw compiler run -- is piped through `grep` or `head`.

## 8. Fix -- bounded, then stop

You are finished when it builds **and** every scenario passes, each requirement a run
can show printed by the check that compared it. One no run can show -- a long deadline,
a failure exit -- is implemented and reported as not shown, never proven by another
revision; one the code lacks is a fix. Keep going until then, within:

- at most **3 build-and-fix cycles**
- at most **3 run-and-fix cycles**

Fix the cause, not the symptom. Widening a timeout, adding a sleep, retrying,
deleting an assertion or loosening what the scenario expects is not a fix.

Still failing after the third cycle of either kind? **Stop and report**: what fails,
the exact output, what you tried, what you think the cause is. An honest "this did
not converge" is a useful result; a half-built application is not.

## 9. Never

- Never modify, add to or delete anything inside areg-sdk.
- Never search a filesystem for an areg file. The documentation lives under
  `<areg-sdk>/docs/agent/` and the tools under `<areg-sdk>/tools/agent/`, and a path a
  page names resolves under one of them. A `find`, a `locate` or an `ls -R` that
  leaves your own project can run for minutes, and its output is then re-sent with
  every later request. If a path does not resolve, report it and carry on without it.
- Never edit a generated file. The generate target is rewritten on every build;
  change the document instead.
- Never diagnose a refused document from a schema. Read the
  `error[<number>/<RULE_NAME>]` message, its `file:line:col:` prefix and its `fix:`
  line where it carries them, then
  `python3 <areg-sdk>/tools/explain_rule.py <number> --at <Element>/@<Attribute>`, which
  always has the rule and its fix. A schema says what an element may contain, never
  which rule refused it or why. Reading one for a spelling is section 4.
- Never run any other script under `<areg-sdk>/tools/`. The rest check the SDK's own
  corpus, tell you nothing about your application, and cost a turn each.

## 10. Stop immediately if

Never for size: markers, programs and steps are the tools' job.

- **The generator produces wrong or broken code from your document.** It is not
  exercised for every feature and its output can genuinely be defective. Never edit a
  generated file and never work around the defect by hand. Stop and report exactly:
  which generated file, which lines, what it produced, what it should have produced,
  and which part of your document triggered it. That report is worth more than a
  finished application.

## 11. Done

Finished is `build_project.py --run` passing. Its last step is `check_contract.py .
--strict`, the pass that allows no open marker, so nothing is run again by hand. Say what
the scenarios proved from the lines they printed. Measure nothing to say it.
