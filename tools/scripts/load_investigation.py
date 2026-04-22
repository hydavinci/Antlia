"""Load investigation findings for a given issue.

Usage:
    vpython3 ${PLUGIN_TOOLS}/scripts/load_investigation.py \
        --issue-slug <slug> --repo-root <path>

Returns the investigation JSON, or empty string if not found.
"""
import argparse
import json
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--issue-slug', required=True)
    parser.add_argument('--repo-root', required=True)
    args = parser.parse_args()

    path = f'{args.repo_root}/.antlia/investigation/{args.issue_slug}.json'
    try:
        with open(path) as f:
            data = json.load(f)
        print(json.dumps(data))
    except (FileNotFoundError, json.JSONDecodeError):
        print('')


if __name__ == '__main__':
    main()
