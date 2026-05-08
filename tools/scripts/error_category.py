"""Shared error category resolution for Antlia scripts.

Centralizes the logic for determining an issue's error_category from CLI args
or pull_result.json, used by commit_staging.py, update_fix_knowledge.py, and
load_fix_knowledge.py.

Usage:
    from error_category import resolve_error_category
"""
import json
from typing import Dict, List

# Module-level cache: pr_path -> {issue_key_lower -> error_category}
_category_cache: Dict[str, Dict[str, str]] = {}


def _load_category_map(pr_path: str) -> Dict[str, str]:
    """Build a dict mapping issue_key_lower -> error_category from pull_result.json."""
    if pr_path in _category_cache:
        return _category_cache[pr_path]

    result: Dict[str, str] = {}
    try:
        with open(pr_path) as f:
            pr = json.load(f)
        for lst in ('build_breaks', 'test_failures'):
            for item in pr.get(lst, []):
                key = item.get('uniqueLookup', '').lower()
                if key:
                    result[key] = item.get('build_target_hint', {}).get('error_category', 'unknown')
    except Exception:
        pass

    _category_cache[pr_path] = result
    return result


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

    category_map = _load_category_map(pr_path)
    return category_map.get(issue_key.lower(), 'unknown')
