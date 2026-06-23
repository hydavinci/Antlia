"""Shared path validation utilities for Antlia scripts.

Centralizes file path safety checks (repo boundary, symlinks, extension whitelist,
blocked patterns) used by commit_staging.py and validate_paths.py.

Usage:
    from path_utils import validate_file_path, validate_file_paths, sanitize_slug
"""
import os
import re
from typing import Dict, List, Tuple

# Slug must be alphanumeric, underscores, hyphens, dots only — no path traversal
_SLUG_RE = re.compile(r'^[a-zA-Z0-9_.\-]+$')


def sanitize_slug(slug: str) -> Tuple[bool, str]:
    """Validate that a slug is safe for use in file paths.

    Returns (True, '') if valid, (False, error_message) otherwise.
    """
    if not slug:
        return False, 'empty slug'
    if not _SLUG_RE.match(slug):
        return False, f'invalid slug characters: {slug!r}'
    if '..' in slug:
        return False, f'slug contains path traversal: {slug!r}'
    return True, ''


def _check_repo_boundary(real_path: str, repo_real: str) -> bool:
    """Check that real_path is inside repo_real using os.path.commonpath()."""
    try:
        common = os.path.commonpath([real_path, repo_real])
        return common == repo_real
    except ValueError:
        # Different drives on Windows
        return False


def validate_file_path(
    file_path: str,
    repo_root: str,
    allowed_ext: List[str],
    blocked_patterns: List[str],
    _repo_real: str = '',
) -> Tuple[bool, str]:
    """Validate a single file path for safety.

    Checks: non-empty, repo boundary, no symlinks, extension whitelist, blocked patterns.
    Pass _repo_real to avoid redundant os.path.realpath(repo_root) in batch calls.

    Returns (True, '') if valid, (False, error_message) otherwise.
    """
    if not file_path:
        return False, 'empty file path'

    full_path = os.path.join(repo_root, file_path)

    # Resolve and check repo boundary
    try:
        real_path = os.path.realpath(full_path)
    except Exception:
        real_path = full_path

    repo_real = _repo_real or os.path.realpath(repo_root)
    if not _check_repo_boundary(real_path, repo_real):
        return False, f'path_violation: {file_path} outside repo root'

    # Reject symlinks
    if os.path.islink(full_path):
        return False, f'path_violation: {file_path} is a symlink'

    # Blocked patterns: check the full relative path so sensitive directory
    # names (for example src/secrets/foo.cc) are blocked too.
    normalized_path = file_path.replace('\\', '/').lower()
    for pattern in blocked_patterns:
        if pattern.lower() in normalized_path:
            return False, f'blocked_pattern: {pattern} in {file_path}'

    # Extension whitelist
    _, ext = os.path.splitext(file_path)
    if ext and allowed_ext and ext not in allowed_ext:
        return False, f'disallowed_file_type: {ext}'

    return True, ''


def validate_file_paths(
    files: List[str],
    repo_root: str,
    allowed_ext: List[str],
    blocked_patterns: List[str],
) -> Tuple[bool, str]:
    """Validate multiple file paths for safety. Stops on first failure.

    Computes repo_real once and reuses it across all files to avoid
    redundant os.path.realpath() calls (saves ~1ms per file in batch).

    Returns (True, '') if all valid, (False, error_message) on first failure.
    """
    repo_real = os.path.realpath(repo_root)
    for f in files:
        ok, err = validate_file_path(f, repo_root, allowed_ext, blocked_patterns, _repo_real=repo_real)
        if not ok:
            return False, err
    return True, ''


def load_path_config(config: Dict) -> Tuple[List[str], List[str]]:
    """Extract allowed extensions and blocked patterns from config dict."""
    allowed_ext = config.get('fixer', {}).get('allowedFileExtensions', [])
    blocked_patterns = config.get('fixer', {}).get('blockedFilePatterns', [])
    return allowed_ext, blocked_patterns
