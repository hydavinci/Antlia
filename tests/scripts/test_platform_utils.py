"""Tests for platform_utils.py platform mapping helpers."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'scripts'))
import platform_utils


class TestPlatformPrefixMap(unittest.TestCase):
    """Test that PLATFORM_PREFIX_MAP loads correctly from platform-map.json."""

    def test_map_is_loaded(self):
        self.assertIsInstance(platform_utils.PLATFORM_PREFIX_MAP, dict)
        self.assertGreater(len(platform_utils.PLATFORM_PREFIX_MAP), 0)

    def test_contains_core_platforms(self):
        m = platform_utils.PLATFORM_PREFIX_MAP
        self.assertEqual(m['win'], 'windows')
        self.assertEqual(m['windows'], 'windows')
        self.assertEqual(m['mac'], 'mac')
        self.assertEqual(m['macos'], 'mac')
        self.assertEqual(m['linux'], 'linux')
        self.assertEqual(m['android'], 'android')
        self.assertEqual(m['ios'], 'ios')

    def test_chromeos_maps_to_linux(self):
        self.assertEqual(platform_utils.PLATFORM_PREFIX_MAP['chromeos'], 'linux')

    def test_matches_json_file(self):
        """Verify loaded map matches the JSON file exactly."""
        map_path = os.path.join(
            os.path.dirname(__file__), '..', '..', 'tools', 'platform-map.json'
        )
        with open(map_path) as f:
            expected = json.load(f)['platformPrefixMap']
        self.assertEqual(platform_utils.PLATFORM_PREFIX_MAP, expected)


class TestPlatformMapper(unittest.TestCase):
    """Test platform_mapper() function."""

    def test_exact_match(self):
        self.assertEqual(platform_utils.platform_mapper('windows'), 'windows')
        self.assertEqual(platform_utils.platform_mapper('linux'), 'linux')
        self.assertEqual(platform_utils.platform_mapper('mac'), 'mac')

    def test_prefix_match(self):
        self.assertEqual(platform_utils.platform_mapper('Windows_x64'), 'windows')
        self.assertEqual(platform_utils.platform_mapper('Mac_arm64'), 'mac')
        self.assertEqual(platform_utils.platform_mapper('Linux_x86'), 'linux')

    def test_case_insensitive(self):
        self.assertEqual(platform_utils.platform_mapper('WINDOWS'), 'windows')
        self.assertEqual(platform_utils.platform_mapper('MacOS'), 'mac')
        self.assertEqual(platform_utils.platform_mapper('LINUX'), 'linux')

    def test_chromeos_maps_to_linux(self):
        self.assertEqual(platform_utils.platform_mapper('ChromeOS_x64'), 'linux')
        self.assertEqual(platform_utils.platform_mapper('chromeos'), 'linux')

    def test_android_and_ios(self):
        self.assertEqual(platform_utils.platform_mapper('Android_arm'), 'android')
        self.assertEqual(platform_utils.platform_mapper('iOS_arm64'), 'ios')

    def test_unknown_platform(self):
        self.assertEqual(platform_utils.platform_mapper('UnknownOS'), 'unknown')
        self.assertEqual(platform_utils.platform_mapper('fuchsia'), 'unknown')

    def test_empty_string(self):
        self.assertEqual(platform_utils.platform_mapper(''), 'unknown')

    def test_none_input(self):
        self.assertEqual(platform_utils.platform_mapper(None), 'unknown')

    def test_win_prefix(self):
        """Ensure 'win' prefix matches before 'windows' full match."""
        self.assertEqual(platform_utils.platform_mapper('win32'), 'windows')
        self.assertEqual(platform_utils.platform_mapper('WinRT'), 'windows')


if __name__ == '__main__':
    unittest.main()
