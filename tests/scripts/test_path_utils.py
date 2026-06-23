"""Tests for path_utils.py file path validation."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'scripts'))
from path_utils import validate_file_path, validate_file_paths, load_path_config, sanitize_slug


class TestSanitizeSlug(unittest.TestCase):
    """Test slug safety validation."""

    def test_valid_slug(self):
        ok, err = sanitize_slug('build_break_toolbar_view')
        self.assertTrue(ok)
        self.assertEqual(err, '')

    def test_slug_with_dots_and_dashes(self):
        ok, err = sanitize_slug('test-failure.v2')
        self.assertTrue(ok)

    def test_empty_slug(self):
        ok, err = sanitize_slug('')
        self.assertFalse(ok)
        self.assertIn('empty', err)

    def test_slug_with_path_traversal(self):
        ok, err = sanitize_slug('../../etc/passwd')
        self.assertFalse(ok)

    def test_slug_with_special_chars(self):
        ok, err = sanitize_slug('issue key;rm -rf /')
        self.assertFalse(ok)
        self.assertIn('invalid', err)

    def test_slug_with_dotdot(self):
        ok, err = sanitize_slug('safe..slug')
        self.assertFalse(ok)
        self.assertIn('traversal', err)


class TestValidateFilePath(unittest.TestCase):
    """Test single file path validation."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.allowed_ext = ['.cc', '.h', '.gn', '.py']
        self.blocked_patterns = ['.env', 'credentials', 'secrets']
        # Create a test file inside repo
        self.test_file = os.path.join(self.tmpdir, 'src', 'test.cc')
        os.makedirs(os.path.dirname(self.test_file), exist_ok=True)
        with open(self.test_file, 'w') as f:
            f.write('// test')

    def test_valid_file_path(self):
        ok, err = validate_file_path('src/test.cc', self.tmpdir, self.allowed_ext, self.blocked_patterns)
        self.assertTrue(ok)

    def test_empty_path_rejected(self):
        ok, err = validate_file_path('', self.tmpdir, self.allowed_ext, self.blocked_patterns)
        self.assertFalse(ok)
        self.assertIn('empty', err)

    def test_path_outside_repo_rejected(self):
        ok, err = validate_file_path('/etc/passwd', self.tmpdir, self.allowed_ext, self.blocked_patterns)
        self.assertFalse(ok)
        self.assertIn('path_violation', err)

    def test_disallowed_extension_rejected(self):
        ok, err = validate_file_path('src/test.exe', self.tmpdir, self.allowed_ext, self.blocked_patterns)
        self.assertFalse(ok)
        self.assertIn('disallowed', err)

    def test_blocked_pattern_rejected(self):
        ok, err = validate_file_path('src/.env.local', self.tmpdir, self.allowed_ext, self.blocked_patterns)
        self.assertFalse(ok)
        self.assertIn('blocked', err)

    def test_credentials_pattern_rejected(self):
        ok, err = validate_file_path('credentials.py', self.tmpdir, self.allowed_ext, self.blocked_patterns)
        self.assertFalse(ok)
        self.assertIn('blocked', err)

    def test_blocked_directory_pattern_rejected(self):
        ok, err = validate_file_path('src/secrets/test.cc', self.tmpdir, self.allowed_ext, self.blocked_patterns)
        self.assertFalse(ok)
        self.assertIn('blocked', err)

    def test_blocked_pattern_is_case_insensitive(self):
        ok, err = validate_file_path('src/Credentials/test.cc', self.tmpdir, self.allowed_ext, self.blocked_patterns)
        self.assertFalse(ok)
        self.assertIn('blocked', err)

    def test_symlink_rejected(self):
        real_file = os.path.join(self.tmpdir, 'real.cc')
        link_path = os.path.join(self.tmpdir, 'link.cc')
        with open(real_file, 'w') as f:
            f.write('// real')
        try:
            os.symlink(real_file, link_path)
        except (OSError, NotImplementedError):
            self.skipTest('Symlinks not supported on this platform')
        ok, err = validate_file_path('link.cc', self.tmpdir, self.allowed_ext, self.blocked_patterns)
        self.assertFalse(ok)
        self.assertIn('symlink', err)

    def test_empty_extension_list_allows_all(self):
        ok, err = validate_file_path('src/test.xyz', self.tmpdir, [], self.blocked_patterns)
        self.assertTrue(ok)


class TestValidateFilePaths(unittest.TestCase):
    """Test batch file path validation."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.allowed_ext = ['.cc', '.h']
        self.blocked_patterns = []

    def test_all_valid(self):
        ok, err = validate_file_paths(['a.cc', 'b.h'], self.tmpdir, self.allowed_ext, self.blocked_patterns)
        self.assertTrue(ok)

    def test_stops_on_first_failure(self):
        ok, err = validate_file_paths(
            ['good.cc', 'bad.exe', 'never_checked.cc'],
            self.tmpdir, self.allowed_ext, self.blocked_patterns
        )
        self.assertFalse(ok)
        self.assertIn('disallowed', err)

    def test_empty_list(self):
        ok, err = validate_file_paths([], self.tmpdir, self.allowed_ext, self.blocked_patterns)
        self.assertTrue(ok)


class TestLoadPathConfig(unittest.TestCase):
    """Test config extraction."""

    def test_loads_from_config(self):
        config = {
            'fixer': {
                'allowedFileExtensions': ['.cc', '.h'],
                'blockedFilePatterns': ['.env'],
            }
        }
        allowed, blocked = load_path_config(config)
        self.assertEqual(allowed, ['.cc', '.h'])
        self.assertEqual(blocked, ['.env'])

    def test_empty_config_returns_defaults(self):
        allowed, blocked = load_path_config({})
        self.assertEqual(allowed, [])
        self.assertEqual(blocked, [])


if __name__ == '__main__':
    unittest.main()
