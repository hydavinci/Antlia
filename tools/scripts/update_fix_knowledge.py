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

# Ensure sibling modules are importable
sys.path.insert(0, os.path.dirname(__file__))
from file_lock import FileLock
from error_category import resolve_error_category
from path_utils import sanitize_slug

# Constants
MAX_KB_PATTERNS = 50
ERROR_SAMPLE_MAX_LEN = 100


def main() -> None:
    """Append successful fix pattern to knowledge base, deduplicating by category+summary."""
    parser = argparse.ArgumentParser()
    parser.add_argument('--repo-root', required=True)
    parser.add_argument('--issue-key', required=True)
    parser.add_argument('--issue-slug', required=True)
    parser.add_argument('--error-category', default='',
                        help='Pre-resolved error category (avoids re-reading pull_result.json)')
    args = parser.parse_args()

    # Validate slug
    slug_ok, slug_err = sanitize_slug(args.issue_slug)
    if not slug_ok:
        print(f'Warning: {slug_err}', file=sys.stderr)
        return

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
    with FileLock(kb_path) as locked:
        if not locked:
            print('Warning: Could not acquire lock for fix_knowledge.json, skipping update',
                  file=sys.stderr)
            return

        kb = {'patterns': []}
        if os.path.exists(kb_path):
            try:
                with open(kb_path) as f:
                    kb = json.load(f)
            except Exception:
                kb = {'patterns': []}

        # Resolve error_category
        pr_path = os.path.join(args.repo_root, '.antlia', 'pull_result.json')
        error_category = resolve_error_category(
            args.issue_key, pr_path, args.error_category)

        # Deduplicate: same error_category + fix_summary -> increment success_count
        fix_summary = notes.get('fix_summary', '')
        merged = False
        for p in kb['patterns']:
            if (p.get('error_category') == error_category and
                    p.get('fix_summary') == fix_summary):
                p['success_count'] = p.get('success_count', 1) + 1
                p['last_used'] = time.time()
                # Update error_sample if new one is more detailed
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
                'files_changed': notes.get('files_changed', []),
                'approach': notes.get('approach', ''),
                'success_count': 1,
            })

        # Keep top N by success_count
        kb['patterns'].sort(key=lambda x: x.get('success_count', 0), reverse=True)
        kb['patterns'] = kb['patterns'][:MAX_KB_PATTERNS]

        os.makedirs(os.path.dirname(kb_path), exist_ok=True)
        with open(kb_path, 'w') as f:
            json.dump(kb, f, indent=2)


if __name__ == '__main__':
    main()
