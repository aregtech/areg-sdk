# Change an existing project

For a project that already has code: a program, a service, a GUI application or a library.
Never scaffold it again or start over. Read the sources the change touches first, and keep
their style and the behaviour nobody asked to change.

## 1. Which kind of project

| The project has | You change |
|---|---|
| `areg-project.json` whose `"spec"` names a file that exists | that file, for everything section 2 lists; the logic in `src/` |
| anything else | the `.siml`, `.dtml`, `.fsml` documents and the sources, by hand: section 3 |

## 2. A project built from design.json

1. Change `design.json`: a request, attribute, broadcast or type in its interface;
   `timers`, `workers`, `steps`, a `"machines"` block; a new service or program in
   `"interfaces"` and `"programs"`; a class of your own, such as a custom event, in
   `"sources"`. `gen_docs.py --rules steps` prints a block's rules;
   so for `timers`, `workers`, `sources`, `machine`.
2. Run `build_project.py`. It **merges** the change into `src/`: new handlers arrive with
   a marker, code of the project stays, and it prints the sections to write. A body
   whose handler is gone, as `response_x` once a step awaits it, moves to `build/replaced/`.
3. Pipe those sections to `--write fix.txt --run`, with a scenario for the new behaviour.

- **`src/` is the only place code is kept.** Edit a body there, or send it as a section
  of `fix.txt`, which replaces it.
- `areg-generated.json` records what the generator wrote. Commit it with the change: a
  clone merges by it. Two branches that changed it: merge `design.json` and `src/`, take
  either copy and build.
- A line you and the generator both changed stays; the build stops and prints the
  generator's: put it in by hand, build again.
- Without that record a handler the design dropped stays, and the contract check names it:
  delete it.
- `--regenerate` drops all code outside the bodies, with a copy in `build/replaced/`.
  No change needs it.

## 3. A project written by hand

| Change | Do |
|---|---|
| Extend a service | its `.siml` (below), then the names of `20-service-interface.md` section 3: override each new `request_` in **every** provider, subscribe in the consumers that want it |
| New service | a new `.siml`; one more `addServiceInterface(<library> <path>)` line, which may name a library that already has documents; a provider, `30-provider.md`; its registration, `32-model.md` |
| New provider or consumer | `gen_skeleton.py --doc <the .siml> --out <dir> --only provider` (or `consumer`) writes the class; name the `.cpp` on its `addExecutable` line and register it in the model |
| One component with several services | `24-component.md` |
| Custom event: new, or more data in one | `23-events.md`. A new field gets a default, and is copied by the copy constructor and the assignment when those are written out |
| Timer | `33-timers.md` |
| Worker, or work moved off a component thread | `37-threads.md` section 2 decides, `38-workers.md` shows it |
| State machine: a state, trigger or action | the `.fsml`, `22-state-machine.md`; a new action is a new override in the component that owns the machine |
| Thread, watchdog, role name | `32-model.md`, `37-threads.md` |

The elements of a `.siml`, in this order; every `ID` in the document is unique, and a new
one takes the next free number:

```xml
<DataTypeList>
    <DataType ID="2" Name="Greeting" Type="Structure">
        <FieldList>
            <Field ID="3" Name="count" DataType="uint32"><Value IsDefault="true">0</Value></Field>
        </FieldList>
    </DataType>
    <DataType ID="4" Name="GreetingList" Type="Container">
        <Container>Array</Container>
        <BaseTypeValue>Greeting</BaseTypeValue>
    </DataType>
</DataTypeList>
<AttributeList>
    <Attribute ID="5" Name="total" DataType="uint32" Notify="OnChange"/>
</AttributeList>
<MethodList>
    <Method ID="6" Name="list_greetings" MethodType="Request" Response="list_greetings">
        <ParamList><Parameter ID="7" Name="since" DataType="uint32"/></ParamList>
    </Method>
    <Method ID="8" Name="list_greetings" MethodType="Response">
        <ParamList><Parameter ID="9" Name="greetings" DataType="GreetingList"/></ParamList>
    </Method>
    <Method ID="10" Name="idle" MethodType="Broadcast"/>
</MethodList>
```

Then `check_contract.py . --strict`, the project's own build, and its tests.

## 4. What a change must respect

- **Programs updated separately need a new version**: `"version"` in `design.json`,
  `Version` in the `.siml`. A consumer connects to the same major and the same or a higher
  minor. Something added: raise the minor, update the provider first. Something removed, or
  a parameter changed, its unit included: raise the major, update both. Messages go by name,
  not by `ID`: a renumbered `.siml` changes nothing.
- **A handler is not told who called.** When the answer depends on the caller, the request
  carries a parameter that identifies it. Nor does `consumer_connected` tell which of these
  left: let a client renew its entry, and drop one not renewed in time.
- **A thread runs one handler at a time**, so a long one delays every message and timer of
  its thread, the message asking it to stop included: a job that must be cancelled checks
  a `std::atomic_bool` that the other thread sets.
- A new behaviour gets a check that fails without it: `52-testing.md`, or a scenario.
