"""Pre-commit validation and optional post-commit knowledge base update.

Usage:
    vpython3 ${PLUGIN_TOOLS}/scripts/commit_staging.py \
        --repo-root <path> --issue-key <key> --issue-slug <slug> \
        --out-dir <dir> --config-path <path> [--obj-target <target>] \
        [--update-knowledge]

Returns JSON to stdout:
    {"status": "ready"|"failed"|"no_changes", "files": [...], "fix_summary": "...", "reason": "..."}

With --update-knowledge: also updates .antlia/cache/fix_knowledge.json after
printing the result (saves a separate vpython3 cold start for update_fix_knowledge.py).
"""
import argparse
import json
import os
import subprocess
import sys
import time

# Ensure sibling modules are importable
sys.path.insert(0, os.path.dirname(__file__))
from path_utils import validate_file_paths, load_path_config, sanitize_slug
from file_lock import FileLock
from error_category import resolve_error_category

# Constants
MAX_KB_PATTERNS = 50
ERROR_SAMPLE_MAX_LEN = 100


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
    parser.add_argument('--diff-lines', type=int, default=-1,
                        help='Pre-computed diff line count from review routing (skips git diff)')
    parser.add_argument('--file-count', type=int, default=-1,
                        help='Pre-computed changed file count from review routing (skips git diff)')
    parser.add_argument('--update-knowledge', action='store_true',
                        help='Also update fix_knowledge.json after validation (saves a vpython3 cold start)')
    args = parser.parse_args()

    result = {'status': 'failed', 'files': [], 'fix_summary': '', 'reason': ''}

    # Validate slug safety
    slug_ok, slug_err = sanitize_slug(args.issue_slug)
    if not slug_ok:
        result['reason'] = f'invalid_slug: {slug_err}'
        print(json.dumps(result))
        return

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

    # 2. Check git diff — use pre-computed stats if available (saves 50-150ms)
    if args.diff_lines >= 0 and args.file_count >= 0 and files_changed:
        # Trust pre-computed stats from review routing; still need to verify changes exist
        try:
            status_output = subprocess.check_output(
                ['git', 'status', '--porcelain'], cwd=args.repo_root,
                text=True, stderr=subprocess.DEVNULL
            ).strip()
        except Exception:
            status_output = ''
        if not status_output:
            result['status'] = 'no_changes'
            result['reason'] = 'no_uncommitted_changes'
            print(json.dumps(result))
            return
        diff_files = files_changed
        diff_lines = args.diff_lines
    else:
        # Fallback: compute from git diff
        try:
            numstat_output = subprocess.check_output(
                ['git', 'diff', '--numstat'], cwd=args.repo_root,
                text=True, stderr=subprocess.DEVNULL
            ).strip()
        except Exception as e:
            print(f'Warning: git diff failed: {e}', file=sys.stderr)
            numstat_output = ''

        diff_files = []
        diff_lines = 0
        if numstat_output:
            for line in numstat_output.splitlines():
                parts = line.split('\t')
                if len(parts) >= 3:
                    if parts[0].isdigit() and parts[1].isdigit():
                        diff_lines += int(parts[0]) + int(parts[1])
                    diff_files.append(parts[2])

        if not numstat_output:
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

    allowed_ext, blocked_patterns = load_path_config(config)

    # 4. Path safety validation (authoritative — final gate before commit)
    ok, err = validate_file_paths(files_changed, args.repo_root, allowed_ext, blocked_patterns)
    if not ok:
        result['reason'] = err
        print(json.dumps(result))
        return

    # 5. Check for GN files — reuse diff_files from step 2 for actual changes
    actual_changed = diff_files if diff_files else files_changed
    gn_files = [f for f in actual_changed if f.endswith(('.gn', '.gni'))]
    result['has_gn_files'] = bool(gn_files)
    result['files'] = actual_changed if actual_changed else files_changed

    # 6. Diff stats already computed in step 2 (single git diff --numstat call)
    result['diff_lines'] = diff_lines
    result['file_count'] = len(files_changed)

    # 7. Resolve error_category
    pr_path = os.path.join(args.repo_root, '.antlia', 'pull_result.json')
    error_category = resolve_error_category(args.issue_key, pr_path, args.error_category)
    result['error_category'] = error_category

    result['status'] = 'ready'
    print(json.dumps(result))

    # Optional: update fix knowledge base in-process (saves ~500ms vpython3 cold start)
    if args.update_knowledge:
        _update_knowledge(args, notes, files_changed, fix_summary, error_category)


def _update_knowledge(args, notes, files_changed, fix_summary, error_category):
    """Update fix_knowledge.json with the successful fix pattern."""
    try:
        kb_path = os.path.join(args.repo_root, '.antlia', 'cache', 'fix_knowledge.json')

        with FileLock(kb_path) as locked:
            if not locked:
                print('Warning: Could not acquire lock for fix_knowledge.json', file=sys.stderr)
                return

            kb = {'patterns': []}
            if os.path.exists(kb_path):
                try:
                    with open(kb_path) as f:
                        kb = json.load(f)
                except Exception:
                    kb = {'patterns': []}

            # Deduplicate: same error_category + fix_summary -> increment
            merged = False
            for p in kb['patterns']:
                if (p.get('error_category') == error_category and
                        p.get('fix_summary') == fix_summary):
                    p['success_count'] = p.get('success_count', 1) + 1
                    p['last_used'] = time.time()
                    new_sample = (notes.get('error_output', '') or '')[:ERROR_SAMPLE_MAX_LEN]
                    if len(new_sample) > len(p.get('error_sample', '')):
                        p['error_sample'] = new_sample
                    merged = True
                    break

            if not merged:
                kb['patterns'].append({
                    'error_category': error_category,
                    'error_sample': (notes.get('error_output', '') or '')[:ERROR_SAMPLE_MAX_LEN],
                    'fix_summary': fix_summary,
                    'files_changed': files_changed,
                    'approach': notes.get('approach', ''),
                    'success_count': 1,
                })

            kb['patterns'].sort(key=lambda x: x.get('success_count', 0), reverse=True)
            kb['patterns'] = kb['patterns'][:MAX_KB_PATTERNS]

            os.makedirs(os.path.dirname(kb_path), exist_ok=True)
            with open(kb_path, 'w') as f:
                json.dump(kb, f, indent=2)
    except Exception as e:
        print(f'# fix_knowledge update skipped: {e}', file=sys.stderr)


if __name__ == '__main__':
    main()
