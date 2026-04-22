"""Clean up semantic search cache: evict expired entries and enforce disk quota.

Usage:
    vpython3 ${PLUGIN_TOOLS}/scripts/cleanup_cache.py \
        --repo-root <path> --config-path <path>
"""
import argparse
import json
import os
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--repo-root', required=True)
    parser.add_argument('--config-path', required=True)
    args = parser.parse_args()

    try:
        with open(args.config_path) as f:
            cfg = json.load(f)
        ttl_minutes = cfg.get('cache', {}).get('semanticSearch', {}).get('ttlMinutes', 240)
        quota_mb = cfg.get('paths', {}).get('cacheDiskQuotaMB', 100)
    except Exception:
        ttl_minutes, quota_mb = 240, 100

    cache_dir = os.path.join(args.repo_root, '.antlia', 'cache', 'semantic_search')
    if not os.path.isdir(cache_dir):
        return

    ttl_secs = ttl_minutes * 60
    now = time.time()
    total_size = 0
    files_by_age = []

    for f in os.listdir(cache_dir):
        path = os.path.join(cache_dir, f)
        if not os.path.isfile(path):
            continue
        mtime = os.path.getmtime(path)
        size = os.path.getsize(path)
        # Evict expired entries
        if now - mtime > ttl_secs:
            os.remove(path)
            continue
        files_by_age.append((mtime, size, path))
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


if __name__ == '__main__':
    main()
