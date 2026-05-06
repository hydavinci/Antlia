"""Shared file-based locking for Antlia scripts.

Provides a context manager for simple file-based locking with stale lock detection.
Used by commit_staging.py and update_fix_knowledge.py to prevent concurrent writes
to fix_knowledge.json.

Usage:
    from file_lock import FileLock

    with FileLock(path) as locked:
        if locked:
            # do work
        else:
            print('Could not acquire lock')
"""
import os
import time

# Lock timing constants
LOCK_TIMEOUT: float = 10.0
STALE_LOCK_AGE: float = 60.0
LOCK_POLL_INTERVAL: float = 0.2


class FileLock:
    """Simple file-based lock using O_CREAT|O_EXCL with stale lock detection.

    Usage as context manager:
        with FileLock('/path/to/file.json') as locked:
            if locked:
                # safely read/write the file
    """

    def __init__(self, target_path: str, timeout: float = LOCK_TIMEOUT):
        self._lock_path = target_path + '.lock'
        self._timeout = timeout
        self._locked = False

    def acquire(self) -> bool:
        """Attempt to acquire the lock within the timeout period."""
        deadline = time.time() + self._timeout
        while time.time() < deadline:
            try:
                fd = os.open(self._lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, str(os.getpid()).encode())
                finally:
                    os.close(fd)
                self._locked = True
                return True
            except FileExistsError:
                # Check if lock is stale
                try:
                    if time.time() - os.path.getmtime(self._lock_path) > STALE_LOCK_AGE:
                        os.remove(self._lock_path)
                        continue
                except OSError:
                    pass
                time.sleep(LOCK_POLL_INTERVAL)
        return False

    def release(self) -> None:
        """Release the lock by removing the lock file."""
        if self._locked:
            try:
                os.remove(self._lock_path)
            except OSError:
                pass
            self._locked = False

    def __enter__(self) -> bool:
        return self.acquire()

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.release()
