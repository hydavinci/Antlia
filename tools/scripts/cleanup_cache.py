"""Clean up semantic search cache and fix knowledge base.

Evicts expired semantic search entries, enforces disk quota, and
trims the fix knowledge base to prevent unbounded growth.

Usage:
    vpython3 ${PLUGIN_TOOLS}/scripts/cleanup_cache.py \
        --repo-root <path> --config-path <path>
"""
import argparse
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Tuple

# Constants
SECONDS_PER_DAY = 86400


def cleanup_semantic_cache(cache_dir: str, ttl_minutes: int, quota_mb: int) -> None:
    """Evict expired entries and enforce disk quota for semantic search cache."""
    if not os.path.isdir(cache_dir):
        return

    ttl_secs = ttl_minutes * 60
    now = time.time()
    total_size = 0
    files_by_age = []

    for entry in os.scandir(cache_dir):
        if not entry.is_file():
            continue
        stat = entry.stat()
        mtime = stat.st_mtime
        size = stat.st_size
        # Evict expired entries
        if now - mtime > ttl_secs:
            os.remove(entry.path)
            continue
        files_by_age.append((mtime, size, entry.path))
        total_size += size

    # Enforce disk quota (evict oldest first)
    quota_bytes = quota_mb * 1024 * 1024
    if total_size > quota_bytes:
        files_by_age.sort()  # oldest first
        for mtime, size, path in files_by_age:
            if total_size <= quota_bytes:
                break
            os.remove(path)
            total_size -= size


def cleanup_fix_knowledge(kb_path: str, max_patterns: int, max_age_days: int = 30) -> None:
    """Trim fix knowledge base: evict old entries and cap at max_patterns."""
    if not os.path.isfile(kb_path):
        return

    try:
        with open(kb_path) as f:
            kb = json.load(f)
    except (json.JSONDecodeError, IOError):
        return

    if not isinstance(kb, dict) or 'patterns' not in kb:
        return

    patterns = kb['patterns']
    if not isinstance(patterns, list):
        return

    now = time.time()
    cutoff = now - (max_age_days * SECONDS_PER_DAY)
    original_count = len(patterns)

    # Remove entries older than max_age_days (by last_used or created timestamp)
    patterns = [
        p for p in patterns
        if p.get('last_used', p.get('created', now)) > cutoff
    ]

    # Cap at max_patterns, keeping highest success_count
    if len(patterns) > max_patterns:
        patterns.sort(key=lambda p: p.get('success_count', 0), reverse=True)
        patterns = patterns[:max_patterns]

    if len(patterns) != original_count:
        kb['patterns'] = patterns
        with open(kb_path, 'w') as f:
            json.dump(kb, f, indent=2)


def main() -> None:
    """Load config and run cache + knowledge base cleanup."""
    parser = argparse.ArgumentParser()
    parser.add_argument('--repo-root', required=True)
    parser.add_argument('--config-path', required=True)
    args = parser.parse_args()

    try:
        with open(args.config_path) as f:
            cfg = json.load(f)
        ttl_minutes = cfg.get('cache', {}).get('semanticSearch', {}).get('ttlMinutes', 240)
        quota_mb = cfg.get('paths', {}).get('cacheDiskQuotaMB', 100)
        max_patterns = cfg.get('cache', {}).get('fixKnowledge', {}).get('maxPatterns', 50)
        max_age_days = cfg.get('cache', {}).get('fixKnowledge', {}).get('maxAgeDays', 30)
    except Exception:
        ttl_minutes, quota_mb, max_patterns, max_age_days = 240, 100, 50, 30

    cache_dir = os.path.join(args.repo_root, '.antlia', 'cache', 'semantic_search')
    kb_path = os.path.join(args.repo_root, '.antlia', 'cache', 'fix_knowledge.json')

    # Run both cleanup tasks in parallel (independent file I/O, saves 50-200ms)
    with ThreadPoolExecutor(max_workers=2) as executor:
        f1 = executor.submit(cleanup_semantic_cache, cache_dir, ttl_minutes, quota_mb)
        f2 = executor.submit(cleanup_fix_knowledge, kb_path, max_patterns, max_age_days)
        f1.result()
        f2.result()


if __name__ == '__main__':
    main()
