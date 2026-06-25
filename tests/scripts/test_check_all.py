"""Tests for check_all.py validation orchestration helpers."""
import os
import subprocess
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

    def test_run_many_invokes_independent_checks(self):
        calls = []
        checks = [
            ('one', ['cmd1'], check_all.REPO_ROOT),
            ('two', ['cmd2'], check_all.REPO_ROOT),
        ]

        check_all.run_many(
            checks,
            run_func=lambda name, command, cwd=check_all.REPO_ROOT: calls.append((name, command, cwd)),
        )

        self.assertEqual(
            set((name, tuple(command)) for name, command, _cwd in calls),
            {('one', ('cmd1',)), ('two', ('cmd2',))},
        )

    def test_run_many_raises_when_any_check_fails(self):
        def fake_run(name, command, cwd=check_all.REPO_ROOT):
            if name == 'bad':
                raise subprocess.CalledProcessError(1, command)

        with self.assertRaises(subprocess.CalledProcessError):
            check_all.run_many([
                ('good', ['ok'], check_all.REPO_ROOT),
                ('bad', ['fail'], check_all.REPO_ROOT),
            ], run_func=fake_run)


if __name__ == '__main__':
    unittest.main()
