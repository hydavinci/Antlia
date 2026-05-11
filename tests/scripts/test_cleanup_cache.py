"""Tests for cleanup_cache.py eviction logic."""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'scripts'))
import cleanup_cache


class TestSemanticCacheCleanup(unittest.TestCase):
    """Test TTL and quota-based cache eviction."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.cache_dir = os.path.join(self.tmpdir, 'cache')
        os.makedirs(self.cache_dir)

    def test_expired_entries_removed(self):
        # Create a file with old mtime
        path = os.path.join(self.cache_dir, 'old.json')
        with open(path, 'w') as f:
            f.write('{}')
        old_time = time.time() - 3600  # 1 hour ago
        os.utime(path, (old_time, old_time))

        cleanup_cache.cleanup_semantic_cache(self.cache_dir, ttl_minutes=30, quota_mb=100)
        self.assertFalse(os.path.exists(path))

    def test_fresh_entries_kept(self):
        path = os.path.join(self.cache_dir, 'fresh.json')
        with open(path, 'w') as f:
            f.write('{}')
        # File just created, should survive TTL check

        cleanup_cache.cleanup_semantic_cache(self.cache_dir, ttl_minutes=30, quota_mb=100)
        self.assertTrue(os.path.exists(path))

    def test_nonexistent_dir_no_error(self):
        # Should not raise
        cleanup_cache.cleanup_semantic_cache('/nonexistent/dir', ttl_minutes=30, quota_mb=100)


class TestFixKnowledgeCleanup(unittest.TestCase):
    """Test fix knowledge base trimming."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.kb_path = os.path.join(self.tmpdir, 'fix_knowledge.json')

    def test_caps_at_max_patterns(self):
        patterns = [
            {'error_category': f'cat_{i}', 'fix_summary': f'fix {i}',
             'success_count': i, 'last_used': time.time()}
            for i in range(10)
        ]
        with open(self.kb_path, 'w') as f:
            json.dump({'patterns': patterns}, f)

        cleanup_cache.cleanup_fix_knowledge(self.kb_path, max_patterns=5)

        with open(self.kb_path) as f:
            result = json.load(f)
        self.assertEqual(len(result['patterns']), 5)
        # Should keep highest success_count (5-9)
        counts = [p['success_count'] for p in result['patterns']]
        self.assertEqual(sorted(counts, reverse=True), counts)

    def test_evicts_old_entries(self):
        old_time = time.time() - 86400 * 60  # 60 days ago
        patterns = [
            {'error_category': 'old', 'fix_summary': 'old fix',
             'success_count': 10, 'last_used': old_time},
            {'error_category': 'new', 'fix_summary': 'new fix',
             'success_count': 1, 'last_used': time.time()},
        ]
        with open(self.kb_path, 'w') as f:
            json.dump({'patterns': patterns}, f)

        cleanup_cache.cleanup_fix_knowledge(self.kb_path, max_patterns=50, max_age_days=30)

        with open(self.kb_path) as f:
            result = json.load(f)
        self.assertEqual(len(result['patterns']), 1)
        self.assertEqual(result['patterns'][0]['error_category'], 'new')

    def test_missing_file_no_error(self):
        cleanup_cache.cleanup_fix_knowledge('/nonexistent/path.json', max_patterns=50)


if __name__ == '__main__':
    unittest.main()
