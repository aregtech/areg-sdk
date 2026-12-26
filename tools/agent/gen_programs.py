"""Write an application of several programs from the "programs" block of design.json.

Each program is an executable in its own folder under src/, with its own main() and
model. A component of a program provides a service (as one or more named instances),
drives the scenario as a consumer of one, or watches one; any component also uses other
services through a client member per provider role. Every rule is a TODO(you) marker,
and worksheet.txt carries every one of them, as for an application of one service.

    python3 gen_skeleton.py --programs --spec design.json [--force]

A module of gen_skeleton.py, which runs it for --programs.
"""
import itertools
import json
import os
import re
import sys

import gen_docs
import gen_skeleton as gs


def fail(message):
    # Output already printed is flushed first, so the error follows what it is about.
    sys.stdout.flush()
    sys.stderr.write('error: {}\n'.format(message))
    sys.exit(1)


def program_dir(program):
    return program['name'] + '/'


class Component:
    """One component of one program, with everything its class is written from."""

    def __init__(self, program, kind, iface, entry):
        self.program = program
        self.kind = kind
        self.iface = iface
        self.entry = entry
        self.roles = []
        self.role = None
        self.uses = []
        self.machine = None
        self.machine_doc = None
        self.cls = None
        self.steps = ()
        self.hold = None
        self.argued = False
        self.name = entry.get('name')
        self.thread = entry.get('thread')
        self.workers = ()
        self.timers = ()


def load_project(specs):
    loaded = [(path, gen_docs.load_spec(path)[0]) for path in specs]
    return gen_docs.merge(loaded)


def components_of(project, specs, services_dir):
    """Every component, its class named, its documents read."""
    ifaces = {}

    def interface(name):
        if name not in ifaces:
            path = os.path.join(services_dir, name + '.siml')
            if not os.path.isfile(path):
                fail('{} does not exist: the documents are written before the '
                     'programs, by build_project.py --spec'.format(path))
            ifaces[name] = (gs.Interface(path), path)
        return ifaces[name]

    # A machine runs in the provider of the service that names it. With none named,
    # the one machine no other machine hosts runs in the one provided service, as an
    # application of one service has it.
    pairs = [(service['name'], machine['name'])
             for service, machine in gen_docs.paired(project)]
    if not pairs:
        hosted = set(inner.get('name') if isinstance(inner, dict) else inner
                     for entry in project['machines'] if isinstance(entry, dict)
                     for inner in entry.get('submachines') or [])
        top = [entry['name'] for entry in project['machines']
               if isinstance(entry, dict) and entry.get('name') not in hosted]
        provided = [service for _, _, kind, service in gen_docs.program_components(project)
                    if kind == 'provides']
        if len(top) == 1 and len(provided) == 1:
            pairs = [(provided[0], top[0])]
    machines = {}
    for service, name in pairs:
        path = os.path.join(services_dir, name + '.fsml')
        found = gs.Interface(path)
        found.load_imports()
        machines[service] = (found, path)

    found = []
    for program, entry, kind, service in gen_docs.program_components(project):
        iface, _ = interface(service)
        component = Component(program, kind, iface, entry)
        if kind == 'provides':
            component.roles = list(entry.get('roles') or [gs.provider_name(iface)])
            component.workers = gs.workers_of(specs, iface)
            if service in machines:
                component.machine, component.machine_doc = machines[service]
        else:
            component.role = entry.get('role') or gen_docs.consumed_role(project, service)
            component.timers = gs.timer_entries(entry.get('timers'))
        component.connects = gen_docs.connect_seconds(entry)
        # Entries naming one service, each with its own role, are one client class.
        merged = {}
        for used, roles in gen_docs.component_uses(entry, project):
            merged.setdefault(used, [])
            merged[used] += [role for role in roles if role not in merged[used]]
        for used, roles in merged.items():
            component.uses.append((interface(used)[0], roles))
        found.append(component)

    # A class name is a file name, and a section of the worksheet is told apart by
    # its file, so every class of the project gets a name of its own.
    watched = {}
    used = {}
    used_here = {}
    for component in found:
        if component.kind == 'watches':
            watched[component.iface.name] = watched.get(component.iface.name, 0) + 1
        for iface, _ in component.uses:
            used[iface.name] = used.get(iface.name, 0) + 1
            here = (component.program['name'], iface.name)
            used_here[here] = used_here.get(here, 0) + 1
    for component in found:
        prefix = gs.pascal(component.program['name'])
        if component.kind == 'provides':
            component.cls = gs.provider_name(component.iface)
        elif component.kind == 'drives':
            component.cls = gs.consumer_name(component.iface)
            reached = dict((role, (iface, member_of(role)))
                           for iface, roles in component.uses for role in roles)
            component.steps = gs.steps_of(specs, component.iface, reached, component.role)
            component.hold = gs.peer_hold(component.steps, component.cls)
        else:
            component.cls = (prefix if watched[component.iface.name] > 1 else '') + \
                component.iface.name + 'Watcher'
        component.clients = []
        label = gs.pascal(component.name or (component.roles[0] if component.roles
                                             else component.role) or '')
        for iface, roles in component.uses:
            here = used_here[(component.program['name'], iface.name)]
            name = (prefix if used[iface.name] > here else '') + \
                (label if here > 1 else '') + iface.name + 'Client'
            component.clients.append((iface, roles, name))
    argued = set(id(c.program) for c in found if c.hold)
    for component in found:
        component.argued = id(component.program) in argued
    names = {}
    for component in found:
        for name in [component.cls] + [c[2] for c in component.clients] + \
                [worker['name'] for worker in component.workers]:
            who = 'the "{}" component of program "{}"'.format(
                component.name or (component.roles[0] if component.roles else component.role),
                component.program['name'])
            if name in names:
                fail('two components of the design would both be the class {}: {} and {}. '
                     'Give the second its own program, or let one component use the '
                     'service for both'.format(name, names[name], who))
            names[name] = who
    return found, ifaces


def member_of(role):
    """The member a client of one provider role is held in."""
    return 'm' + gs.pascal(role)


def forwards(steps, roles, kind, name, indent):
    """The calls handing one message of this client to the driver's step checks, one per
    role a step awaits it from; a client of several roles calls only for its own."""
    pad = ' ' * indent
    lines, done = [], set()
    for step in steps:
        role = step.get('role')
        if role not in roles or step['awaits'] != (kind, name) or role in done:
            continue
        done.add(role)
        call = 'mOwner.{}({});'.format(gs.role_method(step), ', '.join(
            param for _, param in gs.generated_values(gs.role_params(step))))
        if len(roles) > 1:
            lines += [pad + 'if (mRole == "{}")'.format(role), pad + '{',
                      pad + '    ' + call, pad + '}']
        else:
            lines.append(pad + call)
    return lines


def waits_of(components, specs, program):
    """Every wait of one program on another that can end it, as (component, service, role,
    connect seconds, reconnect seconds); a role provided in the program itself is none."""
    home = set((c.iface.name, role) for c in components
               if c.program is program and c.kind == 'provides' for role in c.roles)
    found = []
    for c in components:
        if c.program is not program:
            continue
        if c.kind == 'provides':
            lost = gs.consumers_of(specs, c.iface)['reconnect_seconds']
            if lost:
                found.append((c, c.iface.name, None, 0, lost))
        else:
            driver = gs.driver_of(specs, c.iface)
            found.append((c, c.iface.name, c.role,
                          c.entry.get('connect_seconds', driver['connect_seconds'])
                          if c.kind == 'watches' else driver['connect_seconds'],
                          driver['reconnect_seconds']))
        for iface, roles in c.uses:
            back = gs.driver_of(specs, iface)['reconnect_seconds']
            found += [(c, iface.name, role, c.connects.get(iface.name, 0), back)
                      for role in roles]
    return [w for w in found if (w[1], w[2]) not in home and (w[3] or w[4])]


