"""Tests for check_all.py validation orchestration helpers."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'scripts'))
import check_all


class TestCheckAll(unittest.TestCase):
    def test_skips_plugin_validate_when_claude_cli_is_unavailable(self):
        calls = []

        did_run = check_all.maybe_run_plugin_validate(
            which_func=lambda name: None,
            run_func=lambda name, command: calls.append((name, command)),
            print_func=lambda *args, **kwargs: None,
        )

        self.assertFalse(did_run)
        self.assertEqual(calls, [])

    def test_runs_plugin_validate_when_claude_cli_is_available(self):
        calls = []

        did_run = check_all.maybe_run_plugin_validate(
            which_func=lambda name: '/usr/bin/claude',
            run_func=lambda name, command: calls.append((name, command)),
            print_func=lambda *args, **kwargs: None,
        )

        self.assertTrue(did_run)
        self.assertEqual(calls, [
            ('Claude plugin validation', ['claude', 'plugin', 'validate', '.']),
        ])


if __name__ == '__main__':
    unittest.main()
