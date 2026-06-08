"""Tests for knowledge_utils.py fix knowledge merge logic."""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'scripts'))
from knowledge_utils import merge_fix_pattern, MAX_KB_PATTERNS, ERROR_SAMPLE_MAX_LEN


class TestMergeFixPattern(unittest.TestCase):
    """Test fix pattern merging and deduplication."""

    def test_new_pattern_added(self):
        kb = {'patterns': []}
        notes = {'error_output': 'some error', 'approach': 'added include'}
        merge_fix_pattern(kb, 'missing_include', 'added missing #include', notes, ['foo.cc'])

        self.assertEqual(len(kb['patterns']), 1)
        self.assertEqual(kb['patterns'][0]['error_category'], 'missing_include')
        self.assertEqual(kb['patterns'][0]['fix_summary'], 'added missing #include')
        self.assertEqual(kb['patterns'][0]['success_count'], 1)
        self.assertEqual(kb['patterns'][0]['files_changed'], ['foo.cc'])

    def test_duplicate_pattern_increments_count(self):
        kb = {'patterns': [
            {'error_category': 'missing_include', 'fix_summary': 'add include',
             'success_count': 3, 'error_sample': 'short'},
        ]}
        notes = {'error_output': 'a longer error message here', 'approach': 'same'}
        merge_fix_pattern(kb, 'missing_include', 'add include', notes)

        self.assertEqual(len(kb['patterns']), 1)
        self.assertEqual(kb['patterns'][0]['success_count'], 4)
        self.assertIn('last_used', kb['patterns'][0])

    def test_duplicate_updates_error_sample_if_longer(self):
        kb = {'patterns': [
            {'error_category': 'type_conversion', 'fix_summary': 'cast',
             'success_count': 1, 'error_sample': 'err'},
        ]}
        notes = {'error_output': 'a much longer error output string'}
        merge_fix_pattern(kb, 'type_conversion', 'cast', notes)

        self.assertEqual(kb['patterns'][0]['error_sample'], 'a much longer error output string')

    def test_different_category_creates_new_pattern(self):
        kb = {'patterns': [
            {'error_category': 'missing_include', 'fix_summary': 'add include',
             'success_count': 1},
        ]}
        notes = {'error_output': 'err'}
        merge_fix_pattern(kb, 'type_conversion', 'add cast', notes)

        self.assertEqual(len(kb['patterns']), 2)

    def test_caps_at_max_patterns(self):
        kb = {'patterns': [
            {'error_category': f'cat_{i}', 'fix_summary': f'fix_{i}',
             'success_count': i}
            for i in range(MAX_KB_PATTERNS)
        ]}
        notes = {'error_output': 'err'}
        merge_fix_pattern(kb, 'new_category', 'new fix', notes)

        self.assertEqual(len(kb['patterns']), MAX_KB_PATTERNS)
        # New pattern has success_count=1, should be evicted (lowest)
        counts = [p['success_count'] for p in kb['patterns']]
        self.assertNotIn(0, counts)  # Lowest old pattern should be evicted too if new one kept

    def test_sorts_by_success_count_descending(self):
        kb = {'patterns': []}
        notes = {'error_output': 'err'}
        merge_fix_pattern(kb, 'a', 'fix_a', notes)
        merge_fix_pattern(kb, 'b', 'fix_b', notes)
        merge_fix_pattern(kb, 'b', 'fix_b', notes)  # count=2
        merge_fix_pattern(kb, 'c', 'fix_c', notes)

        counts = [p['success_count'] for p in kb['patterns']]
        self.assertEqual(counts, sorted(counts, reverse=True))

    def test_error_sample_truncated(self):
        long_error = 'x' * 500
        kb = {'patterns': []}
        notes = {'error_output': long_error}
        merge_fix_pattern(kb, 'cat', 'fix', notes)

        self.assertLessEqual(len(kb['patterns'][0]['error_sample']), ERROR_SAMPLE_MAX_LEN)

    def test_files_changed_from_notes_fallback(self):
        kb = {'patterns': []}
        notes = {'error_output': 'err', 'files_changed': ['a.cc', 'b.h']}
        merge_fix_pattern(kb, 'cat', 'fix', notes, files_changed=None)

        self.assertEqual(kb['patterns'][0]['files_changed'], ['a.cc', 'b.h'])

    def test_empty_error_output(self):
        kb = {'patterns': []}
        notes = {}
        merge_fix_pattern(kb, 'cat', 'fix', notes)

        self.assertEqual(kb['patterns'][0]['error_sample'], '')


if __name__ == '__main__':
    unittest.main()