def alone_programs(components, specs, order, lead, binary):
    """The example scenario starting at once the programs that end by a connect deadline
    without the others, the lead last; None when the lead has no such deadline."""
    def ends(program, group):
        there = set((c.iface.name, role) for c in components
                    if c.program in group and c.kind == 'provides' for role in c.roles)
        return [w for w in waits_of(components, specs, program)
                if w[3] and (w[1], w[2]) not in there]
    others = [p for p in order if p is not lead][:8]
    group = next((list(some) + [lead] for size in range(len(others), -1, -1)
                  for some in itertools.combinations(others, size)
                  if all(ends(one, list(some) + [lead]) for one in list(some) + [lead])), [])
    if not group or len(order) < 2:
        return None
    procs = []
    for program in group:
        spec = {'binary': binary(program), 'exit': 1}
        if program is group[-1]:
            spec['lead'] = True
        if all(w[0].kind != 'provides' and w[2] == w[0].role and w[1] == w[0].iface.name
               for w in ends(program, group)):
            spec['expect'] = [gs.CONNECT_FAIL]
        procs.append(spec)
    longest = max(min(w[3] for w in ends(p, group)) for p in group)
    return ('alone', {'router': True, 'timeout': max(30, longest + 10), 'procs': procs})


def client_class(owner, iface, roles, cls, reconnect, driving=False, steps=(), connect=0,
                 shared=False):
    """The client of one used service: a consumer base, subscribed, every answer a marker.

    A provider that goes away is waited for reconnect seconds, the "driver" setting of
    that service, and the section that runs then decides; 0 waits for ever. With connect
    seconds, the first connection is waited for that long once the owner starts. A
    message a step awaits with "role" goes on to the driver's check of that step. Shared
    says other parts of the program wait on deadlines too, in this component or another.
    """
    pad = ' ' * (len(cls) + 13)
    lines = ['class {} final : public    {}ConsumerBase'.format(cls, iface.name),
             '{}, private   areg::TimerConsumer'.format(pad),
             '{',
             'public:',
             '    {}(const areg::String & role, areg::ComponentThread & thread, {} & owner)'
             .format(cls, owner),
             '        : {}ConsumerBase(role, thread)'.format(iface.name),
             '        , areg::TimerConsumer()',
             '        , mOwner(owner)',
             '        , mRole(role)',
             '        , mThread(thread)',
             '        , mDeadline(static_cast<areg::TimerConsumer &>(*this), role)',
             '    { }',
             '']
    if connect:
        lines += ['    //! Starts the wait for the first connection; the connection stops it.',
                  '    void arm_connect_deadline()',
                  '    {',
                  '        mDeadline.stop_timer();',
                  '        mDeadline.start_timer(cConnectSeconds * 1000, '
                  'static_cast<areg::DispatcherThread &>(mThread),',
                  '                              areg::TimerBase::ONE_TIME);',
                  '    }',
                  '']
    early = driving and bool(iface.attributes)
    if early:
        lines += ['    //! Runs each update body once on the value held, when an update arrived',
                  '    //! before the steps of the owner began.',
                  '    void deliver_early()',
                  '    {',
                  '        if (mEarly == false)',
                  '        {',
                  '            return;',
                  '        }',
                  '',
                  '        mEarly = false;']
        for attr_name in gs.subscribe_order(iface.attributes, steps, roles):
            lines += ['        {',
                      '            areg::DataState lateState{ areg::DataState::DataIsInvalid };',
                      '            const auto lateValue = {}(lateState);'.format(
                          iface.spell('attribute', attr_name, 'get')),
                      '            {}(lateValue, lateState);'.format(
                          iface.spell('attribute', attr_name, 'on_update')),
                      '        }']
        lines += ['    }',
                  '']
    lines += ['protected:',
             '    bool service_connected(areg::ServiceConnectionState status, areg::ProxyBase & proxy) final',
             '    {',
             '        bool result{ false };',
             '        if ({}ConsumerBase::service_connected(status, proxy))'.format(iface.name),
             '        {',
             '            result = true;',
             '            if (areg::is_service_connected(status))',
             '            {'] + (
             ['                mWasConnected = true;'] if connect else [])
    for attr_name in gs.subscribe_order(iface.attributes, steps, roles):
        lines.append('                {}(true);'.format(
            iface.spell('attribute', attr_name, 'notify')))
    for name, _ in iface.broadcasts:
        lines.append('                {}(true);'.format(iface.spell('broadcast', name, 'notify')))
    lines += ['                mDeadline.stop_timer();']
    if driving:
        lines.append('                mOwner.client_connected();')
    lines += [gs.marker('connected', 'what {} does once this provider is connected; '
                        'mRole names it'.format(owner), 16),
              '            }',
              '            else if ((status == areg::ServiceConnectionState::Disconnected) ||',
              '                     (status == areg::ServiceConnectionState::ConnectionLost))',
              '            {',
              '                // The framework reconnects; the deadline is how long it is '
              'waited for.',
              '                if (is_quitting() == false)',
              '                {'] + (
              ['                    mOwner.client_lost();'] if driving else []) + [
              gs.marker('lost', 'what losing this provider means to {} while it is '
                        'waited for{}; the cReconnectSeconds deadline starts after it; '
                        'never quit here'.format(
                            owner, '; the steps of {} wait until it is back'.format(owner)
                            if driving else ''), 20),
              '                }',
              '',
              '                if ((cReconnectSeconds != 0) && (is_quitting() == false))',
              '                {',
              '                    mDeadline.stop_timer();',
              '                    mDeadline.start_timer(cReconnectSeconds * 1000, '
              'static_cast<areg::DispatcherThread &>(mThread),',
              '                                          areg::TimerBase::ONE_TIME);',
              '                }',
              '            }',
              '        }',
              '',
              '        return result;',
              '    }',
              '',
              '    void process_timer(areg::Timer & timer) final',
              '    {',
              '        if (&timer == &mDeadline)',
              '        {'] + (
              ['            // The stall watchdog of the owner counts again from here.',
               '            mOwner.resume_pace();'] if driving else []) + [
              '            mKeepRunning = false;',
              *([gs.marker('gone', 'what {} reports when this provider did not {}'
                        'within cReconnectSeconds; quit_with(1) follows{} unless this body '
                        'calls keep_running(){}{}'.format(
                            owner, 'connect within cConnectSeconds or come back '
                            if connect else 'come back ',
                            ', without run_failed,' if driving else '',
                            '; mWasConnected is false when it never connected, so nothing '
                            'was lost' if connect else '',
                            gs.FIRST_ENDS if shared else ''), 12),
              gs.placeholder('            GLOBAL_ERR("FAIL: %s did not {}", mRole.as_string(){});'
                             .format(*(('%s', ', mWasConnected ? "come back" : "connect"')
                                       if connect else ('come back', ''))))]
                if connect or reconnect else gs.filled('gone', 12)),
              '            if (!mKeepRunning)',
              '            {',
              '                quit_with(1);',
              '            }',
              '        }',
              '    }',
              '']
    for name, _ in iface.responses:
        handed = forwards(steps, roles, 'response', name, 8)
        lines += ['    void {}({}) final'.format(iface.spell('response', name),
                                                iface.generated_params('response', name)),
                  '    {'] + (gs.filled(iface.spell('response', name)) if handed else [
                  gs.marker(iface.spell('response', name),
                            'what this answer means to {}'.format(owner))]) + handed + [
                  '    }',
                  '']
    for name, _ in iface.requests:
        lines += ['    void {}({}) final'.format(
                      iface.spell('request', name, 'failed'),
                      iface.generated_params('request', name, 'failed').strip()),
                  '    {'] + gs.request_failed_report(name, 'mRole.as_string()') + [
                  '    }',
                  '']
    for name, params in iface.broadcasts:
        handed = forwards(steps, roles, 'broadcast', name, 8)
        lines += ['    void {}({}) final'.format(iface.spell('broadcast', name),
                                                iface.generated_params('broadcast', name)),
                  '    {',
                  gs.marker(iface.spell('broadcast', name),
                            'what this broadcast means to {}'.format(owner) + (
                                '; it runs before the step_ check of the same broadcast'
                                if handed else gs.unused_buffer(iface, name, params)))
                  ] + handed + [
                  '    }',
                  '']
    for attr_name, _ in iface.attributes:
        lines += ['    void {}({}) final'.format(
                      iface.spell('attribute', attr_name, 'on_update'),
                      iface.generated_params('attribute', attr_name, 'on_update').strip()),
                  '    {',
                  '        if (state == areg::DataState::DataIsOK)',
                  '        {']
        if early:
            lines += ['            if (mOwner.mStep == {}::Step::Start)'.format(owner),
                      '            {',
                      '                mEarly = true;',
                      '                return;',
                      '            }',
                      '']
        handed = forwards(steps, roles, 'update', attr_name, 12)
        slot = 'update_' + iface.spell('attribute', attr_name, 'get')
        lines += (gs.filled(slot, 12) if driving else
                  [gs.marker(slot, 'the new value is ready to use', 12)]) + handed + [
                  '        }',
                  '    }',
                  '']
    lines += ['public:',
              '    //! Called in the gone body, keeps the program running past it.',
              '    inline void keep_running()',
              '    {   mKeepRunning = true; }',
              '',
              'private:',
              '    {} & mOwner;    //!< The component this client works for.'.format(owner),
              '    const areg::String mRole;    //!< The provider role this client uses.',
              '    areg::ComponentThread & mThread;    //!< The thread its timer fires on.',
              '    areg::Timer mDeadline;    //!< How long a lost provider is waited for.',
              '    bool mKeepRunning{ false };    //!< Set by keep_running() in the gone body.'] + (
             ['    bool mWasConnected{ false };    //!< True once this provider has connected.']
             if connect else []) + [
              '    //! Seconds a lost provider is waited for. 0 waits for ever.',
              '    static constexpr uint32_t cReconnectSeconds{{ {} }};'.format(reconnect),
              '']
    if connect:
        lines += ['    //! Seconds the first connection is waited for once the owner starts.',
                  '    static constexpr uint32_t cConnectSeconds{{ {} }};'.format(connect),
                  '']
    if early:
        lines += ['    bool mEarly{ false };    //!< True once an update waits for the steps to begin.',
                  '']
    lines += [
              '    {}() = delete;'.format(cls),
              '    AREG_NOCOPY_NOMOVE({});'.format(cls),
              '};']
    return lines


