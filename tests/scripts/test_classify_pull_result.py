"""Tests for classify_pull_result.py platform classification and error extraction."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'scripts'))
import classify_pull_result


class TestClassifyPlatform(unittest.TestCase):
    """Test platform classification logic."""

    def test_windows_match(self):
        item = {'platform': {'value': ['Windows-x64']}}
        self.assertTrue(classify_pull_result.classify_platform(item, 'windows'))

    def test_windows_no_match_on_linux(self):
        item = {'platform': {'value': ['Windows-x64']}}
        self.assertFalse(classify_pull_result.classify_platform(item, 'linux'))

    def test_mac_match(self):
        item = {'platform': {'value': ['macOS-arm64']}}
        self.assertTrue(classify_pull_result.classify_platform(item, 'mac'))

    def test_android_match(self):
        item = {'platform': {'value': ['Android-arm64']}}
        self.assertTrue(classify_pull_result.classify_platform(item, 'android'))

    def test_empty_platform_defaults_to_match(self):
        item = {'platform': {'value': []}}
        self.assertTrue(classify_pull_result.classify_platform(item, 'windows'))

    def test_missing_platform_defaults_to_match(self):
        item = {}
        self.assertTrue(classify_pull_result.classify_platform(item, 'windows'))

    def test_multi_platform(self):
        item = {'platform': {'value': ['Windows-x64', 'Linux-x64']}}
        self.assertTrue(classify_pull_result.classify_platform(item, 'windows'))
        self.assertTrue(classify_pull_result.classify_platform(item, 'linux'))
        self.assertFalse(classify_pull_result.classify_platform(item, 'mac'))


class TestExtractTargetHint(unittest.TestCase):
    """Test error category extraction."""

    def setUp(self):
        self.error_categories = {
            'type_conversion': ['cannot convert', 'conversion from'],
            'missing_include': ['no such file or directory', 'file not found'],
            'undefined_reference': ['undefined reference', 'unresolved external'],
        }

    def test_type_conversion_detected(self):
        item = {'description': "error: cannot convert 'int' to 'string'", 'target': 'foo.obj'}
        hint = classify_pull_result.extract_target_hint(item, self.error_categories)
        self.assertEqual(hint['error_category'], 'type_conversion')

    def test_undefined_reference_detected(self):
        item = {'description': 'error: undefined reference to `Foo::Bar()`', 'target': 'bar.obj'}
        hint = classify_pull_result.extract_target_hint(item, self.error_categories)
        self.assertEqual(hint['error_category'], 'undefined_reference')

    def test_unknown_category_fallback(self):
        item = {'description': 'some random error', 'target': 'baz.obj'}
        hint = classify_pull_result.extract_target_hint(item, self.error_categories)
        self.assertEqual(hint['error_category'], 'unknown')

    def test_target_from_unique_lookup(self):
        item = {'description': 'error', 'uniqueLookup': 'build;my_target.obj'}
        hint = classify_pull_result.extract_target_hint(item, self.error_categories)
        self.assertEqual(hint['target'], 'my_target.obj')

    def test_specificity_prefers_longest_match(self):
        categories = {
            'short': ['convert'],
            'long': ['cannot convert'],
        }
        item = {'description': "cannot convert type", 'target': 'x.obj'}
        hint = classify_pull_result.extract_target_hint(item, categories)
        self.assertEqual(hint['error_category'], 'long')


if __name__ == '__main__':
    unittest.main()
