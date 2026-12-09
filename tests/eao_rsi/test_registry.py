import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

DEMO_CONFIG = Path('eao_rsi/configs/fixture.yaml')
REGISTRY_CONFIG = Path('eao_rsi/configs/registry.fixture.yaml')


class RegistryTest(unittest.TestCase):
    def cli(self, action, *args, config=DEMO_CONFIG, ok=True):
        result = subprocess.run(
            [sys.executable, '-m', 'eao_rsi.cli', 'registry', action, '--config', str(config), *args],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if not ok:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_validate_lists_roles_permissions_and_pinned_reference_hashes(self):
        report = self.cli('validate')
        self.assertEqual(report['status'], 'valid')
        self.assertEqual(len(report['agents']), 8)
        self.assertEqual(len(report['tools']), 8)
        self.assertEqual(len(report['skills']), 6)
        self.assertEqual(len(report['references']), 4)
        authors = [agent for agent in report['agents'] if agent['role'] == 'author']
        self.assertEqual(len({agent['model_id'] for agent in authors}), 2)
        for ref in report['references']:
            self.assertEqual(ref['sha256'], hashlib.sha256(Path(ref['path']).read_bytes()).hexdigest())
        self.assertEqual(report['registry_sha256'], self.cli('validate')['registry_sha256'])

    def test_smoke_calls_every_registered_tool_and_agent_with_fixture_data(self):
        report = self.cli('smoke')
        self.assertEqual(report['status'], 'passed')
        self.assertEqual(len(report['agent_calls']), 8)
        self.assertEqual(len(report['tool_calls']), 8)
        tools = {call['tool_id']: call['output'] for call in report['tool_calls']}
        self.assertEqual(tools['rebuild_history']['history'], ['project_lookup', 'review', 'review'])
        self.assertTrue(tools['score_plan']['route_acceptable'])
        self.assertEqual(tools['inspect_eao_trace']['prediction']['plan'], ['research'])
        self.assertEqual(report['components']['trainer']['mode'], 'fixture')

    def test_bad_registrations_fail_at_config_load(self):
        def duplicate_agent(config):
            config['agents'].append(config['agents'][0])

        def missing_tool(config):
            config['agents'][0]['allowed_tools'].append('not_registered')

        def wrong_tool_schema(config):
            config['tools'][0]['output_schema'] = 'CatalogResult'

        def incompatible_skill(config):
            config['agents'][0]['allowed_tools'].remove('load_rules')

        def missing_prompt(config):
            config['agents'][0]['prompt_id'] = 'missing.v1'

        def missing_reference(config):
            config['references'][0]['path'] = 'missing.md'

        def escaping_reference(config):
            config['references'][0]['path'] = '../outside.md'

        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / 'invalid.yaml'
            for mutate, expected in (
                (duplicate_agent, 'duplicate agent ID'),
                (missing_tool, 'unknown tool'),
                (wrong_tool_schema, 'schema mismatch'),
                (incompatible_skill, 'requires tools not allowed'),
                (missing_prompt, 'unknown prompt'),
                (missing_reference, 'does not exist'),
                (escaping_reference, 'must be inside the reference root'),
            ):
                with self.subTest(mutate=mutate.__name__):
                    config = yaml.safe_load(REGISTRY_CONFIG.read_text())
                    mutate(config)
                    config_path.write_text(yaml.safe_dump(config))
                    self.assertIn(expected, self.cli('validate', config=config_path, ok=False))

    def test_tool_calls_enforce_actor_allowlist_and_input_schema(self):
        common = ('--agent-id', 'teacher-planner')
        denied = self.cli('call-tool', *common, '--tool-id', 'score_plan', '--input', '{}', ok=False)
        self.assertIn('is not allowed', denied)
        catalog_id = self.cli('call-tool', *common, '--tool-id', 'research', '--input', '{}', ok=False)
        self.assertIn('unknown tool', catalog_id)
        invalid = self.cli('call-tool', *common, '--tool-id', 'load_catalog', '--input', '{"extra":1}', ok=False)
        self.assertIn('Extra inputs are not permitted', invalid)

    def test_split_validation_reports_a_scenario_in_both_partitions(self):
        rows = {'entries': [{'scenario_group_id': 'same-scenario', 'split': 'train'},
                            {'scenario_group_id': 'same-scenario', 'split': 'dev'}]}
        result = self.cli('call-tool', '--agent-id', 'teacher-planner', '--tool-id', 'check_split',
                          '--input', json.dumps(rows))
        self.assertEqual(result['output'], {'valid': False, 'conflicts': ['same-scenario']})