def lookup_name(iface):
    """The method returning the client of one role of a service used under several roles."""
    return gs.snake(iface.name) + '_client'


def lookups(component):
    """For each service the component uses under several roles, its client by role name."""
    lines = []
    for iface, roles, name in component.clients:
        if len(roles) < 2:
            continue
        for const in ('', 'const '):
            lines += ['    //! The client of the {} provider of this role name; nullptr for a role '
                      'this component does not use.'.format(iface.name),
                      '    {}{} * {}(const areg::String & role){}'.format(
                          const, name, lookup_name(iface), ' const' if const else ''),
                      '    {']
            for role in roles:
                spellings = [role] + sorted(set(gen_docs.RENAMED_ROLES.get(role, [])))
                lines += ['        if ({})'.format(' || '.join(
                    ('(role == "{}")' if len(spellings) > 1 else 'role == "{}"').format(one)
                    for one in spellings)),
                          '        {',
                          '            return &{};'.format(member_of(role)),
                          '        }',
                          '']
            lines += ['        return nullptr;',
                      '    }',
                      '',
                      '    //! Every client of the {} service, in the order of the design.'
                      .format(iface.name),
                      '    std::array<{}{} *, {}> {}s(){}'.format(
                          const, name, len(roles), lookup_name(iface), ' const' if const else ''),
                      '    {',
                      '        return {{ {} }};'.format(', '.join(
                          '&' + member_of(role) for role in roles)),
                      '    }',
                      '']
    return lines


def with_clients(lines, component):
    """The class lines of a component, holding one client member per used role."""
    if not component.clients:
        return lines
    lines = list(lines)
    # Every client may read the owner's private members and helpers.
    opening = lines.index('{')
    lines[opening + 1:opening + 1] = ['    friend class {};'.format(name)
                                      for _, _, name in component.clients]
    # The members are initialised after every other initialiser, in declaration order.
    head = next(i for i, line in enumerate(lines)
                if line.startswith('    {}(const areg::ComponentEntry'.format(component.cls)))
    last = head
    while gs.INIT_LINE.match(lines[last + 1]):
        last += 1
    inits = []
    members = []
    for iface, roles, name in component.clients:
        for role in roles:
            inits.append('        , {}("{}", owner, self())'.format(member_of(role), role))
            members.append('    {} {};    //!< The {} provider "{}".'
                           .format(name, member_of(role), iface.name, role))
    lines[last + 1:last + 1] = inits
    armed = ['        {}.arm_connect_deadline();'.format(member_of(role))
             for iface, roles, _ in component.clients
             if component.connects.get(iface.name) for role in roles]
    if armed:
        started = next(i for i, line in enumerate(lines)
                       if 'areg::Component::startup_component(' in line)
        lines[started + 1:started + 1] = armed
    deleted = lines.index('    {}() = delete;'.format(component.cls))
    lines[deleted:deleted] = members + [''] + lookups(component)
    if component.kind == 'drives' and component.steps:
        # The steps begin once this service and every used provider are connected,
        # whichever of them connects last.
        start = lines.index('                if (mStep == Step::Start)')
        lines[start] = '                if ((mStep == Step::Start) && clients_connected())'
        held = [member_of(role) for _, roles, _ in component.clients for role in roles]
        early = [member_of(role) for iface, roles, _ in component.clients
                 if iface.attributes for role in roles]
        # A first step that sends to a used role forgets what that role sent before its
        # request, as begin() does; the kept updates are handed over after begin().
        first = component.steps[0]
        forget = ['{}();'.format(gs.forget_name(first['role']))] \
            if early and first['send'] and first.get('role') and gs.flag_latches(
                gs.late_latches(component.iface, component.steps), first['role']) else []
        lines[start + 3:start + 3] = ['                    {}.deliver_early();'.format(member)
                                      for member in early] + \
            ['                    ' + line for line in forget]
        # A used provider lost stops the steps as the loss of this service does, and
        # they go on once this service and every used provider are connected again.
        holds = '    areg::Timer  mHold;   //!< Ends a step that waits for a time.' in lines
        latches = '    areg::Timer  mLate;   //!< Starts replay_late() once the step has begun.' \
            in lines
        if '                else if (mHoldMs != 0)' in lines:
            again = lines.index('                else if (mHoldMs != 0)')
            lines[again] = '                else if ((mHoldMs != 0) && clients_connected())'
        stopped = (['settle();'] if '    void settle()' in lines else []) + \
            ['mPace.stop_timer();'] + (['mHold.stop_timer();'] if holds else []) + \
            (['mLate.stop_timer();'] if latches else [])
        resumed = ['        else if ((mStep != Step::Start) && (is_quitting() == false) &&',
                   '                 is_connected() && clients_connected())',
                   '        {',
                   '            resume_pace();'] + (
                  ['            if (mHoldMs != 0)',
                   '            {',
                   '                hold(mHoldMs);',
                   '            }'] if holds else []) + [
                   '        }']
        deleted = lines.index('    {}() = delete;'.format(component.cls))
        lines[deleted:deleted] = [
            '    //! True once every used provider is connected.',
            '    bool clients_connected() const',
            '    {',
            '        return {};'.format(' && '.join('{}.is_connected()'.format(m)
                                                    for m in held)),
            '    }',
            '',
            '    //! Begins the scenario when the last used provider connects after this one.',
            '    void client_connected()',
            '    {',
            '        if (mConnected && (mStep == Step::Start) && clients_connected())',
            '        {',
            '            begin(Step::{});'.format(component.steps[0]['enum'])] + [
            '            {}.deliver_early();'.format(member) for member in early] + [
            '            ' + line for line in forget] + [
            '        }'] + resumed + [
            '    }',
            '',
            '    //! Stops the steps while a used provider is lost, once they have begun.',
            '    void client_lost()',
            '    {',
            '        if (mStep != Step::Start)',
            '        {'] + [
            '            ' + line for line in stopped] + [
            '        }',
            '    }',
            '']
    return lines


