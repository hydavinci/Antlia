"""Tests for runtime-facing skill docs."""
import os
import unittest
from pathlib import Path


class TestRuntimeDocs(unittest.TestCase):
    def test_puller_doc_avoids_interactive_inline_python_patterns(self):
        repo_root = Path(__file__).resolve().parents[2]
        text = (repo_root / 'skills' / 'antlia-puller' / 'SKILL.md').read_text(encoding='utf-8')

        self.assertNotIn('vpython3 -c "', text)
        self.assertNotIn('PYEOF', text)
        self.assertNotIn('heredoc', text.lower())

    def test_sheriff_build_breaks_default_to_one_by_one_confirmation(self):
        repo_root = Path(__file__).resolve().parents[2]
        sheriff = (repo_root / 'skills' / 'antlia-sheriff' / 'SKILL.md').read_text(encoding='utf-8')
        dispatch = (repo_root / 'tools' / 'sheriff-dispatch-cycle.md').read_text(encoding='utf-8')

        self.assertIn('BUILD_BREAK_SELECTION_MODE="one_by_one"', sheriff)
        self.assertIn('single-select', sheriff)
        self.assertIn('pause after each completed build break target', sheriff)
        self.assertIn('one_by_one', dispatch)
        self.assertIn('do not dispatch overlapped test failures', dispatch)

    def test_sheriff_commits_locally_and_reminds_about_push(self):
        repo_root = Path(__file__).resolve().parents[2]
        commit_staging = (repo_root / 'tools' / 'commit-staging.md').read_text(encoding='utf-8')
        phase_transitions = (repo_root / 'tools' / 'phase-transitions.md').read_text(encoding='utf-8')

        self.assertIn('Committed locally', commit_staging)
        self.assertIn('push pending', commit_staging)
        self.assertIn('Never push', commit_staging)
        self.assertIn('Local commits still need push', phase_transitions)


if __name__ == '__main__':
    unittest.main()
