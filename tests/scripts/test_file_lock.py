"""Tests for file_lock.py file-based locking."""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'scripts'))
from file_lock import FileLock, STALE_LOCK_AGE


class TestFileLock(unittest.TestCase):
    """Test file-based locking with stale lock detection."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.target = os.path.join(self.tmpdir, 'test.json')
        self.lock_path = self.target + '.lock'
        with open(self.target, 'w') as f:
            f.write('{}')

    def test_acquire_and_release(self):
        lock = FileLock(self.target, timeout=5.0)
        self.assertTrue(lock.acquire())
        self.assertTrue(os.path.exists(self.lock_path))
        lock.release()
        self.assertFalse(os.path.exists(self.lock_path))

    def test_context_manager(self):
        with FileLock(self.target) as locked:
            self.assertTrue(locked)
            self.assertTrue(os.path.exists(self.lock_path))
        # After context exit, lock should be released
        self.assertFalse(os.path.exists(self.lock_path))

    def test_lock_contention_fails_fast(self):
        # Pre-create a lock file (simulates another process holding it)
        with open(self.lock_path, 'w') as f:
            f.write('12345')

        lock = FileLock(self.target, timeout=0.5)
        start = time.time()
        result = lock.acquire()
        elapsed = time.time() - start

        self.assertFalse(result)
        self.assertGreaterEqual(elapsed, 0.4)  # Should wait near timeout

    def test_stale_lock_detected(self):
        # Create a lock file with old mtime
        with open(self.lock_path, 'w') as f:
            f.write('12345')
        old_time = time.time() - STALE_LOCK_AGE - 10
        os.utime(self.lock_path, (old_time, old_time))

        lock = FileLock(self.target, timeout=5.0)
        result = lock.acquire()
        self.assertTrue(result)
        lock.release()

    def test_lock_file_contains_pid(self):
        lock = FileLock(self.target, timeout=5.0)
        lock.acquire()
        with open(self.lock_path) as f:
            content = f.read()
        self.assertEqual(content, str(os.getpid()))
        lock.release()

    def test_double_release_no_error(self):
        lock = FileLock(self.target, timeout=5.0)
        lock.acquire()
        lock.release()
        # Second release should be a no-op, not an error
        lock.release()

    def test_release_without_acquire(self):
        lock = FileLock(self.target, timeout=5.0)
        # Should be a no-op
        lock.release()


if __name__ == '__main__':
    unittest.main()
