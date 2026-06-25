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


if __name__ == '__main__':
    unittest.main()
