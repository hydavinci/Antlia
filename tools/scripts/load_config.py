"""Centralized config loader with profile presets for Antlia agents.

Usage:
    eval $(vpython3 ${PLUGIN_TOOLS}/scripts/load_config.py --config <path> --profile sheriff)
    eval $(vpython3 ${PLUGIN_TOOLS}/scripts/load_config.py --config <path> --profile sheriff \
        --cleanup --repo-root <path>)

Profiles:
    minimal       - Auth resource IDs only
    puller        - Auth + API endpoints
    investigator  - Auth + API endpoints + timeouts
    fixer         - Auth + fixer settings + timeouts
    sheriff       - All config values

The --cleanup flag runs cache cleanup in the same process (saves a vpython3 cold start).
"""
import argparse
import json
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

PROFILES: Dict[str, List[Tuple[str, List[str]]]] = {
    'minimal': [
        ('ADO_RESOURCE', ['authentication', 'aad', 'resourceIds', 'ado']),
        ('PUMP_RESOURCE', ['authentication', 'aad', 'resourceIds', 'pumpui']),
    ],
}

# Build profiles via inheritance to avoid repeating common entries
PROFILES['puller'] = PROFILES['minimal'] + [
    ('PUMPUI_BASE', ['api', 'endpoints', 'pumpui', 'baseUrl']),
    ('ADO_BASE', ['api', 'endpoints', 'ado', 'baseUrl']),
    ('ADO_REPO', ['api', 'git', 'repoName']),
    ('ADO_API_VER', ['api', 'endpoints', 'ado', 'apiVersion']),
]

PROFILES['investigator'] = PROFILES['puller'] + [
    ('TIMEOUT_INVESTIGATOR', ['fixer', 'timeouts', 'investigatorMinutes']),
    ('FLAKY_RUNS', ['flakyDetection', 'runs']),
    ('RETRY_MAX_ATTEMPTS', ['retry', 'assignmentCheck', 'maxAttempts']),
    ('RETRY_TOTAL_TIMEOUT', ['retry', 'assignmentCheck', 'totalTimeoutSeconds']),
    ('RETRY_TIMEOUT_PER', ['retry', 'assignmentCheck', 'timeoutPerAttemptSeconds']),
    ('RETRY_MAX_DELAY', ['retry', 'assignmentCheck', 'maxDelaySeconds']),
]

PROFILES['fixer'] = PROFILES['minimal'] + [
    ('MAX_ATTEMPTS', ['fixer', 'maxAttemptsBeforeBlocked']),
    ('FLAKY_RUNS', ['flakyDetection', 'runs']),
    ('GN_MAX_ITERATIONS', ['fixer', 'gnCheckMaxIterations']),
]

PROFILES['sheriff'] = PROFILES['puller'] + [
    ('MAX_ATTEMPTS', ['fixer', 'maxAttemptsBeforeBlocked']),
    ('GN_BATCH_THRESHOLD', ['fixer', 'gnCheckBatchThreshold']),
    ('MAX_PARALLEL', ['fixer', 'maxParallelWorkers']),
    ('BUILD_BREAK_SELECTION_MODE', ['fixer', 'buildBreakSelection', 'mode']),
    ('BUILD_BREAK_GROUPS_PER_ROUND', ['fixer', 'buildBreakSelection', 'maxGroupsPerRound']),
    ('PAUSE_AFTER_BUILD_BREAK_FIX', ['fixer', 'buildBreakSelection', 'pauseAfterEachFix']),
    ('OVERLAP_TF_DURING_BUILD_BREAKS', ['fixer', 'buildBreakSelection', 'overlapTestFailuresDuringBuildBreaks']),
    ('GN_PRECHECK_MODE', ['fixer', 'buildBreakSelection', 'gnPrecheckMode']),
    ('TIMEOUT_INVESTIGATOR', ['fixer', 'timeouts', 'investigatorMinutes']),
    ('TIMEOUT_BUILDER', ['fixer', 'timeouts', 'builderMinutes']),
    ('TIMEOUT_TESTER', ['fixer', 'timeouts', 'testerMinutes']),
    ('TIMEOUT_REVIEWER', ['fixer', 'timeouts', 'reviewerMinutes']),
    ('MAX_PARALLEL_TESTERS', ['fixer', 'maxParallelTesters']),
    ('MAX_PARALLEL_BUILDERS', ['fixer', 'maxParallelBuilders']),
    ('GN_MAX_ITERATIONS', ['fixer', 'gnCheckMaxIterations']),
    ('TOKEN_REFRESH_THRESHOLD', ['authentication', 'tokenRefreshThresholdMinutes']),
    ('TOKEN_FILE_CACHE_TTL', ['authentication', 'tokenFileCacheTtlSeconds']),
    ('AGENT_TIMEOUT_GRACE', ['fixer', 'agentTimeoutGracePeriodSeconds']),
    ('PULL_RESULT_FRESHNESS', ['polling', 'pullResultFreshnessMinutes']),
    ('FAST_CYCLE_THRESHOLD', ['polling', 'fastCycleThresholdMinutes']),
    ('STALE_LOCK_AGE', ['paths', 'staleLockAgeSeconds']),
]


