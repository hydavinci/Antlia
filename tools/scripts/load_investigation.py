"""Load investigation findings for a given issue.

Usage:
    vpython3 ${PLUGIN_TOOLS}/scripts/load_investigation.py \
        --issue-slug <slug> --repo-root <path>

Returns:
    - Investigation JSON if file exists and is valid
    - Empty string if file not found (not yet investigated)
    - '{"error": "investigation_corrupted"}' if file exists but is invalid JSON
"""
import argparse
import json
import sys


def main() -> None:
    """Load investigation JSON for an issue, printing result to stdout."""
    parser = argparse.ArgumentParser()
    parser.add_argument('--issue-slug', required=True)
    parser.add_argument('--repo-root', required=True)
    args = parser.parse_args()

    path = f'{args.repo_root}/.antlia/investigation/{args.issue_slug}.json'
    try:
        with open(path) as f:
            data = json.load(f)
        print(json.dumps(data))
    except FileNotFoundError:
        print('')
    except json.JSONDecodeError:
        print('{"error": "investigation_corrupted"}')
        print(f'Warning: {path} exists but contains invalid JSON', file=sys.stderr)
    except Exception as e:
        print(json.dumps({"error": "investigation_read_failed", "reason": str(e)}))
        print(f'Warning: Failed to read {path}: {e}', file=sys.stderr)


if __name__ == '__main__':
    main()