def watcher_class(iface, cls, driver, timers=(), reached=True, shared=False):
    """A consumer that subscribes and reacts, and ends only when a rule of its own says so."""
    lines = ['class {} final : public    areg::Component'.format(cls),
             '{}, protected {}ConsumerBase'.format(' ' * (len(cls) + 13), iface.name),
             '{}, private   areg::TimerConsumer'.format(' ' * (len(cls) + 13)),
             '{',
             'public:',
             '    {}(const areg::ComponentEntry & entry, areg::ComponentThread & owner)'.format(cls),
             '        : areg::Component(entry, owner)',
             '        , {}ConsumerBase(entry.mDependencyServices[0].mRoleName, owner)'.format(iface.name),
             '        , areg::TimerConsumer()',
             '        , mDeadline(static_cast<areg::TimerConsumer &>(self()), "Deadline")'] + \
            gs.timer_inits(timers) + [
             '    { }',
             '',
             'protected:',
             '    void startup_component(areg::ComponentThread & thread) final',
             '    {',
             '        areg::Component::startup_component(thread);',
             '        arm_deadline(cConnectSeconds);'] + gs.timer_starts(timers) + [
             '    }',
             '',
             '    bool service_connected(areg::ServiceConnectionState status, areg::ProxyBase & proxy) final',
             '    {',
             '        bool result{ false };',
             '        if ({}ConsumerBase::service_connected(status, proxy))'.format(iface.name),
             '        {',
             '            result = true;',
             '            if (areg::is_service_connected(status))',
             '            {',
             '                mDeadline.stop_timer();',
             '                mConnected = true;']
    for attr_name, _ in iface.attributes:
        lines.append('                {}(true);'.format(
            iface.spell('attribute', attr_name, 'notify')))
    for name, _ in iface.broadcasts:
        lines.append('                {}(true);'.format(iface.spell('broadcast', name, 'notify')))
    lines += ['            }',
              '            else if ((status == areg::ServiceConnectionState::Disconnected) ||',
              '                     (status == areg::ServiceConnectionState::ConnectionLost))',
              '            {',
              '                // The provider went away. The framework reconnects and',
              '                // calls this again; the reconnect deadline is the exit.',
              '                if (is_quitting() == false)',
              '                {',
              gs.marker('watch_lost', 'what losing the provider means to this watcher', 20),
              '                    arm_deadline(cReconnectSeconds);',
              '                }',
              '            }',
              '            else if ((status == areg::ServiceConnectionState::Rejected) ||',
              '                     (status == areg::ServiceConnectionState::Shutdown))',
              '            {',
              '                mDeadline.stop_timer();',
              '                GLOBAL_ERR("service is %s{}", areg::as_string(status));'
              .format(', giving up' if driver['reconnect_seconds'] else '')] + (
              ['                give_up("the service refused this program or was shut down");']
              if driver['reconnect_seconds'] else []) + [
              '            }',
              '        }',
              '',
              '        return result;',
              '    }',
              '',
              '    void process_timer(areg::Timer & timer) final',
              '    {',
              '        if (&timer == &mDeadline)',
              '        {',
              '            const char * why = mConnected ? "the provider did not come back '
              'within the reconnect deadline of {} s"'.format(driver['reconnect_seconds']),
              '                                          : "no provider connected within '
              'the connect deadline of {} s";'.format(driver['connect_seconds']),
              '            GLOBAL_ERR("FAIL: %s", why);',
              '            give_up(why);',
              '            return;',
              '        }'] + ([''] if timers else []) + gs.timer_branches(timers, True) + [
              '    }',
              '']
    for name, _ in iface.responses:
        lines += ['    void {}({}) final'.format(iface.spell('response', name),
                                                iface.generated_params('response', name)),
                  '    {'] + gs.filled('watch_' + iface.spell('response', name)) + [
                  '    }',
                  '']
    for name, _ in iface.requests:
        lines += ['    void {}({}) final'.format(
                      iface.spell('request', name, 'failed'),
                      iface.generated_params('request', name, 'failed').strip()),
                  '    {'] + gs.request_failed_report(name) + [
                  '        give_up("request {} failed");'.format(name),
                  '    }',
                  '']
    for name, _ in iface.broadcasts:
        lines += ['    void {}({}) final'.format(iface.spell('broadcast', name),
                                                iface.generated_params('broadcast', name)),
                  '    {',
                  gs.marker('watch_' + iface.spell('broadcast', name),
                            'what this broadcast means to the watcher, or one // line; '
                            'quit_with(0) there ends this program'),
                  '    }',
                  '']
    for attr_name, _ in iface.attributes:
        lines += ['    void {}({}) final'.format(
                      iface.spell('attribute', attr_name, 'on_update'),
                      iface.generated_params('attribute', attr_name, 'on_update').strip()),
                  '    {',
                  '        if (state == areg::DataState::DataIsOK)',
                  '        {',
                  gs.marker('watch_update_' + iface.spell('attribute', attr_name, 'get'),
                            'what the new value means to the watcher, or one // line; '
                            'quit_with(0) there ends this program', 12),
                  '        }',
                  '    }',
                  '']
    lines += gs.timer_helpers(timers)
    lines += ['private:',
              '    //! This component as a reference, for a member initialiser that takes one.',
              '    inline {} & self()'.format(cls),
              '    {   return (*this); }',
              '',
              '    //! Starts the deadline timer for this many seconds. 0 stops it and',
              '    //! waits for ever.',
              '    void arm_deadline(uint32_t seconds)',
              '    {',
              '        mDeadline.stop_timer();',
              '        if (seconds != 0)',
              '        {',
              '            mDeadline.start_timer(seconds * 1000,',
              '                                  static_cast<areg::DispatcherThread &>'
              '(master_thread()),',
              '                                  areg::TimerBase::ONE_TIME);',
              '        }',
              '    }',
              ''] + gs.give_up_lines(driver, reached, shared) + [
              '    areg::Timer  mDeadline;   //!< Ends the run when no provider is there.',
              '    bool         mConnected{ false };   //!< True once the service has '
              'connected.',
              gs.GAVE_UP,
              ''] + gs.timer_members(timers) + [
              '    //! Seconds to wait for the provider to appear. 0 waits for ever.',
              '    static constexpr uint32_t cConnectSeconds{{ {} }};'
              .format(driver['connect_seconds']),
              '    //! Seconds to wait for it to come back. 0 waits for ever.',
              '    static constexpr uint32_t cReconnectSeconds{{ {} }};'
              .format(driver['reconnect_seconds']),
              '',
              '    {}() = delete;'.format(cls),
              '    AREG_NOCOPY_NOMOVE({});'.format(cls),
              '};']
    return lines


