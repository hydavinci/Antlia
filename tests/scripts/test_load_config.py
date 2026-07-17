"""Tests for load_config.py config profile loading and shell export safety."""
import json
import os
import sys
import tempfile
import unittest
from io import StringIO
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'scripts'))
import load_config
from validate_json import validate


class TestResolve(unittest.TestCase):
    """Test nested config value resolution."""

    def test_simple_path(self):
        config = {'a': {'b': {'c': 'value'}}}
        self.assertEqual(load_config.resolve(config, ['a', 'b', 'c']), 'value')

    def test_missing_key_returns_none(self):
        config = {'a': {'b': 1}}
        self.assertIsNone(load_config.resolve(config, ['a', 'x']))

    def test_empty_path(self):
        config = {'a': 1}
        self.assertEqual(load_config.resolve(config, []), config)

    def test_non_dict_intermediate_returns_none(self):
        config = {'a': 'string_not_dict'}
        self.assertIsNone(load_config.resolve(config, ['a', 'b']))

    def test_integer_value(self):
        config = {'fixer': {'maxAttemptsBeforeBlocked': 3}}
        self.assertEqual(load_config.resolve(config, ['fixer', 'maxAttemptsBeforeBlocked']), 3)


class TestRealConfigSchema(unittest.TestCase):
    """Test the checked-in config against its schema."""

    def test_antlia_config_matches_schema(self):
        repo_root = os.path.join(os.path.dirname(__file__), '..', '..')
        config_path = os.path.join(repo_root, 'tools', 'antlia-config.json')
        schema_path = os.path.join(repo_root, 'schemas', 'antlia-config.schema.json')
        with open(config_path) as f:
            config = json.load(f)
        with open(schema_path) as f:
            schema = json.load(f)

        self.assertEqual(validate(config, schema), [])


class TestProfileOutput(unittest.TestCase):
    """Test profile-based shell export generation."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.config_path = os.path.join(self.tmpdir, 'config.json')
        self.config = {
            'authentication': {
                'aad': {
                    'resourceIds': {
                        'ado': 'ado-resource-id',
                        'pumpui': 'pump-resource-id',
                    }
                },
                'tokenRefreshThresholdMinutes': 45,
            },
            'api': {
                'endpoints': {
                    'ado': {
                        'baseUrl': 'https://dev.azure.com/organization/project',
                        'apiVersion': '7.1',
                    },
                    'pumpui': {
                        'baseUrl': 'https://pumpui.azurewebsites.net',
                    },
                },
                'git': {'repoName': 'chromium.src'},
            },
            'fixer': {
                'maxAttemptsBeforeBlocked': 3,
                'gnCheckBatchThreshold': 3,
                'maxParallelWorkers': 10,
                'maxParallelTesters': 2,
                'maxParallelBuilders': 2,
                'gnCheckMaxIterations': 5,
                'buildBreakSelection': {
                    'mode': 'one_by_one',
                    'maxGroupsPerRound': 1,
                    'pauseAfterEachFix': True,
                    'overlapTestFailuresDuringBuildBreaks': False,
                    'gnPrecheckMode': 'when_gn_related',
                },
                'timeouts': {
                    'investigatorMinutes': 30,
                    'builderMinutes': 40,
                    'testerMinutes': 40,
                    'reviewerMinutes': 20,
                },
            },
            'flakyDetection': {'runs': 3},
            'retry': {
                'assignmentCheck': {
                    'maxAttempts': 10,
                    'totalTimeoutSeconds': 60,
                    'timeoutPerAttemptSeconds': 10,
                    'maxDelaySeconds': 16,
                },
            },
            'defaults': {'outDir': 'Release'},
        }
        with open(self.config_path, 'w') as f:
            json.dump(self.config, f)

    def _run_profile(self, profile):
        """Run load_config.main() with given profile and capture stdout."""
        with patch('sys.argv', ['load_config.py', '--config', self.config_path, '--profile', profile]):
            captured = StringIO()
            with patch('sys.stdout', captured):
                load_config.main()
        return captured.getvalue()

    def test_minimal_profile(self):
        output = self._run_profile('minimal')
        self.assertIn("ADO_RESOURCE='ado-resource-id'", output)
        self.assertIn("PUMP_RESOURCE='pump-resource-id'", output)
        self.assertIn("CONFIG_OUT_DIR='Release'", output)
        # Should NOT contain fixer settings
        self.assertNotIn('MAX_ATTEMPTS', output)

    def test_sheriff_profile(self):
        output = self._run_profile('sheriff')
        self.assertIn("MAX_ATTEMPTS='3'", output)
        self.assertIn("MAX_PARALLEL='10'", output)
        self.assertIn("TIMEOUT_BUILDER='40'", output)
        self.assertIn("TOKEN_REFRESH_THRESHOLD='45'", output)
        self.assertIn("BUILD_BREAK_SELECTION_MODE='one_by_one'", output)
        self.assertIn("BUILD_BREAK_GROUPS_PER_ROUND='1'", output)
        self.assertIn("PAUSE_AFTER_BUILD_BREAK_FIX='true'", output)
        self.assertIn("OVERLAP_TF_DURING_BUILD_BREAKS='false'", output)
        self.assertIn("GN_PRECHECK_MODE='when_gn_related'", output)

    def test_fixer_profile(self):
        output = self._run_profile('fixer')
        self.assertIn("MAX_ATTEMPTS='3'", output)
        self.assertIn("GN_MAX_ITERATIONS='5'", output)
        # Should NOT contain sheriff-only settings
        self.assertNotIn('MAX_PARALLEL=', output)

    def test_puller_profile_exports_pump_and_ado_endpoints(self):
        output = self._run_profile('puller')
        self.assertIn("PUMPUI_BASE='https://pumpui.azurewebsites.net'", output)
        self.assertIn("ADO_BASE='https://dev.azure.com/organization/project'", output)
        self.assertIn("ADO_API_VER='7.1'", output)

    def test_control_characters_rejected(self):
        """Config values with control characters should cause exit."""
        self.config['authentication']['aad']['resourceIds']['ado'] = 'value\nwith\nnewlines'
        with open(self.config_path, 'w') as f:
            json.dump(self.config, f)

        with patch('sys.argv', ['load_config.py', '--config', self.config_path, '--profile', 'minimal']):
            with self.assertRaises(SystemExit) as ctx:
                captured = StringIO()
                with patch('sys.stdout', captured):
                    load_config.main()
            self.assertEqual(ctx.exception.code, 1)

    def test_single_quotes_escaped(self):
        """Values with single quotes should be properly escaped for shell."""
        self.config['defaults']['outDir'] = "Release'Debug"
        with open(self.config_path, 'w') as f:
            json.dump(self.config, f)

        output = self._run_profile('minimal')
        # Shell escaping: O'Brien -> 'O'\''Brien'
        self.assertIn("Release'\\''Debug", output)


if __name__ == '__main__':
    unittest.main()
