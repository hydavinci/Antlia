"""Update fix knowledge base after a successful commit.

Usage:
    vpython3 ${PLUGIN_TOOLS}/scripts/update_fix_knowledge.py \
        --repo-root <path> --issue-key <key> --issue-slug <slug>

Appends the successful fix pattern to .antlia/cache/fix_knowledge.json.
Deduplicates by error_category + fix_summary. Keeps top 50 by success_count.
Uses file locking to prevent concurrent write corruption.
"""
import argparse
import json
import os
import sys
import time


def _lock_path(kb_path: str) -> str:
    return kb_path + '.lock'


def _acquire_lock(kb_path: str, timeout: float = 10.0) -> bool:
    """Acquire a simple file-based lock. Returns True on success."""
    lock = _lock_path(kb_path)
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            # Check if lock is stale (>60s old)
            try:
                if time.time() - os.path.getmtime(lock) > 60:
                    os.remove(lock)
                    continue
            except OSError:
                pass
            time.sleep(0.2)
    return False


def _release_lock(kb_path: str) -> None:
    try:
        os.remove(_lock_path(kb_path))
    except OSError:
        pass


def main() -> None:
    """Append successful fix pattern to knowledge base, deduplicating by category+summary."""
    parser = argparse.ArgumentParser()
    parser.add_argument('--repo-root', required=True)
    parser.add_argument('--issue-key', required=True)
    parser.add_argument('--issue-slug', required=True)
    parser.add_argument('--error-category', default='',
                        help='Pre-resolved error category (avoids re-reading pull_result.json)')
    args = parser.parse_args()

    kb_path = os.path.join(args.repo_root, '.antlia', 'cache', 'fix_knowledge.json')
    notes_path = os.path.join(args.repo_root, '.antlia', 'notes', f'{args.issue_slug}.json')

    try:
        with open(notes_path) as f:
            notes = json.load(f)
    except FileNotFoundError:
        return  # No notes yet, skip silently
    except (json.JSONDecodeError, IOError) as e:
        print(f'Warning: Cannot read notes {notes_path}: {e}', file=sys.stderr)
        return

    # Load or initialize knowledge base (with file locking)
    if not _acquire_lock(kb_path):
        print('Warning: Could not acquire lock for fix_knowledge.json, skipping update',
              file=sys.stderr)
        return

    try:
        kb = {'patterns': []}
        if os.path.exists(kb_path):
            try:
                with open(kb_path) as f:
                    kb = json.load(f)
            except Exception:
                kb = {'patterns': []}

        # Read error_category: prefer CLI arg, fall back to pull_result.json
        error_category = args.error_category if args.error_category else 'unknown'
        if not args.error_category:
            try:
                pr_path = os.path.join(args.repo_root, '.antlia', 'pull_result.json')
                with open(pr_path) as f:
                    pr = json.load(f)
                for item in pr.get('build_breaks', []) + pr.get('test_failures', []):
                    if item.get('uniqueLookup', '').lower() == args.issue_key.lower():
                        error_category = item.get('build_target_hint', {}).get(
                            'error_category', 'unknown')
                        break
            except Exception:
                pass

        # Deduplicate: same error_category + fix_summary → increment success_count
        merged = False
        for p in kb['patterns']:
            if (p.get('error_category') == error_category and
                    p.get('fix_summary') == notes.get('fix_summary', '')):
                p['success_count'] = p.get('success_count', 1) + 1
                p['last_used'] = time.time()
                # Update error_sample if new one is more detailed
                new_sample = (notes.get('error_output', '') or '')[:100]
                if len(new_sample) > len(p.get('error_sample', '')):
                    p['error_sample'] = new_sample
                merged = True
                break

        if not merged:
            kb['patterns'].append({
                'error_category': error_category,
                'error_sample': (notes.get('error_output', '') or '')[:100],
                'fix_summary': notes.get('fix_summary', ''),
                'files_changed': notes.get('files_changed', []),
                'approach': notes.get('approach', ''),
                'success_count': 1,
            })

        # Keep top 50 by success_count
        kb['patterns'].sort(key=lambda x: x.get('success_count', 0), reverse=True)
        kb['patterns'] = kb['patterns'][:50]

        os.makedirs(os.path.dirname(kb_path), exist_ok=True)
        with open(kb_path, 'w') as f:
            json.dump(kb, f, indent=2)
    finally:
        _release_lock(kb_path)


if __name__ == '__main__':
    main()