def component_classes(component, specs, include_root, waits=()):
    """The files of one component and of the clients it holds, under its program folder.

    waits is what waits_of() finds for the program of the component."""
    iface = component.iface
    folder = program_dir(component.program)
    machine = component.machine
    own = any(w[0] is component and w[1] == iface.name for w in waits)
    if component.kind == 'provides':
        lines = gs.provider_class(iface, component.cls, machine, gs.timers_of(specs, iface),
                                  component.workers, gs.consumers_of(specs, iface))
        if len(component.roles) > 1:
            lines = [line.replace('an attribute is invalid until it is set once',
                                  'an attribute is invalid until it is set once; '
                                  'role_name(), a const areg::String &, says which instance '
                                  'this is')
                     for line in lines]
        bases = ['#include "{}/{}ProviderBase.hpp"'.format(include_root, iface.name)]
        if machine:
            bases += ['#include "{}/{}ActionHandler.hpp"'.format(include_root, machine.name),
                      '#include "{}/{}FSM.hpp"'.format(include_root, machine.name)]
            bases += ['#include "{}/{}ActionHandler.hpp"'.format(
                os.path.dirname(document).replace('\\', '/'), inner.name)
                for inner, document, _ in machine.all_imports()]
        bases += ['#include "{}.hpp"'.format(worker['name']) for worker in component.workers]
        bases.append(gs.marker('includes', gs.INCLUDES_HINT, 0))
        slot, hint = 'provider_state', None
        prelude = gs.QUIT_DECLARATION + (gs.ARGUMENT_DECLARATION if component.argued else [])
        brief = 'Provider of the {} service.'.format(iface.name)
    elif component.kind == 'drives':
        lines = gs.consumer_class(iface, component.cls, component.steps,
                                  gs.driver_of(specs, iface), component.hold, component.timers,
                                  own, len(waits) > 1)
        bases = ['#include "{}/{}ConsumerBase.hpp"'.format(include_root, iface.name)]
        slot = 'consumer_state'
        hint = ('the members and helpers your checks need, defined here, or one // line '
                'saying none is needed; the step the scenario is on is mStep already'
                if component.steps else None)
        prelude = gs.QUIT_DECLARATION + (gs.HOLD_DECLARATION if component.hold else
                                         gs.ARGUMENT_DECLARATION if component.argued else [])
        brief = 'Consumer of the {} service; it drives the scenario.'.format(iface.name)
    else:
        driver = dict(gs.driver_of(specs, iface))
        if 'connect_seconds' in component.entry:
            driver['connect_seconds'] = component.entry['connect_seconds']
        lines = watcher_class(iface, component.cls, driver, component.timers, own,
                              len(waits) > 1)
        bases = ['#include "{}/{}ConsumerBase.hpp"'.format(include_root, iface.name)]
        slot, hint = 'watcher_state', None
        prelude = gs.QUIT_DECLARATION + (gs.ARGUMENT_DECLARATION if component.argued else [])
        brief = 'Watcher of the {} service: it subscribes and reacts.'.format(iface.name)
    if component.kind != 'provides':
        bases.append(gs.includes_marker(slot, 'consumer' if component.kind == 'drives'
                                        else 'watcher'))
    lines = with_clients(lines, component)
    for timer in component.timers:
        if sum(1 for line in lines
               if re.match(r'    [\w:]+\s+{}[;\[{{]'.format(timer['member']), line)) > 1:
            fail('timer "{}" of {} and a generated member are both {}: rename the timer'
                 .format(timer['name'], component.cls, timer['member']))
    includes = gs.class_includes(iface, machine) + gs.timer_includes(lines) + \
        gs.consumer_includes(lines) + [''] + bases
    if any(len(roles) > 1 for _, roles, _ in component.clients):
        includes.insert(0, '#include <array>')
    includes += ['#include "{}.hpp"'.format(name) for _, _, name in component.clients]
    files = gs.component_files(component.cls, brief, includes, lines, slot,
                               prelude, **({'state_hint': hint} if hint else {}))
    produced = [(folder + name, text) for name, text in files]
    for worker in component.workers:
        produced += [(folder + name, text)
                     for name, text in gs.worker_files(iface, worker, include_root)]
    for used, roles, name in component.clients:
        client = client_class(component.cls, used, roles, name,
                              gs.driver_of(specs, used)['reconnect_seconds'],
                              component.kind == 'drives' and bool(component.steps),
                              component.steps if component.kind == 'drives' else (),
                              component.connects.get(used.name, 0),
                              len(waits) > 1)
        client_includes = gs.class_includes(used) + gs.timer_includes(client) + [
            '', '#include "{}/{}ConsumerBase.hpp"'.format(include_root, used.name)] + (
            [gs.includes_marker(name_slot(name), 'client')])
        prelude_lines = gs.QUIT_DECLARATION + ['class {};'.format(component.cls), '']
        files = gs.component_files(name, 'What {} uses of the {} service: one member per '
                                   'provider role.'.format(component.cls, used.name),
                                   client_includes, client, name_slot(name),
                                   prelude_lines,
                                   state_hint='the members a client of {} keeps, or one // '
                                              'line saying none is needed'.format(used.name))
        produced += [(folder + file_name,
                      text.replace('#include "{}.hpp"\n'.format(name),
                                   '#include "{}.hpp"\n#include "{}.hpp"\n'
                                   .format(name, component.cls), 1)
                      if file_name.endswith('.cpp') else text)
                     for file_name, text in files]
    return produced


def name_slot(cls):
    return gs.snake(cls) + '_state'


def hosted(program, components, placed):
    """What one program registers in one placement, as (component, role or None, thread)."""
    found = []
    for c in components:
        if c.kind == 'provides':
            for role in c.roles:
                where, thread = placed.get(role, (c.program['name'], c.thread))
                if where == program['name']:
                    found.append((c, role, thread or c.thread))
        else:
            where, thread = placed.get(c.name, (c.program['name'], c.thread)) if c.name \
                else (c.program['name'], c.thread)
            if where == program['name']:
                found.append((c, None, thread or c.thread))
    return found


def model_lines(model, instances, local=None):
    """One model: its threads, each with the components registered in it.

    With local, the name of a function that builds it at run time instead, for a model
    the command line picks: one source holds one static model.
    """
    threads = {}
    working = {}
    for c, role, thread in instances:
        if c.kind == 'provides':
            name = thread or '{}Thread'.format(role)
            if c.workers:
                if (name, c.cls) in working:
                    fail('roles "{}" and "{}" of {} both run in thread "{}", and {} has a '
                         'worker thread. Its events go to the thread they are sent to, so '
                         'each role of it runs in a thread of its own: give the component '
                         'no "thread", or place the roles apart'
                         .format(working[(name, c.cls)], role, c.cls, name, c.cls))
                working[(name, c.cls)] = role
            lines = ['        BEGIN_REGISTER_COMPONENT("{}", {})'.format(role, c.cls),
                     '            REGISTER_IMPLEMENT_SERVICE({}::ServiceName, '
                     '{}::InterfaceVersion)'.format(c.iface.name, c.iface.name)] + \
                gs.worker_registration(c.workers, '            ') + \
                    ['        END_REGISTER_COMPONENT("{}")'.format(role)]
        else:
            name = thread or '{}Thread'.format(c.cls)
            member = '_' + gs.snake(c.cls)
            lines = ['        BEGIN_REGISTER_COMPONENT({}, {})'.format(member, c.cls),
                     '            REGISTER_DEPENDENCY("{}")'.format(c.role),
                     '        END_REGISTER_COMPONENT({})'.format(member)]
        threads.setdefault(name, []).extend(lines)
    body = []
    for name, lines in threads.items():
        body += ['    BEGIN_REGISTER_THREAD("{}")'.format(name)] + lines + \
                ['    END_REGISTER_THREAD("{}")'.format(name)]
    if local is None:
        return ['BEGIN_MODEL({})'.format(model)] + body + ['END_MODEL({})'.format(model), '']
    return (['//! Builds the model of one deployment, before it is loaded.',
             'void {}()'.format(local),
             '{',
             '    BEGIN_MODEL_LOCAL({})'.format(model)] +
            ['    ' + line for line in body] +
            ['    END_MODEL_LOCAL({})'.format(model), '}', ''])


