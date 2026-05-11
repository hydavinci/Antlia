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
from knowledge_utils import merge_fix_pattern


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

        fix_summary = notes.get('fix_summary', '')
        merge_fix_pattern(kb, error_category, fix_summary, notes)

        os.makedirs(os.path.dirname(kb_path), exist_ok=True)
        with open(kb_path, 'w') as f:
            json.dump(kb, f, indent=2)


if __name__ == '__main__':
    main()
