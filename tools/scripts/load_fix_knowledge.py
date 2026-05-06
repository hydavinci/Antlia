"""Load fix knowledge base entries matching the current issue's error category.

Usage:
    vpython3 ${PLUGIN_TOOLS}/scripts/load_fix_knowledge.py \
        --kb-path <path> --pr-path <path> --issue-key <key> --issue-type <build_break|test_failure>

Returns matching patterns as JSON array (max 5), or empty string if no match.
"""
import argparse
import json
import os
import sys

# Ensure sibling modules are importable
sys.path.insert(0, os.path.dirname(__file__))
from error_category import resolve_error_category

# Constants
MAX_KB_MATCHES = 5


def main() -> None:
    """Match issue's error_category against knowledge base and print top matches."""
    parser = argparse.ArgumentParser()
    parser.add_argument('--kb-path', required=True, help='Path to fix_knowledge.json')
    parser.add_argument('--pr-path', required=True, help='Path to pull_result.json')
    parser.add_argument('--issue-key', required=True, help='Issue uniqueLookup key')
    parser.add_argument('--issue-type', required=True,
                        choices=['build_break', 'test_failure'],
                        help='Issue type determines which lists to search')
    parser.add_argument('--error-category', default='',
                        help='Pre-resolved error category (avoids re-reading pull_result.json)')
    args = parser.parse_args()

    # Resolve error_category using shared utility
    search_both = args.issue_type == 'build_break'
    error_category = resolve_error_category(
        args.issue_key, args.pr_path, args.error_category,
        issue_type=args.issue_type, search_both_lists=search_both)

    # Filter knowledge base for matching error_category
    try:
        with open(args.kb_path) as f:
            kb = json.load(f)
    except FileNotFoundError:
        print('')
        return
    except (json.JSONDecodeError, IOError) as e:
        print(json.dumps({"error": "kb_read_failed", "reason": str(e)}))
        print(f'Warning: Failed to read knowledge base: {e}', file=sys.stderr)
        return

    matches = [p for p in kb.get('patterns', [])
               if p.get('error_category') == error_category]
    if matches:
        print(json.dumps(matches[:MAX_KB_MATCHES], indent=2))
    else:
        print('')


if __name__ == '__main__':
    main()
