"""Tests for error_category.py error category resolution."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'scripts'))
import error_category


class TestResolveErrorCategory(unittest.TestCase):
    """Test error category resolution from CLI and pull_result.json."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.pr_path = os.path.join(self.tmpdir, 'pull_result.json')
        # Clear module-level cache between tests
        error_category._category_cache.clear()

    def _write_pull_result(self, build_breaks=None, test_failures=None):
        data = {
            'build_breaks': build_breaks or [],
            'test_failures': test_failures or [],
        }
        with open(self.pr_path, 'w') as f:
            json.dump(data, f)

    def test_cli_category_takes_priority(self):
        self._write_pull_result()
        result = error_category.resolve_error_category(
            'key1', self.pr_path, cli_category='type_conversion')
        self.assertEqual(result, 'type_conversion')

    def test_lookup_from_build_breaks(self):
        self._write_pull_result(build_breaks=[
            {'uniqueLookup': 'BB;toolbar_view.obj',
             'build_target_hint': {'error_category': 'missing_include'}},
        ])
        result = error_category.resolve_error_category(
            'BB;toolbar_view.obj', self.pr_path)
        self.assertEqual(result, 'missing_include')

    def test_lookup_from_test_failures(self):
        self._write_pull_result(test_failures=[
            {'uniqueLookup': 'TF;BrowserTest.Foo',
             'build_target_hint': {'error_category': 'assertion_failure'}},
        ])
        result = error_category.resolve_error_category(
            'TF;BrowserTest.Foo', self.pr_path)
        self.assertEqual(result, 'assertion_failure')

    def test_case_insensitive_lookup(self):
        self._write_pull_result(build_breaks=[
            {'uniqueLookup': 'BB;ToolBar_View.OBJ',
             'build_target_hint': {'error_category': 'link_error'}},
        ])
        result = error_category.resolve_error_category(
            'bb;toolbar_view.obj', self.pr_path)
        self.assertEqual(result, 'link_error')

    def test_lookup_prefers_normalized_key_when_present(self):
        self._write_pull_result(build_breaks=[
            {'uniqueLookup': 'BB;ToolBar View.OBJ',
             'uniqueLookupNormalized': 'bb;toolbar_view.obj',
             'build_target_hint': {'error_category': 'missing_include'}},
        ])
        result = error_category.resolve_error_category(
            'BB;Toolbar_View.obj', self.pr_path)
        self.assertEqual(result, 'missing_include')

    def test_unknown_key_returns_unknown(self):
        self._write_pull_result(build_breaks=[
            {'uniqueLookup': 'BB;other.obj',
             'build_target_hint': {'error_category': 'type_conversion'}},
        ])
        result = error_category.resolve_error_category(
            'BB;nonexistent.obj', self.pr_path)
        self.assertEqual(result, 'unknown')

    def test_missing_file_returns_unknown(self):
        result = error_category.resolve_error_category(
            'key1', '/nonexistent/pull_result.json')
        self.assertEqual(result, 'unknown')

    def test_cache_is_populated(self):
        self._write_pull_result(build_breaks=[
            {'uniqueLookup': 'BB;foo.obj',
             'build_target_hint': {'error_category': 'format_check'}},
        ])
        # First call populates cache
        error_category.resolve_error_category('BB;foo.obj', self.pr_path)
        self.assertIn(self.pr_path, error_category._category_cache)

    def test_cache_invalidation_on_file_change(self):
        """After file changes, cache should return updated data when re-loaded."""
        self._write_pull_result(build_breaks=[
            {'uniqueLookup': 'BB;foo.obj',
             'build_target_hint': {'error_category': 'old_cat'}},
        ])
        result1 = error_category.resolve_error_category('BB;foo.obj', self.pr_path)
        self.assertEqual(result1, 'old_cat')

        # Clear cache and write new data
        error_category._category_cache.clear()
        self._write_pull_result(build_breaks=[
            {'uniqueLookup': 'BB;foo.obj',
             'build_target_hint': {'error_category': 'new_cat'}},
        ])
        result2 = error_category.resolve_error_category('BB;foo.obj', self.pr_path)
        self.assertEqual(result2, 'new_cat')


if __name__ == '__main__':
    unittest.main()
