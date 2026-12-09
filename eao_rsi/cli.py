import argparse
import json
import sqlite3
import sys
from pathlib import Path
from uuid import uuid4

import yaml
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from langsmith import tracing_context
from pydantic import ValidationError

from .graph import build_graph
from .registry import Registry
from .registry_fixture import smoke
from .schemas import AuditDecision, AuditGate, RunConfig
from .store import RunError, RunStore


def pending_gate(store, snapshot):
    if not snapshot.interrupts:
        return None
    interrupt, = snapshot.interrupts
    checkpoint_id = snapshot.config['configurable']['checkpoint_id']
    packet = interrupt.value['ref']
    return AuditGate.model_validate({
        'gate_id': f'{store.run_id}:{interrupt.value["phase"]}:{checkpoint_id}',
        'checkpoint_id': checkpoint_id,
        'interrupt_id': interrupt.id,
        'phase': interrupt.value['phase'],
        'node': interrupt.value['node'],
        'packet': packet,
        'packet_sha256': packet['sha256'],
        'allowed_actions': ['approve', 'hold', 'reject'],
    }).model_dump(mode='json')


def record_gate(store, gate):
    if gate:
        store.event(f'gate:{gate["gate_id"]}', 'gate_opened', gate)


def describe_run(store, snapshot, gate):
    status = 'awaiting_review' if gate else snapshot.values.get('status', 'not_started')
    return {
        'run_id': store.run_id,
        'status': status,
        'phase': f'{gate["phase"]}_review' if gate else snapshot.values.get('phase'),
        'run_dir': str(store.path),
        'manifest_sha256': snapshot.values.get('manifest_sha256'),
        'pending_gate': gate,
    }


def inspect_run(store, snapshot, gate, gate_id):
    view = describe_run(store, snapshot, gate)
    events = store.events()
    gates = {event['payload']['gate_id']: {**event['payload'], 'status': 'pending'}
             for event in events if event['event_type'] == 'gate_opened'}
    if gate:
        gates.setdefault(gate['gate_id'], {**gate, 'status': 'pending'})
    for event in events:
        if event['event_type'] == 'decision_recorded':
            decision = event['payload']
            if decision['action'] != 'hold':
                gates[decision['gate_id']]['status'] = (
                    'accepted' if decision['action'] == 'approve' else 'rejected'
                )
    view.update(events=events, gates=list(gates.values()), artifacts={})
    for name in ('input', 'output'):
        reference = snapshot.values.get(f'{name}_ref')
        if reference:
            view['artifacts'][name] = {'ref': reference, 'content': store.read_artifact(reference)}
    if gate_id:
        if gate_id not in gates:
            raise RunError('unknown review gate')
        selected = gates[gate_id]
        view['selected_gate'] = {**selected, 'content': store.read_artifact(selected['packet'])}
    return view


def resume_run(store, graph, thread, snapshot, gate, decision):
    record_gate(store, gate)
    events = store.events()
    key = f'decision:{decision.decision_id}'
    payload = decision.model_dump(mode='json')
    previous = next((event for event in events if event['key'] == key), None)
    if previous and previous['payload'] != payload:
        raise RunError('decision ID already exists with different content')

    matches_gate = gate and all(payload[field] == gate[field] for field in (
        'gate_id', 'checkpoint_id', 'packet_sha256',
    ))
    if matches_gate:
        final_decision = next((event for event in events if event['event_type'] == 'decision_recorded'
                               and event['payload']['gate_id'] == decision.gate_id
                               and event['payload']['action'] != 'hold'), None)
        if final_decision and final_decision['key'] != key:
            raise RunError('gate already has a final decision, resubmit that decision to recover')
        store.fixture(snapshot.values['manifest_sha256'])
        store.read_artifact(gate['packet'])
        store.event(key, 'decision_recorded', payload)
        if decision.action != 'hold':
            graph.invoke(Command(resume=decision.action), thread)
    elif not previous:
        raise RunError('decision does not match the pending gate, checkpoint and packet')
    elif gate is None and snapshot.next and decision.action != 'hold':
        # The last approval may have passed the gate before the process exited.
        last_action = next(event for event in reversed(events)
                           if event['event_type'] == 'decision_recorded'
                           and event['payload']['action'] != 'hold')
        if last_action['key'] == key:
            graph.invoke(None, thread)

    current = graph.get_state(thread)
    current_gate = pending_gate(store, current)
    record_gate(store, current_gate)
    return {**describe_run(store, current, current_gate), 'duplicate_decision': previous is not None}


def execute(args):
    if args.command == 'registry':
        registry = Registry.load(args.config, args.reference_root)
        if args.registry_command == 'validate':
            return registry.describe()
        if args.registry_command == 'smoke':
            return smoke(registry)
        return registry.call_tool(args.agent_id, args.tool_id, json.loads(args.input))

    run_id = args.run_id or uuid4().hex
    store = RunStore(args.runs_dir, run_id)
    if args.command == 'run':
        store.create(RunConfig.model_validate(yaml.safe_load(args.config.read_text())))
    else:
        store.require_existing()
    with store.lock():
        return execute_with_store(args, store)


def execute_with_store(args, store):
    thread = {'configurable': {'thread_id': store.run_id}}
    with tracing_context(enabled=False), SqliteSaver.from_conn_string(str(store.checkpoint_path)) as checkpointer:
        graph = build_graph(store, checkpointer)
        if args.command == 'run':
            graph.invoke({'run_id': store.run_id, 'manifest_sha256': store.manifest_digest()}, thread)
        snapshot = graph.get_state(thread)
        gate = pending_gate(store, snapshot)
        if args.command == 'run':
            record_gate(store, gate)
        if args.command == 'inspect':
            return inspect_run(store, snapshot, gate, args.gate_id)
        if args.command == 'resume':
            decision = AuditDecision.model_validate_json(args.decision.read_bytes())
            return resume_run(store, graph, thread, snapshot, gate, decision)
        return describe_run(store, snapshot, gate)


def main():
    parser = argparse.ArgumentParser(description='EAO RSI offline workflow skeleton')
    parser.add_argument('--runs-dir', type=Path, default=Path('runs/eao_rsi'))
    commands = parser.add_subparsers(dest='command', required=True)
    registry = commands.add_parser('registry', help='validate and exercise the offline registry')
    registry_commands = registry.add_subparsers(dest='registry_command', required=True)
    for name in ('validate', 'smoke', 'call-tool'):
        registry_command = registry_commands.add_parser(name)
        registry_command.add_argument('--config', type=Path, required=True)
        registry_command.add_argument('--reference-root', type=Path, default=Path.cwd())
        if name == 'call-tool':
            registry_command.add_argument('--agent-id', required=True)
            registry_command.add_argument('--tool-id', required=True)
            registry_command.add_argument('--input', required=True, help='JSON payload')
    run = commands.add_parser('run', help='start a fixture run')
    run.add_argument('--run-id')
    run.add_argument('--config', type=Path, required=True)
    run.add_argument('--review', choices=['step'], default='step')
    for name, help_text in (
        ('status', 'show the persisted run state'),
        ('inspect', 'show gates, artifacts and audit events'),
        ('resume', 'submit a decision for a review gate'),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument('--run-id', required=True)
        if name == 'inspect':
            command.add_argument('--gate-id')
        if name == 'resume':
            command.add_argument('--decision', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = execute(args)
    except (OSError, RunError, ValidationError, ValueError, sqlite3.Error, yaml.YAMLError) as error:
        print(f'eao-rsi: {error}', file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
