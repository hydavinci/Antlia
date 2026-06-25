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

    def test_shared_fixture_matches_javascript_contract(self):
        fixture_path = os.path.join(
            os.path.dirname(__file__), '..', 'fixtures', 'classify_pull_result_fixture.json'
        )
        with open(fixture_path) as f:
            fixture = json.load(f)

        actual = []
        for item in fixture['items']:
            actual.append({
                'uniqueLookupNormalized': item['uniqueLookup'].lower(),
                'build_target_hint': classify_pull_result.extract_target_hint(
                    item, fixture['errorCategories']
                ),
            })

        self.assertEqual(actual, fixture['expectedHints'])

    def test_classify_item_includes_required_contract_fields(self):
        fixture_path = os.path.join(
            os.path.dirname(__file__), '..', 'fixtures', 'classify_pull_result_fixture.json'
        )
        with open(fixture_path) as f:
            fixture = json.load(f)

        classified = classify_pull_result.classify_item(
            fixture['items'][0],
            build_id_to_def={'42': '900'},
            def_map={'900': 'Blocking'},
            current_platform='windows',
            error_categories=fixture['errorCategories'],
        )

        self.assertEqual(classified['uniqueLookup'], 'Build;Toolbar_View.obj')
        self.assertEqual(classified['uniqueLookupNormalized'], 'build;toolbar_view.obj')
        self.assertEqual(classified['pipeline_group'], 'Blocking')
        self.assertTrue(classified['platform_match'])
        self.assertEqual(classified['build_target_hint'], fixture['expectedHints'][0]['build_target_hint'])
        self.assertEqual(classified['raw'], fixture['items'][0])


class TestPumpResponseItems(unittest.TestCase):
    """Test raw PumpUI response normalization."""

    def test_extract_items_accepts_envelope(self):
        self.assertEqual(
            classify_pull_result.extract_items({'items': [{'uniqueLookup': 'A'}]}, 'bb'),
            [{'uniqueLookup': 'A'}],
        )

    def test_extract_items_accepts_bare_array(self):
        self.assertEqual(
            classify_pull_result.extract_items([{'uniqueLookup': 'A'}], 'tf'),
            [{'uniqueLookup': 'A'}],
        )

    def test_extract_items_rejects_missing_items_key(self):
        with self.assertRaises(ValueError):
            classify_pull_result.extract_items({'value': []}, 'bb')


if __name__ == '__main__':
    unittest.main()
