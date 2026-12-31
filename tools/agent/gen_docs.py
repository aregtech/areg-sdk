#!/usr/bin/env python3
"""Write the .dtml, .siml and .fsml documents of a project from one JSON description.

The three grammars carry numeric IDs, and they refer to each other by those numbers: a
transition names its target state by ID, a guard names an attribute by ID. Assigning
and resolving them is bookkeeping that has nothing to do with the design, and it is
where an author spends effort and gets it wrong. This tool takes states, methods,
attributes and types BY NAME, writes every document, and refuses a name that was never
declared -- in any of the three documents, so the data types a service and its state
machine share are declared once and checked once.

    python3 tools/agent/gen_docs.py --spec design.json --outdir src/services
    python3 tools/agent/gen_docs.py --template design.json   # every key, empty, to fill
    python3 tools/agent/gen_docs.py --example            # a whole spec to copy
    python3 tools/agent/gen_docs.py --spec a.json --spec b.json --outdir src/services

A spec holds up to three sections, all of them optional:

    {
      "datatypes":  {"name": "SharedTypes", "declare": [ ... ]},   -> SharedTypes.dtml
      "interfaces": [ { ... } ],                                   -> one .siml each
      "machines":   [ { ... } ]                                    -> one .fsml each
    }

A large project splits across several spec files and passes each with its own --spec:
they are merged, so every interface sees the shared data types and the cross-document
checks still run over all of them.

Interfaces and machines may also declare types of their own, in "types", when only that
one document needs them. A type declared in "datatypes" is spelled Space::Type in an
interface or a machine, where Space is the data type document's name; the include is
added for you.
"""
import argparse
import contextlib
import copy
import difflib
import json
import os
import re
import sys
import textwrap
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Rule 108 is decided in one place, the shared catalogue, and reported from two:
# here, before a document is written, and check_contract.py, after. Reading the
# number rather than writing it is what keeps the two from drifting apart.
RULES_XML = os.path.join(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))), 'tools', 'schema', 'rules.xml')
FINAL_ENTRY_RULE = 'RULE_FINAL_ENTRY_ORDER'
WARNING_BAND = 100


def rule_number(name, band):
    """The number the shared catalogue gives a rule, or None when it cannot be read."""
    try:
        root = ET.parse(RULES_XML).getroot()
    except (ET.ParseError, OSError):
        return None
    for rule in root.iter('Rule'):
        if rule.get('Name') == name:
            return str(int(rule.get('Number')) + band)
    return None

import codegen_names  # noqa: E402
from interpreter import PYTHON  # noqa: E402
from docmodel import (TYPE_KINDS,
                      Refused, Vocabulary, Writer, described, esc, esc_text, fail,
                      gathering, log_mark, named_list, refuse, reserve_params, spell, unique,
                      write_constants, write_datatypes, write_includes, write_method,
                      write_overview, write_params)

DTML_VERSION = '1.0.0'
SIML_VERSION = '1.1.0'
FSML_VERSION = '1.2.0'
# The first versions that carry LogValue; a document without it keeps the older number.
SIML_LOG_VERSION = '1.2.0'
FSML_LOG_VERSION = '1.3.0'

CATEGORIES = ('Private', 'Public', 'Internet')
STATE_KINDS = {'normal': 'Normal', 'final': 'Final', 'history': 'History'}
GUARD_OPS = ('eq', 'ne', 'lt', 'le', 'gt', 'ge')
SOURCES = {'param': 'Param', 'attr': 'Attribute', 'const': 'Constant', 'expr': 'Expression',
           'raw': 'Expression'}

# The key of a note in a spec. The reader skips it wherever it appears.
NOTE = '#|'

# Every key each kind of spec object may carry. Any other key is refused.
KEYS = {
    'spec': ('datatypes', 'interfaces', 'machines', 'programs', 'deployments', 'sources'),
    'source': ('file', 'description'),
    'deployment': ('name', 'description', 'place'),
    'program': ('name', 'description', 'components'),
    'component': ('name', 'provides', 'roles', 'drives', 'watches', 'role', 'uses', 'thread',
                  'connect_seconds', 'timers', 'description'),
    'use': ('service', 'role', 'roles', 'connect_seconds'),
    'datatypes': ('name', 'description', 'version', 'declare', 'includes'),
    'interface': ('name', 'category', 'description', 'version', 'types', 'attributes',
                  'requests', 'responses', 'broadcasts', 'constants', 'includes',
                  'machine', 'steps', 'driver', 'consumers', 'timers', 'workers'),
    'driver': ('connect_seconds', 'reconnect_seconds', 'stall_ticks'),
    'consumers': ('connect_seconds', 'reconnect_seconds'),
    'machine': ('name', 'description', 'version', 'threading', 'types', 'attributes',
                'constants', 'triggers', 'timers', 'events', 'actions', 'conditions',
                'submachines', 'includes', 'initial', 'states'),
    'enumerator': ('name', 'value', 'description'),
    'field': ('name', 'type', 'default', 'description'),
    'service attribute': ('name', 'type', 'notify', 'description', 'log_value'),
    'machine attribute': ('name', 'type', 'value', 'description', 'log_value'),
    'request': ('name', 'description', 'params', 'answer', 'answer_description', 'response',
                'log_value'),
    'method': ('name', 'description', 'params', 'log_value'),
    'action': ('name', 'description', 'params'),
    'parameter': ('name', 'type', 'default', 'description', 'values'),
    'constant': ('name', 'type', 'value', 'description'),
    'include': ('name', 'description', 'alias', 'version'),
    'timer': ('name', 'timeout', 'repeat', 'description'),
    'service timer': ('name', 'owner', 'timeout', 'repeat', 'start', 'instances', 'description'),
    'owned timer': ('name', 'timeout', 'repeat', 'start', 'instances', 'description'),
    'worker': ('name', 'period_ms', 'start', 'timers', 'events', 'description'),
    'worker event': ('name', 'to', 'params', 'description'),
    'condition': ('name', 'description', 'params', 'implement', 'body', 'return'),
    'submachine': ('name', 'path', 'version', 'description'),
    'state': ('name', 'kind', 'depth', 'description', 'entry', 'exit', 'transitions',
              'initial', 'final_event', 'states', 'submachine'),
    'transition': ('on', 'to', 'guard', 'set', 'do', 'description'),
    'step': ('name', 'description', 'role', 'send', 'args', 'await', 'until', 'wait'),
}
TYPE_KEYS = {
    'Enumeration': ('name', 'kind', 'description', 'values', 'derives'),
    'Structure': ('name', 'kind', 'description', 'fields'),
    'Container': ('name', 'kind', 'description', 'container', 'of', 'key'),
    'Imported': ('name', 'kind', 'description', 'header', 'location', 'object', 'namespace'),
}
# An object step and an object guard node, by the key that says what it is, in the
# order write_operation and write_guard_node look for it.
STEP_KEYS = {'call': ('call', 'args'), 'send': ('send', 'args'), 'start': ('start',),
             'stop': ('stop',), 'set': ('set', 'to')}
GUARD_KEYS = {'all': ('all',), 'any': ('any',), 'not': ('not',), 'call': ('call', 'args')}
# The one shape the generator reads for a key. A key that takes more than one, such
# as "value" or "default", is not here.
SHAPES = dict(
    [(key, (list, 'a list, [...]')) for key in (
        'actions', 'all', 'answer', 'any', 'attributes', 'broadcasts', 'conditions',
        'constants', 'declare', 'do', 'entry', 'events', 'exit', 'fields', 'includes',
        'interfaces', 'machines', 'params', 'requests', 'responses', 'states', 'steps',
        'submachines', 'timers', 'transitions', 'triggers', 'types', 'values',
        'programs', 'components', 'uses', 'roles', 'deployments', 'workers', 'sources')] +
    [(key, (str, 'a string')) for key in (
        'alias', 'answer_description', 'await', 'body', 'call', 'category', 'container',
        'derives', 'description', 'final_event', 'header', 'implement', 'initial', 'key',
        'kind', 'location', 'name', 'namespace', 'notify', 'object', 'of', 'on', 'path',
        'return', 'send', 'stop', 'threading', 'to', 'type', 'provides', 'drives',
        'watches', 'role', 'service', 'thread', 'file')] +
    [(key, (dict, 'an object, {...}')) for key in ('datatypes', 'driver', 'consumers', 'set',
                                                     'until', 'place')] +
    [('log_value', (bool, 'true or false'))])
SINGULAR = {'attributes': 'attribute', 'requests': 'request', 'responses': 'response',
            'broadcasts': 'broadcast', 'constants': 'constant', 'includes': 'include',
            'params': 'parameter', 'answer': 'answer parameter', 'declare': 'type',
            'types': 'type', 'values': 'enumerator', 'fields': 'field', 'events': 'event',
            'timers': 'timer', 'triggers': 'trigger', 'actions': 'action',
            'conditions': 'condition', 'submachines': 'submachine', 'steps': 'step',
            'states': 'state', 'interfaces': 'service interface', 'machines': 'state machine',
            'datatypes': 'data type document', 'programs': 'program',
            'components': 'component', 'uses': 'used service', 'workers': 'worker',
            'sources': 'source file'}


# ----------------------------------------------------------------------------- shared

def declared_types(spec, where):
    types = named_list(spec, 'types', where)
    unique(types, '"types" of ' + where)
    return types


def vocabulary_for(spec, shared_space, shared_names, where, prefix=''):
    types = declared_types(spec, where)
    vocab = Vocabulary(shared_space, shared_names, prefix)
    vocab.declare(set(t['name'] for t in types))
    return types, vocab


def shared_includes(spec, vocab, extra):
    """The IncludeList entries: the data type document when it is used, then the rest."""
    entries = []
    if vocab.space and uses_shared_space(spec, vocab):
        entries.append({'name': '{}{}.dtml'.format(vocab.prefix, vocab.space),
                        'description': 'The data types this project declares once.'})
    entries.extend(named_list(spec, 'includes', spec['name']))
    entries.extend(extra)
    return entries


def uses_shared_space(spec, vocab):
    """Whether anything in this document spells a type of the shared document."""
    prefix = vocab.space + '::'
    return prefix in json.dumps(spec)


# ------------------------------------------------------------------------------- dtml