def program_main(program, components, placements):
    """The main.cpp of one program: its models, one per deployment, and main()."""
    name = program['name']
    per = [(deployment, hosted(program, components, placed))
           for deployment, placed in placements]
    mine = []
    for _, instances in per:
        for c, _, _ in instances:
            if c not in mine:
                mine.append(c)
    driver = next((c for c in mine if c.kind == 'drives'), None)
    chosen = len(placements) > 1
    lines = ['/**',
             ' * \\file    {}main.cpp'.format(program_dir(program)),
             ' * \\brief   The {} program. The model and main(); the components are in '
             'their own files.'.format(name),
             ' **/'] + gs.MAIN_INCLUDES + ['']
    if (driver is not None and driver.hold) or chosen:
        lines += ['#include <cstring>', '']
    lines += ['#include "{}{}.hpp"'.format('' if c.program is program else
                                           '../' + program_dir(c.program), c.cls)
              for c in mine] + ['']
    lines += gs.EXIT_CODE + gs.main_top(gs.snake(name))
    if driver is not None and driver.hold:
        lines += gs.HOLD_CODE
    lines += ['constexpr char const _modelName[]{{ "{}Model" }};'.format(gs.pascal(name))]
    for deployment, _ in per[1:]:
        lines.append('constexpr char const _model{}[]{{ "{}Model{}" }};'
                     .format(gs.pascal(deployment), gs.pascal(name), gs.pascal(deployment)))
    lines.append('')
    consumers = [c for c in mine if c.kind != 'provides']
    if consumers:
        lines.append('// A unique role name lets several consumer processes run at the same time.')
        for c in consumers:
            lines.append('const areg::String _{}(areg::generate_name("{}"));'
                         .format(gs.snake(c.cls), c.cls))
        lines.append('')
    # One model is registered: a second that names the same threads and roles is
    # refused, so with deployments each is built only when it is the one chosen.
    lines += model_lines('_modelName', per[0][1], 'build_model_default' if chosen else None)
    for deployment, instances in per[1:]:
        lines += model_lines('_model' + gs.pascal(deployment), instances,
                             'build_model_' + gs.snake(deployment).lower())
    if chosen:
        lines += ['//! The model of the deployment named on the command line, the first',
                  '//! when none is named, or nullptr for a name no deployment has.',
                  'const char * deployment_model(int argc, char * argv[])',
                  '{',
                  '    const char * name{{ "{}" }};'.format(per[0][0]),
                  '    for (int i = 1; i + 1 < argc; ++i)',
                  '    {',
                  '        if (std::strcmp(argv[i], "--deployment") == 0)',
                  '        {',
                  '            name = argv[i + 1];',
                  '        }',
                  '    }',
                  '',
                  '    const char * model{ nullptr };',
                  '    if (std::strcmp(name, "{}") == 0)'.format(per[0][0]),
                  '    {',
                  '        build_model_default();',
                  '        model = _modelName;',
                  '    }']
        for deployment, _ in per[1:]:
            lines += ['    else if (std::strcmp(name, "{}") == 0)'.format(deployment),
                      '    {',
                      '        {}();'.format('build_model_' + gs.snake(deployment).lower()),
                      '        model = _model{};'.format(gs.pascal(deployment)),
                      '    }']
        lines += ['',
                  '    return model;',
                  '}',
                  '']
    held = driver is not None and bool(driver.hold)
    body = gs.HOLD_MAIN if held else gs.EXIT_MAIN
    if chosen:
        selected = ['int main(int argc, char * argv[])',
                    '{',
                    body[2],
                    '    const char * model{ deployment_model(argc, argv) };',
                    '    if (model == nullptr)',
                    '    {',
                    '        GLOBAL_ERR("unknown --deployment; the deployments: {}");'
                    .format(', '.join(d for d, _ in per)),
                    '        areg::Application::release();',
                    '        return 2;',
                    '    }',
                    '']
        rest = body[3:]
        lines += gs.main_run(selected + [line.replace('(_modelName)', '(model)')
                                          for line in rest], gs.snake(name), held)
    else:
        lines += gs.main_run(body, gs.snake(name), held)
    return (program_dir(program) + 'main.cpp', '\n'.join(lines)), mine


EXECUTABLE = gs.EXECUTABLE
DOCUMENT = gs.DOCUMENT


def write_cmake(path, programs, produced, hosts=None, companions=None):
    """One executable line per program, naming its main() and every source it compiles.

    A source the caller added to a program's line is kept. The scaffold's executables
    and a program's whose main.cpp is gone are replaced; a line of the caller's own is
    never touched.
    """
    with open(path, encoding='utf-8') as handle:
        lines = handle.read().splitlines()
    names = set(p['name'] for p in programs)
    library = next((found.group(2) for found in map(DOCUMENT.match, lines) if found), None)
    library = library or next((found.group(3) for found in map(EXECUTABLE.match, lines)
                               if found), None)
    project = gs.project_name(
        lines, ['provider', 'consumer'] + sorted(names, key=len, reverse=True))
    if library is None or project is None:
        fail('{} names no executable of the scaffold, so the project name is unknown'
             .format(path))
    wanted = {}
    for program in programs:
        folder = program_dir(program)
        sources = [folder + 'main.cpp'] + [n for n, _ in produced
                                           if n.startswith(folder) and n.endswith('.cpp')
                                           and not n.endswith('main.cpp')]
        # A class another program owns, which a deployment places here, is compiled
        # here too, from where it is.
        for c in (hosts or {}).get(program['name'], []):
            if c.program is not program:
                home = program_dir(c.program)
                sources += [home + c.cls + '.cpp'] + \
                    [home + name + '.cpp' for _, _, name in c.clients] + \
                    [home + worker['name'] + '.cpp' for worker in c.workers]
        sources += [(companions or {})[name] for name in sources if name in (companions or {})]
        wanted['{}_{}'.format(project, program['name'])] = sources
    changed, extra = [], {}
    for found in map(EXECUTABLE.match, lines):
        if found and found.group(2) in wanted:
            extra[found.group(2)] = [n for n in found.group(4).split()
                                     if n not in wanted[found.group(2)]
                                     and n not in gs.SCAFFOLD_MAINS
                                     and n not in gs.SCAFFOLD_MAINS.values()
                                     and os.path.isfile(os.path.join(os.path.dirname(path), n))]
    calls = {exe: 'addExecutable({} {} {})'.format(
        exe, library, ' '.join(sources + extra.get(exe, [])))
        for exe, sources in wanted.items()}
    replaced = gs.dead_executables(lines, project, os.path.dirname(path))
    replaced |= {project + '_provider', project + '_consumer', project}
    kept = gs.declare_executables(lines, calls, replaced)
    if kept != lines:
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write('\n'.join(kept) + '\n')
        changed = ['{}: {} executable(s), one per program'.format(
            os.path.basename(path), len(wanted))]
    return changed, project


def drop_placeholders(out, produced):
    """Remove the scaffold's provider.cpp and consumer.cpp, which no line compiles now."""
    classes = set(os.path.basename(n)[:-4] for n, _ in produced if n.endswith('.hpp'))
    for old in list(gs.SCAFFOLD_MAINS) + ['main.cpp']:
        path = os.path.join(out, old)
        if not os.path.isfile(path):
            continue
        with open(path, encoding='utf-8', errors='ignore') as handle:
            text = handle.read()
        if 'BEGIN_MODEL' not in text or not gs.SCAFFOLD_BASE.search(text) \
                or any(name in text for name in classes):
            continue
        os.remove(path)
        print('removed {} -- the placeholder the programs replaced'
              .format(path.replace('\\', '/')))


def clients_of(components, specs, lost):
    """Each other program that watches or uses a provider of lost, with the longest
    nonzero reconnect_seconds among those services: its generated code exits 1 then."""
    provided = set((c.iface.name, role) for c in components
                   if c.program is lost and c.kind == 'provides' for role in c.roles)
    found = {}
    for c in components:
        if c.program is lost:
            continue
        reached = [c.iface] if c.kind == 'watches' and (c.iface.name, c.role) in provided \
            else []
        reached += [iface for iface, roles in c.uses
                    if any((iface.name, role) in provided for role in roles)]
        for iface in reached:
            seconds = gs.driver_of(specs, iface)['reconnect_seconds']
            if seconds:
                name = c.program['name']
                found[name] = max(found.get(name, 0), seconds)
    return found


