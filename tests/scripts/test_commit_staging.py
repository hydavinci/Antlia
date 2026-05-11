"""Tests for commit_staging.py path validation and diff logic."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

# Add scripts dir to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'scripts'))
import commit_staging


class TestPathValidation(unittest.TestCase):
    """Test the path safety validation in commit_staging."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.repo_root = self.tmpdir
        # Create minimal config
        self.config_path = os.path.join(self.tmpdir, 'config.json')
        config = {
            'fixer': {
                'allowedFileExtensions': ['.cc', '.h', '.gn', '.gni', '.py'],
                'blockedFilePatterns': ['OWNERS', 'DEPS', '.gitmodules']
            }
        }
        with open(self.config_path, 'w') as f:
            json.dump(config, f)

        # Create .antlia dirs
        os.makedirs(os.path.join(self.tmpdir, '.antlia', 'notes'))

    def _write_notes(self, files_changed, fix_summary='test fix'):
        notes = {
            'issue_key': 'test_key',
            'issue_slug': 'test_slug',
            'files_changed': files_changed,
            'fix_summary': fix_summary,
            'reproduced': True,
            'approach': 'test',
            'reviewer_feedback': [],
            'attempt': 1,
        }
        path = os.path.join(self.tmpdir, '.antlia', 'notes', 'test_slug.json')
        with open(path, 'w') as f:
            json.dump(notes, f)

    @patch('subprocess.check_output')
    def test_rejects_path_outside_repo(self, mock_sub):
        mock_sub.return_value = 'some/file.cc\n'
        self._write_notes(['/etc/passwd'])

        sys.argv = [
            'commit_staging.py',
            '--repo-root', self.repo_root,
            '--issue-key', 'test_key',
            '--issue-slug', 'test_slug',
            '--out-dir', 'Release',
            '--config-path', self.config_path,
        ]
        from io import StringIO
        captured = StringIO()
        with patch('sys.stdout', captured):
            commit_staging.main()
        result = json.loads(captured.getvalue())
        self.assertEqual(result['status'], 'failed')
        self.assertIn('path_violation', result['reason'])

    @patch('subprocess.check_output')
    def test_rejects_blocked_pattern(self, mock_sub):
        mock_sub.return_value = 'OWNERS\n'
        owners_path = os.path.join(self.repo_root, 'src')
        os.makedirs(owners_path, exist_ok=True)
        self._write_notes(['src/OWNERS'])

        sys.argv = [
            'commit_staging.py',
            '--repo-root', self.repo_root,
            '--issue-key', 'test_key',
            '--issue-slug', 'test_slug',
            '--out-dir', 'Release',
            '--config-path', self.config_path,
        ]
        from io import StringIO
        captured = StringIO()
        with patch('sys.stdout', captured):
            commit_staging.main()
        result = json.loads(captured.getvalue())
        self.assertEqual(result['status'], 'failed')
        self.assertIn('blocked_pattern', result['reason'])

    @patch('subprocess.check_output')
    def test_rejects_disallowed_extension(self, mock_sub):
        mock_sub.return_value = 'src/file.exe\n'
        self._write_notes(['src/file.exe'])

        sys.argv = [
            'commit_staging.py',
            '--repo-root', self.repo_root,
            '--issue-key', 'test_key',
            '--issue-slug', 'test_slug',
            '--out-dir', 'Release',
            '--config-path', self.config_path,
        ]
        from io import StringIO
        captured = StringIO()
        with patch('sys.stdout', captured):
            commit_staging.main()
        result = json.loads(captured.getvalue())
        self.assertEqual(result['status'], 'failed')
        self.assertIn('disallowed_file_type', result['reason'])

    @patch('subprocess.check_output')
    def test_no_changes_returns_no_changes(self, mock_sub):
        mock_sub.return_value = ''
        self._write_notes(['src/file.cc'])

        sys.argv = [
            'commit_staging.py',
            '--repo-root', self.repo_root,
            '--issue-key', 'test_key',
            '--issue-slug', 'test_slug',
            '--out-dir', 'Release',
            '--config-path', self.config_path,
        ]
        from io import StringIO
        captured = StringIO()
        with patch('sys.stdout', captured):
            commit_staging.main()
        result = json.loads(captured.getvalue())
        self.assertEqual(result['status'], 'no_changes')


if __name__ == '__main__':
    unittest.main()
