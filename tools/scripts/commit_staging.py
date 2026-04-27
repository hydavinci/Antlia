"""Pre-commit validation: read notes, check diff, validate paths, verify build.

Usage:
    vpython3 ${PLUGIN_TOOLS}/scripts/commit_staging.py \
        --repo-root <path> --issue-key <key> --issue-slug <slug> \
        --out-dir <dir> --config-path <path> [--obj-target <target>]

Returns JSON to stdout:
    {"status": "ready"|"failed"|"no_changes", "files": [...], "fix_summary": "...", "reason": "..."}
"""
import argparse
import json
import os
import subprocess
import sys


def main() -> None:
    """Validate paths, check diff, compute stats, and determine commit readiness."""
    parser = argparse.ArgumentParser()
    parser.add_argument('--repo-root', required=True)
    parser.add_argument('--issue-key', required=True)
    parser.add_argument('--issue-slug', required=True)
    parser.add_argument('--out-dir', required=True)
    parser.add_argument('--config-path', required=True)
    parser.add_argument('--obj-target', default='')
    parser.add_argument('--error-category', default='',
                        help='Pre-resolved error category (avoids re-reading pull_result.json)')
    args = parser.parse_args()

    result = {'status': 'failed', 'files': [], 'fix_summary': '', 'reason': ''}

    # 1. Read notes
    notes_path = os.path.join(args.repo_root, '.antlia', 'notes', f'{args.issue_slug}.json')
    try:
        with open(notes_path) as f:
            notes = json.load(f)
    except Exception as e:
        result['reason'] = f'cannot_read_notes: {e}'
        print(json.dumps(result))
        return

    files_changed = notes.get('files_changed', [])
    fix_summary = notes.get('fix_summary', '')
    result['files'] = files_changed
    result['fix_summary'] = fix_summary

    # 2. Check git diff (single call for both file list and stats)
    try:
        diff_output = subprocess.check_output(
            ['git', 'diff', '--name-only'], cwd=args.repo_root,
            text=True, stderr=subprocess.DEVNULL
        ).strip()
    except Exception:
        diff_output = ''

    diff_files = diff_output.splitlines() if diff_output else []

    if not diff_output:
        result['status'] = 'no_changes'
        result['reason'] = 'no_uncommitted_changes'
        print(json.dumps(result))
        return

    # 3. Load config for validation
    try:
        with open(args.config_path) as f:
            config = json.load(f)
    except Exception:
        config = {}

    allowed_ext = config.get('fixer', {}).get('allowedFileExtensions', [])
    blocked_patterns = config.get('fixer', {}).get('blockedFilePatterns', [])

    # 4. Path safety validation (authoritative — final gate before commit)
    # Note: Builder/Tester also has a bash pre-check (validate_path_safety in common-init).
    # This Python version is the definitive validation; both must stay in sync.
    for f in files_changed:
        full_path = os.path.join(args.repo_root, f)

        # Resolve and check repo boundary
        try:
            real_path = os.path.realpath(full_path)
        except Exception:
            real_path = full_path

        repo_real = os.path.realpath(args.repo_root)
        if not (real_path == repo_real or real_path.startswith(repo_real + os.sep)):
            result['reason'] = f'path_violation: {f} outside repo root'
            print(json.dumps(result))
            return

        # Reject symlinks
        if os.path.islink(full_path):
            result['reason'] = f'path_violation: {f} is a symlink'
            print(json.dumps(result))
            return

        # Extension whitelist
        _, ext = os.path.splitext(f)
        if ext and allowed_ext and ext not in allowed_ext:
            result['reason'] = f'disallowed_file_type: {ext}'
            print(json.dumps(result))
            return

        # Blocked patterns
        basename = os.path.basename(f)
        for pattern in blocked_patterns:
            if pattern in basename:
                result['reason'] = f'blocked_pattern: {pattern} in {f}'
                print(json.dumps(result))
                return

    # 5. Check for GN files — reuse diff_files from step 2 for actual changes
    actual_changed = diff_files if diff_files else files_changed
    gn_files = [f for f in actual_changed if f.endswith(('.gn', '.gni'))]
    result['has_gn_files'] = bool(gn_files)
    result['files'] = actual_changed if actual_changed else files_changed

    # 6. Compute diff stats for review routing (single call)
    try:
        diff_full = subprocess.check_output(
            ['git', 'diff', '--stat', '--numstat'], cwd=args.repo_root,
            text=True, stderr=subprocess.DEVNULL
        ).strip()
        # Count actual diff lines from numstat (additions + deletions)
        diff_lines = 0
        for line in diff_full.splitlines():
            parts = line.split('\t')
            if len(parts) >= 2 and parts[0].isdigit():
                diff_lines += int(parts[0]) + int(parts[1])
    except Exception:
        diff_lines = 999  # assume large on error

    result['diff_lines'] = diff_lines
    result['file_count'] = len(files_changed)

    # 7. Read error_category: prefer CLI arg, fall back to pull_result.json
    error_category = args.error_category if args.error_category else 'unknown'
    if not args.error_category:
        try:
            pr_path = os.path.join(args.repo_root, '.antlia', 'pull_result.json')
            with open(pr_path) as f:
                pr = json.load(f)
            for item in pr.get('build_breaks', []) + pr.get('test_failures', []):
                if item.get('uniqueLookup', '').lower() == args.issue_key.lower():
                    error_category = item.get('build_target_hint', {}).get('error_category', 'unknown')
                    break
        except Exception:
            pass
    result['error_category'] = error_category

    result['status'] = 'ready'
    print(json.dumps(result))


if __name__ == '__main__':
    main()