def consumer_lost(components, specs, order, binary, driver):
    """(program, scenario) for each program whose provider watches its consumers.

    Every other program that consumes it is killed once it logged its first consumer; a
    program that drives steps itself is left out, as its lead exit is the steps' own.
    The timeout is the reconnect deadline only, the caller adds the normal run's.
    """
    found = []
    for program in order:
        here = [c for c in components if c.program is program]
        watching = [c for c in here if c.kind == 'provides'
                    and gs.consumers_of(specs, c.iface)['reconnect_seconds']]
        if not watching or any(c.kind == 'drives' for c in here):
            continue
        provided = set((c.iface.name, role) for c in watching for role in c.roles)

        def consumes(other):
            reached = [(c.iface.name, c.role) for c in components if c.program is other
                       and c.kind in ('drives', 'watches')]
            reached += [(iface.name, role) for c in components if c.program is other
                        for iface, roles in c.uses for role in roles]
            return any(pair in provided for pair in reached)

        users, others = [], []
        for other in order:
            if other is program:
                continue
            spec = {'binary': binary(other), 'name': other['name']}
            if driver and other is driver.program and driver.hold:
                spec['args'] = [gs.HOLD_FLAG]
            (users if consumes(other) else others).append(spec)
        if not users:
            continue
        reconnect = max(gs.consumers_of(specs, c.iface)['reconnect_seconds'] for c in watching)
        found.append((program, gs.consumer_lost_scenario(
            gs.CONSUMER_LOST_SCENARIO, {'binary': binary(program), 'name': program['name']},
            users, watching[0].cls, 0, reconnect, True, others,
            driver.hold if driver and any('args' in spec for spec in users) else None)))
    return found


def write_scenarios(path, programs, components, project_name, specs, deployments=()):
    """The normal run of every program, and a peer loss."""
    if not os.path.exists(path):
        return
    try:
        with open(path, encoding='utf-8') as handle:
            document = json.load(handle)
        first = document['scenarios'][0]
    except (ValueError, OSError, KeyError, IndexError, TypeError):
        print('  kept   {} -- it is not the file setup_project.py wrote'.format(path))
        return
    driver = next((c for c in components if c.kind == 'drives'), None)
    lead = driver.program if driver else programs[-1]
    order = [p for p in programs if p is not lead] + [lead]

    def binary(program):
        return '{}_{}'.format(project_name, program['name'])

    kept = not first.pop('scaffold', False)

    def kinds(program):
        return set(c.kind for c in components if c.program is program)

    procs = []
    for program in order:
        spec = {'binary': binary(program), 'name': program['name']}
        watcher = 'watches' in kinds(program)
        if program is lead or watcher or not (driver and driver.steps):
            spec['expect'] = [gs.SCENARIO_TODO.format(
                gs.expect_slot('smoke', {'binary': binary(program), 'name': program['name']}))]
        else:
            spec['expect'] = []
        if program is lead:
            spec['lead'] = True
            spec['exit'] = 0
        procs.append(spec)
    requests = len(driver.iface.requests) if driver else 0
    scenarios = [{'name': 'smoke', 'timeout': 60 + requests * gs.STEP_INTERVAL_MS // 1000,
                  'router': True, 'procs': procs}]
    # Every other deployment runs the same programs, started with its name; the
    # driver's own checks are the proof, so it has no expectation of its own.
    for deployment in deployments:
        scenarios.append({'name': 'smoke-{}'.format(deployment),
                          'timeout': scenarios[0]['timeout'], 'router': True,
                          'procs': [dict({'binary': p['binary'], 'name': p['name'],
                                          'args': ['--deployment', deployment]},
                                         **({'lead': True, 'exit': 0} if p.get('lead') else {}))
                                    for p in procs]})
    ordered = gs.start_order(procs, procs[-1], scenarios[0]['timeout'],
                             gs.driver_of(specs, driver.iface)['connect_seconds']) \
        if driver and driver.steps and len(procs) > 1 else None
    if ordered:
        scenarios.append(ordered)
    reconnect = gs.driver_of(specs, driver.iface)['reconnect_seconds'] if driver else 0
    lost = next((c.program for c in components if c.kind == 'provides'
                 and driver.role in c.roles), None) if driver else None
    # A driven provider in the lead's own program: the peer lost is a program
    # providing a service the lead uses.
    if driver and (lost is None or lost is lead):
        used = [(iface, set(roles)) for c in components if c.program is lead
                for iface, roles in c.uses]
        found = next(((c.program, iface) for c in components for iface, roles in used
                      if c.kind == 'provides' and c.program is not lead
                      and roles & set(c.roles)), None)
        if found:
            lost = found[0]
            reconnect = gs.driver_of(specs, found[1])['reconnect_seconds']
    killed = None
    if driver and reconnect:
        held = driver.hold or gs.held_step(list(driver.steps))
        trigger = '^step {}$'.format(re.escape(held['name'])) if held else \
            gs.STOP_TODO.format(gs.stop_slot(gs.PEER_LOST_SCENARIO))
        clients = clients_of(components, specs, lost) if lost is not None else {}
        lost_procs = []
        for program in order:
            spec = {'binary': binary(program), 'name': program['name']}
            if program is lead:
                if driver.hold:
                    spec['args'] = [gs.HOLD_FLAG]
                spec.update({'lead': True, 'exit': 1})
            elif program is not lost and clients.get(program['name']):
                spec['exit'] = 1
            lost_procs.append(spec)
        if lost is not None and lost is not lead:
            killed = lost['name']
            scenarios.append({'name': gs.PEER_LOST_SCENARIO,
                              'timeout': scenarios[0]['timeout'] +
                              max([reconnect] + list(clients.values())),
                              'router': True,
                              'stop': {'proc': lost['name'], 'after': trigger,
                                       'signal': 'kill'},
                              'procs': lost_procs})
    watched = consumer_lost(components, specs, order, binary, driver)
    for index, (program, scenario) in enumerate(watched):
        if len(watched) > 1:
            scenario['name'] = '{}-{}'.format(gs.CONSUMER_LOST_SCENARIO, program['name'])
        scenario['timeout'] += scenarios[0]['timeout']
        scenarios.append(scenario)
    if kept:
        # The user's scenarios stay as written; a generated run they lack is added.
        print('  kept   {} -- its expectations are yours, not the scaffold\'s'.format(path))
        names = set(s.get('name') for s in document['scenarios'] if isinstance(s, dict))
        added = [s for s in scenarios[1:] if s['name'] not in names
                 and (s['name'] == gs.START_ORDER_SCENARIO
                      or s['name'] == gs.PEER_LOST_SCENARIO and 'TODO' not in json.dumps(s)
                      or s['name'].startswith(gs.CONSUMER_LOST_SCENARIO))]
        if added:
            document['scenarios'].extend(added)
            with open(path, 'w', encoding='utf-8') as handle:
                json.dump(document, handle, indent=2)
                handle.write('\n')
            print(gs.KEPT_ADDED_NOTE.format(', '.join('"{}"'.format(s['name']) for s in added)))
        return
    document['scenarios'] = scenarios + [s for s in document['scenarios'][1:]
                                         if s.get('name') not in
                                         set(x['name'] for x in scenarios)
                                         and s.get('name') != gs.PEER_LOST_SCENARIO]
    with open(path, 'w', encoding='utf-8') as handle:
        json.dump(document, handle, indent=2)
        handle.write('\n')
    print('wrote  {}'.format(path))
    print('  {} program(s), router on: "smoke" runs them all and {} leads it; each'
          .format(len(order), lead['name']))
    print('  "expect" hole is a section of the worksheet. {}'
          .format('A peer-lost scenario was added, and needs nothing from you.' if killed
                  else 'No peer-lost scenario was added: one is a scenario with "stop", '
                  'its keys in docs/agent/53-scenarios.md "The peer going away".'
                  if not (driver and driver.steps and not reconnect) else ''))
    if driver and driver.steps and not reconnect:
        print(gs.NO_PEER_LOST_NOTE.format(gs.PEER_LOST_SCENARIO))
    if ordered:
        print(gs.START_ORDER_NOTE.format(gs.START_ORDER_SCENARIO, lead['name'],
                                         gs.START_ORDER_DELAY))
    for program, scenario in watched:
        stops = scenario['stop'] if isinstance(scenario['stop'], list) else [scenario['stop']]
        print(gs.CONSUMER_LOST_NOTE.format(scenario['name'],
                                           ' and '.join(stop['proc'] for stop in stops),
                                           program['name'], program['name']))
    if killed:
        print('  peer-lost kills {} and expects {} to exit 1; its "stop" "proc" names'
              .format(killed, ' and '.join([lead['name']] + sorted(
                  name for name in clients if name != lead['name']))))
        print('  any other program, and "exit": 1 on a process expects its exit too. Both change')
        print('  in the --write bodies.txt call: the "== {}" section the worksheet prints, sent changed.'
              .format('scenario ' + gs.PEER_LOST_SCENARIO))


