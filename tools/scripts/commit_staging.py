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
    parser.add_argument('--update-knowledge', action='store_true',
                        help='Also update fix_knowledge.json after validation (saves a vpython3 cold start)')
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

    # 2. Check git diff (single call for file list + stats)
    try:
        numstat_output = subprocess.check_output(
            ['git', 'diff', '--numstat'], cwd=args.repo_root,
            text=True, stderr=subprocess.DEVNULL
        ).strip()
    except Exception:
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

    # 6. Diff stats already computed in step 2 (single git diff --numstat call)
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

    # Optional: update fix knowledge base in-process (saves ~500ms vpython3 cold start)
    if args.update_knowledge:
        try:
            kb_path = os.path.join(args.repo_root, '.antlia', 'cache', 'fix_knowledge.json')
            lock_path = kb_path + '.lock'

            # Acquire simple file lock
            deadline = time.time() + 10.0
            locked = False
            while time.time() < deadline:
                try:
                    fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                    os.write(fd, str(os.getpid()).encode())
                    os.close(fd)
                    locked = True
                    break
                except FileExistsError:
                    try:
                        if time.time() - os.path.getmtime(lock_path) > 60:
                            os.remove(lock_path)
                            continue
                    except OSError:
                        pass
                    time.sleep(0.2)

            if locked:
                try:
                    kb = {'patterns': []}
                    if os.path.exists(kb_path):
                        try:
                            with open(kb_path) as f:
                                kb = json.load(f)
                        except Exception:
                            kb = {'patterns': []}

                    # Deduplicate: same error_category + fix_summary → increment
                    merged = False
                    for p in kb['patterns']:
                        if (p.get('error_category') == error_category and
                                p.get('fix_summary') == fix_summary):
                            p['success_count'] = p.get('success_count', 1) + 1
                            p['last_used'] = time.time()
                            new_sample = (notes.get('error_output', '') or '')[:100]
                            if len(new_sample) > len(p.get('error_sample', '')):
                                p['error_sample'] = new_sample
                            merged = True
                            break

                    if not merged:
                        kb['patterns'].append({
                            'error_category': error_category,
                            'error_sample': (notes.get('error_output', '') or '')[:100],
                            'fix_summary': fix_summary,
                            'files_changed': files_changed,
                            'approach': notes.get('approach', ''),
                            'success_count': 1,
                        })

                    kb['patterns'].sort(key=lambda x: x.get('success_count', 0), reverse=True)
                    kb['patterns'] = kb['patterns'][:50]

                    os.makedirs(os.path.dirname(kb_path), exist_ok=True)
                    with open(kb_path, 'w') as f:
                        json.dump(kb, f, indent=2)
                finally:
                    try:
                        os.remove(lock_path)
                    except OSError:
                        pass
        except Exception as e:
            print(f'# fix_knowledge update skipped: {e}', file=sys.stderr)


if __name__ == '__main__':
    main()