def build_dtml(spec):
    if not spec.get('name'):
        fail('"datatypes" has no "name"; it is the namespace every host spells')
    where = 'the data type document "{}"'.format(spec['name'])
    types = named_list(spec, 'declare', where)
    unique(types, where)
    if not types:
        fail('{} declares nothing'.format(where))
    vocab = Vocabulary()
    vocab.declare(set(t['name'] for t in types))
    vocab.own = spec['name']

    writer = Writer()
    writer.add(0, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>')
    writer.add(0, '<DataTypeDocument FormatVersion="{}">'.format(DTML_VERSION))
    write_overview(writer, 1, spec)
    write_datatypes(writer, 1, types, vocab)
    write_includes(writer, 1, named_list(spec, 'includes', where))
    writer.add(0, '</DataTypeDocument>')
    return writer.text()


# ------------------------------------------------------------------------------- siml

# What codegen.jar writes in front of a name of each kind. A name that already starts
# with one of these is written twice: request "request_get" becomes request_request_get().
GENERATED_PREFIXES = {
    'request': ('request_', 'response_', 'broadcast_'),
    'response': ('request_', 'response_', 'broadcast_'),
    'broadcast': ('request_', 'response_', 'broadcast_'),
    'attribute': ('on_', 'notify_on_'),
}
GENERATED_SPELLING = {
    'request': 'request_{}()',
    'response': 'response_{}()',
    'broadcast': 'broadcast_{}()',
    'attribute': 'on_{}_update()',
}


def check_generated_prefixes(entries, kind, where):
    """Refuses a name that starts with a prefix the generator adds to it."""
    for entry in entries:
        name = entry['name']
        for prefix in GENERATED_PREFIXES[kind]:
            if name.startswith(prefix) and len(name) > len(prefix):
                fail('{} "{}" of {} starts with "{}", which the generator adds itself: it '
                     'would be generated as {}. Name it "{}".'
                     .format(kind, name, where, prefix,
                             GENERATED_SPELLING[kind].format(name), name[len(prefix):]))


def build_siml(spec, shared_space, shared_names, prefix=''):
    if not spec.get('name'):
        fail('every entry of "interfaces" needs a "name"')
    where = 'the service interface "{}"'.format(spec['name'])
    types, vocab = vocabulary_for(spec, shared_space, shared_names, where, prefix)

    category = spec.get('category', 'Public')
    if category not in CATEGORIES:
        fail('{} is "{}"; a category is one of {}'
             .format(where, category, ', '.join(CATEGORIES)))

    attributes = named_list(spec, 'attributes', where)
    requests = named_list(spec, 'requests', where)
    responses = named_list(spec, 'responses', where)
    broadcasts = named_list(spec, 'broadcasts', where)
    constants = named_list(spec, 'constants', where)
    unique(attributes, where)
    unique(broadcasts, where)
    check_generated_prefixes(requests, 'request', where)
    check_generated_prefixes(responses, 'response', where)
    check_generated_prefixes(broadcasts, 'broadcast', where)
    check_generated_prefixes(attributes, 'attribute', where)

    # A request that carries "answer" declares its response here, so the two names
    # cannot drift apart.
    named = set(r['name'] for r in responses)
    for request in requests:
        if request.get('answer') is None:
            continue
        if request['name'] in named:
            fail('request "{}" of {} carries "answer" and there is also a response of '
                 'that name; write one or the other'.format(request['name'], where))
        responses.append({'name': request['name'], 'params': request['answer'],
                          'description': request.get('answer_description',
                                                     'The answer to {}.'.format(request['name'])),
                          'log_value': request.get('log_value')})
        request['response'] = request['name']

    for response in responses:
        if response['name'] not in set(r['name'] for r in requests):
            fail('response "{}" of {} answers no request of that name'
                 .format(response['name'], where))

    writer = Writer()
    writer.add(0, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>')
    writer.add(0, '<ServiceInterface FormatVersion="{}">'.format(
        SIML_LOG_VERSION if any(log_mark(entry) for entry in
                                attributes + requests + responses + broadcasts)
        else SIML_VERSION))
    write_overview(writer, 1, spec, ' Category="{}"'.format(category))
    write_datatypes(writer, 1, types, vocab)

    if attributes:
        writer.add(1, '<AttributeList>')
        for entry in attributes:
            atype = vocab.check(entry.get('type'),
                                'attribute "{}" of {}'.format(entry['name'], where))
            notify = entry.get('notify', 'OnChange')
            if notify not in ('OnChange', 'Always'):
                fail('attribute "{}" of {} notifies "{}"; it is OnChange or Always'
                     .format(entry['name'], where, notify))
            head = '<Attribute ID="{}" Name="{}" DataType="{}" Notify="{}"'.format(
                writer.reserve(('attr', entry['name'])), esc(entry['name']),
                esc(atype), notify) + log_mark(entry)
            if entry.get('description'):
                writer.add(2, head + '>')
                described(writer, 3, entry)
                writer.add(2, '</Attribute>')
            else:
                writer.add(2, head + '/>')
        writer.add(1, '</AttributeList>')

    if requests or responses or broadcasts:
        writer.add(1, '<MethodList>')
        for entry in requests:
            extra = ''
            if entry.get('response'):
                if not isinstance(entry['response'], str):
                    fail('request "{}" of {} writes "response" out in place, and it '
                         'is the name of a response declared beside the request. The '
                         'parameters of a response written in place go under '
                         '"answer"'.format(entry['name'], where))
                if entry['response'] not in set(r['name'] for r in responses):
                    fail('request "{}" of {} names response "{}", which is not declared'
                         .format(entry['name'], where, entry['response']))
                extra = ' Response="{}"'.format(esc(entry['response']))
            write_method(writer, 2, entry, 'Request', vocab, extra)
        for entry in responses:
            write_method(writer, 2, entry, 'Response', vocab)
        for entry in broadcasts:
            write_method(writer, 2, entry, 'Broadcast', vocab)
        writer.add(1, '</MethodList>')

    write_constants(writer, 1, constants, vocab)
    write_includes(writer, 1, shared_includes(spec, vocab, []))
    writer.add(0, '</ServiceInterface>')
    return writer.text()


# ------------------------------------------------------------------------------- fsml

class Machine:
    """The machine spec, checked, with an identifier reserved for everything named."""

    def __init__(self, spec, shared_space, shared_names, prefix='', hosted=False):
        if not spec.get('name'):
            fail('every entry of "machines" needs a "name"')
        self.spec = spec
        self.where = 'the state machine "{}"'.format(spec['name'])
        self.types, self.vocab = vocabulary_for(spec, shared_space, shared_names,
                                               self.where, prefix)

        self.attributes = named_list(spec, 'attributes', self.where)
        self.constants = named_list(spec, 'constants', self.where)
        self.events = named_list(spec, 'events', self.where)
        self.timers = named_list(spec, 'timers', self.where)
        self.triggers = named_list(spec, 'triggers', self.where)
        self.actions = named_list(spec, 'actions', self.where)
        self.conditions = named_list(spec, 'conditions', self.where)
        self.submachines = named_list(spec, 'submachines', self.where)
        if not self.actions and not self.conditions and not hosted:
            fail('{} has no action, so it generates nothing to implement'.format(self.where))

        self.attribute_names = unique(self.attributes, self.where)
        self.attribute_types = dict((a['name'], a.get('type'))
                                    for a in self.attributes if isinstance(a, dict))
        self.constant_names = unique(self.constants, self.where)
        self.constant_types = dict((c['name'], c.get('type'))
                                   for c in self.constants if isinstance(c, dict))
        self.timer_names = unique(self.timers, self.where)
        self.event_names = unique(self.events, self.where)
        self.trigger_names = unique(self.triggers, self.where)
        self.action_names = unique(self.actions, self.where)
        self.condition_names = unique(self.conditions, self.where)
        self.submachine_names = unique(self.submachines, self.where)

        clash = (self.timer_names & self.event_names) | (self.timer_names & self.trigger_names) \
            | (self.event_names & self.trigger_names)
        if clash:
            fail('a timer, an event and a trigger cannot share a name: {}'
                 .format(', '.join(sorted(clash))))
        clash = self.attribute_names & self.constant_names
        if clash:
            fail('an attribute and a constant cannot share a name, because a guard names '
                 'either of them the same way: {}'.format(', '.join(sorted(clash))))

        self.states = spec.get('states') or []
        if not self.states:
            fail('{} has no "states"'.format(self.where))
        self.state_names = set()
        collect_states(self.states, self.state_names, self.where)
        self.parents, self.kinds = {}, {}
        collect_parents(self.states, None, self.parents, self.kinds)

        # A "final_event" is by definition an event this machine sends to itself, so
        # declaring it twice is bookkeeping. Anything a state ends on and "events" does
        # not carry is declared here, in the order the states name it.
        for name in final_events(self.states):
            if name not in self.event_names:
                self.events.append({'name': name,
                                    'description': 'Sent when the nested level of a '
                                                   'composite reaches its Final state.'})
                self.event_names.add(name)

        self.params_of = {}
        # The declared type of each of them, so a value written for a String is spelt
        # as C++ spells one.
        self.types_of = {}
        for kind, entries in (('Trigger', self.triggers), ('Event', self.events),
                              ('Action', self.actions), ('Condition', self.conditions)):
            for entry in entries:
                declared = named_list(entry, 'params', entry['name'])
                self.params_of[(kind, entry['name'])] = [p['name'] for p in declared]
                self.types_of[(kind, entry['name'])] = \
                    dict((p['name'], p.get('type')) for p in declared)

    def stimulus_kind(self, name):
        if name in self.trigger_names:
            return 'Trigger'
        if name in self.timer_names:
            return 'Timer'
        if name in self.event_names:
            return 'Event'
        fail('"{}" is named by a transition of {} but is not a trigger, a timer or an '
             'event'.format(name, self.where))


def final_events(states):
    """Every event a state ends on, in the order the document names them."""
    found = []
    for state in states:
        if state.get('final_event') and state['final_event'] not in found:
            found.append(state['final_event'])
        found.extend(n for n in final_events(state.get('states') or [])
                     if n not in found)
    return found


def collect_parents(states, parent, parents, kinds):
    """The composite holding each state, None for the top level, and each state's kind."""
    for state in states:
        parents[state.get('name')] = parent
        kinds[state.get('name')] = state.get('kind')
        collect_parents(state.get('states') or [], state.get('name'), parents, kinds)


def ancestry(machine, name):
    """The state and every composite holding it, innermost first."""
    chain = [name]
    while machine.parents.get(chain[-1]):
        chain.append(machine.parents[chain[-1]])
    return chain


def target_remedy(machine, owner, target):
    """What a "to" that names no state should be instead."""
    name = re.split(r'[/\\]', target)[-1]
    lead = '"to" names one state, never a path.' if name != target else ''
    if name not in machine.state_names:
        close = difflib.get_close_matches(name, sorted(machine.state_names), 1)
        return ' '.join(filter(None, [lead, 'Did you mean "{}"?'.format(close[0]) if close else '']))
    lead += ' ' if lead else ''
    for source in ancestry(machine, owner):
        for holder in ancestry(machine, name):
            if machine.parents.get(source) != machine.parents.get(holder):
                continue
            marker = (machine.kinds.get(name) == 'history'
                      and machine.parents.get(name) == holder)
            if source == owner and (holder == name or marker):
                return lead + 'Write "{}".'.format(name)
            if holder == name:
                return (lead + '"{0}" is not beside "{1}": to leave "{2}" from inside it, '
                        'put this transition on "{2}", whose transitions fire from anywhere '
                        'inside it. A transition of the state inside, on the same "on", is '
                        'tried first.'.format(name, owner, source))
            return (lead + 'A transition enters a composite only through the composite: '
                    'target "{}", which holds "{}" and starts at its "initial", from a state beside '
                    'it.'.format(holder, name))
    return lead.strip()


def collect_states(states, seen, where):
    """Every state name in the tree, so a transition target can be checked."""
    for state in states:
        name = state.get('name')
        if not name:
            fail('every state of {} needs a name'.format(where))
        if name in seen:
            fail('two states of {} are named "{}"; a state name is unique document-wide'
                 .format(where, name))
        seen.add(name)
        if state.get('states') and state.get('submachine'):
            fail('state "{}" carries both "states" and "submachine"; it hosts one or the '
                 'other, never both'.format(name))
        collect_states(state.get('states') or [], seen, where)


def reserve_all(machine, writer, states):
    for state in states:
        writer.reserve(('state', state['name']))
        reserve_all(machine, writer, state.get('states') or [])


# The document types whose values are written in C++ as a quoted literal.
TEXT_TYPES = ('String', 'WideString')


def as_cpp_text(text, type_name):
    """A literal value as C++ spells it for its declared type.

    Text for a String is quoted here: a design says what a value is, not how C++
    writes one, and an unquoted CARD-0001 reaches the compiler as a token.
    """
    if type_name not in TEXT_TYPES:
        return text
    if len(text) > 1 and text.startswith('"') and text.endswith('"'):
        return text
    return '"{}"'.format(text.replace(chr(92), chr(92) * 2).replace('"', chr(92) + '"'))


def source_of(machine, value, stimulus, where, type_name=None):
    """How a written value reaches the generated code: a declared name or a literal.

    "param:x", "attr:X", "const:X", "raw:<c++>" (or "expr:<c++>") and "lit:<text>" say
    it outright. A bare name that was declared is that declaration; anything else is a
    literal, and a literal of a String parameter is quoted here. A JSON true or false is the C++
    token of that name, not Python's spelling of it.
    """
    text = spell(value)
    if text == '' and type_name is not None and type_name not in TEXT_TYPES:
        fail('{} gives "" for a "{}": only a String takes an empty value'
             .format(where, type_name))
    prefix, sep, rest = text.partition(':')
    if prefix == 'lit' and sep:
        return 'Value', as_cpp_text(rest, type_name)
    if prefix in SOURCES and sep and not rest:
        fail('{} writes "{}:" with nothing after the colon. Name what it reads, or '
             'write "lit:" for an empty value.'.format(where, prefix))
    if prefix in SOURCES and rest:
        if prefix == 'param' and stimulus and rest not in machine.params_of.get(stimulus, []):
            fail('{} reads parameter "{}", which "{}" does not declare. It declares: {}'
                 .format(where, rest, stimulus[1],
                         ', '.join(machine.params_of.get(stimulus, [])) or 'none'))
        if prefix == 'attr' and rest not in machine.attribute_names:
            fail('{} reads attribute "{}", which is not declared'.format(where, rest))
        if prefix == 'const' and rest not in machine.constant_names:
            fail('{} reads constant "{}", which is not declared'.format(where, rest))
        return SOURCES[prefix], rest
    if stimulus and text in machine.params_of.get(stimulus, []):
        return 'Param', text
    if text in machine.attribute_names:
        return 'Attribute', text
    if text in machine.constant_names:
        return 'Constant', text
    return 'Value', as_cpp_text(text, type_name)


def write_arguments(machine, writer, depth, owner_kind, owner, args, stimulus, where):
    """The ArgumentList an ActionCall or an EventSend carries."""
    declared = machine.params_of.get((owner_kind, owner), [])
    types = machine.types_of.get((owner_kind, owner), {})
    if not args:
        return
    if not isinstance(args, dict):
        fail('{} passes arguments as {{"parameter": "value"}}'.format(where))
    for name in args:
        if name not in declared:
            fail('{} passes "{}", which "{}" does not declare. It declares: {}'
                 .format(where, name, owner, ', '.join(declared) or 'none'))
    writer.add(depth, '<ArgumentList>')
    for name, value in args.items():
        kind, text = source_of(machine, value, stimulus, where, types.get(name))
        head = '<Argument ID="{}" Name="{}" Source="{}"'.format(
            writer.ident(), esc(name), kind)
        if kind == 'Expression':
            writer.add(depth + 1, head + '>')
            writer.add(depth + 2, '<Expression><![CDATA[{}]]></Expression>'.format(text))
            writer.add(depth + 1, '</Argument>')
        else:
            writer.add(depth + 1, head + ' Value="{}"/>'.format(esc(text)))
    writer.add(depth, '</ArgumentList>')


def write_operation(machine, writer, depth, step, stimulus, where):
    """One entry of an OperationList, however the spec spells it.

    A string is "action", "start Timer", "stop Timer" or "send Event". An object is
    {"call": ...}, {"send": ...}, {"start": ...}, {"stop": ...} or {"set": ...}, and
    "call" and "send" may add "args".
    """
    if isinstance(step, str):
        verb, _, rest = step.partition(' ')
        if verb in ('start', 'stop', 'send') and rest:
            step = {verb: rest}
        else:
            step = {'call': step}
    if not isinstance(step, dict):
        fail('{} runs {!r}, which is not a step'.format(where, step))

    if 'call' in step:
        name = step['call']
        if name not in machine.action_names:
            fail('{} calls "{}", which is not in "actions". It declares: {}'
                 .format(where, name, ', '.join(sorted(machine.action_names))))
        args = step.get('args')
        head = '<ActionCall ID="{}" Action="{}"'.format(writer.ident(), esc(name))
        if not args:
            writer.add(depth, head + '/>')
        else:
            writer.add(depth, head + '>')
            write_arguments(machine, writer, depth + 1, 'Action', name, args, stimulus, where)
            writer.add(depth, '</ActionCall>')
    elif 'send' in step:
        name = step['send']
        if name not in machine.event_names:
            fail('{} sends "{}", which is not in "events"'.format(where, name))
        args = step.get('args')
        head = '<EventSend ID="{}" Event="{}"'.format(writer.ident(), esc(name))
        if not args:
            writer.add(depth, head + '/>')
        else:
            writer.add(depth, head + '>')
            write_arguments(machine, writer, depth + 1, 'Event', name, args, stimulus, where)
            writer.add(depth, '</EventSend>')
    elif 'start' in step or 'stop' in step:
        verb = 'start' if 'start' in step else 'stop'
        name = step[verb]
        if name not in machine.timer_names:
            fail('{} {}s "{}", which is not in "timers"'.format(where, verb, name))
        writer.add(depth, '<Timer{} ID="{}" Timer="{}"/>'.format(
            'Start' if verb == 'start' else 'Stop', writer.ident(), esc(name)))
    elif 'set' in step:
        if not isinstance(step['set'], str):
            fail('{} has "set": {} in "do": a step sets one attribute, {{"set": "<attribute>", '
                 '"to": <value>}}; several at once are the transition\'s own "set": '
                 '{{"<attribute>": <value>, ...}}, which runs before "do"'
                 .format(where, json.dumps(step['set'])))
        write_assignment(machine, writer, depth, step['set'], step.get('to'), stimulus, where)
    else:
        fail('{} runs {!r}: a step calls, sends, starts, stops or sets'.format(where, step))


def write_assignment(machine, writer, depth, attribute, value, stimulus, where):
    if attribute not in machine.attribute_names:
        fail('{} assigns "{}", which is not in "attributes"'.format(where, attribute))
    kind, text = source_of(machine, value, stimulus, where,
                           machine.attribute_types.get(attribute))
    head = '<AttributeSet ID="{}" Attribute="{}" Source="{}"'.format(
        writer.ident(), esc(attribute), kind)
    if kind == 'Expression':
        writer.add(depth, head + '>')
        writer.add(depth + 1, '<Expression><![CDATA[{}]]></Expression>'.format(text))
        writer.add(depth, '</AttributeSet>')
    else:
        writer.add(depth, head + ' Value="{}"/>'.format(esc(text)))


def write_operation_list(machine, writer, depth, tag, steps, assignments, stimulus, where):
    if not steps and not assignments:
        return
    # "set" runs before "do", so an action already sees the attributes this transition
    # assigns. A step that has to run earlier is written as {"set": ...} inside "do".
    writer.add(depth, '<{}>'.format(tag))
    for attribute, value in (assignments or {}).items():
        write_assignment(machine, writer, depth + 1, attribute, value, stimulus, where)
    for step in steps or []:
        write_operation(machine, writer, depth + 1, step, stimulus, where)
    writer.add(depth, '</{}>'.format(tag))


def condition_params(machine, name):
    """What one condition declares: each parameter, and whether it carries a Default."""
    for entry in machine.conditions:
        if entry['name'] == name:
            return [(p['name'], p.get('default') is not None)
                    for p in named_list(entry, 'params', name)]
    return []


def guard_call_arguments(machine, name, args, where):
    """Each declared parameter of a guard call paired with the value bound to it.

    The generator binds an Arg to a formal by the formal's document ID and refuses a
    formal that is neither mapped nor defaulted. Checking that here means the refusal
    names the spec the author wrote, not the XML this tool generated from it.
    """
    declared = condition_params(machine, name)
    names = [param for param, _ in declared]
    if isinstance(args, dict):
        for key in args:
            if key not in names:
                fail('{} passes "{}" to "{}", which does not declare it. It declares: '
                     '{}'.format(where, key, name, ', '.join(names) or 'no parameters'))
        given = dict(args)
    elif isinstance(args, (list, tuple)):
        if len(args) > len(declared):
            fail('{} passes {} argument(s) to "{}", which declares {}: {}'
                 .format(where, len(args), name, len(declared),
                         ', '.join(names) or 'no parameters'))
        given = dict(zip(names, args))
    elif args is None:
        given = {}
    else:
        fail('{}: the arguments of a guard call are a list in the order "{}" declares '
             'its parameters, or a {{"parameter": value}} object; got {}'
             .format(where, name, type(args).__name__))
    unmapped = [param for param, has_default in declared
                if param not in given and not has_default]
    if unmapped:
        fail('{} calls "{}" and maps nothing to {}, which declare(s) no default. '
             '"{}" declares: {}. Give a value for each, as a list in that order or as '
             '{{"parameter": value}}, or give the parameter a "default".'
             .format(where, name, ', '.join('"%s"' % u for u in unmapped), name,
                     ', '.join(names)))
    return [(param, given[param]) for param, _ in declared if param in given]


def guard_operand_type(machine, value, stimulus, where):
    """The declared type of a guard operand that names a parameter, attribute or constant.

    None for a literal or verbatim C++, which carry no type of their own.
    """
    text = spell(value)
    prefix, sep, rest = text.partition(':')
    if prefix in ('raw', 'expr', 'lambda') and sep and rest:
        return None
    kind, name = source_of(machine, value, stimulus, where)
    if kind == 'Param':
        return machine.types_of.get(stimulus, {}).get(name)
    if kind == 'Attribute':
        return machine.attribute_types.get(name)
    if kind == 'Constant':
        return machine.constant_types.get(name)
    return None


def write_guard_node(machine, writer, depth, node, stimulus, where, type_name=None):
    """One node of the guard tree: a group, a negation, a comparison or a call.

    type_name is the type a literal leaf is written as: the other side of its comparison,
    or the parameter of the condition it is passed to.
    """
    if isinstance(node, dict):
        for key, tag in (('all', 'And'), ('any', 'Or')):
            if key in node:
                parts = node[key]
                if not isinstance(parts, list) or len(parts) < 2:
                    fail('{}: "{}" combines two or more conditions'.format(where, key))
                writer.add(depth, '<{}>'.format(tag))
                for part in parts:
                    write_guard_node(machine, writer, depth + 1, part, stimulus, where)
                writer.add(depth, '</{}>'.format(tag))
                return
        if 'not' in node:
            writer.add(depth, '<Not>')
            write_guard_node(machine, writer, depth + 1, node['not'], stimulus, where)
            writer.add(depth, '</Not>')
            return
        if 'call' in node:
            name = node['call']
            if name not in machine.condition_names:
                fail('{} asks "{}", which is not in "conditions"'.format(where, name))
            pairs = guard_call_arguments(machine, name, node.get('args'), where)
            head = '<Call id="{}" name="{}"'.format(
                writer.of(('condition', name)), esc(name))
            if not pairs:
                writer.add(depth, head + '/>')
                return
            writer.add(depth, head + '>')
            types = machine.types_of.get(('Condition', name), {})
            for param, value in pairs:
                writer.add(depth + 1, '<Arg id="{}">'.format(
                    writer.of(('param', 'Condition', name, param))))
                write_guard_node(machine, writer, depth + 2, value, stimulus, where,
                                 types.get(param))
                writer.add(depth + 1, '</Arg>')
            writer.add(depth, '</Call>')
            return
        fail('{}: a guard object is "all", "any", "not" or "call"; got {}'
             .format(where, ', '.join(sorted(node))))

    if isinstance(node, list):
        if len(node) != 3:
            fail('{}: a comparison is [left, operator, right]; got {!r}'.format(where, node))
        left, operator, right = node
        if operator not in GUARD_OPS:
            fail('{}: an operator is one of {}; got "{}"'
                 .format(where, ', '.join(GUARD_OPS), operator))
        left_type = guard_operand_type(machine, left, stimulus, where)
        right_type = guard_operand_type(machine, right, stimulus, where)
        writer.add(depth, '<Cmp op="{}">'.format(operator))
        write_guard_operand(machine, writer, depth + 1, left, stimulus, where, right_type)
        write_guard_operand(machine, writer, depth + 1, right, stimulus, where, left_type)
        writer.add(depth, '</Cmp>')
        return
    write_guard_operand(machine, writer, depth, node, stimulus, where, type_name)


def write_guard_operand(machine, writer, depth, value, stimulus, where, type_name=None):
    """A leaf of the guard tree. A guard names a declaration by ID, never by name.

    A literal is spelt as type_name spells it, so the text of a String is quoted.
    """
    text = spell(value)
    prefix, _, rest = text.partition(':')
    if prefix in ('raw', 'expr', 'lambda') and rest:
        writer.add(depth, '<{0}><![CDATA[{1}]]></{0}>'
                   .format('Lambda' if prefix == 'lambda' else 'Raw', rest))
        return
    kind, name = source_of(machine, value, stimulus, where, type_name)
    if kind == 'Attribute':
        writer.add(depth, '<Attr id="{}" name="{}"/>'
                   .format(writer.of(('attr', name)), esc(name)))
    elif kind == 'Constant':
        writer.add(depth, '<Const id="{}" name="{}"/>'
                   .format(writer.of(('const', name)), esc(name)))
    elif kind == 'Param':
        writer.add(depth, '<Param id="{}" name="{}"/>'
                   .format(writer.of(('param', stimulus[0], stimulus[1], name)), esc(name)))
    else:
        writer.add(depth, '<Lit>{}</Lit>'.format(esc_text(name)))


def write_transition(machine, writer, depth, transition, owner):
    stimulus_name = transition.get('on')
    if not stimulus_name:
        fail('every transition of "{}" needs an "on"'.format(owner))
    kind_of = machine.stimulus_kind(stimulus_name)
    stimulus = (kind_of, stimulus_name) if kind_of != 'Timer' else None
    where = 'the transition of "{}" on "{}"'.format(owner, stimulus_name)

    target = transition.get('to')
    if target is not None and target not in machine.state_names:
        remedy = target_remedy(machine, owner, target)
        fail('{} goes to "{}", which is not a state of {}.{}'
             .format(where, target, machine.where, ' ' + remedy if remedy else ''))
    head = '<Transition ID="{}" Kind="{}" StimulusKind="{}" Stimulus="{}"'.format(
        writer.ident(), 'External' if target else 'Internal', kind_of, esc(stimulus_name))
    if target:
        head += ' To="{}"'.format(writer.of(('state', target)))

    guard = transition.get('guard')
    steps = transition.get('do')
    assignments = transition.get('set')
    if guard is None and not (steps or assignments or transition.get('description')):
        writer.add(depth, head + '/>')
        return

    # cTransition is a sequence: Description, then Guard, then OperationList.
    writer.add(depth, head + '>')
    described(writer, depth + 1, transition)
    if guard is not None:
        writer.add(depth + 1, '<Guard state="ok">')
        writer.add(depth + 2, '<Expr>')
        write_guard_node(machine, writer, depth + 3, guard, stimulus, where)
        writer.add(depth + 2, '</Expr>')
        writer.add(depth + 1, '</Guard>')
    write_operation_list(machine, writer, depth + 1, 'OperationList', steps, assignments,
                         stimulus, where)
    writer.add(depth, '</Transition>')


def write_state(machine, writer, depth, state):
    kind = STATE_KINDS.get(str(state.get('kind', 'normal')).lower())
    if kind is None:
        fail('state "{}" is a "{}"; a kind is one of {}'
             .format(state['name'], state.get('kind'), ', '.join(sorted(STATE_KINDS))))
    head = '<State ID="{}" Name="{}" Kind="{}"'.format(
        writer.of(('state', state['name'])), esc(state['name']), kind)
    if kind == 'History':
        depth_of = str(state.get('depth', 'Shallow')).capitalize()
        if depth_of not in ('Shallow', 'Deep'):
            fail('state "{}" remembers "{}"; a history depth is Shallow or Deep'
                 .format(state['name'], state.get('depth')))
        head += ' HistoryDepth="{}"'.format(depth_of)
    if state.get('submachine'):
        if state['submachine'] not in machine.submachine_names:
            fail('state "{}" hosts "{}", which is neither another machine of this design '
                 'nor in "submachines". A .fsml the project holds is listed as '
                 '"submachines": [{{"name": "{}", "version": "1.0.0", "path": "<its .fsml, '
                 'from the project root>"}}]'
                 .format(state['name'], state['submachine'], state['submachine']))
        head += ' Submachine="{}"'.format(esc(state['submachine']))
    if state.get('final_event'):
        if state['final_event'] not in machine.event_names:
            fail('state "{}" ends on "{}", which is not in "events"'
                 .format(state['name'], state['final_event']))
        head += ' OnFinal="{}"'.format(esc(state['final_event']))

    transitions = state.get('transitions') or []
    children = state.get('states') or []
    if not (transitions or children or state.get('entry') or state.get('exit')
            or state.get('description')):
        writer.add(depth, head + '/>')
        return

    writer.add(depth, head + '>')
    described(writer, depth + 1, state)
    where = 'state "{}"'.format(state['name'])
    write_operation_list(machine, writer, depth + 1, 'EntryList', state.get('entry'),
                         None, None, 'the entry of ' + where)
    write_operation_list(machine, writer, depth + 1, 'ExitList', state.get('exit'),
                         None, None, 'the exit of ' + where)
    if transitions:
        writer.add(depth + 1, '<TransitionList>')
        for transition in transitions:
            write_transition(machine, writer, depth + 2, transition, state['name'])
        writer.add(depth + 1, '</TransitionList>')
    if children:
        write_state_list(machine, writer, depth + 1, children, state.get('initial'),
                         '{}Start'.format(state['name']), state['name'])
    writer.add(depth, '</State>')


def write_state_list(machine, writer, depth, states, initial, start_name, owner):
    """A StateList, led by the Start pseudo-state that names the first real one."""
    if not initial:
        fail('"{}" has states but no "initial" naming the one it starts in'.format(owner))
    if initial not in machine.state_names:
        fail('the "initial" of "{}" names "{}", which is not a state'.format(owner, initial))
    writer.add(depth, '<StateList>')
    writer.add(depth + 1, '<State ID="{}" Name="{}" Kind="Start">'
               .format(writer.ident(), esc(start_name)))
    writer.add(depth + 2, '<TransitionList>')
    writer.add(depth + 3, '<Transition ID="{}" Kind="Initial" To="{}"/>'
               .format(writer.ident(), writer.of(('state', initial))))
    writer.add(depth + 2, '</TransitionList>')
    writer.add(depth + 1, '</State>')
    for state in states:
        write_state(machine, writer, depth + 1, state)
    writer.add(depth, '</StateList>')


def build_fsml(spec, shared_space, shared_names, prefix='', hosted=False):
    machine = Machine(spec, shared_space, shared_names, prefix, hosted)
    writer = Writer()
    vocab = machine.vocab

    # Everything a number can point at gets that number before anything points at it.
    reserve_all(machine, writer, machine.states)
    for entry in machine.attributes:
        writer.reserve(('attr', entry['name']))
    for entry in machine.constants:
        writer.reserve(('const', entry['name']))
    for entry in machine.conditions:
        writer.reserve(('condition', entry['name']))
    for kind, entries in (('Trigger', machine.triggers), ('Event', machine.events),
                          ('Action', machine.actions), ('Condition', machine.conditions)):
        reserve_params(writer, kind, entries)

    writer.add(0, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>')
    writer.add(0, '<StateMachine FormatVersion="{}">'.format(
        FSML_LOG_VERSION if any(log_mark(entry) for entry in
                                machine.attributes + machine.triggers + machine.events)
        else FSML_VERSION))
    threading = spec.get('threading', 'Local')
    if threading not in ('Local', 'Shared'):
        fail('{} runs "{}"; threading is Local or Shared'.format(machine.where, threading))
    write_overview(writer, 1, spec, ' Threading="{}"'.format(threading))
    write_datatypes(writer, 1, machine.types, vocab)

    if machine.attributes:
        writer.add(1, '<AttributeList>')
        for entry in machine.attributes:
            atype = vocab.check(entry.get('type'),
                                'attribute "{}" of {}'.format(entry['name'], machine.where))
            head = '<Attribute ID="{}" Name="{}" DataType="{}" Value="{}"'.format(
                writer.of(('attr', entry['name'])), esc(entry['name']), esc(atype),
                esc(entry.get('value', ''))) + log_mark(entry)
            if entry.get('description'):
                writer.add(2, head + '>')
                described(writer, 3, entry)
                writer.add(2, '</Attribute>')
            else:
                writer.add(2, head + '/>')
        writer.add(1, '</AttributeList>')

    if machine.events:
        writer.add(1, '<EventList>')
        for entry in machine.events:
            params = named_list(entry, 'params', entry['name'])
            head = '<Event ID="{}" Name="{}"{}'.format(writer.ident(), esc(entry['name']),
                                                        log_mark(entry))
            if not params and not entry.get('description'):
                writer.add(2, head + '/>')
                continue
            writer.add(2, head + '>')
            described(writer, 3, entry)
            write_params(writer, 3, entry['name'], 'Event', params, vocab)
            writer.add(2, '</Event>')
        writer.add(1, '</EventList>')

    if machine.timers:
        writer.add(1, '<TimerList>')
        for entry in machine.timers:
            timeout = entry.get('timeout', 300)
            if not str(timeout).isdigit() or int(timeout) < 1:
                fail('timer "{}" of {} waits "{}"; a timeout is milliseconds, at least 1'
                     .format(entry['name'], machine.where, timeout))
            head = '<Timer ID="{}" Name="{}" Timeout="{}" Repeat="{}"'.format(
                writer.ident(), esc(entry['name']), esc(timeout),
                esc(timer_repeats(spec)[entry['name']]))
            if entry.get('description'):
                writer.add(2, head + '>')
                described(writer, 3, entry)
                writer.add(2, '</Timer>')
            else:
                writer.add(2, head + '/>')
        writer.add(1, '</TimerList>')

    if machine.triggers or machine.actions or machine.conditions:
        writer.add(1, '<MethodList>')
        for entry in machine.triggers:
            write_method(writer, 2, entry, 'Trigger', vocab)
        for entry in machine.actions:
            write_method(writer, 2, entry, 'Action', vocab)
        for entry in machine.conditions:
            implement = entry.get('implement', 'Handler')
            if implement not in ('Handler', 'Embedded'):
                fail('condition "{}" of {} is "{}"; it is a Handler the code implements or '
                     'an Embedded body written here'
                     .format(entry['name'], machine.where, implement))
            body = entry.get('body')
            if implement == 'Embedded' and not body:
                fail('condition "{}" of {} is Embedded and carries no "body"'
                     .format(entry['name'], machine.where))
            if implement == 'Handler' and body:
                fail('condition "{}" of {} carries a "body" but is a Handler; make it '
                     'Embedded or drop the body'.format(entry['name'], machine.where))
            extra = ' Return="{}" Implement="{}"'.format(
                esc(entry.get('return', 'bool')), implement)
            write_method(writer, 2, entry, 'Condition', vocab, extra, body,
                         writer.of(('condition', entry['name'])))
        writer.add(1, '</MethodList>')

    write_constants(writer, 1, machine.constants, vocab)
    hosted = []
    for entry in machine.submachines:
        if not entry.get('path'):
            fail('submachine "{}" of {} has no "path" naming its .fsml document, and no '
                 'machine of this design is called "{}"'
                 .format(entry['name'], machine.where, entry['name']))
        hosted.append({'name': entry['path'], 'alias': entry['name'],
                       'version': entry.get('version', '1.0.0'),
                       'description': entry.get('description')})
    includes = shared_includes(spec, vocab, hosted)
    write_includes(writer, 1, includes, allow_alias=True)

    write_state_list(machine, writer, 1, machine.states, spec.get('initial'), 'Start',
                     spec['name'])
    writer.add(0, '</StateMachine>')
    return writer.text()


# ---------------------------------------------------------------------------- project

def refuse_key(key, allowed, where):
    """Stop on a key the generator does not read, naming the keys it does."""
    if key.startswith(('#', '/', '_')) or key.lower() in ('comment', 'comments', 'note',
                                                          'notes'):
        fail('{} carries "{}". A note in a spec is a "{}" key; any other key is read as '
             'a field, and "{}" is not one.'.format(where, key, NOTE, key))
    if key == 'log_value':
        fail('{} carries "log_value". It goes on a request, response, broadcast, attribute, '
             'trigger or event, beside its "name", and hides every value of that one; a '
             'parameter or a field has no mark of its own.'.format(where))
    near = difflib.get_close_matches(key, allowed, n=1)
    fail('{} carries "{}", which is not one of its keys. {}Its keys: {}'
         .format(where, key, 'Did you mean "{}"? '.format(near[0]) if near else '',
                 ', '.join(allowed)))


def shape_of(value):
    """What a JSON value is, in the words a refusal uses."""
    if isinstance(value, bool):
        return 'true or false'
    if isinstance(value, (int, float)):
        return 'a number'
    return {str: 'a string', list: 'a list', dict: 'an object'}.get(type(value), 'null')


def check_keys(node, allowed, where):
    if isinstance(node, dict):
        for key in node:
            if key not in allowed:
                refuse_key(key, allowed, where)
            shape = SHAPES.get(key)
            if shape and node[key] is not None and not isinstance(node[key], shape[0]):
                fail('{} gives "{}" as {}, and it is {}.'
                     .format(where, key, shape_of(node[key]), shape[1]))


def listed(owner, key):
    """The object entries of one list; a bare name carries no key to check."""
    entries = owner.get(key) if isinstance(owner, dict) else None
    return [entry for entry in entries if isinstance(entry, dict)] \
        if isinstance(entries, list) else []


def check_list(owner, key, kind, where):
    """Check every object entry of one list against its kind, and return them."""
    entries = listed(owner, key)
    for entry in entries:
        here = '{} "{}" of {}'.format(SINGULAR.get(key, key), entry.get('name', '?'), where)
        check_keys(entry, KEYS[kind], here)
        for inner in ('params', 'answer'):
            check_list(entry, inner, 'parameter', here)
    return entries


def check_types(owner, key, where):
    for entry in listed(owner, key):
        here = 'type "{}" of {}'.format(entry.get('name', '?'), where)
        kind = TYPE_KINDS.get(str(entry.get('kind', '')).lower())
        if kind:
            check_keys(entry, TYPE_KEYS[kind], here)
        check_list(entry, 'values', 'enumerator', here)
        check_list(entry, 'fields', 'field', here)


def check_steps(steps, where):
    for step in steps if isinstance(steps, list) else []:
        verb = next((v for v in STEP_KEYS if v in step), None) \
            if isinstance(step, dict) else None
        if verb:
            check_keys(step, STEP_KEYS[verb], 'a "{}" step of {}'.format(verb, where))


def check_guard(node, where):
    if isinstance(node, list):
        for part in node:
            check_guard(part, where)
        return
    verb = next((v for v in GUARD_KEYS if v in node), None) if isinstance(node, dict) else None
    if verb is None:
        return
    check_keys(node, GUARD_KEYS[verb], 'a guard "{}" of {}'.format(verb, where))
    if verb != 'call':
        check_guard(node[verb], where)
        return
    args = node.get('args')
    for value in args.values() if isinstance(args, dict) else \
            args if isinstance(args, list) else []:
        check_guard(value, where)


def check_states(states, where):
    for state in states if isinstance(states, list) else []:
        if not isinstance(state, dict):
            continue
        name = state.get('name', '?')
        here = 'state "{}" of {}'.format(name, where)
        check_keys(state, KEYS['state'], here)
        check_steps(state.get('entry'), 'the entry of ' + here)
        check_steps(state.get('exit'), 'the exit of ' + here)
        for transition in listed(state, 'transitions'):
            there = 'the transition of "{}" on "{}"'.format(name, transition.get('on', '?'))
            check_keys(transition, KEYS['transition'], there)
            check_guard(transition.get('guard'), there)
            check_steps(transition.get('do'), there)
        check_states(state.get('states'), where)


def check_shape(project):
    """Refuse every key the generator would not read, before any document is written."""
    shared = project.get('datatypes')
    if isinstance(shared, dict):
        where = 'the data type document "{}"'.format(shared.get('name', '?'))
        check_keys(shared, KEYS['datatypes'], where)
        check_types(shared, 'declare', where)
        check_list(shared, 'includes', 'include', where)
    for spec in project['interfaces']:
        if not isinstance(spec, dict):
            continue
        where = 'the service interface "{}"'.format(spec.get('name', '?'))
        check_keys(spec, KEYS['interface'], where)
        check_types(spec, 'types', where)
        # driver is one object, not a list, so check_list does not reach it. A key
        # misspelled here would otherwise fall back to the default in silence.
        if isinstance(spec.get('driver'), dict):
            check_keys(spec['driver'], KEYS['driver'],
                       'the driver of "{}"'.format(spec.get('name', '?')))
        if isinstance(spec.get('consumers'), dict):
            check_keys(spec['consumers'], KEYS['consumers'],
                       'the consumers block of "{}"'.format(spec.get('name', '?')))
        for key, kind in (('attributes', 'service attribute'), ('requests', 'request'),
                          ('responses', 'method'), ('broadcasts', 'method'),
                          ('constants', 'constant'), ('includes', 'include'),
                          ('steps', 'step'), ('timers', 'service timer')):
            check_list(spec, key, kind, where)
        for worker in check_list(spec, 'workers', 'worker', where):
            check_list(worker, 'events', 'worker event', 'worker "{}" of {}'
                       .format(worker.get('name', '?'), where))
            check_list(worker, 'timers', 'owned timer', 'worker "{}" of {}'
                       .format(worker.get('name', '?'), where))
    for spec in project['machines']:
        if not isinstance(spec, dict):
            continue
        where = 'the state machine "{}"'.format(spec.get('name', '?'))
        check_keys(spec, KEYS['machine'], where)
        check_types(spec, 'types', where)
        for key, kind in (('attributes', 'machine attribute'), ('constants', 'constant'),
                          ('triggers', 'method'), ('timers', 'timer'), ('events', 'method'),
                          ('actions', 'action'), ('conditions', 'condition'),
                          ('submachines', 'submachine'), ('includes', 'include')):
            check_list(spec, key, kind, where)
        check_states(spec.get('states'), where)
    check_sources(project)


# A file of the project's own under src/: <dir>/<Name>.hpp or .cpp, or <Name>.hpp flat.
SOURCE_FILE = re.compile(r'^(?:[A-Za-z_]\w*/)?[A-Za-z_]\w*\.(?:hpp|h|cpp)$')


def check_sources(project):
    """Every "sources" entry names one file of the project's own, once."""
    seen = set()
    for entry in project.get('sources') or []:
        if not isinstance(entry, dict):
            fail('"sources" is a list of objects: {"file": "<dir>/<Name>.hpp", '
                 '"description": "..."}')
        check_keys(entry, KEYS['source'], 'a file of "sources"')
        name = entry.get('file')
        if not isinstance(name, str) or not SOURCE_FILE.match(name):
            fail('"sources" names {}: a file is "<dir>/<Name>.hpp" or "<dir>/<Name>.cpp", '
                 '<dir> the folder under src/ of the program that compiles it'
                 .format(json.dumps(name)))
        if name in seen:
            fail('"sources" names "{}" twice'.format(name))
        seen.add(name)


def entry_names(owner, key):
    """The names one list of a spec declares, in order. An entry with no name is skipped."""
    entries = owner.get(key) if isinstance(owner, dict) else None
    if isinstance(entries, dict):
        return [name for name in entries if isinstance(name, str) and name != NOTE]
    names = []
    for entry in entries if isinstance(entries, list) else []:
        name = entry.get('name') if isinstance(entry, dict) else entry
        if isinstance(name, str) and name:
            names.append(name)
    return names


def check_names(owner, key, where):
    """No two names of one list are one: each name of a document gets one ID."""
    kind = SINGULAR.get(key, key)
    seen = set()
    for name in entry_names(owner, key):
        if name in seen:
            fail('two {}s of {} are named "{}". A name is unique among the {}s of one '
                 'document'.format(kind, where, name, kind))
        seen.add(name)


def check_type_names(owner, key, where):
    """The names of the types one document declares, their enumerators and fields."""
    check_names(owner, key, where)
    for entry in listed(owner, key):
        here = 'type "{}" of {}'.format(entry.get('name', '?'), where)
        check_names(entry, 'values', here)
        check_names(entry, 'fields', here)


def check_param_names(owner, key, where):
    """The parameter names of every method in one list of a document."""
    for entry in listed(owner, key):
        here = '{} "{}" of {}'.format(SINGULAR.get(key, key), entry.get('name', '?'), where)
        for inner in ('params', 'answer'):
            check_names(entry, inner, here)


def check_state_names(states, where):
    for state in states if isinstance(states, list) else []:
        if isinstance(state, dict):
            check_names({'states': [state]}, 'states', where)
            check_state_names(state.get('states'), where)


def check_unique_names(project):
    """No list of the design names two entries alike, before any document is built.
    Whether a name compiles is codegen.jar's to say; check_codegen asks it."""
    shared = project.get('datatypes')
    if isinstance(shared, dict):
        check_names({'datatypes': [shared]}, 'datatypes', 'the project')
        check_type_names(shared, 'declare', 'the data type document "{}"'
                         .format(shared.get('name', '?')))
    check_names(project, 'interfaces', 'the project')
    for spec in listed(project, 'interfaces'):
        where = 'the service interface "{}"'.format(spec.get('name', '?'))
        check_type_names(spec, 'types', where)
        check_names(spec, 'attributes', where)
        for key in ('requests', 'responses', 'broadcasts'):
            check_names(spec, key, where)
            check_param_names(spec, key, where)
        check_names(spec, 'constants', where)
    check_names(project, 'machines', 'the project')
    for spec in listed(project, 'machines'):
        where = 'the state machine "{}"'.format(spec.get('name', '?'))
        check_type_names(spec, 'types', where)
        check_names(spec, 'attributes', where)
        for key in ('constants', 'timers', 'triggers', 'conditions', 'events', 'actions',
                    'submachines'):
            check_names(spec, key, where)
        for key in ('triggers', 'events', 'actions', 'conditions'):
            check_param_names(spec, key, where)
        check_state_names(spec.get('states'), where)


def imported_documents(project, documents, prefix):
    """The .fsml a machine hosts that this design does not write: each is read from
    the project, where its "path" is spelled from."""
    written = set(os.path.normpath(prefix + name) for name, _ in documents)
    found = []
    for spec in listed(project, 'machines'):
        for entry in listed(spec, 'submachines'):
            path = entry.get('path')
            if not isinstance(path, str) or os.path.normpath(path) in written:
                continue
            if not os.path.isfile(path):
                fail('machine "{}" hosts "{}" from {}, which is neither a machine of this '
                     'design nor a file under the project root {}. Name the .fsml that '
                     'exists, spelled from the project root, or add the machine to '
                     '"machines".'.format(spec.get('name', '?'), entry.get('name', '?'),
                                          path, os.getcwd()))
            with open(path, encoding='utf-8') as handle:
                found.append((os.path.normpath(path).replace(os.sep, '/'), handle.read()))
    return list(dict(found).items())


def check_codegen(documents, prefix, imported=()):
    """codegen.jar generates every document built from this design, before any is
    written. What it refuses is reported in its own words: a name C++ cannot carry, a
    keyword, two attributes with one accessor. An imported document is checked with
    the documents that host it."""
    import shutil
    import tempfile
    everything = [(prefix + name, text) for name, text in documents] + list(imported)
    holder = tempfile.mkdtemp(prefix='areg-gen-docs-')
    try:
        paths = []
        for name, text in everything:
            path = os.path.abspath(os.path.join(holder, name))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8', newline='\n') as handle:
                handle.write(text)
            paths.append(path)
        report = codegen_names.refusal(paths, holder)
    except codegen_names.CodegenError as error:
        fail(str(error))
    finally:
        shutil.rmtree(holder, True)
    if report:
        tools = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        report, fixed = with_rule_fixes(report, os.path.join(tools, 'schema', 'rules.xml'))
        fail('codegen.jar refuses the documents this design describes. Nothing was '
             'written to --outdir: the documents were generated into a scratch '
             'directory to check them, so a "files written" line below reports that '
             'run and not your tree. Each finding names the element, the list it is '
             'in and the rule it breaks. Correct what the finding points at -- a name, '
             'a type, or the structure behind a type -- and generate again; {}:\n'
             .format('the "fix:" line under an error is its rule\'s' if fixed else
                     '{} {}/explain_rule.py <number> reads the rule out in full, '
                     'with its fix'.format(PYTHON, tools.replace(chr(92), '/')))
             + report.replace(os.path.abspath(holder) + os.sep, ''))


FINDING_RULE = re.compile(r'\berror\[\d+/(RULE_\w+)\]')


def with_rule_fixes(report, registry):
    """The report with the registry's fix under each error finding, and whether any was added.

    A finding's own lines are the one naming the rule and those indented deeper after it.
    """
    try:
        fixes = {node.get('Name'): ' '.join((node.findtext('Fix') or '').replace('\\a ', '')
                                            .replace('\\c ', '').replace('\\b ', '').split())
                 for node in ET.parse(registry).getroot().iter('Rule')}
    except (ET.ParseError, OSError):
        return report, False
    out, fixed, pending, depth = [], False, None, 0
    for line in report.split('\n'):
        indent = len(line) - len(line.lstrip())
        if pending and indent <= depth:
            out.append(' ' * (depth + 2) + 'fix: ' + pending)
            pending = None
        out.append(line)
        found = FINDING_RULE.search(line)
        if found and fixes.get(found.group(1)):
            pending, depth, fixed = fixes[found.group(1)], indent, True
    if pending:
        out.append(' ' * (depth + 2) + 'fix: ' + pending)
    return '\n'.join(out), fixed


def without_notes(node):
    if isinstance(node, dict):
        return {key: without_notes(value) for key, value in node.items() if key != NOTE}
    if isinstance(node, list):
        return [without_notes(value) for value in node]
    return node


def canonical(node):
    return json.dumps(without_notes(node), sort_keys=True)


def samples_of(node, found):
    """The canonical text of every object entry of a list in the template."""
    if isinstance(node, dict):
        for value in node.values():
            samples_of(value, found)
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, dict):
                found.add(canonical(item))
            samples_of(item, found)
    return found


def is_empty(value):
    return value is None or value == '' or value == [] or value == {}


# Keys an empty list means something on. A request with "answer": [] declares a
# response that carries no value; without the key it has none. Every other empty
# list means the same as an absent key.
MEANINGFUL_EMPTY = ('answer',)

# Every key any level of a spec reads. A key outside this set is a misspelling
# wherever it stands, so an empty value does not make it absent: it is kept here so
# the key checks refuse it by name. Dropping it instead leaves the misspelling in the
# file to be refused later, once a value has been written into it.
KNOWN_KEYS = frozenset(
    [NOTE] + [key for names in KEYS.values() for key in names]
    + [key for names in TYPE_KEYS.values() for key in names]
    + [key for names in STEP_KEYS.values() for key in names]
    + [key for names in GUARD_KEYS.values() for key in names])


def value_map(key, value):
    """True for an object whose keys are names and whose values are values."""
    return isinstance(value, dict) and key in ('args', 'until', 'set')


def settle(node, skipped, values=False):
    """The spec as the generator reads it: no notes, no template sample left as the
    template wrote it, and no empty value, which means the same as an absent key.
    An empty text stays where it is a value: in "args", "until" and "set", and as
    the "to" of a {"set": ...} step."""
    if isinstance(node, dict):
        result = {}
        for key, value in node.items():
            if key == NOTE:
                continue
            # A list the template wrote and nobody filled arrives here holding its
            # sample, and empties when the sample is dropped. One written empty was
            # written by the author, and the two mean opposite things.
            written_empty = isinstance(value, list) and not value
            given = values or (key == 'to' and isinstance(node.get('set'), str))
            value = settle(value, skipped, values or value_map(key, value))
            if not is_empty(value) or (given and value == ''):
                result[key] = value
            elif written_empty and key in MEANINGFUL_EMPTY:
                result[key] = []
            elif key not in KNOWN_KEYS:
                result[key] = value
        return result
    if isinstance(node, list):
        result = []
        for item in node:
            if isinstance(item, dict) and canonical(item) in SAMPLES:
                skipped.append(item)
                continue
            item = settle(item, skipped)
            if not is_empty(item):
                result.append(item)
        return result
    return node


def settle_awaits(spec):
    """Rewrites a step awaiting a consumer method name to the name of what it receives.

    response_<r>, broadcast_<b>, on_<attr>_update and <attr>_update each name one thing.
    A name that is not a string is left to check_shape() to refuse.
    """
    def names(iface, key, wanted=lambda entry: True):
        return [entry.get('name') for entry in listed(iface, key)
                if isinstance(entry.get('name'), str) and wanted(entry)]

    for iface in listed(spec, 'interfaces'):
        answers = set(names(iface, 'responses'))
        answers |= set(names(iface, 'requests',
                             lambda entry: 'answer' in entry or entry.get('response')))
        broadcasts = set(names(iface, 'broadcasts'))
        attributes = dict((name.replace('_', '').lower(), name)
                          for name in names(iface, 'attributes'))
        for step in listed(iface, 'steps'):
            target = step.get('await')
            if not isinstance(target, str) or target in answers | broadcasts \
                    or target in attributes.values():
                continue
            meant = None
            if target.startswith('response_') and target[9:] in answers:
                meant = target[9:]
            elif target.startswith('broadcast_') and target[10:] in broadcasts:
                meant = target[10:]
            elif target.endswith('_update'):
                bare = target[3:-7] if target.startswith('on_') else target[:-7]
                meant = attributes.get(bare.replace('_', '').lower())
            if meant is not None:
                step['await'] = meant


def settle_start(level, owner):
    """Rewrites a state of kind "start" or "initial" into its level's "initial".

    The level is a machine or a state holding "states". A second start, or one the
    level's "initial" does not name, is refused.
    """
    for state in listed(level, 'states'):
        if str(state.get('kind', '')).lower() in ('start', 'initial'):
            if level.get('initial') in (None, '', state.get('name')):
                level['initial'] = state.get('name')
                del state['kind']
            else:
                fail('state "{}" is marked "kind": "{}", and the "initial" of "{}" names '
                     '"{}". The level\'s "initial" alone names the state it starts in: drop '
                     'the kind'.format(state.get('name'), state['kind'], owner,
                                       level.get('initial')))
        settle_start(state, state.get('name'))


# The spacing a role written as a phrase carries where its identifier has "_".
ROLE_SPACING = re.compile(r'[\s-]+')
# Each role written as a phrase, by the identifier it was read as.
RENAMED_ROLES = {}


def role_identifier(role):
    """A role as a C identifier: its spaces and dashes become "_"."""
    return ROLE_SPACING.sub('_', role.strip()) if isinstance(role, str) else role


def settle_roles(spec):
    """Read every role of the spec as a C identifier, and record each one renamed."""
    def one(role):
        named = role_identifier(role)
        if named != role:
            RENAMED_ROLES.setdefault(named, []).append(role)
        return named

    def both(owner):
        if isinstance(owner.get('role'), str):
            owner['role'] = one(owner['role'])
        if isinstance(owner.get('roles'), list):
            owner['roles'] = [one(role) for role in owner['roles']]

    for program in listed(spec, 'programs'):
        for component in listed(program, 'components'):
            both(component)
            for use in listed(component, 'uses'):
                both(use)
    for interface in listed(spec, 'interfaces'):
        for step in listed(interface, 'steps'):
            both(step)


def load_spec(path):
    """One spec file as the generator reads it, and how many samples it left untouched."""
    twice = []

    def unique(pairs):
        keys = [key for key, _ in pairs]
        twice.extend((dict(pairs).get('name'), key) for key in dict.fromkeys(keys)
                     if keys.count(key) > 1)
        return dict(pairs)

    try:
        with open(path, encoding='utf-8') as handle:
            raw = json.load(handle, object_pairs_hook=unique)
    except json.JSONDecodeError as problem:
        before = problem.doc[:problem.pos].rstrip('\r\n').split('\n')[-1][-60:]
        after = problem.doc[problem.pos:problem.pos + 20].split('\n')[0]
        fail('cannot read {}: {}, in: {}{}'.format(path, problem, before, after))
    except (OSError, ValueError) as problem:
        fail('cannot read {}: {}'.format(path, problem))
    if twice:
        fail('{} writes a key twice in one object: {}. JSON keeps only the last of them, '
             'so everything under the first is lost. Write each key once, its entries '
             'merged into one list.'
             .format(path, '; '.join('"{}" in {}'.format(
                 key, '"{}"'.format(name) if isinstance(name, str) else 'an object')
                 for name, key in twice)))
    if not isinstance(raw, dict):
        fail('{} is not a spec object'.format(path))
    skipped = []
    spec = settle(raw, skipped)
    settle_roles(spec)
    settle_awaits(spec)
    for machine in listed(spec, 'machines'):
        settle_start(machine, machine.get('name'))
    settle_submachines(listed(spec, 'machines'))
    if NOTE in raw and not spec:
        fail('{} is still the template: nothing in it is filled. Give each document the '
             'task needs a "name" and its entries, and delete a section it does not need.'
             .format(path))
    return spec, len(skipped)


def settle_submachines(machines):
    """List in "submachines" every machine of these that a state of another one hosts.

    The entry takes the hosted machine's version; its path is settled later, as for an
    entry written by hand. A name that is no machine of these is left to be refused.
    """
    def hosts(states):
        for state in states if isinstance(states, list) else []:
            if isinstance(state, dict):
                if isinstance(state.get('submachine'), str):
                    yield state['submachine']
                yield from hosts(state.get('states'))

    designed = dict((spec['name'], spec) for spec in machines
                    if isinstance(spec.get('name'), str))
    for spec in machines:
        entries = spec.get('submachines')
        if entries is not None and not isinstance(entries, list):
            continue
        listed_names = set(entry.get('name') if isinstance(entry, dict) else entry
                           for entry in entries or [] if isinstance(entry, (dict, str)))
        for name in hosts(spec.get('states')):
            if name in designed and name != spec.get('name') and name not in listed_names:
                entries = spec.setdefault('submachines', [])
                entries.append({'name': name,
                                'version': designed[name].get('version', '1.0.0')})
                listed_names.add(name)


def render(node, depth=0, lead=0):
    """JSON with every value that fits on its line kept on one line."""
    pad = '  ' * depth
    flat = json.dumps(node, separators=(', ', ': '))
    if not isinstance(node, (dict, list)) or not node \
            or len(pad) + lead + len(flat) <= TEMPLATE_WIDTH:
        return flat
    inner = '  ' * (depth + 1)
    if isinstance(node, list):
        return '[\n{}\n{}]'.format(
            ',\n'.join(inner + render(item, depth + 1) for item in node), pad)
    lines, line = [], ''
    for key, value in node.items():
        head = json.dumps(key) + ': '
        item = head + render(value, depth + 1, len(head))
        if '\n' not in item and line and len(line) + 2 + len(item) <= TEMPLATE_WIDTH:
            line += ', ' + item
            continue
        if line:
            lines.append(line)
        line = inner + item
        if '\n' in item:
            lines.append(line)
            line = ''
    if line:
        lines.append(line)
    return '{{\n{}\n{}}}'.format(',\n'.join(lines), pad)


def write_template(path, features=None):
    """Write the template to path, unless a file there already carries work.

    features names the optional blocks it holds; None writes every one.

    Returns "wrote", or "work" for a file that is not an untouched template, which is
    never replaced.
    """
    if os.path.exists(path):
        try:
            with open(path, encoding='utf-8') as handle:
                raw = json.load(handle)
        except (OSError, ValueError):
            return 'work'
        if not (isinstance(raw, dict) and NOTE in raw and not settle(raw, [])):
            return 'work'
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(render(template_for(features)) + '\n')
    return 'wrote'


def merge(specs):
    """One project from every spec file given."""
    project = {'datatypes': None, 'interfaces': [], 'machines': [], 'programs': [],
               'deployments': [], 'sources': []}
    for path, spec in specs:
        if not isinstance(spec, dict):
            fail('{} is not a spec object'.format(path))
        check_keys(spec, KEYS['spec'], path)
        shared = spec.get('datatypes')
        # A data type block that declares and includes nothing is the same as none.
        if isinstance(shared, dict) and not shared.get('declare') and not shared.get('includes'):
            spec = dict(spec, datatypes=None)
        if spec.get('datatypes'):
            if project['datatypes']:
                fail('{} declares a second "datatypes" document; a project has one'
                     .format(path))
            project['datatypes'] = spec['datatypes']
        project['interfaces'].extend(spec.get('interfaces') or [])
        project['machines'].extend(spec.get('machines') or [])
        project['programs'].extend(spec.get('programs') or [])
        project['deployments'].extend(spec.get('deployments') or [])
        project['sources'].extend(spec.get('sources') or [])
    if not (project['datatypes'] or project['interfaces'] or project['machines']):
        fail('the spec describes no document')
    return project


def program_components(project):
    """Every component of "programs", as (program, component, kind, service), in order."""
    found = []
    for program in listed(project, 'programs'):
        for component in listed(program, 'components'):
            kinds = [kind for kind in COMPONENT_KINDS if component.get(kind)]
            found.append((program, component, kinds[0] if len(kinds) == 1 else None,
                          component.get(kinds[0]) if len(kinds) == 1 else None))
    return found


# What a component of a program does with its service, exactly one per component.
COMPONENT_KINDS = ('provides', 'drives', 'watches')


def component_names(project):
    """Every object a deployment can place, by name: provided roles and named components.

    Each maps to (program, component, the role when it is one instance of a provider).
    """
    found = {}
    for program, component, kind, service in program_components(project):
        if kind == 'provides':
            for role in component.get('roles') or [str(service) + 'Provider']:
                found[role] = (program, component, role)
        if component.get('name'):
            found[component['name']] = (program, component, None)
    return found


def placement(project, deployment=None):
    """Where every object runs in one deployment: name -> (program name, thread or None).

    Without a deployment it is the "programs" block itself.
    """
    placed = {}
    for name, (program, component, _) in component_names(project).items():
        placed[name] = (program.get('name'), component.get('thread'))
    for name, target in ((deployment or {}).get('place') or {}).items():
        program, _, thread = str(target).partition('/')
        placed[name] = (program, thread or None)
    return placed


def check_deployments(project):
    """Every deployment names objects that exist and programs that exist."""
    deployments = project.get('deployments') or []
    if not deployments:
        return
    if not project.get('programs'):
        fail('"deployments" moves the objects of "programs", and the design has none')
    programs = set(p.get('name') for p in listed(project, 'programs'))
    objects = component_names(project)
    names = set()
    for deployment in deployments:
        if not isinstance(deployment, dict):
            fail('a deployment is {"name": "...", "place": {"<role or component name>": '
                 '"<program>" or "<program>/<thread>"}}')
        name = deployment.get('name')
        here = 'deployment "{}"'.format(name)
        check_keys(deployment, KEYS['deployment'], here)
        if not isinstance(name, str) or not IDENTIFIER.match(name) or name in names \
                or name == 'default':
            fail('{} needs a name of its own a C identifier can carry, other than '
                 '"default", which is the "programs" block itself: it is what '
                 '--deployment selects'.format(here))
        names.add(name)
        for moved, target in (deployment.get('place') or {}).items():
            if moved not in objects:
                fail('{} places "{}", which is no role a component provides and no '
                     'component "name". It can place: {}'
                     .format(here, moved, ', '.join(sorted(objects))))
            program, _, thread = str(target).partition('/')
            if program not in programs:
                fail('{} places "{}" in "{}", which is no program. The programs: {}'
                     .format(here, moved, target, ', '.join(sorted(programs))))
            if thread and not THREAD_NAME.match(thread):
                fail('{} places "{}" in the thread "{}", which a thread name cannot '
                     'carry: letters, digits, _ and -'.format(here, moved, thread))


def provided_roles(project):
    """The roles each service is provided as, by service name."""
    found = {}
    for _, component, kind, service in program_components(project):
        if kind == 'provides':
            found.setdefault(service, []).extend(component.get('roles')
                                                 or [str(service) + 'Provider'])
    return found


def consumed_role(project, service):
    """The provider a consumer naming no role talks to: the one role of that service."""
    roles = provided_roles(project).get(service) or []
    return roles[0] if len(roles) == 1 else str(service) + 'Provider'


def component_uses(component, project=None):
    """The services a component uses, as (service, [roles]), a bare name as its default."""
    found = []
    for entry in component.get('uses') or []:
        if isinstance(entry, str):
            entry = {'service': entry}
        if not isinstance(entry, dict):
            continue
        service = entry.get('service')
        roles = entry.get('roles') or ([entry['role']] if entry.get('role') else
                                       [consumed_role(project, service) if project
                                        else str(service) + 'Provider'])
        found.append((service, roles))
    return found


def connect_seconds(component):
    """The seconds each used service's first connection is waited for, 0 for ever."""
    found = {}
    for entry in component.get('uses') or []:
        if isinstance(entry, dict) and entry.get('connect_seconds'):
            service = entry.get('service')
            found[service] = max(found.get(service, 0), entry['connect_seconds'])
    return found


def check_programs(project):
    """The "programs" block: every name resolves, and every role is provided once.

    Each program and each component is checked on its own and every problem is reported
    in one refusal. The roles are checked against each other only when every component
    could be read, so one mistake is not reported a second time as a missing role.
    """
    programs = project.get('programs') or []
    if not programs:
        return
    services = set(entry.get('name') for entry in project['interfaces']
                   if isinstance(entry, dict))
    if not isinstance(programs, list) or not all(isinstance(p, dict) for p in programs):
        fail('"programs" is a list of objects, one per executable: '
             '{"name": "...", "components": [...]}')
    names, roles, provided, driven, problems = set(), {}, {}, [], []
    read = True
    for program in programs:
        name = program.get('name')
        here = 'program "{}"'.format(name)
        with gathering(problems), contextlib.suppress(Refused):
            check_keys(program, KEYS['program'], here)
            if not isinstance(name, str) or not IDENTIFIER.match(name) \
                    or name.lower() in names:
                fail('{} needs a name of its own that a C identifier can carry: it names '
                     'the executable and its folder under src/'.format(here))
        names.add(str(name).lower())
        components = program.get('components')
        if not isinstance(components, list) or not components \
                or not all(isinstance(c, dict) for c in components):
            read = False
            with gathering(problems), contextlib.suppress(Refused):
                fail('{} lists no component. Each is {{"provides": "<Service>"}}, '
                     '{{"drives": "<Service>"}} or {{"watches": "<Service>"}}'.format(here))
            continue
        for component in components:
            with gathering(problems):
                try:
                    check_component(project, component, here, name, services, roles,
                                    provided, driven, problems)
                except Refused:
                    read = False
    if read:
        for program, component, kind, service in program_components(project):
            with gathering(problems), contextlib.suppress(Refused):
                check_consumed_roles(project, program, component, kind, service, roles)
    with gathering(problems), contextlib.suppress(Refused):
        if len(driven) > 1:
            fail('{} drive a scenario, and one component leads it. Make the others '
                 '"watches"'.format(' and '.join(where for _, where in driven)))
    for entry in project['interfaces'] if read else []:
        if not isinstance(entry, dict):
            continue
        with gathering(problems), contextlib.suppress(Refused):
            if entry.get('name') not in provided:
                fail('no component of "programs" provides "{}". Every service the design '
                     'declares runs in one program'.format(entry.get('name')))
            if entry.get('steps') and not any(s == entry.get('name') for s, _ in driven):
                fail('"{}" declares steps, and no component drives it. The steps run in '
                     'the component that "drives" that service'.format(entry.get('name')))
    if problems:
        refuse(problems)


def one_kind_form(component, kinds):
    """The valid form of a component that names several of provides, drives and watches."""
    if len(kinds) < 2:
        return ('Another service it calls, waits on or reads goes in its "uses"')
    keep = 'drives' if 'drives' in kinds else 'provides'
    moved = [kind for kind in kinds if kind != keep]
    role = component.get('role') or '<role>'
    uses = ', '.join('{{"service": "{}", "role": "{}"}}'.format(component[kind], role)
                     for kind in moved if kind != 'provides')
    text = 'Keep "{}": "{}"'.format(keep, component[keep])
    if uses:
        text += ' and put {} in its "uses": [{}]; it calls, subscribes to and reads a used ' \
                'service as a client'.format(' and '.join('"{}"'.format(component[kind])
                                                          for kind in moved
                                                          if kind != 'provides'), uses)
    if 'provides' in moved:
        text += ('; "{0}" gets a component of its own in this program, {{"provides": "{0}", '
                 '"roles": [...], "thread": "..."}}, and this one names it in "uses". Its '
                 'requests and broadcasts are the messages between the two'
                 .format(component['provides']))
    return text


def check_component(project, component, here, name, services, roles, provided, driven,
                    problems):
    """One component of a program: its keys, its service, its roles and its "uses"."""
    check_keys(component, KEYS['component'], 'a component of ' + here)
    for key, pattern, kind in (('name', IDENTIFIER, 'a C identifier cannot carry'),
                               ('thread', THREAD_NAME, 'a thread name cannot carry: '
                                                       'letters, digits, _ and - only')):
        value = component.get(key)
        if value is not None and (not isinstance(value, str)
                                  or not pattern.match(value)):
            fail('a component of {} gives the {} {!r}, which {}'
                 .format(here, key, value, kind))
    kinds = [kind for kind in COMPONENT_KINDS if component.get(kind)]
    if len(kinds) != 1:
        fail('a component of {} names {}: each provides, drives or watches '
             'exactly one service. {}'
             .format(here, ' and '.join(kinds) or 'none of '
                     '"provides", "drives" and "watches"', one_kind_form(component, kinds)))
    kind, service = kinds[0], component[kinds[0]]
    where = '{} "{}" of {}'.format(kind, service, here)
    if service not in services:
        fail('{} names a service the design does not declare. Its services: {}'
             .format(where, ', '.join(sorted(s for s in services if s))))
    if kind == 'provides':
        given = component.get('roles') or [service + 'Provider']
        if component.get('role'):
            # Reported, and read as the instance it names, so the roles that consume it
            # are checked in the same call.
            problems.append('{} gives "role", which names a provider to use. A providing '
                            'component names its own instances with "roles"'.format(where))
            given = [component['role']]
        if service in provided:
            fail('{} provides it a second time, in program "{}" too. One '
                 'component provides a service; several instances of it are '
                 'its "roles"'.format(where, provided[service]))
        provided[service] = name
        for role in given:
            if not isinstance(role, str) or not IDENTIFIER.match(role):
                fail('{} gives the role {!r}: a role is a name a C identifier '
                     'can carry'.format(where, role))
            if role in roles:
                fail('{} gives the role "{}", which {} already has. A role '
                     'names one provider in the whole system'
                     .format(where, role, roles[role][1]))
            roles[role] = (service, where)
    elif component.get('roles'):
        fail('{} gives "roles", which names the instances a component '
             'provides. The instance it {} is "role", and the other instances '
             'it talks to are "uses": [{{"service": "{}", "roles": [...]}}], one '
             'client member each'.format(where, kind, service))
    if kind == 'drives':
        driven.append((service, where))
    if component.get('timers') and kind == 'provides':
        fail('{} gives "timers". A provider\'s are "timers" of the interface "{}"'
             .format(where, service))
    check_list(component, 'timers', 'owned timer', where)
    check_timer_list(component.get('timers'), where)
    for entry in component.get('timers') or []:
        check_consumer_timer(entry['name'], where)
    if 'connect_seconds' in component:
        seconds = component['connect_seconds']
        if kind != 'watches':
            fail('{} carries "connect_seconds", which only a component that watches takes. '
                 'A driving component waits as its interface\'s "driver" block says; a used '
                 'service takes it on its "uses" entry'.format(where))
        if isinstance(seconds, bool) or not isinstance(seconds, int) or seconds < 0:
            fail('{} gives "connect_seconds" as {!r}. It is a whole number of seconds the '
                 'first connection is waited for, and 0 waits for ever'.format(where, seconds))
    for entry in component.get('uses') or []:
        if isinstance(entry, dict):
            if 'reconnect_seconds' in entry:
                fail('a used service of {} carries "reconnect_seconds", which is not one of '
                     'its keys. How long every client of "{}" waits for its provider to come '
                     'back is the "reconnect_seconds" of that interface\'s "driver" block, one '
                     'value per service. Its keys: {}'
                     .format(where, entry.get('service'), ', '.join(KEYS['use'])))
            check_keys(entry, KEYS['use'], 'a used service of ' + where)
            seconds = entry.get('connect_seconds', 0)
            if isinstance(seconds, bool) or not isinstance(seconds, int) or seconds < 0:
                fail('a used service of {} gives "connect_seconds" as {!r}. It is a whole '
                     'number of seconds the first connection is waited for, and 0 waits '
                     'for ever'.format(where, seconds))
        elif not isinstance(entry, str):
            fail('a used service of {} is a service name or {{"service": ..., '
                 '"role": ...}}'.format(where))
    for used, used_roles in component_uses(component, project):
        if used not in services:
            fail('{} uses "{}", which the design does not declare'
                 .format(where, used))
        if used == service and kind == 'provides':
            fail('{} uses the service it provides. Another instance of it is '
                 'consumed by another component'.format(where))
        if used == service and (component.get('role')
                                or consumed_role(project, service)) \
                in used_roles:
            fail('{} uses the role it already {}: list the other instances only. Its own '
                 'role waits for its first connection as the "driver" block of "{}" says{}'
                 .format(where, kind, service,
                         ', or as "connect_seconds" on this component'
                         if kind == 'watches' else ''))


def check_consumed_roles(project, program, component, kind, service, roles):
    """Every role a component consumes is provided, and provides the service it names."""
    where = '{} "{}" of program "{}"'.format(kind, service, program.get('name'))
    wanted = []
    if kind in ('drives', 'watches'):
        wanted.append((service, component.get('role') or consumed_role(project, service)))
    for used, used_roles in component_uses(component, project):
        wanted += [(used, role) for role in used_roles]
    for used, role in wanted:
        if role not in roles:
            own = kind in ('drives', 'watches') and used == service \
                and role == component.get('role')
            fail('{} consumes the role "{}", which no component provides.{} The roles '
                 'provided: {}'.format(where, role,
                                       ' Its "role" is the provider instance it talks '
                                       'to, not a name of its own.' if own else '',
                                       ', '.join(sorted(roles)) or 'none'))
        if roles[role][0] != used:
            fail('{} consumes "{}" as a {}, and that role provides {}'
                 .format(where, role, used, roles[role][0]))


def check_final_entry(project):
    """Rule 108, in the vocabulary the design is written in, before it is generated.

    A composite reports its level finished by sending itself the event named by
    "final_event", and that event is queued. Entry operations of the nested "final"
    state therefore run while the machine is still inside the composite. The same
    rule is reported by check_contract.py after the document is written; naming it
    here saves writing the document twice.
    """
    number = rule_number(FINAL_ENTRY_RULE, WARNING_BAND)
    if number is None:
        return
    escape = 'areg-check: ignore ' + number

    def walk(states, composite, machine):
        for state in states or []:
            if not isinstance(state, dict):
                continue
            nested = state.get('states')
            if (composite is not None and composite.get('final_event')
                    and str(state.get('kind', '')).lower() == 'final'
                    and state.get('entry')
                    and escape not in (state.get('description') or '')):
                fail('machine "{}": state "{}" is the final state of "{}" and carries '
                     '"entry". Those run while the machine is still inside "{}": the '
                     '"{}" event has not been dispatched yet. Move them to the '
                     'transition of "{}" that fires on "{}". If they are meant to run '
                     'before the level is left, put "{}" in the description of "{}". '
                     '(rule {})'
                     .format(machine, state.get('name', '?'), composite.get('name', '?'),
                             composite.get('name', '?'), composite['final_event'],
                             composite.get('name', '?'), composite['final_event'],
                             escape, state.get('name', '?'), number))
            walk(nested, state, machine)

    for machine in project.get('machines') or []:
        if isinstance(machine, dict):
            walk(machine.get('states'), None, machine.get('name', '?'))


def paired(project):
    """The (interface, machine) pairs of this project.

    A machine is folded into the provider of one service, so the two are one program
    and carry one type per attribute name. An interface names its machine with
    "machine"; a project holding one of each is that pair without saying so. Two
    services that name no machine share nothing and may both carry "Status".
    """
    machines = dict((entry.get('name'), entry) for entry in project['machines']
                    if isinstance(entry, dict))
    pairs, named = [], False
    for interface in project['interfaces']:
        wanted = interface.get('machine')
        if wanted is None:
            continue
        named = True
        if wanted not in machines:
            fail('the service "{}" names the machine "{}", which this project does not '
                 'declare. Its machines: {}'
                 .format(interface.get('name', '?'), wanted,
                         ', '.join(sorted(n for n in machines if n)) or 'none'))
        pairs.append((interface, machines[wanted]))
    if not named and len(project['interfaces']) == 1 and len(project['machines']) == 1:
        pairs.append((project['interfaces'][0], project['machines'][0]))
    return pairs


def top_machines(project):
    """The machines no other machine hosts: each runs in a provider."""
    hosted = set(inner.get('name') if isinstance(inner, dict) else inner
                 for entry in listed(project, 'machines')
                 for inner in entry.get('submachines') or [])
    return [entry for entry in listed(project, 'machines') if entry.get('name') not in hosted]


def provided_services(project):
    """The services a program provides, or every service of a design with no programs."""
    names = set(service for _, _, kind, service in program_components(project)
                if kind == 'provides')
    return [entry for entry in listed(project, 'interfaces')
            if not names or entry.get('name') in names]


def cross_check(project):
    """What only a service and the machine behind it can see: one name, one meaning."""
    pairs = paired(project)
    services = provided_services(project)
    if project.get('programs') and len(services) > 1:
        bound = set(machine.get('name') for _, machine in pairs)
        for machine in top_machines(project):
            if machine.get('name') not in bound:
                fail('the machine "{0}" runs in no provider: this design provides the '
                     'interfaces {1}, and none names it. Decide which service controls '
                     'what the machine describes and add "machine": "{0}" to the interface '
                     'it implements; that provider owns and drives the machine, and its '
                     'actions become worksheet sections'
                     .format(machine.get('name', '?'),
                             ', '.join(str(entry.get('name')) for entry in services)))
    for interface, machine in pairs:
        types = {}
        for entry in (interface, machine):
            for attribute in named_list(entry, 'attributes', entry.get('name', '?')):
                name = attribute.get('name')
                declared = attribute.get('type')
                if name in types and types[name][0] != declared:
                    fail('attribute "{}" is a {} in "{}" and a {} in "{}". A service and '
                         'the machine behind it carry one type per name.'
                         .format(name, types[name][0], types[name][1], declared,
                                 entry['name']))
                types[name] = (declared, entry['name'])


# The driver declares these two steps itself, around the ones a spec lists.
STEP_RESERVED = ('start', 'done')
IDENTIFIER = re.compile(r'^[A-Za-z_]\w*$')
# The characters a thread name may hold.
THREAD_NAME = re.compile(r'^[A-Za-z_][\w-]*$')


# One tick of a stepped consumer, in seconds. The driver's stall watchdog counts
# these, so a tick count and a second are the same number here.
DRIVER_TICK_SECONDS = 1

# A lost peer ends a program only when the design gives a number of seconds.
DRIVER_DEFAULTS = {'connect_seconds': 0, 'reconnect_seconds': 0}

# The least default stall watchdog, in ticks.
STALL_FLOOR_TICKS = 20

# Ticks a default stall watchdog outlasts the longest timed step by.
STALL_MARGIN_TICKS = 2


def whole(value):
    """True for a whole number that is not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def driver_of(spec):
    """The driver settings of one interface, every key present.

    A stall watchdog the spec does not name is at least the floor and the reconnect
    deadline, and outlasts every timed step.
    """
    settings = dict(DRIVER_DEFAULTS)
    given = spec.get('driver') if isinstance(spec, dict) else None
    if isinstance(given, dict):
        settings.update((key, value) for key, value in given.items() if key != NOTE)
    if not (isinstance(given, dict) and 'stall_ticks' in given):
        reconnect = settings['reconnect_seconds']
        floor = [STALL_FLOOR_TICKS]
        if whole(reconnect) and reconnect > 0:
            floor.append(reconnect)
        steps = spec.get('steps') if isinstance(spec, dict) else None
        for step in steps if isinstance(steps, list) else []:
            wait = step.get('wait') if isinstance(step, dict) else None
            if whole(wait) and wait > 0:
                floor.append(-(-wait // (1000 * DRIVER_TICK_SECONDS)) + STALL_MARGIN_TICKS)
        settings['stall_ticks'] = max(floor)
    return settings


def check_drivers(project):
    """A consumer's deadlines and its watchdog are whole numbers."""
    for spec in project['interfaces']:
        given = spec.get('driver') if isinstance(spec, dict) else None
        if given is None:
            continue
        where = 'the driver of "{}"'.format(spec.get('name', '?'))
        if not isinstance(given, dict):
            fail('{} is an object of {}'.format(where, ', '.join(sorted(driver_of({})))))
        settings = driver_of(spec)
        for key in sorted(settings):
            value = settings[key]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                fail('{} gives "{}" as {!r}. It is a whole number of {}, and 0 turns it '
                     'off'.format(where, key, value,
                                  'ticks' if key == 'stall_ticks' else 'seconds'))


def consumers_of(spec):
    """How long the provider of one interface waits for its consumers, every key present."""
    settings = {'connect_seconds': 0, 'reconnect_seconds': 0}
    given = spec.get('consumers') if isinstance(spec, dict) else None
    if isinstance(given, dict):
        settings.update((key, value) for key, value in given.items() if key != NOTE)
    return settings


def check_consumers(project):
    """A provider's waits for its consumers are whole numbers of seconds."""
    for spec in project['interfaces']:
        given = spec.get('consumers') if isinstance(spec, dict) else None
        if given is None:
            continue
        where = 'the consumers block of "{}"'.format(spec.get('name', '?'))
        if not isinstance(given, dict):
            fail('{} is an object of connect_seconds and reconnect_seconds'.format(where))
        for key, value in sorted(consumers_of(spec).items()):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                fail('{} gives "{}" as {!r}. It is a whole number of seconds, and 0 turns it '
                     'off'.format(where, key, value))


def check_service_timers(project):
    """The timers of every provider, consumer, watcher and worker, each on its owner's entry."""
    for spec in project['interfaces']:
        if not isinstance(spec, dict):
            continue
        of = '"{}"'.format(spec.get('name', '?'))
        check_timer_list(spec.get('timers'), of)
        for entry in listed(spec, 'timers'):
            owner = entry.get('owner', 'provider')
            if owner not in ('provider', 'consumer'):
                fail('timer "{}" of {} gives owner {!r}: "provider", the default, or '
                     '"consumer". A worker\'s timer goes in "timers" of its "workers" entry'
                     .format(entry.get('name'), of, owner))
            if owner == 'consumer':
                check_consumer_timer(entry['name'], of)
            if owner == 'consumer' and project.get('programs'):
                fail('timer "{}" of {} gives owner "consumer", and "programs" names the '
                     'consumers: put it in "timers" of the component that drives or watches'
                     .format(entry.get('name'), of))
        for worker in listed(spec, 'workers'):
            check_timer_list(worker.get('timers'), 'worker "{}"'.format(worker.get('name')))
            if worker.get('period_ms') and any(
                    entry.get('name', '').lower() == 'tick' for entry in listed(worker, 'timers')):
                fail('worker "{}" has a period_ms and a timer "Tick", which are both mTick: '
                     'rename the timer'.format(worker.get('name')))


# The timers every generated consumer has already, as m<Name>.
CONSUMER_TIMERS = ('deadline', 'pace', 'hold', 'late')


def check_consumer_timer(name, where):
    """A consumer's own timer is not named like one its generated class has."""
    if str(name).lower() in CONSUMER_TIMERS:
        fail('timer "{}" of {} has the name of a timer the generated consumer has: Deadline, '
             'Pace, Hold and Late are taken'.format(name, where))


def check_timer_list(timers, of):
    """The "timers" of one owner: unique names, a timeout in ms, a count, a start flag."""
    if not timers:
        return
    where = 'the timers of {}'.format(of)
    if not isinstance(timers, list):
        fail('{} are a list of timer objects'.format(where))
    seen = set()
    for entry in timers:
        name = entry.get('name') if isinstance(entry, dict) else None
        if not isinstance(name, str) or not IDENTIFIER.match(name):
            fail('{}: a timer is {{"name": "<identifier>", "timeout": <ms>}}; got {!r}'
                 .format(where, entry))
        if name in seen:
            fail('{} declare "{}" twice'.format(where, name))
        seen.add(name)
        here = 'timer "{}" of {}'.format(name, of)
        timeout, repeat = entry.get('timeout'), entry.get('repeat', 1)
        if not whole(timeout) or timeout <= 0:
            fail('{} gives timeout {!r}: a whole number of milliseconds above 0'
                 .format(here, timeout))
        if not whole(repeat) or repeat < 0:
            fail('{} gives repeat {!r}: how many times it fires, 0 until stopped'
                 .format(here, repeat))
        if not isinstance(entry.get('start', False), bool):
            fail('{} gives start {!r}: true starts it with the component'
                 .format(here, entry.get('start')))
        instances = entry.get('instances', 1)
        if not whole(instances) or not 1 <= instances <= 64:
            fail('{} gives instances {!r}: how many run at once, 1 to 64'
                 .format(here, instances))
        if instances > 1 and (repeat != 1 or entry.get('start')):
            fail('{} runs {} instances: each fires once, so it takes "repeat": 1 '
                 'and no "start"'.format(here, instances))


WORKER_TARGETS = ('provider', 'worker')
SNAKE_NAME = re.compile(r'^[a-z][a-z0-9_]*$')


def worker_class_name(name):
    """The class a worker name gives, or the Action value an event name gives: PascalCase."""
    return ''.join(part[:1].upper() + part[1:] for part in name.split('_') if part)


def check_workers(project):
    """A provider's worker threads: names that become classes, a period or an event to
    run on, events that say which way they go, and types the documents declare."""
    shared = project.get('datatypes') if isinstance(project.get('datatypes'), dict) else None
    space = shared.get('name') if shared else None
    shared_names = set(entry_names(shared, 'declare')) if shared else set()
    taken = set(entry_names(project, 'interfaces')) | set(entry_names(project, 'machines'))
    taken |= set(name + suffix for name in entry_names(project, 'interfaces')
                 for suffix in ('Provider', 'Consumer'))
    taken |= shared_names | ({space} if space else set())
    for spec in listed(project, 'interfaces'):
        taken |= set(entry_names(spec, 'types'))
    seen = set()
    for spec in listed(project, 'interfaces'):
        workers = spec.get('workers')
        if not workers:
            continue
        owner = spec.get('name', '?')
        if not isinstance(workers, list):
            fail('the workers of "{}" are a list of worker objects'.format(owner))
        _, vocab = vocabulary_for(spec, space, shared_names, owner)
        events = set()
        for worker in workers:
            name = worker.get('name') if isinstance(worker, dict) else None
            if not isinstance(name, str) or not IDENTIFIER.match(name):
                fail('the workers of "{}": a worker is {{"name": "<ClassName>", "period_ms": '
                     '<ms>, "events": [...]}}; got {!r}'.format(owner, worker))
            here = 'worker "{}" of "{}"'.format(name, owner)
            cls = worker_class_name(name)
            if cls in seen:
                fail('two workers of the design are the class "{}". The name is the worker\'s '
                     'class, in PascalCase, so it is unique in the design'.format(cls))
            generated = [cls] + [cls + kind + suffix for kind in ('Command', 'Report')
                                 for suffix in ('', 'Event', 'EventConsumer')]
            if set(generated) & taken:
                fail('{} is named like a service, a machine, a type or a generated class. '
                     'The name is the worker\'s class {}, and {}Command and {}Report are its '
                     'events: choose another, such as "{}Worker"'.format(here, cls, cls, cls, cls))
            seen.add(cls)
            if worker.get('start') not in (None, True, False):
                fail('{} gives start {!r}: true or left out, its thread runs as long as the '
                     'provider; false, a body starts it with start_<name>() and ends or '
                     'replaces it with stop_<name>()'.format(here, worker.get('start')))
            helper = re.sub(r'(?<=[a-z0-9])([A-Z])', r'_\1', name).lower()
            clash = [timer.get('name') for timer in listed(spec, 'timers')
                     if worker.get('start') is False and timer.get('name') == helper]
            if clash:
                fail('{} and timer "{}" would both have start_{}() and stop_{}(). Rename '
                     'one of them'.format(here, clash[0], helper, helper))
            period = worker.get('period_ms')
            if period is not None and (not whole(period) or period <= 0):
                fail('{} gives period_ms {!r}: a whole number of milliseconds above 0, or '
                     'leave it out for a worker that only reacts to its events'
                     .format(here, period))
            inbound = False
            actions = set()
            for event in listed(worker, 'events'):
                ename = event.get('name')
                there = 'event "{}" of {}'.format(ename, here)
                if not isinstance(ename, str) or not SNAKE_NAME.match(ename):
                    fail('{}: an event name is snake_case, such as "readings" or '
                         '"set_rate"; it becomes send_<name>() and on_<name>()'.format(there))
                if ename in events:
                    fail('{}: two events of the workers of "{}" are named "{}". The provider '
                         'carries one send_{}() or on_{}(), so the name is unique among its '
                         'workers'.format(there, owner, ename, ename, ename))
                events.add(ename)
                action = worker_class_name(ename)
                if action in actions:
                    fail('{}: two events of {} are both the Action value {}. Rename one of '
                         'them'.format(there, here, action))
                actions.add(action)
                target = event.get('to')
                if target not in WORKER_TARGETS:
                    fail('{} goes "to" {!r}. It is "provider": the worker sends it and the '
                         'provider\'s on_{} runs on the provider\'s thread; or "worker": the '
                         'provider sends it and the worker\'s on_{} runs on the worker'
                         .format(there, target, ename, ename))
                inbound = inbound or target == 'worker'
                for param in listed(event, 'params'):
                    if not isinstance(param.get('name'), str) or \
                            not IDENTIFIER.match(param.get('name')):
                        fail('{}: a parameter is {{"name": "<identifier>", "type": "<type>"}}; '
                             'got {!r}'.format(there, param))
                    vocab.check(param.get('type'), 'parameter "{}" of {}'
                                .format(param['name'], there))
            if period is None and not inbound:
                fail('{} has no period_ms and no event "to": "worker", so nothing ever runs '
                     'on it. Give it period_ms for work every N ms, or an event the provider '
                     'sends it'.format(here))


def awaitable(spec):
    """What a step of this service may await, as design.json spells it, by kind."""
    said = []
    for key, kind in (('responses', 'response'), ('broadcasts', 'broadcast'),
                      ('attributes', 'attribute')):
        names = [entry.get('name') for entry in listed(spec, key)]
        if names:
            said.append('{} {}'.format(kind, ', '.join(names)))
    answered = [entry.get('name') for entry in listed(spec, 'requests')
                if 'answer' in entry or entry.get('response')]
    if answered:
        said.append('the answer of request {}'.format(', '.join(answered)))
    return '; '.join(said) or 'nothing: the service declares none'


def step_roles(project, spec):
    """The provider roles the driver of this service uses, each with its service, and
    the roles it drives."""
    used, driven = {}, set()
    for _, component, kind, service in program_components(project):
        if kind != 'drives' or service != spec.get('name'):
            continue
        driven.add(component.get('role') or consumed_role(project, service))
        for name, roles in component_uses(component, project):
            used.update((role, name) for role in roles)
    return used, driven


def step_service(project, spec, step, used, driven, here):
    """The service a step sends to and awaits: the driven one, or the one its "role" uses."""
    role = step.get('role')
    if role is None or role in driven:
        return spec, 'the service'
    if not isinstance(role, str) or role not in used:
        fail('{} names role {}, which the component driving "{}" does not use. {}. "role" '
             'is a provider role in that component\'s "uses": the step sends to and '
             'awaits that service instead; leave it out for "{}" itself'
             .format(here, json.dumps(role), spec.get('name'),
                     'It uses: ' + ', '.join(sorted(used)) if used
                     else 'It uses no other service',
                     spec.get('name')))
    found = next((entry for entry in project['interfaces']
                  if isinstance(entry, dict) and entry.get('name') == used[role]), None)
    if found is None:
        fail('{} names role "{}" of "{}", which the design does not declare'
             .format(here, role, used[role]))
    return found, '{}, the service of role "{}"'.format(found.get('name'), role)


def check_sequences(project):
    """A consumer's steps name only what their service declares, in a shape one driver runs.

    Every step is checked against the document as it stands, so a fault in one says
    nothing about the next. They are gathered and reported together: one refusal per
    call makes the caller fix a step, generate again, and be told about the next one
    that was already there.
    """
    enums = enum_values(project)
    problems = []
    for spec in project['interfaces']:
        steps = spec.get('steps') if isinstance(spec, dict) else None
        if not steps:
            continue
        where = 'the steps of "{}"'.format(spec.get('name', '?'))
        if not isinstance(steps, list):
            fail('{} are a list of step objects'.format(where))
        used, driven = step_roles(project, spec)
        seen = set()
        owed = {}
        sent = {}
        for index, step in enumerate(steps):
            with gathering(problems), contextlib.suppress(Refused):
                if not isinstance(step, dict):
                    fail('{} list {!r}, which is not a step object'.format(where, step))
                name = step.get('name')
                here = 'step "{}" of {}'.format(name, where)
                svc, of = step_service(project, spec, step, used, driven, here)
                requests = dict((entry.get('name'), entry)
                                for entry in listed(svc, 'requests'))
                awaited = set(entry.get('name')
                              for key in ('responses', 'broadcasts', 'attributes')
                              for entry in listed(svc, key))
                awaited |= set(name for name, entry in requests.items()
                               if 'answer' in entry or entry.get('response'))
                party = (svc.get('name'), step_party(step, driven))
                owe_answers(step, requests, owed.setdefault(party, {}), where,
                            steps[index + 1:], driven)
                count_sent(step, requests, sent.setdefault(party, {}), where,
                           steps[index + 1:], driven)
                if not isinstance(name, str) or not IDENTIFIER.match(name):
                    fail('{} has no name a C++ identifier can carry'.format(here))
                key = name.replace('_', '').lower()
                if key in STEP_RESERVED:
                    key += 'step'
                if key in seen:
                    fail('{} is named twice: a step name is unique, underscores and case '
                         'aside'.format(here))
                seen.add(key)
                send, target, wait = step.get('send'), step.get('await'), step.get('wait') or 0
                args = step.get('args') or {}
                if send is not None and send not in requests:
                    fail('{} sends "{}", which is not a request of {}. Its '
                         'requests: {}'.format(here, send, of, ', '.join(sorted(requests))
                                               or 'none'))
                if not isinstance(args, dict):
                    fail('{}: args is an object, {{"<parameter>": <C++ value>}}'.format(here))
                params = [entry.get('name') for entry in listed(requests.get(send), 'params')]
                for given in args:
                    if given not in params:
                        fail('{} gives "{}", which request "{}" does not take. It takes: {}'
                             .format(here, given, send, ', '.join(params) or 'nothing'))
                for param in params:
                    if param not in args:
                        fail('{} gives no value for parameter "{}" of request "{}"'
                             .format(here, param, send))
                for entry in listed(requests.get(send), 'params'):
                    if args.get(entry.get('name')) == '' and entry.get('type') not in TEXT_TYPES:
                        fail('{} gives "" for parameter "{}" of request "{}", a "{}": only a '
                             'String takes an empty value'
                             .format(here, entry.get('name'), send, entry.get('type')))
                # A value outside the set its parameter declares reaches a provider with
                # no case for it, which usually does nothing, and the step then awaits an
                # update nothing sends. The run reads as a stall with no cause.
                for entry in listed(requests.get(send), 'params'):
                    allowed = entry.get('values')
                    given = args.get(entry.get('name'))
                    if isinstance(allowed, list) and allowed and given not in allowed:
                        fail('{} sends {}({}={}), and "{}" takes only {}. '
                             '"values" lists every legal value of a set: a range '
                             '(1 to 100) is no set, so leave "values" out and the '
                             'provider refuses what is out of range, which a step may '
                             'then send to see it refused. Never add an illegal value '
                             'to "values"'
                             .format(here, send, entry.get('name'), json.dumps(given),
                                     entry.get('name'),
                                     ', '.join(json.dumps(one) for one in allowed)))
                    # The generator qualifies a field of an enumeration with its type, and
                    # a name that type has no field of becomes a C++ error naming the
                    # generated call site rather than the step that wrote it.
                    fields = enums.get(str(entry.get('type', '')).rsplit('::', 1)[-1])
                    if fields and isinstance(given, str) \
                            and not given.startswith(('expr:', 'raw:')) \
                            and given.rsplit('::', 1)[-1] not in fields:
                        fail('{} sends {}({}={}), and "{}" has no such field. It has: {}; '
                             'a C++ expression is "raw:<c++>"'
                             .format(here, send, entry.get('name'), json.dumps(given),
                                     entry.get('type'), ', '.join(fields)))
                    # A qualifier is the C++ spelling of the type, or a trailing part of it.
                    if fields and isinstance(given, str) and '::' in given \
                            and not given.startswith(('expr:', 'raw:')):
                        declared = str(entry.get('type'))
                        spelt = declared if '::' in declared \
                            else '{}::{}'.format(svc.get('name'), declared)
                        qualifier, field = given.rsplit('::', 1)
                        if qualifier != spelt and not spelt.endswith('::' + qualifier):
                            fail('{} gives "{}" for a "{}", and "{}" is not that type. C++ '
                                 'spells this field "{}::{}"'
                                 .format(here, given, declared, qualifier, spelt, field))
                if isinstance(wait, bool) or not isinstance(wait, int) or wait < 0:
                    fail('{}: wait is a number of milliseconds'.format(here))
                if target is not None and wait:
                    fail('{} awaits "{}" and also waits {} ms. A step does one of the two: '
                         'split it into two steps'.format(here, target, wait))
                if step.get('until') and target is None and send is None:
                    fail('{} has "until" and awaits nothing: "until" holds a step until '
                         'what it awaits arrives with those values'.format(here))
                stall = driver_of(spec)['stall_ticks']
                if whole(stall) and stall and wait >= stall * DRIVER_TICK_SECONDS * 1000:
                    fail('{} waits {} ms, and the stall watchdog of the driver ends the run after '
                         '{} second(s) with no step begun. Make the driver\'s stall_ticks longer '
                         'than the wait, or leave stall_ticks out and the generator makes it '
                         'longer'.format(here, wait, stall))
                if target is not None and target not in awaited:
                    fail('{} awaits "{}", which is no response, broadcast or attribute of '
                         '{}. It awaits one of: {}'
                         .format(here, target, of, awaitable(svc)))
                if send is None and target is None and not wait:
                    fail('{} sends nothing, awaits nothing and waits for no time'.format(here))
    if problems:
        refuse(problems)


def answer_of(requests, name):
    """The answer a step's "send" or "await" names, when it names a request with one."""
    entry = requests.get(name)
    if not isinstance(entry, dict):
        return name
    return entry.get('response') or (name if 'answer' in entry else None)


def owe_answers(step, requests, owed, where, later=(), driven=()):
    """Counts the answers still to come from steps that send and wait a time, and refuses
    a step that awaits its own answer while one of them may arrive first. Awaiting any
    other message settles them: the provider answered before it sent that. A step that
    only awaits one of them, with no "until", collects every one the steps only awaiting
    it right after it leave."""
    send, target, wait = step.get('send'), step.get('await'), step.get('wait') or 0
    mine = answer_of(requests, send) if send in requests else None
    awaits = mine if target is None and send is not None and not wait \
        else answer_of(requests, target) if target is not None else None
    if mine is not None and awaits == mine:
        earlier = owed.get(mine)
        if earlier:
            many = len(earlier) > 1
            fail('step "{}" of {} sends "{}" and awaits its answer while the {} to {} {}, '
                 'sent before it, may still come: this step would take {}. Let {} await '
                 'its answer, or collect {} first in steps that only await "{}"'
                 .format(step.get('name'), where, send, 'answers' if many else 'answer',
                         'steps' if many else 'step',
                         ', '.join('"{}"'.format(n) for n in earlier),
                         'one of them' if many else 'that one',
                         'each of them' if many else 'that step',
                         'them' if many else 'it', send))
        return
    if awaits is not None and owed.get(awaits):
        take = 1
        if send is None and not step.get('until'):
            rest = 0
            for each in later:
                if not isinstance(each, dict) or each.get('send') is not None \
                        or each.get('wait') or answer_of(requests, each.get('await')) != awaits \
                        or step_party(each, driven) != step_party(step, driven):
                    break
                rest += 1
            take = max(1, len(owed[awaits]) - rest)
        del owed[awaits][:take]
    elif awaits is not None:
        owed.clear()
    if mine is not None and wait and target is None:
        owed.setdefault(mine, []).append(step.get('name'))


def role_key(step):
    """The role a step sends to and awaits, spelt as its client is named."""
    role = step.get('role')
    return role.replace(' ', '_') if isinstance(role, str) else ''


def step_party(step, driven=()):
    """The provider a step sends to and awaits: '' for the driven one, else its used role."""
    role = step.get('role') if isinstance(step, dict) else None
    return '' if role is None or role in driven else role_key(step)


def count_sent(step, requests, sent, where, later=(), driven=()):
    """Counts the answers of one role's requests that no step has taken yet, and refuses
    a step that only awaits an answer when none is still to come."""
    answers = set(answer_of(requests, name) for name in requests) - {None}
    send, target, wait = step.get('send'), step.get('await'), step.get('wait') or 0
    mine = answer_of(requests, send) if send in requests else None
    if mine is not None:
        own = not wait and (target is None or answer_of(requests, target) == mine)
        entry = sent.setdefault(mine, {'open': 0})
        entry.update(last=step.get('name'), took=own)
        if not own:
            entry['open'] += 1
        return
    awaits = answer_of(requests, target) if target is not None else None
    if send is not None or awaits not in answers:
        return
    entry = sent.get(awaits, {'open': 0})
    if entry['open'] == 0:
        last = entry.get('last')
        if last is None:
            why, cure = 'no step before it sends the request', \
                'Send the request in a step before it'
        elif entry['took']:
            why = 'step "{}" sends it and awaits its own answer, as a step with a ' \
                  'request and no "wait" does'.format(last)
            cure = 'Check the answer in step "{0}" and delete this one, or give "{0}" ' \
                   '"wait": 1 so that it only sends and this step collects the answer' \
                   .format(last)
        else:
            why, cure = 'the answer to step "{}" is taken by a step before this one' \
                .format(last), 'Delete this step, or send the request again before it'
        fail('step "{}" of {} only awaits "{}", and no request sent before it is still '
             'owed that answer: {}. A request is answered once, so no answer reaches this '
             'step and the stall watchdog fails the run. {}'
             .format(step.get('name'), where, target, why, cure))
    take = 1
    if not step.get('until'):
        rest = 0
        for each in later:
            if not isinstance(each, dict) or each.get('send') is not None \
                    or each.get('wait') or answer_of(requests, each.get('await')) != awaits \
                    or step_party(each, driven) != step_party(step, driven):
                break
            rest += 1
        take = max(1, entry['open'] - rest)
    entry['open'] = max(0, entry['open'] - take)


def attribute_reads(node, found, written=None):
    """Every name a rule of the machine reads, collected from one node.

    A guard operand, an argument of an action call or an event send, and the value
    side of a "set" are reads. The key side of a "set" is a write, and a write alone
    is not a use. A raw: or expr: value reads every name in it, an attribute spelled
    X or mAttrX, except the attribute its own "set" assigns.
    """
    if isinstance(node, str):
        if node.startswith(('raw:', 'expr:')):
            for name in re.findall(r'[A-Za-z_]\w*', node.split(':', 1)[1]):
                name = name[len('mAttr'):] if name.startswith('mAttr') else name
                if name and name != written:
                    found.add(name)
        else:
            found.add(node[5:] if node.startswith('attr:') else node)
    elif isinstance(node, list):
        for item in node:
            attribute_reads(item, found, written)
    elif isinstance(node, dict):
        for key, value in node.items():
            if key == 'set' and isinstance(value, dict):
                for attribute, assigned in value.items():
                    attribute_reads(assigned, found, attribute)
            elif key in ('description', 'name', 'on', 'to', 'send', 'call'):
                continue
            else:
                attribute_reads(value, found)


def shared_request_actions(project, spec):
    """Actions run with the same arguments on two or more triggers that each forward a
    request with an answer.

    An action has no parameter naming the stimulus that ran it, so its body cannot
    tell which of those requests it is answering. A trigger forwards a request when
    one name holds the other.
    """
    answered = [request.get('name') for entry in project.get('interfaces') or []
                for request in entry.get('requests') or []
                if request.get('name') and request.get('answer')]
    if not answered:
        return []

    def forwards(trigger):
        return any(name == trigger or name in trigger or trigger in name
                   for name in answered)

    runs = {}
    moves = []

    def walk(states):
        for state in states or []:
            for move in state.get('transitions') or []:
                on = move.get('on')
                called = set()
                for step in move.get('do') or []:
                    name = step if isinstance(step, str) else \
                        step.get('call') if isinstance(step, dict) else None
                    if isinstance(name, str) and on and forwards(on):
                        called.add(name)
                        args = json.dumps(step.get('args'), sort_keys=True) \
                            if isinstance(step, dict) else 'null'
                        triggers = runs.setdefault(name, {}).setdefault(args, [])
                        if on not in triggers:
                            triggers.append(on)
                if called:
                    moves.append((on, called))
            walk(state.get('states'))

    walk(spec.get('states'))
    actions = set(entry.get('name') for entry in spec.get('actions') or []
                  if isinstance(entry, dict))
    alike = {}
    for name, calls in runs.items():
        lists = [triggers for triggers in calls.values() if len(triggers) > 1]
        if name in actions and lists:
            alike[name] = [on for triggers in lists for on in triggers]
    # A transition that also runs an action of its own trigger alone answers through it.
    own = actions - set(alike)
    return [(name, triggers) for name, triggers in alike.items()
            if any(on in triggers and name in called and not (called & own - {name})
                   for on, called in moves)]


def hosted_accumulators(project, spec):
    """Attributes of a hosted machine that every assignment derives from their own value."""
    name = spec.get('name')
    hosted = any(state.get('submachine') == name
                 for other in project.get('machines') or [] if other is not spec
                 for state in all_states(other.get('states')))
    if not name or not hosted:
        return []
    assigned = {}

    def collect(node):
        if isinstance(node, list):
            for item in node:
                collect(item)
        elif isinstance(node, dict):
            pairs = node['set'].items() if isinstance(node.get('set'), dict) else \
                [(node['set'], node.get('to'))] if isinstance(node.get('set'), str) else []
            for attribute, value in pairs:
                assigned.setdefault(attribute, []).append(spell(value))
            for key, value in node.items():
                if key != 'set':
                    collect(value)

    collect(spec.get('states'))
    found = []
    for attribute, values in assigned.items():
        own = re.compile(r'\b(mAttr)?{}\b'.format(re.escape(attribute)))
        if all(value == 'attr:' + attribute
               or (value.startswith(('raw:', 'expr:')) and own.search(value))
               for value in values):
            found.append(attribute)
    return found


def start_value(spec, attribute):
    """How a "set" spells the value attribute starts with."""
    declared = next((a for a in spec.get('attributes') or []
                     if a.get('name') == attribute), {})
    value = declared.get('value')
    if value is None or value == '':
        return '"lit:0"' if declared.get('type') != 'String' else 'its start value'
    if isinstance(value, bool):
        value = 'true' if value else 'false'
    value = str(value)
    spelled = '::' in value or value.startswith(('lit:', 'raw:', 'expr:'))
    return '"{}{}"'.format('' if spelled else 'lit:', value)


def all_states(states):
    """Every state of a list, nested states included."""
    for state in states or []:
        yield state
        yield from all_states(state.get('states'))


def unread_attributes(spec):
    """Machine attributes nothing in the machine reads.

    An attribute no guard, condition call, action argument or event argument reads
    holds no part in sequencing. It is business data the component computes, and it
    belongs to the component: keeping it in the machine costs a declaration, a
    setter on every transition, and the design thought behind both.
    """
    declared = [entry.get('name') for entry in spec.get('attributes') or []
                if entry.get('name')]
    if not declared:
        return []
    found = set()
    attribute_reads(spec.get('states') or [], found)
    return [name for name in declared if name not in found]


def state_key(name):
    """One state or enum-value name reduced to what a comparison can use."""
    return ''.join(ch for ch in name if ch.isalnum()).upper()


def published_states(states, ancestors=()):
    """Every state a consumer could be told about, with the keys its name may match.

    A final state and a history pseudostate are not phases a peer observes, and a
    composite state is entered only by entering one of its children, so neither is
    reported. A child usually spells its parent's name into its own, so the parent's
    key is offered as a prefix to strip.
    """
    found = []
    for state in states or []:
        name = state.get('name')
        if not name or (state.get('kind') or 'normal') != 'normal':
            continue
        children = state.get('states')
        if children or state.get('submachine'):
            found.extend(published_states(children, ancestors + (name,)))
            continue
        keys = {state_key(name)}
        for parent in ancestors:
            head = state_key(parent)
            if head and keys and state_key(name).startswith(head):
                keys.add(state_key(name)[len(head):])
        found.append((name, set(key for key in keys if key)))
    return found


def enum_values(project):
    """Every enum this project declares, by the name an attribute may spell it with."""
    found = {}
    sources = [project.get('datatypes') or {}]
    sources.extend(project.get('interfaces') or [])
    for owner in sources:
        for entry in named_list(owner, 'declare') + named_list(owner, 'types'):
            if entry.get('kind') != 'enum':
                continue
            names = [value.get('name') for value in named_list(entry, 'values')
                     if value.get('name')]
            found[entry['name']] = names
    return found


SPELT_OUT = 4


def says(keys, offered):
    """True when one of these names is a name the peer is offered.

    Spelt-out names are compared loosely in both directions, so a state HEATING is
    said by a value HeatingWater and a state PAUSED by an attribute IsPaused. A short
    name is compared whole, or it would match by accident inside a longer one.
    """
    for key in keys:
        for name in offered:
            if key == name:
                return True
            if len(key) >= SPELT_OUT and key in name:
                return True
            if len(name) >= SPELT_OUT and name in key:
                return True
    return False


def otherwise_visible(interface):
    """Names the peer sees besides one attribute's values: the other members.

    A design may publish a phase as its own flag or announce it as a broadcast rather
    than as a value of the state attribute. That peer can see the phase, so nothing
    is missing from it.
    """
    offered = set()
    for key in ('attributes', 'broadcasts', 'responses'):
        for entry in named_list(interface, key):
            offered.add(state_key(entry['name']))
    return offered


def state_mirrors(project, spec):
    """Attributes that publish this machine's states, and the states they cannot say.

    An attribute whose enum takes several of a machine's state names is how a peer
    watches that machine. A state missing from it, and named nowhere else on the
    interface, is a phase the peer cannot see -- and nothing else reports that: the
    documents generate, the code compiles, and the consumer waits for an update that
    is never sent.
    """
    enums = enum_values(project)
    states = published_states(spec.get('states'))
    if len(states) < 2:
        return []
    found = []
    entries = state_entries(spec.get('states'))
    for interface in project.get('interfaces') or []:
        elsewhere = otherwise_visible(interface)
        for attribute in named_list(interface, 'attributes'):
            declared = (attribute.get('type') or '').split('::')[-1]
            if declared not in enums:
                continue
            offered = set(state_key(value) for value in enums[declared])
            matched = [name for name, keys in states if says(keys, offered)]
            given = re.compile(r'^(?:lit:)?(?:\w+::)*{}::\w+$'.format(re.escape(declared)))
            missing = [name for name, keys in states
                       if not says(keys, offered) and not says(keys, elsewhere)
                       and not any(given.match(value) for value in entries.get(name, ()))]
            # One state name in common is already evidence that the enum mirrors
            # this machine: a peer reads it to tell the phases apart. Below that
            # nothing tells a mirror from an unrelated enumeration.
            if len(matched) >= 1 and missing:
                found.append((interface.get('name', '?'), attribute['name'],
                              (attribute.get('notify') or 'OnChange'),
                              len(matched), missing))
    return found


def state_entries(states):
    """State name -> the text values its "entry" passes to actions, at any depth."""
    found = {}
    for state in states or []:
        if not isinstance(state, dict):
            continue
        values = found.setdefault(state.get('name'), [])
        for step in state.get('entry') or []:
            if isinstance(step, dict) and isinstance(step.get('args'), dict):
                values += [value.strip() for value in step['args'].values()
                           if isinstance(value, str)]
        found.update(state_entries(state.get('states')))
    return found


def trigger_coverage(spec, asked=()):
    """Which states answer each trigger, in declaration order. A trigger in `asked`
    carries a request owed an answer; a state taking it only behind guards is marked "?".

    A trigger has no effect in a state that declares no transition on it. Codegen
    accepts the machine, the generated call compiles, and nothing reports that it
    did nothing. A composite state answers for every state it contains.
    """
    names = [entry['name'] for entry in named_list(spec, 'triggers', spec.get('name', '?'))]
    if not names:
        return []
    answered = dict((name, []) for name in names)

    def walk(states, entry, enters, sure):
        """entry: the state this level starts in. enters: this level is entered at start.
        sure: the triggers an enclosing state takes with no guard."""
        for state in states or []:
            label = state.get('name')
            if not label:
                continue
            starts = enters and label == entry
            mark = label + ('*' if starts else '') \
                         + ('+' if state.get('states') else '')
            moves = [move for move in state.get('transitions') or [] if isinstance(move, dict)]
            taken = set(move.get('on') for move in moves if move.get('on') in answered)
            unguarded = set(move.get('on') for move in moves if not move.get('guard'))
            for on in names:
                if on in taken:
                    answered[on].append(mark + ('?' if on in asked and on not in unguarded | sure
                                                else ''))
            walk(state.get('states'), state.get('initial'), starts, sure | unguarded)

    walk(spec.get('states'), spec.get('initial'), True, set())
    return [(name, answered[name]) for name in names]


def unanswered_requests(project, spec):
    """The triggers of machine `spec` that carry a request with an answer of the
    service it runs: one name for both."""
    triggers = set(entry['name'] for entry in named_list(spec, 'triggers', spec.get('name', '?')))
    return [request.get('name') for interface, machine in paired(project) if machine is spec
            for request in interface.get('requests') or []
            if ('answer' in request or request.get('response'))
            and request.get('name') in triggers]


def states_without(spec, trigger):
    """The states in which `trigger` does nothing: neither they nor a state enclosing
    them has a transition on it. A composite none of whose states takes it is named
    once, with "+"; a final or history state is never named."""
    def walk(states):
        labels, whole = [], True
        for state in states or []:
            if not isinstance(state, dict) or not state.get('name') \
                    or state.get('kind') in ('final', 'history'):
                continue
            if any(isinstance(move, dict) and move.get('on') == trigger
                   for move in state.get('transitions') or []):
                whole = False
            elif state.get('states'):
                inner, all_inside = walk(state.get('states'))
                if all_inside:
                    labels.append(state['name'] + '+')
                else:
                    labels += inner
                    whole = False
            else:
                labels.append(state['name'])
        return labels, whole and bool(labels)

    return walk(spec.get('states'))[0]


def hosts_taking(project, spec, trigger):
    """{state: hosted machine} for each state of `spec` hosting a machine of the design
    that has a transition on `trigger`, or any hosted machine when `trigger` is None."""
    machines = dict((entry.get('name'), entry) for entry in project.get('machines') or []
                    if isinstance(entry, dict))
    found = {}
    for state in all_states(spec.get('states')):
        inner = machines.get(state.get('submachine')) if isinstance(state, dict) else None
        if inner is not None and inner is not spec and (trigger is None or any(
                isinstance(move, dict) and move.get('on') == trigger
                for hosted in all_states(inner.get('states'))
                for move in hosted.get('transitions') or [])):
            found[state['name']] = inner['name']
    return found


def moves_without_do(spec, trigger):
    """Each transition on `trigger` that runs no "do", as "STATE -> TARGET"."""
    found = []

    def walk(states):
        for state in states or []:
            if not isinstance(state, dict):
                continue
            for move in state.get('transitions') or []:
                if isinstance(move, dict) and move.get('on') == trigger \
                        and not move.get('do'):
                    found.append('{} -> {}'.format(state.get('name', '?'),
                                                   move.get('to') or 'itself'))
            walk(state.get('states'))

    walk(spec.get('states'))
    return found


def timer_repeats(spec):
    """Timer name -> how many times it fires, 0 until stopped.

    A timer with no "repeat" fires once, except one a state both stays and leaves on
    under a guard: it fires until stopped when only the "entry" of states that also
    stop it on "exit" starts it.
    """
    timers = [timer for timer in spec.get('timers') or [] if isinstance(timer, dict)]
    repeats = {timer.get('name'): timer.get('repeat', 1) for timer in timers}
    every, restarted = [], set()

    def steps(state, key):
        return [step for step in state.get(key) or [] if isinstance(step, str)]

    def walk(states):
        for state in states or []:
            every.append(state)
            for move in state.get('transitions') or []:
                restarted.update(step[len('start '):].strip()
                                 for step in move.get('do') or []
                                 if isinstance(step, str) and step.startswith('start '))
            walk(state.get('states'))

    walk(spec.get('states'))
    for timer in timers:
        name = timer.get('name')
        if 'repeat' in timer or name in restarted:
            continue
        owners = [state for state in every if 'start ' + name in steps(state, 'entry')]
        if not owners or any('stop ' + name not in steps(state, 'exit') for state in owners):
            continue
        for state in owners:
            moves = [move for move in state.get('transitions') or [] if move.get('on') == name]
            if any(move.get('to') for move in moves) \
                    and any(not move.get('to') for move in moves) \
                    and any(move.get('guard') for move in moves):
                repeats[name] = 0
    return repeats


def self_transitions(spec):
    """(state, trigger) of each transition to its own state, where that state's "entry"
    starts a timer that is not repeating and the transition's "do" does not start again."""
    repeats = timer_repeats(spec)
    found = []

    def walk(states):
        for state in states or []:
            label = state.get('name')
            started = [step[len('start '):].strip() for step in state.get('entry') or []
                       if isinstance(step, str) and step.startswith('start ')]
            for move in state.get('transitions') or []:
                if label and move.get('to') == label and any(
                        repeats.get(name, 0) != 0 and 'start ' + name not in (move.get('do') or [])
                        for name in started):
                    found.append((label, move.get('on', '?')))
            walk(state.get('states'))

    walk(spec.get('states'))
    return found


def lapsed_timers(spec):
    """(state, timer, repeat) of each state that stays on a timer its "entry" starts,
    where none of its transitions starts it again and it is not repeating."""
    repeats = timer_repeats(spec)
    found = []

    def walk(states):
        for state in states or []:
            for name in [step[len('start '):].strip() for step in state.get('entry') or []
                         if isinstance(step, str) and step.startswith('start ')]:
                stays = [move for move in state.get('transitions') or []
                         if move.get('on') == name and not move.get('to')]
                if stays and repeats.get(name, 0) != 0 and not any(
                        'start ' + name in (move.get('do') or [])
                        for move in state['transitions']):
                    found.append((state.get('name'), name, repeats[name]))
            walk(state.get('states'))

    walk(spec.get('states'))
    return found


def check_identities(documents):
    """No two documents of one run write the same file.

    The overwrite preflight sees files that were there before the run. Two documents
    of the run itself collide inside it: the first is written, the second replaces it,
    and both are reported as written. A filesystem that folds case collides on a name
    that differs only in case, so the comparison folds it too.
    """
    seen = {}
    for name, _text in documents:
        key = name.lower()
        if key in seen:
            both = '"{}"'.format(name) if seen[key] == name \
                else '"{}" and "{}", which are one file on Windows and macOS' \
                .format(seen[key], name)
            fail('two documents of this project are written as {}: the second would '
                 'replace the first. Give every service, machine and datatypes block a '
                 'name of its own.'.format(both))
        seen[key] = name


def settle_hosted_paths(project, prefix):
    """A hosted machine of this design takes the path of the document written for it.
    A path given for it that names no file is refused with the one it would take."""
    designed = set(spec.get('name') for spec in listed(project, 'machines'))
    for spec in listed(project, 'machines'):
        for entry in listed(spec, 'submachines'):
            if not isinstance(entry, dict) or entry.get('name') not in designed:
                continue
            path = '{}{}.fsml'.format(prefix, entry['name'])
            given = entry.get('path')
            if not given:
                entry['path'] = path
            elif os.path.normpath(given) != os.path.normpath(path) \
                    and not os.path.isfile(given):
                fail('machine "{}" hosts "{}", a machine of this design, from {}, which '
                     'is no file; this design writes it to {}. Give that path, or leave '
                     '"path" out'
                     .format(spec.get('name', '?'), entry['name'], given, path))


def build_all(project, prefix=''):
    """Every document of the project, as (file name, text)."""
    shared = project.get('datatypes')
    space = shared['name'] if shared else None
    names = set(t['name'] for t in named_list(shared, 'declare', 'datatypes')) if shared else set()

    settle_hosted_paths(project, prefix)
    documents = []
    if shared:
        documents.append(('{}.dtml'.format(shared['name']), build_dtml(shared)))
    for spec in project['interfaces']:
        documents.append(('{}.siml'.format(spec['name']), build_siml(spec, space, names, prefix)))
    hosted = set(entry.get('name') for spec in project['machines']
                 for entry in listed(spec, 'submachines'))
    for spec in project['machines']:
        documents.append(('{}.fsml'.format(spec['name']),
                          build_fsml(spec, space, names, prefix, spec['name'] in hosted)))
    return documents


EXAMPLE = {
    "datatypes": {
        "name": "GateTypes",
        "description": "Types the service and the machine behind it both carry.",
        "declare": [
            {"name": "Quality", "kind": "enum", "description": "How far a reading is trusted.",
             "values": [{"name": "Suspect", "value": 0}, {"name": "Good", "value": 1}]},
            {"name": "Reading", "kind": "struct",
             "fields": [{"name": "value", "type": "uint32", "description": "What it measured."},
                        {"name": "quality", "type": "Quality", "default": "Quality::Good"}]}
        ]
    },
    "interfaces": [{
        "name": "GateService",
        "category": "Public",
        "description": "Contract between the gate and the program that operates it.",
        "types": [{"name": "History", "kind": "container", "container": "Array",
                   "of": "GateTypes::Reading",
                   "description": "Readings, newest last. Only this document needs it."}],
        "attributes": [{"name": "Width", "type": "uint32", "notify": "OnChange",
                        "description": "How far the gate stands open, in millimetres."},
                       {"name": "Recent", "type": "History", "notify": "Always",
                        "description": "Every reading since the gate last closed."}],
        "constants": [{"name": "MaxWidth", "type": "uint32", "value": "2000"}],
        "requests": [
            {"name": "open", "description": "Open the gate to a width.",
             "params": [{"name": "width", "type": "uint32",
                         "description": "One of the widths the gate is built for.",
                         "values": [600, 1200, 2000]}],
             "answer": [{"name": "accepted", "type": "bool"},
                        {"name": "reason", "type": "String"}]},
            {"name": "widen", "description": "Open the gate further by one motor step.",
             "params": [{"name": "by", "type": "uint32", "values": [100, 200]}]},
            {"name": "close", "description": "Close the gate.",
             "params": [{"name": "by", "type": "String"}]}
        ],
        "broadcasts": [{"name": "gate_moved", "description": "Sent on every move.",
                        "params": [{"name": "width", "type": "uint32"},
                                   {"name": "reading", "type": "GateTypes::Reading"}]}],
        "steps": [{"name": "open_wide", "send": "open", "args": {"width": 1200}},
                  {"name": "widen", "send": "widen", "args": {"by": 200}, "await": "Width",
                   "until": {"Width": 1400}},
                  {"name": "widen_more", "send": "widen", "args": {"by": 100},
                   "await": "Width", "until": {"Width": 1500},
                   "description": "Wider by 300 in all: 300 is not a value of by, so it "
                                  "is two steps."},
                  {"name": "hold", "wait": 500},
                  {"name": "close_gate", "send": "close",
                   "args": {"by": "night shift"}, "await": "gate_moved",
                   "until": {"width": 0},
                   "description": "A String value is written as it reads: the "
                                  "generator quotes it. until holds the step "
                                  "until a gate_moved with width 0 arrives."}]
    }],
    "machines": [{
        "name": "Gate",
        "description": "Opens to a width, then closes.",
        "attributes": [{"name": "Width", "type": "uint32", "value": "0"},
                       {"name": "Quality", "type": "GateTypes::Quality",
                        "value": "GateTypes::Quality::Good"},
                       {"name": "LastReading", "type": "GateTypes::Reading",
                        "description": "What the gate last measured."}],
        "constants": [{"name": "MaxWidth", "type": "uint32", "value": "2000"}],
        "timers": [{"name": "StepTimer", "timeout": 300}],
        "events": [{"name": "Refused", "params": [{"name": "asked", "type": "uint32"}]},
                   {"name": "Opened", "description": "The OPENING level reached its Final."}],
        "triggers": [{"name": "open", "params": [{"name": "width", "type": "uint32"}]},
                     {"name": "close"}],
        "actions": [{"name": "on_opening"}, {"name": "on_open"},
                    {"name": "on_refused",
                     "params": [{"name": "asked", "type": "uint32"},
                                {"name": "reading", "type": "GateTypes::Reading"}]}],
        "conditions": [{"name": "has_power", "description": "True while the gate has power."},
                       {"name": "can_reach", "description": "True when the motor reaches it.",
                        "params": [{"name": "width", "type": "uint32"}]}],
        "initial": "CLOSED",
        "states": [
            {"name": "CLOSED",
             "transitions": [
                 {"on": "open", "to": "OPENING",
                  "guard": {"all": [["width", "le", "MaxWidth"],
                                    ["Quality", "eq", "GateTypes::Quality::Good"],
                                    {"call": "has_power"},
                                    {"call": "can_reach", "args": {"width": "width"}}]},
                  "set": {"Width": "param:width"}},
                 {"on": "open", "description": "Too wide, untrusted, or no power.",
                  "set": {"Quality": "GateTypes::Quality::Suspect"},
                  "do": [{"send": "Refused", "args": {"asked": "width"}}]}
             ]},
            {"name": "OPENING",
             "description": "A level of its own: its \"states\" run through their own "
                            "\"initial\", and \"final_event\" is how the level reports "
                            "that it finished.",
             "entry": ["on_opening"],
             "initial": "UNLOCKING",
             "final_event": "Opened",
             "transitions": [{"on": "Opened", "to": "OPEN"}],
             "states": [
                 {"name": "UNLOCKING",
                  "entry": ["start StepTimer"], "exit": ["stop StepTimer"],
                  "transitions": [{"on": "StepTimer", "to": "SWINGING"}]},
                 {"name": "SWINGING",
                  "entry": ["start StepTimer"], "exit": ["stop StepTimer"],
                  "transitions": [{"on": "StepTimer", "to": "SWUNG"}]},
                 {"name": "SWUNG", "kind": "final"}
             ]},
            {"name": "OPEN",
             "entry": ["on_open"],
             "transitions": [{"on": "close", "to": "CLOSED",
                              "guard": ["Width", "gt", "lit:0"]},
                             {"on": "Refused",
                              "do": [{"call": "on_refused",
                                      "args": {"asked": "asked",
                                               "reading": "attr:LastReading"}}]}]}
        ]
    }]
}

# A design of several services in several programs, printed by --example programs.
EXAMPLE_PROGRAMS = {
    NOTE: ["A stock service and an order desk that answers only after the stock has.",
           "programs: one executable each, under src/<name>/. A component provides one",
           "service (\"roles\" runs named instances of it), drives the scenario (the steps of",
           "that service; \"role\" is the instance it talks to) or watches one, as the board",
           "does: it reacts to updates and drives nothing. A role is a C identifier in code",
           "and at run time, each space or dash in it as \"_\": role_name(), the log and an",
           "expect pattern say a_b for \"a b\". \"uses\" gives any component a",
           "client member per used role: mStock below, called as",
           "mStock.request_reserve(...), every answer a worksheet section. Programs",
           "connect in no order: the desk sets Ready from mStock's connected and lost",
           "sections and the buyer's first step awaits it; refusing an order while mStock",
           "is not connected is normal. A service used",
           "under several roles, one \"uses\" entry each, is also reached by role name:",
           "StockService gives stock_service_client(role), nullptr for a role not used,",
           "and stock_service_clients(), a std::array of pointers to all.",
           "A client waits",
           "for its first connection without limit; \"connect_seconds\": N on a use runs its",
           "\"gone\" section and exits 1 after N seconds without one. The role a component",
           "drives or watches is no use: it waits as the \"driver\" block says, a watcher",
           "with a \"connect_seconds\" of its own as that; its first values come in the",
           "order the attributes are declared. How long a lost one is waited for is",
           "\"reconnect_seconds\" of that interface's \"driver\" block, one value for every",
           "client of the service. A step with \"role\"",
           "sends to and awaits a used role: stock_left awaits the stock's Bolts, which",
           "comes in no order against the desk's answer, until 98, the 100 it starts with",
           "less the 2 ordered: the value from subscribing is the one from before the",
           "order. \"thread\" puts components of one program in one thread; without it, each",
           "has one of its own. deployments: named alternatives, each placing a role or a",
           "named component in another program or program/thread; every program is started",
           "with the same --deployment <name>, without it \"programs\" places them. \"timers\"",
           "on a component that drives or watches are its own, keys as an interface's.",
           "Without programs, a design is one service."],
    "interfaces": [
        {"name": "StockService", "category": "Public", "description": "Items in stock.",
         "attributes": [{"name": "Bolts", "type": "uint32", "notify": "Always"}],
         "requests": [{"name": "reserve", "params": [{"name": "count", "type": "uint32"}],
                       "answer": [{"name": "reserved", "type": "bool"}]}]},
        {"name": "OrderService", "category": "Public", "description": "Orders of bolts.",
         "attributes": [{"name": "Ready", "type": "bool"}],
         "requests": [{"name": "place", "params": [{"name": "count", "type": "uint32"}],
                       "answer": [{"name": "accepted", "type": "bool"}]}],
         "steps": [{"name": "desk_ready", "await": "Ready", "until": {"Ready": True}},
                   {"name": "small", "send": "place", "args": {"count": 2}},
                   {"name": "stock_left", "role": "stock", "await": "Bolts",
                    "until": {"Bolts": 98}},
                   {"name": "large", "send": "place", "args": {"count": 90}}]}
    ],
    "programs": [
        {"name": "warehouse", "components": [{"provides": "StockService", "roles": ["stock"]}]},
        {"name": "desk", "components": [{"provides": "OrderService", "roles": ["desk"],
                                         "uses": [{"service": "StockService", "role": "stock"}],
                                         "thread": "orders"}]},
        {"name": "customer", "components": [{"name": "buyer", "drives": "OrderService",
                                             "role": "desk",
                                             "uses": [{"service": "StockService",
                                                       "role": "stock"}]}]},
        {"name": "board", "components": [{"watches": "StockService", "role": "stock"}]}
    ],
    "deployments": [{"name": "together", "description": "The stock runs inside the desk.",
                     "place": {"stock": "desk/orders"}}]
}

# A timed piece of behaviour reused by a machine, printed by --example submachine.
EXAMPLE_ALIASES = {'machine': 'submachine', 'workers': 'worker'}
EXAMPLE_MACHINE = {
    NOTE: ["A press that feeds a part before every pass. Feed is one hosted machine, timed",
           "and limited to two tries, used from two states of Press. Each hosting state",
           "runs its own instance from its initial state on every entry, so a piece run N",
           "times is a hosting state entered N times: PRESSING and REFEEDING alternate. A",
           "transition to its own state would not restart it. A try with material ends",
           "when FeedTimer fires; with none, FeedTimer does nothing and TryTimer, the",
           "deadline, ends it. Feed resets Tries as each visit starts. Its final raises",
           "the host's final_event, which carries no outcome: the action on the way to FED",
           "records it and the condition fed reads it. The provider writes each action and",
           "condition once, for every instance."],
    "interfaces": [{
        "name": "PressService", "category": "Public", "description": "A press of parts.",
        "machine": "Press",
        "attributes": [{"name": "Passes", "type": "uint32", "notify": "Always",
                        "description": "Passes finished in this job."}],
        "requests": [{"name": "press", "params": [{"name": "passes", "type": "uint32"}],
                      "answer": [{"name": "accepted", "type": "bool"}]}],
        "broadcasts": [{"name": "feed_failed", "params": [{"name": "attempt", "type": "uint32"}]},
                       {"name": "job_ended", "params": [{"name": "done", "type": "bool"}]}],
        "steps": [{"name": "press_two", "send": "press", "args": {"passes": 2},
                   "await": "job_ended"}]
    }],
    "machines": [
        {"name": "Feed",
         "description": "One feed: a part takes 200 ms; a try with none ends at 300 ms; two tries.",
         "attributes": [{"name": "Tries", "type": "uint32", "value": "0"}],
         "timers": [{"name": "FeedTimer", "timeout": 200}, {"name": "TryTimer", "timeout": 300}],
         "events": [{"name": "Begin", "description": "Starts each visit with no tries."}],
         "actions": [{"name": "feed_ended", "params": [{"name": "fed", "type": "bool"}]},
                     {"name": "try_failed", "params": [{"name": "attempt", "type": "uint32"}]}],
         "conditions": [{"name": "has_material"}],
         "initial": "FEEDING",
         "states": [
             {"name": "FEEDING", "entry": ["send Begin", "start FeedTimer", "start TryTimer"],
              "exit": ["stop FeedTimer", "stop TryTimer"],
              "transitions": [
                  {"on": "Begin", "set": {"Tries": "lit:0"}},
                  {"on": "FeedTimer", "to": "FED", "guard": {"call": "has_material"},
                   "do": [{"call": "feed_ended", "args": {"fed": "lit:true"}}]},
                  {"on": "TryTimer", "to": "FED", "guard": ["Tries", "eq", "lit:1"],
                   "do": [{"call": "try_failed", "args": {"attempt": "lit:2"}},
                          {"call": "feed_ended", "args": {"fed": "lit:false"}}]},
                  {"on": "TryTimer", "set": {"Tries": "raw:mAttrTries + 1"},
                   "do": [{"call": "try_failed", "args": {"attempt": "attr:Tries"}},
                          "start FeedTimer", "start TryTimer"]}]},
             {"name": "FED", "kind": "final"}]},
        {"name": "Press", "description": "Feeds, then presses, until every pass is done.",
         "attributes": [{"name": "Done", "type": "uint32", "value": "0"},
                        {"name": "Wanted", "type": "uint32", "value": "0"}],
         "triggers": [{"name": "press", "params": [{"name": "passes", "type": "uint32"}]}],
         "timers": [{"name": "PassTimer", "timeout": 200}],
         "events": [{"name": "FirstFed"}, {"name": "Refed"}],
         "actions": [{"name": "accept"}, {"name": "refuse"},
                     {"name": "pass_done", "params": [{"name": "passes", "type": "uint32"}]},
                     {"name": "end_job", "params": [{"name": "done", "type": "bool"}]}],
         "conditions": [{"name": "fed"}],
         "initial": "IDLE",
         "states": [
             {"name": "IDLE",
              "transitions": [{"on": "press", "to": "FEEDING_FIRST", "do": ["accept"],
                               "set": {"Wanted": "param:passes", "Done": "lit:0"}}]},
             {"name": "FEEDING_FIRST", "submachine": "Feed", "final_event": "FirstFed",
              "transitions": [
                  {"on": "FirstFed", "to": "PRESSING", "guard": {"call": "fed"},
                   "set": {"Done": "raw:mAttrDone + 1"}},
                  {"on": "FirstFed", "to": "IDLE",
                   "do": [{"call": "end_job", "args": {"done": "lit:false"}}]},
                  {"on": "press", "do": ["refuse"]}]},
             {"name": "PRESSING", "entry": ["start PassTimer"], "exit": ["stop PassTimer"],
              "transitions": [
                  {"on": "PassTimer", "to": "IDLE", "guard": ["Done", "ge", "Wanted"],
                   "do": [{"call": "pass_done", "args": {"passes": "attr:Done"}},
                          {"call": "end_job", "args": {"done": "lit:true"}}]},
                  {"on": "PassTimer", "to": "REFEEDING",
                   "do": [{"call": "pass_done", "args": {"passes": "attr:Done"}}]},
                  {"on": "press", "do": ["refuse"]}]},
             {"name": "REFEEDING", "submachine": "Feed", "final_event": "Refed",
              "transitions": [
                  {"on": "Refed", "to": "PRESSING", "guard": {"call": "fed"},
                   "set": {"Done": "raw:mAttrDone + 1"}},
                  {"on": "Refed", "to": "IDLE",
                   "do": [{"call": "end_job", "args": {"done": "lit:false"}}]},
                  {"on": "press", "do": ["refuse"]}]}]}
    ]
}

EXAMPLE_WORKER = {
    "interfaces": [{
        "name": "Meter", "category": "Public",
        "description": "A level a worker thread reads from the device every 100 ms.",
        "attributes": [{"name": "Level", "type": "uint32", "notify": "Always"}],
        "requests": [{"name": "pause", "params": [{"name": "paused", "type": "bool"}]}],
        "workers": [{
            NOTE: ["Bodies: sampler_state (the worker's members), sampler_tick (read, then",
                   "send_sample(level)), on_sample in the provider (set_level(level)),",
                   "on_set_paused in the worker. request_pause calls send_set_paused(paused)."],
            "name": "Sampler", "period_ms": 100, "description": "Reads the device.",
            "events": [{"name": "sample", "to": "provider",
                        "params": [{"name": "level", "type": "uint32"}]},
                       {"name": "set_paused", "to": "worker",
                        "params": [{"name": "paused", "type": "bool"}]}]
        }]
    }]
}

TEMPLATE_WIDTH = 92

TEMPLATE = {
    NOTE: ["The design of this project: every document is written from this file. Fill the",
           "values and keep the keys. An entry left exactly as written here is skipped and an",
           "empty value is absent, so delete only a section the task does not need. A list",
           "takes as many entries as the design has: copy its sample for each.",
           "",
           "What goes where, when this file is written or changed. Each answer is a rule,",
           "not a preference; docs/agent/05-design.md is the same four with the reasoning.",
           "",
           "1. WHAT IS AN INTERFACE. A .siml is a service interface: a contract that provides",
           "nothing. A service is a component implementing interfaces under its role name; a",
           "consumer knows that role name and the interface it uses. One interface per",
           "contract between two parties, not per class, entity or file. Two tests: who owns",
           "the state (the provider; if neither side owns any there is no interface, only a",
           "function call), and would a second consumer make sense (if only ever one caller,",
           "it is a method). If both sides call each other that is two interfaces, one",
           "provided by each side: an interface is one-directional by construction.",
           "",
           "2. WHICH SHAPE. An interface is a C++ class shared between processes: attributes",
           "are its data members, requests its methods, broadcasts its signals. The",
           "commonest error is putting everything in requests.",
           "  attribute -- a data member the provider owns: as many as its state has, one",
           "    value each. A consumer subscribes to all as it connects and holds a copy it",
           "    reads at any time as x(state), sent on subscribing (the current value,",
           "    before anything it asks next) and per notify. A part stops by unsubscribing",
           "    and restarts by subscribing again; it stays loaded. Only an attribute has a",
           "    validity state (areg::DataState). It says what something is now, not that",
           "    something happened: a value that leaves and returns (idle, busy, idle) looks",
           "    unchanged.",
           "  broadcast -- a signal: several values that mean something together, sent at",
           "    the moment it happened (a job finished, a limit was hit). Nothing is kept:",
           "    one sent before a consumer subscribed is gone.",
           "  request/response -- a method call whose return value is the response, sent",
           "    only to the caller, at once or when the work is done.",
           "A thread handles a provider's messages in the order it sent them (set_x,",
           "broadcast_y, response_z); two threads or two providers in no order. A consumer",
           "that polls with a request wants an attribute. Telling everyone is a broadcast,",
           "not a response. Where several values are reported together and a late subscriber",
           "must learn the latest, publish that one as an attribute beside the broadcast.",
           "",
           "3. COMPONENTS AND THREADS. A component is one instance with one role name, and",
           "that role name is its routing identity: one component per role, not per service,",
           "and a consumer names its provider by it character for character. A thread is a",
           "dispatcher and every handler in it runs one at a time, so the thread boundary is",
           "a blocking boundary, not a performance one. Anything slow -- a file, a socket, a",
           "long computation -- gets its own thread or it stops every component sharing it.",
           "Start with a thread per component and merge later, with a reason.",
           "",
           "4. HOW MANY PROCESSES. Ask only when there is a reason to separate: independent",
           "lifetimes, isolation of a crash, different privileges, different machines.",
           "Otherwise one process. The split fixes category in every document it touches, so",
           "set the split first. A Private interface consumed from another process never",
           "connects and nothing reports it."],
    "datatypes": {
        NOTE: ["Types two documents share, spelled <name>::<Type> inside them. A type only one",
               "document needs goes in that document's own types list, in the same shape;",
               "a shared one is used by name and never listed there.",
               "kind: enum (values), struct (fields), container (container Array or LinkedList",
               "with of; HashMap, Map or Pair with key and of), imported (header, object)."],
        "name": "", "description": "",
        "declare": [
            {"name": "", "kind": "enum", "description": "",
             "values": [{"name": "", "value": 0, "description": ""}]},
            {"name": "", "kind": "struct", "description": "",
             "fields": [{"name": "", "type": "", "default": "", "description": ""}]},
            {"name": "", "kind": "container", "container": "Array", "of": "", "description": ""}
        ]
    },
    "interfaces": [{
        NOTE: ["A .siml: a service interface, implemented by a service. category: Public across",
               "processes, Private inside one, Internet across machines.",
               "type: bool char uint8 int16 uint16 int32 uint32 int64 uint64 float double String",
               "WideString BinaryBuffer DateTime, a type of types, or <datatypes name>::<Type>.",
               "A BinaryBuffer of up to 0x7FFFFFFF bytes is one message.",
               "notify: OnChange sends a value only when it differs from the one held; Always",
               "sends every set. A request with answer, even [], has a same-named response the",
               "provider must send; with no answer key, none. Broadcasts reach every subscriber.",
               "A request with an answer stays busy until its response is sent: another call",
               "of it meanwhile fails with RequestBusy. Answered inside the handler, it is free",
               "again at once, so a caller's answers come in the order it asked. A handler",
               "that returns unanswered (a timer, a signal, another service's answer comes",
               "first) releases it with unblock_current_request(); the answer is",
               "prepare_response(session), then response_<name>(...). Several open",
               "may be answered in any order: the caller tells them apart by the answer",
               "fields; a response carries only those, never the request's parameters. Nothing",
               "times a request out: while its provider stays connected it waits until answered,",
               "so a wait that must end is a \"timers\" entry, \"instances\" one per open request.",
               "A request, response or broadcast name is written snake_case, without the prefix",
               "the generator adds: open_valve is request_open_valve. Attributes are converted.",
               "A parameter name used in several answers and broadcasts has one type in all.",
               "values: the legal values of a parameter, only when they are a set its type",
               "does not state. A step that sends one outside it is refused here.",
               "log_value: false on a request, broadcast or attribute, not on a parameter,",
               "hides a password in the logs."],
        "name": "", "category": "Public", "description": "", "machine": "",
        "types": [],
        "attributes": [{"name": "", "type": "", "notify": "OnChange", "description": ""}],
        "requests": [{"name": "", "description": "",
                      "params": [{"name": "", "type": "", "description": "", "values": []}],
                      "answer": [{"name": "", "type": "", "description": ""}]}],
        "broadcasts": [{"name": "", "description": "",
                        "params": [{"name": "", "type": "", "description": ""}]}],
        "constants": [{"name": "", "type": "", "value": "", "description": ""}],
        "timers": [{
            NOTE: ["The provider's timers: periodic or delayed work, a wait that must end;",
                   "delete it when there is none. \"owner\": \"consumer\": the consumer's. A",
                   "worker and, in \"programs\", a component that drives or watches has",
                   "\"timers\" on its own entry. timeout: milliseconds. repeat: how many times",
                   "it fires, 0 until stopped. start: true starts it with its owner;",
                   "otherwise a body calls start_<name>(). Each gets a timer_<name> section,",
                   "<name> in snake_case: SessionDeadline gives start_session_deadline() and",
                   "stop_session_deadline().",
                   "Delays that overlap: \"instances\": N (2 to 64), N timers of repeat 1, one",
                   "per key: start_<name>(key), key a uint32_t such as a session, is false when",
                   "all N run for other keys, stop_<name>(key), and timer_<name> reads key. A",
                   "deadline on silence is repeat 1, started again by start_<name>() on each",
                   "arrival; never a short repeat 0 that compares clocks."],
            "name": "", "timeout": 1000, "repeat": 0, "start": False, "description": ""
        }],
        "workers": [{
            NOTE: ["A dispatcher thread of the provider's own, told things by events, for work a",
                   "handler must not do: a device read every N ms, a slow computation. start:",
                   "true, it runs until the provider's shutdown body has ended;",
                   "false, a body calls start_<name>() and stop_<name>(), which ends a handler's hold(ms) wait, stops it and waits;",
                   "what it sent still arrives after, in order, a send from its <name>_exit",
                   "section last. stop then start replaces a stuck one. period_ms:",
                   "<name>_tick runs every period on the worker. An event is snake_case and is",
                   "everything that crosses: the worker never touches provider members. to",
                   "provider: the worker calls send_<event>(...), the provider's on_<event> runs",
                   "on the provider thread; to worker, the reverse, on_<event> on the worker."],
            "name": "", "period_ms": 100, "start": True, "description": "",
            "events": [{"name": "", "to": "provider", "params": [{"name": "", "type": ""}],
                        "description": ""}]
        }],
        "driver": {
            NOTE: ["When a lost provider ends the consumer program. 0, the default: never,",
                   "it stays up and reconnects. Set a number only where the task has the",
                   "program end, with exit 1: connect_seconds without a provider from",
                   "its start, to drive or watch, a use has its own;",
                   "reconnect_seconds without the one it lost, for every client.",
                   "stall_ticks, left out: the seconds a step waits for what it awaits, by",
                   "default the largest of 20, reconnect_seconds and a step's wait + 2."],
            "connect_seconds": 0, "reconnect_seconds": 0
        },
        "consumers": {
            NOTE: ["For a provider that ends without consumers, or reacts in consumer_left",
                   "to one leaving; else delete it. With both 0 it goes on serving. Give",
                   "a number only where the task says it ends, with exit 1: no consumer within",
                   "connect_seconds of its start, or none back within reconnect_seconds of the",
                   "last one lost: it died or its connection broke. One released, even the",
                   "last, or hung but connected starts none: \"timers\" limit that."],
            "connect_seconds": 0, "reconnect_seconds": 0
        },
        "steps": [{
            NOTE: ["For a consumer that drives a scenario and then exits, branching included;",
                   "delete it only for one that stays up and reacts. The generator writes the",
                   "sequencing; a step that awaits gets one marker for its check, one that waits",
                   "none, so end on one that awaits.",
                   "send: a request, with args {parameter: C++ value}; an enum value is",
                   "spelled whole: \"GateTypes::Quality::Good\", \"<Interface>::<Type>::<Value>\";",
                   "an expression \"raw:<c++>\".",
                   "await: a response, a broadcast or an attribute; a request with an answer",
                   "awaits its response unless the step names another. wait: milliseconds,",
                   "instead of await. Several requests in flight: each sends with wait: 1, then",
                   "one step that only awaits the answer collects them all, each kept until it",
                   "runs: its check records each by an answer field that names it (an id the",
                   "request sent or the provider gave) and stay()s until every one is in. A step",
                   "that sends nothing and awaits an update or a broadcast also takes the latest",
                   "one no step checked that arrived since the last request a step sent that",
                   "service; a broadcast several such steps await is kept for each: the latest as",
                   "many as there are such steps.",
                   "Every step sends, awaits or waits; a check alone is not a step.",
                   "Steps run in order; the run exits 0 after the last or at go_to(Step::Done). A",
                   "check calls fail(), stay() for the next arrival it awaits, or go_to(Step::Name).",
                   "Steps begin once its provider and every role it uses connect; services that",
                   "provider uses may connect later: the first step awaits its Ready (--example programs).",
                   "Each update and broadcast has an update_/broadcast_ section run on every arrival.",
                   "until: {parameter: value as in args}, for what arrives more than once: the",
                   "step holds until one arrives with them.",
                   "One step per request sent or change awaited in turn, not one per arrival: a",
                   "stream of updates is one step that stay()s. A task line that acts, waits and",
                   "acts again is several steps, and the last of them prints it, only after its",
                   "check compared what the line states. A step starting work which takes time",
                   "awaits what says it finished before a later step or a go_to() sends again.",
                   "An attribute's first update is its value on subscribing, still the one from",
                   "before the first step's request, so an until on a value it can hold before",
                   "the work (idle, closed, 0) ends the step at once. Await a value only the",
                   "work produces, its response (only after the request), or a broadcast sent",
                   "at the work's end (on every call, several values together). On subscribing, the",
                   "value a role's first step awaits comes after its others; two providers' in no order.",
                   "role: one of this program's \"uses\" roles, spelled as there; the step sends to and",
                   "awaits it instead. A step collects the answers of one role: one per role in flight."],
            "name": "", "role": "", "send": "", "args": {}, "await": "", "until": {}, "wait": 0,
            "description": ""
        }]
    }],
    "machines": [{
        NOTE: ["A .fsml, only when the test of the runbook's section 4 holds; in doubt, none:",
               "delete this section otherwise. The machine lives inside the provider of the",
               "interface that names it with \"machine\": \"<its name>\" and is not part of the",
               "contract: consumers see requests and broadcasts, never states.",
               "The provider owns it: a request handler fires a trigger, an action performs an",
               "effect, and every decision is a guard here. Name a trigger after the request",
               "that fires it.",
               "Every name a state uses is declared in a list of this machine. A trigger, a",
               "timer and an event never share a name; a state name is unique across levels.",
               "Attribute X has accessors x() and set_x(), StageIndex stage_index(), so no",
               "trigger is named X, x or set_x.",
               "attributes: what guards compare and set assigns, each with its initial value;",
               "a contract attribute of the same name is another value, set by provider code.",
               "conditions: a question a guard asks the code. actions: an effect the code runs."],
        "name": "", "description": "",
        "types": [],
        "attributes": [{"name": "", "type": "", "value": "", "description": ""}],
        "constants": [{"name": "", "type": "", "value": "", "description": ""}],
        "triggers": [{"name": "", "description": "", "params": [{"name": "", "type": ""}]}],
        "timers": [{"name": "", "timeout": 300, "repeat": 1, "description": ""}],
        "events": [{"name": "", "description": "", "params": [{"name": "", "type": ""}]}],
        "actions": [{"name": "", "description": "", "params": [{"name": "", "type": ""}]}],
        "conditions": [{"name": "", "description": "", "params": [{"name": "", "type": ""}]}],
        "initial": "",
        "states": [{
            NOTE: ["on: a trigger, a timer or an event. to: a sibling state; empty, the state",
                   "stays. Transitions on one stimulus are tried in order and the first whose",
                   "guard holds is taken: the guarded ones first, the fallback last.",
                   "guard: [left, op, right] with op eq ne lt le gt ge; {call: condition, args:",
                   "{param: value}}; {all: [...]}, {any: [...]}, {not: ...}. An operand is a",
                   "declared name, or param:x attr:X const:X lit:text raw:c++, as is a set value",
                   "or an arg; the text of a String is quoted for you.",
                   "set: {Attribute: value}, applied before do. do, entry and exit list: action,",
                   "start Timer (ignored while it runs), stop Timer, send Event, or {call: action,",
                   "args: {param: value}}. kind: empty, final or history. A composite has its own",
                   "initial and states; its final substate ends the level and sends final_event,",
                   "which a transition of the composite takes. A history substate goes in the",
                   "states of the composite it resumes; a transition of a state outside that",
                   "composite targets it to resume where it left off.",
                   "submachine: a machine of this design run inside this state instead of",
                   "states; several states hosting it write it once (--example submachine)."],
            "name": "", "kind": "", "entry": [], "exit": [],
            "transitions": [{"on": "", "to": "", "guard": [], "set": {}, "do": []}],
            "initial": "", "final_event": "", "submachine": "",
            "states": [{
                NOTE: ["A substate. The composite's own \"initial\" names one of these, and a",
                       "transition of the composite fires on its \"final_event\"."],
                "name": "", "kind": "", "entry": [], "exit": [],
                "transitions": [{"on": "", "to": "", "guard": [], "set": {}, "do": []}]
            }, {
                NOTE: ["kind history goes here, in the states of the composite it resumes. It is",
                       "a target, never a state the machine sits in: a transition of a state",
                       "outside the composite names it. depth Shallow resumes the direct",
                       "substate, Deep also the substates below it."],
                "name": "", "kind": "history", "depth": "Shallow"
            }, {
                NOTE: ["kind final ends the level and sends the final_event above. It carries",
                       "no entry: put the work on the transition out."],
                "name": "", "kind": "final"
            }]
        }]
    }],
    "sources": [{
        NOTE: ["A file of your own beside the generated ones: a class the generator writes no",
               "shape for, such as the data of a custom event or a plain thread blocked in a",
               "read of its own. A part on a thread of its own that another part reaches by",
               "messages is a component of \"programs\" with a service of its own",
               "(gen_docs.py --example programs), not a source. file is <dir>/<Name>.hpp or",
               ".cpp, an entry each, <dir> the folder under src/ of the program that compiles it (provider",
               "or consumer without programs, none in local mode). Each gets one worksheet",
               "section that holds its code; a .cpp is compiled into that program."],
        "file": "", "description": ""
    }]
}

SAMPLES = samples_of(TEMPLATE, set())


def earlier_template():
    """The template as it was before its machine timer carried "repeat" and its interface
    "machine"."""
    earlier = copy.deepcopy(TEMPLATE)
    earlier['interfaces'][0].pop('machine', None)
    for timer in earlier['machines'][0]['timers']:
        timer.pop('repeat', None)
    return earlier


# A sample an earlier template wrote also reads as untouched.
SAMPLES |= samples_of(earlier_template(), set())

# The optional blocks of the template, by the feature that receives them: a top-level key,
# or a key inside every entry of a top-level list.
FEATURES = {
    'machine': [('machines',), ('interfaces', 'machine')],
    'timers': [('interfaces', 'timers')],
    'workers': [('interfaces', 'workers')],
    'steps': [('interfaces', 'driver'), ('interfaces', 'consumers'), ('interfaces', 'steps')],
    'sources': [('sources',)],
}
FEATURE_FILE = 'areg-project.json'
# The names --example prints.
EXAMPLE_NAMES = ('service', 'programs', 'submachine', 'machine', 'worker')
# The feature an example name stands for.
EXAMPLE_FEATURES = {'submachine': 'machine', 'worker': 'workers'}


def features_of(text):
    """The feature names of a comma-separated list, an example name read as the feature it
    shows; an unknown name is refused."""
    names = [name.strip() for name in text.split(',') if name.strip()]
    names = [EXAMPLE_FEATURES.get(name, name) for name in names]
    unknown = [name for name in names if name not in FEATURES]
    if unknown:
        examples = [name for name in unknown if name in EXAMPLE_NAMES]
        fail('unknown feature {}. The features are {}; an empty list names none.{}'.format(
            ', '.join('"{}"'.format(name) for name in unknown), ', '.join(sorted(FEATURES)),
            ' {} has no rules of its own: gen_docs.py --example {} prints its keys in use.'
            .format(', '.join(examples), ' '.join(examples)) if examples else ''))
    return sorted(set(names))


def template_for(features=None):
    """The template with the blocks of the named features only; None names every one."""
    chosen = copy.deepcopy(TEMPLATE)
    for feature, blocks in FEATURES.items():
        if features is None or feature in features:
            continue
        for block in blocks:
            if len(block) == 1:
                chosen.pop(block[0], None)
            else:
                for entry in chosen.get(block[0]) or []:
                    entry.pop(block[1], None)
    return chosen


def notes_in(node):
    """Every note inside a template block, in order, as one text."""
    texts = []
    if isinstance(node, dict):
        for key, value in node.items():
            texts.append(' '.join(value) if key == NOTE else notes_in(value))
    elif isinstance(node, list):
        texts.extend(notes_in(value) for value in node)
    return ' '.join(' '.join(texts).split())


def feature_rules(feature):
    """The notes the template carries for one feature's blocks."""
    texts = []
    for block in FEATURES[feature]:
        node = TEMPLATE[block[0]]
        texts.append(notes_in(node if len(block) == 1 else node[0][block[1]]))
    return ' '.join(texts)


def used_features(project):
    """The features whose blocks a design fills."""
    used = {'machine'} if listed(project, 'machines') else set()
    if listed(project, 'sources'):
        used.add('sources')
    for interface in listed(project, 'interfaces'):
        for feature, blocks in FEATURES.items():
            if any(len(block) > 1 and interface.get(block[1]) for block in blocks):
                used.add(feature)
    return used


def delivered_features(spec_path):
    """The features the scaffold was given, from the manifest beside this spec; None for all."""
    path = os.path.join(os.path.dirname(os.path.abspath(spec_path)), FEATURE_FILE)
    try:
        with open(path, encoding='utf-8') as handle:
            named = json.load(handle).get('features')
    except (OSError, ValueError, AttributeError):
        return None
    return named if isinstance(named, list) else None


def without_notes(node):
    """A template block with its notes taken out."""
    if isinstance(node, dict):
        return {key: without_notes(value) for key, value in node.items() if key != NOTE}
    if isinstance(node, list):
        return [without_notes(value) for value in node]
    return node


def feature_shape(feature):
    """Where each block of one feature goes in design.json, and its keys."""
    if feature == 'machine':
        return ['shape: gen_docs.py --example machine']
    lines = []
    for block in FEATURES[feature]:
        node = TEMPLATE[block[0]] if len(block) == 1 else TEMPLATE[block[0]][0][block[1]]
        lines.append('shape, {}: {}'.format(
            'at the top' if len(block) == 1 else 'a key of its interface',
            render({block[-1]: without_notes(node)})))
    return lines


def print_rules(features):
    """The template's rules of each feature named, wrapped, then the shape of its blocks."""
    for feature in features:
        print('== {}'.format(feature))
        for line in textwrap.wrap(feature_rules(feature), 88):
            print(line)
        for line in feature_shape(feature):
            print(line)


def print_undelivered(project, spec_paths, whole):
    """A note for each feature a design uses and its template left out: the rules
    themselves when whole, otherwise the command that prints them."""
    delivered = delivered_features(spec_paths[0]) if spec_paths else None
    if delivered is None:
        return
    for feature in sorted(used_features(project) - set(delivered)):
        if whole:
            print('  note  design.json uses "{}", a feature its template left out; its rules:'
                  .format(feature))
            for line in textwrap.wrap(feature_rules(feature), 84):
                print('        ' + line)
        else:
            print('  note  design.json uses "{}", a feature its template left out; its rules: '
                  '{} {} --rules {}'.format(feature, PYTHON,
                                            os.path.abspath(__file__).replace('\\', '/'),
                                            feature))


# A document rewritten with the same text still gets a new modification time, and a
# build system and run_scenarios.py both read that time as an edit. build_project.py
# --run regenerates every document on every call, so an unconditional write made the
# documents newer than binaries the build had nothing to relink: the scenarios step
# of that same command then refused its own build as stale, and every later call
# widened the gap. The comparison is of text, so a checkout with either line ending
# answers the same.
def unchanged(path, text):
    """Whether this document already holds exactly this text."""
    try:
        with open(path, encoding='utf-8') as handle:
            return handle.read() == text
    except (OSError, UnicodeDecodeError):
        return False


def silent_losses(project):
    """(interfaces whose loss ends a program, used interfaces with no "driver" block)."""
    used = set(use.get('service') for program in project.get('programs') or []
               for component in program.get('components') or [] if isinstance(component, dict)
               for use in component.get('uses') or [] if isinstance(use, dict))
    specs = [spec for spec in project['interfaces'] if isinstance(spec, dict)]
    ending = [spec.get('name') for spec in specs if driver_of(spec)['reconnect_seconds']]
    silent = [spec.get('name') for spec in specs
              if not isinstance(spec.get('driver'), dict) and spec.get('name') in used]
    return (ending, silent) if ending and silent else ([], [])


def idle_connects(project):
    """The used interfaces whose driver block has a connect_seconds nothing waits by: no
    component drives or watches them, and a use has none of its own."""
    held = set(service for _, _, kind, service in program_components(project)
               if kind in ('drives', 'watches'))
    bare = set(service for _, component, _, _ in program_components(project)
               for service, _ in component_uses(component, project)
               if not connect_seconds(component).get(service))
    return [spec['name'] for spec in project['interfaces']
            if isinstance(spec, dict) and spec.get('name') in bare - held
            and driver_of(spec)['connect_seconds']]


def review(project, skipped):
    """Prints every note a design earns. Writes nothing and reads nothing back."""
    if skipped:
        print('  note  {} sample entr{} of the template, left as written, skipped. '
              'The document is written and this asks for no change: an entry left as '
              'the template spells it is not part of the design.'
              .format(skipped, 'y' if skipped == 1 else 'ies'))
    ending, silent = silent_losses(project)
    if silent:
        print('  note  losing {} ends a program after its "reconnect_seconds"; {} ha{} no '
              '"driver" block, so a program using it stays up when it is lost. Asks for a '
              'change only when the task has that loss end the program too: "driver": '
              '{{"reconnect_seconds": N}} there.'.format(
                  ', '.join(ending), ', '.join(silent), 's' if len(silent) == 1 else 've'))
    for name in idle_connects(project):
        print('  note  "connect_seconds" in the "driver" block of {0} ends nothing: no '
              'component drives or watches {0}, and a component that uses it waits for its '
              'first connection without limit. When that has to end a program, put it on the '
              'use: {{"service": "{0}", "connect_seconds": N}}.'.format(name))
    unread = {}
    for spec in project['machines']:
        for name in unread_attributes(spec):
            unread.setdefault(spec.get('name', '?'), []).append(name)
    for owner in sorted(unread):
        print('  note  {}: attribute(s) {} written and passed to no guard, condition or '
              'action as an argument.'
              .format(owner, ', '.join('"%s"' % n for n in unread[owner])))
        print('        If no condition or action body reads it either, it belongs to the '
              'component that computes it: take the attribute out of the machine.')
    for spec in project['machines']:
        shared = shared_request_actions(project, spec)
        if shared:
            print('  note  {}: {}.'.format(spec.get('name', '?'), '; '.join(
                'action "{}" runs on {}'.format(name, ', '.join(triggers))
                for name, triggers in shared)))
            print('        Each of these triggers forwards a request with its own '
                  'response, and an action cannot tell which trigger ran it. Declare '
                  'one action per trigger, or pass what differs as an argument.')
        for attribute in hosted_accumulators(project, spec):
            print('  note  {0}: attribute "{1}" is only ever set from its own value. A '
                  'hosted instance keeps it between visits, so it never starts again. When '
                  'it counts per visit, reset it inside {0} as each visit starts, however '
                  'the last one ended: the "entry" of "{2}" sends an event, and a transition '
                  'of "{2}" on that event, with no "to", sets "{1}" to {3}. A '
                  'transition of the host cannot set it.'
                  .format(spec.get('name', '?'), attribute, spec.get('initial', '?'),
                          start_value(spec, attribute)))
        for owner, attribute, notify, matched, missing in state_mirrors(project, spec):
            print('  note  {}: attribute "{}" of {} takes {} of this machine\'s state '
                  'names and has no value for: {}. The document is written and this asks '
                  'for no change. A consumer cannot see the machine enter such a state: '
                  'right for one left at once or one no peer tells apart; a state a peer '
                  'must see gets a value.'
                  .format(spec.get('name', '?'), attribute, owner, matched,
                          ', '.join(missing)))
            if matched == 1:
                print('          One name in common can be coincidence: if this '
                      'enumeration does not mirror the machine, nothing is wrong here.')
            if notify != 'Always':
                print('          Under Notify="{}", leaving such a state and re-entering '
                      'the one it came from re-sets the value already held and notifies '
                      'nobody: if a consumer waits for that update, declare the attribute '
                      'Notify="Always".'.format(notify))
        for state, trigger in self_transitions(spec):
            print('  note  {}: state "{}" goes to itself on "{}". A transition to its own '
                  'state runs in place: its "exit" and "entry" do not run, so a timer the '
                  'entry starts is not started again. Put what must run again in "do", '
                  'or give such a timer "repeat": 0.'
                  .format(spec.get('name', '?'), state, trigger))
        for state, timer, repeat in lapsed_timers(spec):
            print('  note  {}: state "{}" stays on timer "{}", whose "repeat": {} runs that '
                  'transition {} time(s) per visit. Right for a deadline; to run it on every '
                  'tick, add "start {}" to its "do", or give the timer "repeat": 0.'
                  .format(spec.get('name', '?'), state, timer, repeat, repeat, timer))
        coverage = trigger_coverage(spec, unanswered_requests(project, spec))
        if coverage:
            print('  table {}: which states answer each trigger (* the initial state, '
                  '+ also while inside it, ? a request answered only while a guard holds). The document is '
                  'written and this asks for no change: it is here to read, because a '
                  'trigger called in a state '
                  'not listed beside it does nothing and nothing reports it.'
                  .format(spec.get('name', '?')))
            width = max(len(name) for name, _ in coverage)
            for name, states in coverage:
                print('          {}  {}'.format(name.ljust(width),
                                                ', '.join(states) or 'NO STATE'))
            for name in unanswered_requests(project, spec):
                where = states_without(spec, name)
                hosting = hosts_taking(project, spec, name)
                hosted = [state for state in where if state in hosting]
                where = [state for state in where if state not in hosting]
                hosts = hosts_taking(project, spec, None)
                passing = [state for state in where if state in hosts]
                where = [state for state in where if state not in hosts]
                if passing:
                    print('  note  {0}: request "{1}" reaches it through {1}(), and no '
                          'transition takes it in {2}, which host {3}: sent there, it is never '
                          'answered unless request_{1} answers when {1}() returns false or '
                          'hands it to a trigger of the hosted machine through a forwarder the '
                          'worksheet names. Give it a transition in those states, a refusal '
                          'too, unless it goes to the hosted machine: a transition takes it '
                          'first.'
                          .format(spec.get('name', '?'), name, ', '.join(passing),
                                  ', '.join(sorted(set(hosts[state] for state in passing)))))
                if where:
                    print('  note  {0}: request "{1}" reaches it through {1}(), and no '
                          'transition takes it in {2}: sent there, it is never answered '
                          'unless request_{1} answers when {1}() returns false. Give it '
                          'a transition in those states, a refusal too.'
                          .format(spec.get('name', '?'), name, ', '.join(where)))
                if hosted:
                    print('  note  {0}: request "{1}" in {2} is taken by the machine each '
                          'hosts ({3}), not by {1}(), which returns false there: '
                          'request_{1} then calls that state\'s forwarder, mFsm.{1}_<state>(...) '
                          'as the worksheet spells it. A transition of {0} on "{1}" in those '
                          'states would take it from the hosted machine.'
                          .format(spec.get('name', '?'), name, ', '.join(hosted),
                                  ', '.join(sorted(set(hosting[state] for state in hosted)))))
    # The documents are legitimate, so this is a note and not a refusal. It is said
    # in the words build_project.py refuses with, several steps later, and it is said
    # on both paths: build_project.py passes --chained, so a note only the bare call
    # prints is a note the documented path never shows.
    services = [entry for entry in project.get('interfaces') or [] if isinstance(entry, dict)]
    if len(services) > 1 and not project.get('programs'):
        print('  note  this design describes {} services. Declare which program runs which '
              'in "programs", and build_project.py writes every program; '
              'gen_docs.py --example programs prints the shape.'.format(len(services)))
    hosted = set(inner.get('name') if isinstance(inner, dict) else inner
                 for entry in project.get('machines') or [] if isinstance(entry, dict)
                 for inner in entry.get('submachines') or [])
    top = [entry.get('name') for entry in project.get('machines') or []
           if isinstance(entry, dict) and entry.get('name') not in hosted]
    if len(top) > 1 and len(paired(project)) < len(top):
        print('  note  this design describes {} state machines no other machine hosts: {}. '
              'Declare on each service the machine its provider runs: "machine".'
              .format(len(top), ', '.join(str(name) for name in top)))

EXAMPLE_NAMES = ('service', 'programs', 'submachine', 'machine', 'worker', 'workers', 'timers',
                 'steps', 'sources')


class ExampleNames(argparse.Action):
    """--example names, each value split at its commas, as --features takes them."""

    def __call__(self, parser, namespace, values, option_string=None):
        names = [part for value in values for part in value.split(',') if part]
        for name in names:
            if name not in EXAMPLE_NAMES:
                parser.error('argument --example: invalid choice: {!r} (choose from {})'
                             .format(name, ', '.join(EXAMPLE_NAMES)))
        setattr(namespace, self.dest, (getattr(namespace, self.dest) or []) + names)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--spec', action='append', default=[],
                        help='a JSON description; pass it once per spec file')
    parser.add_argument('--outdir', help='the directory the documents are written to')
    parser.add_argument('--example', nargs='*', action=ExampleNames,
                        metavar='{' + ','.join(EXAMPLE_NAMES) + '}',
                        help='print a whole spec to copy, and write nothing; several names, '
                             'separated by spaces or commas, print several in one call, '
                             '"service" when none is named. '
                             '"programs" prints one of several services in several '
                             'programs: roles, uses, threads and deployments. "submachine" '
                             '("machine" too) prints a timed machine hosted from two states '
                             'and run N times; "service" already holds a machine. "worker" '
                             'prints a provider with a worker thread; "timers", "steps" and '
                             '"sources" print their rules and shape, as --rules does')
    parser.add_argument('--template', metavar='PATH',
                        help='write a spec with every key present and empty, each section '
                             'with its note, to fill in. A file there that carries work is '
                             'never replaced. "-" prints it and writes nothing')
    parser.add_argument('--features', metavar='LIST',
                        help='with --template, the optional blocks it holds, comma-separated: '
                             'machine, timers, workers, steps, sources; an empty list writes '
                             'none and leaving it out writes every one')
    parser.add_argument('--rules', metavar='LIST',
                        help='print the template\'s rules of these features, comma-separated, '
                             'and write nothing')
    parser.add_argument('--review', action='store_true',
                        help='check the design and print every note it earns, writing '
                             'nothing. build_project.py --spec prints the same notes '
                             'and builds in the same call: a review before it is a '
                             'request more')
    parser.add_argument('--force', action='store_true', help='overwrite existing documents')
    parser.add_argument('--chained', action='store_true',
                        help='run by build_project.py, which does the next steps itself: '
                             'do not print them')
    args = parser.parse_args()

    if args.example is not None:
        # The same renderer the template uses: every value that fits stays on its
        # line. The page tells the agent to read this in one call, and one value per
        # line makes that call twice the size for nothing.
        names = list(dict.fromkeys(EXAMPLE_ALIASES.get(name, name)
                                   for name in args.example or ['service']))
        for name in names:
            if name in FEATURES:
                print_rules([name])
                continue
            if len(names) > 1:
                print('== gen_docs.py --example {}'.format(name))
            print(render({'service': EXAMPLE, 'programs': EXAMPLE_PROGRAMS,
                          'submachine': EXAMPLE_MACHINE, 'worker': EXAMPLE_WORKER}[name]))
        return 0
    if args.rules is not None:
        print_rules(features_of(args.rules) or sorted(FEATURES))
        return 0
    if args.template:
        features = None if args.features is None else features_of(args.features)
        if args.template == '-':
            print(render(template_for(features)))
            return 0
        if write_template(args.template, features) == 'work':
            fail('{} already carries a design, and a template never replaces one. Fill '
                 'that file, or name another path.'.format(args.template))
        print('wrote {}: every key of a design, empty. Fill the values and keep the keys; '
              'an entry left as written is skipped.'.format(args.template))
        return 0
    if not args.spec or not (args.outdir or args.review):
        parser.error('--spec and --outdir are both required, or --example, '
                     'or --template, or --review')
    # An include names a document the way the project root spells it, so a review of a
    # design not yet written reads it the way build_project.py will write it.
    if not args.outdir:
        args.outdir = os.path.join('src', 'services')

    specs = []
    skipped = 0
    for path in args.spec:
        spec, count = load_spec(path)
        specs.append((path, spec))
        skipped += count

    if RENAMED_ROLES:
        print('  note  a role is a C identifier, so {}; the client looked up by role name '
              'takes either spelling'.format(', '.join(
                  '"{}" is {}'.format(phrase, named)
                  for named, phrases in sorted(RENAMED_ROLES.items())
                  for phrase in sorted(set(phrases)))))
    project = merge(specs)
    print_undelivered(project, args.spec, args.review)
    settle_submachines(listed(project, 'machines'))
    check_shape(project)
    check_unique_names(project)
    cross_check(project)
    problems = []
    for check in (check_sequences, check_drivers, check_consumers, check_service_timers, check_workers,
                  check_final_entry, check_programs):
        with gathering(problems), contextlib.suppress(Refused):
            check(project)
    if problems:
        refuse(problems)
    check_deployments(project)
    # An include names a document the way the project root spells it, which is the
    # directory the documents are written to.
    prefix = '' if os.path.isabs(args.outdir) else \
        args.outdir.replace(os.sep, '/').rstrip('/') + '/'
    documents = build_all(project, prefix)
    check_identities(documents)
    imported = imported_documents(project, documents, prefix)

    if args.review:
        # Every note the build prints, at the point the design is still one file to
        # edit: after the build each of them costs a regeneration. The notes come
        # before the refusal so that one review answers everything the design is
        # asked, and one edit can settle all of it.
        review(project, skipped)
        check_codegen(documents, prefix, imported)
        print('  reviewed {} document(s) of {} spec(s). Nothing was written. Build the '
              'project with build_project.py --spec.'
              .format(len(documents), len(specs)))
        return 0

    check_codegen(documents, prefix, imported)

    try:
        os.makedirs(args.outdir, exist_ok=True)
    except OSError as problem:
        fail('--outdir {} cannot be used as a directory: {}'
             .format(args.outdir, problem.strerror or problem))
    for name, text in documents:
        target = os.path.join(args.outdir, name)
        if os.path.exists(target) and not args.force:
            fail('{} exists; pass --force to overwrite it'.format(target))
    for name, text in documents:
        target = os.path.join(args.outdir, name)
        if unchanged(target, text):
            print('unchanged {}'.format(target))
            continue
        try:
            with open(target, 'w', encoding='utf-8') as handle:
                handle.write(text)
        except OSError as problem:
            fail('{} cannot be written: {}'.format(target,
                                                   problem.strerror or problem))
        print('wrote {}'.format(target))
    review(project, skipped)
    if args.chained:
        print('  {} document(s).'.format(len(documents)))
    else:
        print('  {} document(s). Generate the code with codegen.jar, then the application '
              'with gen_skeleton.py --app.'.format(len(documents)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