def wiring(programs, components, deployments=()):
    """The worksheet lines saying which program holds what, and how its parts meet."""
    lines = ['The programs, and how their components reach each other:']
    for program in programs:
        parts = []
        for c in components:
            if c.program is not program:
                continue
            said = c.cls
            if c.kind == 'provides':
                said += ' as ' + ', '.join(c.roles)
            elif c.kind == 'drives':
                said += ' drives the scenario on ' + c.role
            else:
                said += ' watches ' + c.role
            for iface, roles, name in c.clients:
                said += '; {} {}'.format(name, ', '.join(member_of(r) for r in roles))
            if c.thread:
                said += ' (thread {})'.format(c.thread)
            parts.append(said)
        lines.append('  {}: {}'.format(program['name'], '. '.join(parts)))
    for deployment in deployments:
        moves = ', '.join('{} in {}'.format(k, v)
                          for k, v in sorted((deployment.get('place') or {}).items()))
        lines.append('  deployment {}: {}; every program is started with --deployment {}, '
                     'none for the placement above, and a role is reached the same way '
                     'wherever it runs'
                     .format(deployment['name'], moves or 'as above', deployment['name']))
    if any(c.clients for c in components):
        member = member_of(next(r for c in components for _, rs, _ in c.clients for r in rs))
        lines += ['A component calls a used provider through its member, as',
                  '{0}.request_<name>(...), and reads an attribute there with the consumer'
                  .format(member),
                  'getter listed above, as {}.<getter>(state). A client\'s'.format(member),
                  'sections call request_<name>(...) bare and reach their component as',
                  'mOwner, whose header the client\'s .cpp',
                  'includes; private members and *_state helpers included,',
                  'its own types spelt as {}::Name; quit_with() stays a free call.'
                  .format(next(c.cls for c in components if c.clients)),
                  'mRole names the provider the client talks to. A driver begins its steps',
                  'once every provider it uses is connected.']
        renamed = [(role, phrase) for c in components for _, rs, _ in c.clients for role in rs
                   for phrase in sorted(set(gen_docs.RENAMED_ROLES.get(role, [])))]
        if renamed:
            lines += ['mRole is spelt as a C identifier, "{}" for "{}":'
                      .format(renamed[0][0], renamed[0][1]),
                      'a name compared with it is spelt the same way.']
    several = [(c, iface, roles) for c in components for iface, roles, _ in c.clients
               if len(roles) > 1]
    if several:
        component, iface, roles = several[0]
        lines += ['A service used under several roles is also reached by role name:',
                  '{}(role) of {} returns that role\'s client,'
                  .format(lookup_name(iface), component.cls),
                  'nullptr for a role it does not use; {}s() returns pointers'
                  .format(lookup_name(iface)),
                  'to all of them as a std::array, so a role added to "uses" needs no code.']
        renamed = [(role, phrase) for role in roles
                   for phrase in sorted(set(gen_docs.RENAMED_ROLES.get(role, [])))]
        if renamed:
            lines += ['It takes the spelling of the design too: "{}" and "{}" are the same role.'
                      .format(renamed[0][1], renamed[0][0])]
    if any(c.clients for c in components if c.kind == 'provides'):
        lines += ['A request answered after its handler returns -- when a used provider',
                  'answers, a timer fires or an event arrives -- keeps its caller, an',
                  'areg::SessionID (a uint32_t):',
                  '  const areg::SessionID session{ unblock_current_request() };',
                  'and once the answer is known, the same component sends it to that caller,',
                  'after the set_ calls the answer reports, so the caller reads them on it:',
                  '  if (prepare_response(session)) { response_<name>(...); }',
                  'Several such requests may be open at once, each with its own session.',
                  'areg::StubBase::INVALID_SESSION_ID is no session, for a slot that holds none.',
                  'A provider\'s handlers can run before the providers it uses connect,',
                  'whatever its callers see connected: programs connect in no order.',
                  'bool {}.is_connected() tells, true already in its connected section,'
                  .format(member_of(next(r for c in components if c.kind == 'provides'
                                         for _, rs, _ in c.clients for r in rs))),
                  'and a request sent through a member not yet connected fails at once:',
                  'request_<name>_failed(ServiceUnavailable). Refusing the caller then is',
                  'normal. A caller that must not meet it waits for this provider to say it',
                  'is ready: an attribute set from these clients\' connected and lost',
                  'sections (design.json), which a driver\'s first step awaits. Without one,',
                  'hold the request and send it from their connected sections.',
                  'A client\'s request_<name>_failed is generated and only logs the reason:',
                  'a caller held for that request gets no answer from it.']
    return lines


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--spec', action='append', default=[], required=True)
    parser.add_argument('--services', default=os.path.join('src', 'services'))
    parser.add_argument('--out', default='src')
    parser.add_argument('--scenarios', default='scenarios.json')
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--manifest')
    parser.add_argument('--carried', default=gs.CARRIED_BODIES)
    args = parser.parse_args(argv)
    gs.CARRIED_BODIES = args.carried

    project = load_project(args.spec)
    programs = project.get('programs') or []
    if not programs:
        fail('the design has no "programs" block')
    gen_docs.check_programs(project)
    cmake = os.path.join(args.out, 'CMakeLists.txt')
    if not os.path.isfile(cmake):
        fail('{} is missing, so the project name is unknown: setup_project.py writes it'
             .format(cmake.replace('\\', '/')))
    gs.read_kept_hold(args.out)
    components, ifaces = components_of(project, args.spec, args.services)
    include_root = os.path.relpath(os.path.abspath(args.services),
                                   os.getcwd()).replace('\\', '/')
    produced = []
    for component in components:
        produced += component_classes(component, args.spec, include_root,
                                      waits_of(components, args.spec, component.program))
    placements = [('default', gen_docs.placement(project))] + \
        [(d['name'], gen_docs.placement(project, d)) for d in project.get('deployments') or []]
    hosts = {}
    for program in programs:
        main_file, mine = program_main(program, components, placements)
        produced.append(main_file)
        hosts[program['name']] = mine
    produced += gs.own_sources(args.spec, set(program_dir(p) for p in programs),
                               include_root)
    companions = gs.write_split(args.out, produced, args.manifest, args.force)
    retained = produced
    drop_placeholders(args.out, produced)
    changed, project_name = write_cmake(cmake, programs, produced, hosts, companions)
    for change in changed:
        print('  {}/{}'.format(args.out.replace('\\', '/'), change))
    for path in gs.ensure_config(args.out):
        print('wrote  {}'.format(os.path.relpath(path).replace('\\', '/')))
    write_scenarios(args.scenarios, programs, components, project_name, args.spec,
                    [name for name, _ in placements[1:]])

    driver = next((c for c in components if c.kind == 'drives'), None)
    contracts = []
    for name, (iface, path) in sorted(ifaces.items()):
        contracts.append((iface, path))
    for component in components:
        if component.machine is not None:
            contracts.append((component.machine, component.machine_doc))
    first = gs.first_worksheet()
    written = gs.write_worksheet(retained, args.out, contracts[0][0], contracts[0][1],
                                 None, None, args.scenarios,
                                 driver.steps if driver else (),
                                 contracts=contracts,
                                 extra=wiring(programs, components,
                                              project.get('deployments') or []),
                                 alone=alone_programs(
                                     components, args.spec, programs,
                                     driver.program if driver else programs[-1],
                                     lambda p: '{}_{}'.format(project_name, p['name'])))
    gs.print_todos(retained, args.out, written is not None,
                   len(gs.scenario_holes(args.scenarios)), args.scenarios, first,
                   written or ())
    if first:
        print(gs.APP_NOTE)
    return 0