def shell_quote(value: Any) -> str:
    """Return a single-quoted shell literal for a config value."""
    if isinstance(value, bool):
        value = 'true' if value else 'false'
    return "'" + str(value).replace("'", "'\\''") + "'"


def resolve(config: Dict[str, Any], path: List[str]) -> Optional[Any]:
    """Walk a nested dict using a list of keys, returning the value or None."""
    node = config
    for key in path:
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def main() -> None:
    """Parse args, load config, print shell exports, and optionally run cache cleanup."""
    parser = argparse.ArgumentParser(description='Load Antlia config as shell exports')
    parser.add_argument('--config', required=True, help='Path to antlia-config.json')
    parser.add_argument('--profile', required=True, choices=sorted(PROFILES.keys()),
                        help='Config profile to load')
    parser.add_argument('--cleanup', action='store_true',
                        help='Also run cache cleanup (saves a vpython3 cold start)')
    parser.add_argument('--repo-root', default='',
                        help='Repo root path (required when --cleanup is set)')
    args = parser.parse_args()

    try:
        with open(args.config) as f:
            config = json.load(f)
    except Exception as e:
        print(f'echo "ERROR: Cannot load config: {e}"', file=sys.stdout)
        sys.exit(1)

    for var_name, path in PROFILES[args.profile]:
        value = resolve(config, path)
        if value is not None:
            str_value = 'true' if isinstance(value, bool) else str(value)
            # Reject values with control characters (newlines, null bytes, etc.)
            if re.search(r'[\x00-\x1f\x7f]', str_value):
                print(f'echo "ERROR: Config value {var_name} contains control characters"',
                      file=sys.stdout)
                sys.exit(1)
            print(f"{var_name}={shell_quote(value)}")

    # Always export OUT_DIR default
    out_dir = resolve(config, ['defaults', 'outDir']) or 'Release'
    print(f"CONFIG_OUT_DIR={shell_quote(out_dir)}")

    # Optional: run cache cleanup in-process to avoid separate vpython3 invocation
    if args.cleanup and args.repo_root:
        try:
            import os
            sys.path.insert(0, os.path.dirname(__file__))
            import cleanup_cache

            ttl_minutes = resolve(config, ['cache', 'semanticSearch', 'ttlMinutes']) or 480
            quota_mb = resolve(config, ['paths', 'cacheDiskQuotaMB']) or 100
            max_patterns = resolve(config, ['cache', 'fixKnowledge', 'maxPatterns']) or 50
            max_age_days = resolve(config, ['cache', 'fixKnowledge', 'maxAgeDays']) or 30

            cache_dir = os.path.join(args.repo_root, '.antlia', 'cache', 'semantic_search')
            cleanup_cache.cleanup_semantic_cache(cache_dir, ttl_minutes, quota_mb)

            kb_path = os.path.join(args.repo_root, '.antlia', 'cache', 'fix_knowledge.json')
            cleanup_cache.cleanup_fix_knowledge(kb_path, max_patterns, max_age_days)
        except Exception as e:
            # Cache cleanup failure is non-fatal
            print(f'# cache cleanup skipped: {e}', file=sys.stdout)


if __name__ == '__main__':
    main()
