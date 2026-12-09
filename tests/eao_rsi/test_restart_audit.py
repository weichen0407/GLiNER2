import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CONFIG = Path('eao_rsi/configs/fixture.yaml')


class RestartAuditTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.runs = self.root / 'runs'
        self.run_dir = self.runs / 'review-demo'

    def cli(self, *args, expect_ok=True):
        process = subprocess.run(
            [sys.executable, '-m', 'eao_rsi.cli', '--runs-dir', str(self.runs), *args],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if expect_ok:
            self.assertEqual(process.returncode, 0, process.stderr)
            return json.loads(process.stdout)
        self.assertNotEqual(process.returncode, 0)
        return process.stderr

    def decision(self, review, decision_id, action):
        gate = review['pending_gate']
        path = self.root / f'{decision_id}.json'
        path.write_text(json.dumps({
            'decision_id': decision_id,
            'gate_id': gate['gate_id'],
            'checkpoint_id': gate['checkpoint_id'],
            'packet_sha256': gate['packet_sha256'],
            'action': action,
            'reviewer': 'phase-1-reviewer',
            'reason': 'Test the saved review contract',
        }), encoding='utf-8')
        return str(path)

    def run_fixture(self):
        return self.cli('run', '--run-id', 'review-demo', '--config', str(CONFIG), '--review', 'step')

    def resume(self, decision, **kwargs):
        return self.cli('resume', '--run-id', 'review-demo', '--decision', decision, **kwargs)

    def inspect(self):
        return self.cli('inspect', '--run-id', 'review-demo')

    def test_both_review_points_survive_fresh_processes_and_deduplicate(self):
        before = self.run_fixture()
        self.assertEqual(before['status'], 'awaiting_review')
        self.assertEqual(before['pending_gate']['phase'], 'before')
        self.assertFalse((self.run_dir / 'artifacts/fixture-output.json').exists())
        fresh = self.cli('status', '--run-id', 'review-demo')
        self.assertEqual(fresh['pending_gate'], before['pending_gate'])

        first = self.decision(before, 'approve-input', 'approve')
        after = self.resume(first)
        self.assertEqual(after['status'], 'awaiting_review')
        self.assertEqual(after['pending_gate']['phase'], 'after')
        self.assertNotEqual(before['pending_gate']['checkpoint_id'], after['pending_gate']['checkpoint_id'])
        result = self.run_dir / 'artifacts/fixture-output.json'
        self.assertEqual(json.loads(result.read_text()), {'is_rd': True, 'plan': ['research']})
        original_write = result.stat().st_mtime_ns
        self.assertTrue(self.resume(first)['duplicate_decision'])
        self.assertEqual(result.stat().st_mtime_ns, original_write)

        second = self.decision(after, 'approve-output', 'approve')
        self.assertEqual(self.resume(second)['status'], 'completed')
        self.assertTrue(self.resume(second)['duplicate_decision'])
        audit = self.inspect()
        self.assertEqual([g['phase'] for g in audit['gates']], ['before', 'after'])
        self.assertTrue(all(g['status'] == 'accepted' for g in audit['gates']))
        kinds = [event['event_type'] for event in audit['events']]
        self.assertEqual(kinds.count('fixture_executed'), 1)
        self.assertEqual(kinds.count('decision_recorded'), 2)
        self.assertEqual(kinds.count('run_finished'), 1)
        self.assertEqual(audit['artifacts']['output']['content']['plan'], ['research'])

    def test_hold_and_rejection_keep_the_fixture_unexecuted(self):
        before = self.run_fixture()
        held = self.resume(self.decision(before, 'hold-input', 'hold'))
        self.assertEqual(held['pending_gate'], before['pending_gate'])
        rejected = self.resume(self.decision(before, 'reject-input', 'reject'))
        self.assertEqual(rejected['status'], 'rejected')
        self.assertIsNone(rejected['pending_gate'])
        self.assertFalse((self.run_dir / 'artifacts/fixture-output.json').exists())
        self.assertEqual(self.inspect()['gates'][0]['status'], 'rejected')

    def test_stale_decision_cannot_approve_the_next_gate(self):
        before = self.run_fixture()
        self.resume(self.decision(before, 'approve-input', 'approve'))
        stale = self.decision(before, 'stale-approval', 'approve')
        self.assertIn('does not match', self.resume(stale, expect_ok=False))
        self.assertEqual(self.cli('status', '--run-id', 'review-demo')['pending_gate']['phase'], 'after')

    def test_restart_reuses_the_decision_saved_before_graph_resume(self):
        before = self.run_fixture()
        approval = self.decision(before, 'persisted-approval', 'approve')
        interrupted = subprocess.run([
            sys.executable, '-c',
            'import os; from unittest.mock import patch; '
            'from langgraph.graph.state import CompiledStateGraph; from eao_rsi.cli import main; '
            'patch.object(CompiledStateGraph, "invoke", side_effect=lambda *a, **k: os._exit(99)).start(); '
            'main()',
            '--runs-dir', str(self.runs), 'resume', '--run-id', 'review-demo', '--decision', approval,
        ], capture_output=True, text=True, timeout=20)
        self.assertEqual(interrupted.returncode, 99, interrupted.stderr)
        self.assertFalse((self.run_dir / 'artifacts/fixture-output.json').exists())
        conflict = self.decision(before, 'conflicting-rejection', 'reject')
        self.assertIn('already has a final decision', self.resume(conflict, expect_ok=False))
        recovered = self.resume(approval)
        self.assertTrue(recovered['duplicate_decision'])
        self.assertEqual(recovered['pending_gate']['phase'], 'after')
        events = self.inspect()['events']
        self.assertEqual(sum(event['event_type'] == 'decision_recorded' for event in events), 1)

    def test_modified_manifest_is_rejected_before_running_the_fixture(self):
        before = self.run_fixture()
        manifest = self.run_dir / 'manifest.json'
        content = json.loads(manifest.read_text())
        content['config']['fixture']['response']['plan'] = ['project_lookup']
        manifest.write_text(json.dumps(content))
        approval = self.decision(before, 'approve-modified-config', 'approve')
        self.assertIn('manifest has changed', self.resume(approval, expect_ok=False))
        self.assertFalse((self.run_dir / 'artifacts/fixture-output.json').exists())
