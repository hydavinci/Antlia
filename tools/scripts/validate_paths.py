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

# Ensure sibling modules are importable
sys.path.insert(0, os.path.dirname(__file__))
from path_utils import validate_file_paths, load_path_config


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

    allowed_ext, blocked_patterns = load_path_config(config)
    ok, err = validate_file_paths(files, args.repo_root, allowed_ext, blocked_patterns)

    if ok:
        print('ok')
    else:
        print(err, file=sys.stderr)
        print(err)
        sys.exit(1)


if __name__ == '__main__':
    main()
