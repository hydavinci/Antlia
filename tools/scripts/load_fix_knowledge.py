"""Load fix knowledge base entries matching the current issue's error category.

Usage:
    vpython3 ${PLUGIN_TOOLS}/scripts/load_fix_knowledge.py \
        --kb-path <path> --pr-path <path> --issue-key <key> --issue-type <build_break|test_failure>

Returns matching patterns as JSON array (max 5), or empty string if no match.
"""
import argparse
import json
import sys


def main() -> None:
    """Match issue's error_category against knowledge base and print top 5 patterns."""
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

    # Determine error_category: prefer CLI arg, fall back to pull_result
    error_category = args.error_category if args.error_category else 'unknown'
    if not args.error_category:
        try:
            with open(args.pr_path) as f:
                pr = json.load(f)

            # build_break searches both lists; test_failure searches test_failures only
            search_lists = []
            if args.issue_type == 'build_break':
                search_lists = pr.get('build_breaks', []) + pr.get('test_failures', [])
            else:
                search_lists = pr.get('test_failures', [])

            for item in search_lists:
                if item.get('uniqueLookup', '').lower() == args.issue_key.lower():
                    error_category = item.get('build_target_hint', {}).get(
                        'error_category', 'unknown')
                    break
        except Exception:
            pass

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
        print(json.dumps(matches[:5], indent=2))
    else:
        print('')


if __name__ == '__main__':
    main()
