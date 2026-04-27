"""Batch validate file paths for safety before committing.

Usage:
    vpython3 ${PLUGIN_TOOLS}/scripts/validate_paths.py \
        --files '["file1.cc","file2.h"]' --config <path> --repo-root <path>

Returns: 'ok' on success, 'PATH_VIOLATION: ...' or 'BLOCKED_EXT: ...' on failure (exit 1).
Validates all files in one vpython3 invocation to avoid per-file cold start overhead.
"""
import argparse
import json
import os
import sys
from typing import List


def main() -> None:
    """Validate all file paths against repo boundary, symlink, extension, and pattern rules."""
    parser = argparse.ArgumentParser(description='Batch validate file paths')
    parser.add_argument('--files', required=True, help='JSON array of file paths')
    parser.add_argument('--config', required=True, help='Path to antlia-config.json')
    parser.add_argument('--repo-root', required=True, help='Repo root path')
    args = parser.parse_args()

    try:
        files: List[str] = json.loads(args.files)
    except (json.JSONDecodeError, TypeError) as e:
        msg = f'PATH_VIOLATION: invalid files JSON: {e}'
        print(msg, file=sys.stderr)
        print(msg)
        sys.exit(1)

    if not files:
        print('ok')
        return

    try:
        with open(args.config) as f:
            config = json.load(f)
    except Exception:
        config = {}

    allowed_ext = config.get('fixer', {}).get('allowedFileExtensions', [])
    blocked_patterns = config.get('fixer', {}).get('blockedFilePatterns', [])
    repo_real = os.path.realpath(args.repo_root)

    for file_path in files:
        if not file_path:
            msg = 'PATH_VIOLATION: empty file path'
            print(msg, file=sys.stderr)
            print(msg)
            sys.exit(1)

        full_path = os.path.join(args.repo_root, file_path)

        # Resolve and check repo boundary
        try:
            real_path = os.path.realpath(full_path)
        except Exception:
            real_path = full_path

        if not (real_path == repo_real or real_path.startswith(repo_real + os.sep)):
            msg = f'PATH_VIOLATION: {file_path} is outside repo root'
            print(msg, file=sys.stderr)
            print(msg)
            sys.exit(1)

        # Reject symlinks
        if os.path.islink(full_path):
            msg = f'PATH_VIOLATION: {file_path} is a symlink'
            print(msg, file=sys.stderr)
            print(msg)
            sys.exit(1)

        # Extension whitelist
        _, ext = os.path.splitext(file_path)
        if ext and allowed_ext and ext not in allowed_ext:
            msg = f'BLOCKED_EXT: {ext}'
            print(msg, file=sys.stderr)
            print(msg)
            sys.exit(1)

        # Blocked patterns
        basename = os.path.basename(file_path)
        for pattern in blocked_patterns:
            if pattern in basename:
                msg = f'BLOCKED_PATTERN: {pattern} in {file_path}'
                print(msg, file=sys.stderr)
                print(msg)
                sys.exit(1)

    print('ok')


if __name__ == '__main__':
    main()
