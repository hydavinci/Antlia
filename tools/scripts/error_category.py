"""Shared error category resolution for Antlia scripts.

Centralizes the logic for determining an issue's error_category from CLI args
or pull_result.json, used by commit_staging.py, update_fix_knowledge.py, and
load_fix_knowledge.py.

Usage:
    from error_category import resolve_error_category
"""
import json
from typing import List


def resolve_error_category(
    issue_key: str,
    pr_path: str,
    cli_category: str = '',
    issue_type: str = '',
    search_both_lists: bool = True,
) -> str:
    """Resolve the error_category for an issue.

    Priority: cli_category > lookup from pull_result.json > 'unknown'.

    Args:
        issue_key: Issue uniqueLookup key (case-insensitive match).
        pr_path: Path to pull_result.json.
        cli_category: Pre-resolved category from CLI arg (takes priority).
        issue_type: 'build_break' or 'test_failure' (controls search lists).
        search_both_lists: If True, search both build_breaks and test_failures.
                          If False, only search the list matching issue_type.

    Returns:
        The resolved error category string, or 'unknown'.
    """
    if cli_category:
        return cli_category

    try:
        with open(pr_path) as f:
            pr = json.load(f)

        search_lists: List[dict] = []
        if search_both_lists or issue_type == 'build_break':
            search_lists.extend(pr.get('build_breaks', []))
        if search_both_lists or issue_type == 'test_failure':
            search_lists.extend(pr.get('test_failures', []))

        issue_key_lower = issue_key.lower()
        for item in search_lists:
            if item.get('uniqueLookup', '').lower() == issue_key_lower:
                return item.get('build_target_hint', {}).get('error_category', 'unknown')
    except Exception:
        pass

    return 'unknown'
