"""Classify PumpUI build breaks and test failures into pull_result.json.

Usage:
    vpython3 ${PLUGIN_TOOLS}/scripts/classify_pull_result.py \
        --repo-root <path> --plugin-tools <path> --ado-token <token> \
        --ado-base <url> --ado-api-ver <ver> --platform <windows|mac|linux>

Reads: .antlia/bb_items.json, .antlia/tf_items.json (from PumpUI curl responses)
Writes: .antlia/pull_result.json
Returns: 'ok' on success, 'error: <reason>' on failure
"""
import argparse
import json
import os
import sys
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone
from typing import Any, Dict, List

from platform_utils import PLATFORM_PREFIX_MAP


def classify_platform(item: Dict[str, Any], current_platform: str) -> bool:
    """Check if an issue's platform values include the current build platform."""
    values = item.get('platform', {}).get('value', [])
    if not values:
        return True  # no platform info -> include conservatively (may need fixing)
    canonical = set()
    for v in values:
        lower_v = v.lower()
        for prefix, name in PLATFORM_PREFIX_MAP.items():
            if lower_v.startswith(prefix):
                canonical.add(name)
                break
        # Unknown platform values are ignored (not treated as matching)
    if not canonical:
        return False  # all values were unrecognized -> don't assume on-platform
    return current_platform in canonical


def extract_target_hint(item: Dict[str, Any], error_categories: Dict[str, List[str]],
                        sorted_patterns: List[tuple] = None) -> Dict[str, str]:
    """Extract build target, error hint, and error category from an issue item.

    Args:
        sorted_patterns: Pre-sorted (category, pattern, len) tuples, longest first.
                        Computed once and reused across all items for efficiency.
    """
    desc = item.get('description', '') or item.get('errorMessage', '')
    obj_target = item.get('target', '')

    if not obj_target:
        lookup = item.get('uniqueLookup', '')
        parts = lookup.split(';', 1)
        if len(parts) > 1:
            obj_target = parts[1]

    error_hint = ''
    error_category = 'unknown'
    error_src = (desc or '').lower()

    if sorted_patterns is None:
        sorted_patterns = []
        for category, patterns in error_categories.items():
            for pattern in patterns:
                sorted_patterns.append((category, pattern.lower(), len(pattern)))
        sorted_patterns.sort(key=lambda x: x[2], reverse=True)

    # Use pre-sorted patterns (longest first) for early exit
    if sorted_patterns and error_src:
        for category, pattern, plen in sorted_patterns:
            if pattern in error_src:
                error_category = category
                error_hint = pattern
                break  # Longest match wins — patterns are sorted by length desc

    if not error_hint:
        error_hint = desc[:60].strip()

    return {
        'target': obj_target,
        'error': error_hint,
        'error_category': error_category,
    }


def classify_item(item: Dict[str, Any], build_id_to_def: Dict[str, str],
                  def_map: Dict[str, str], current_platform: str,
                  error_categories: Dict[str, List[str]],
                  sorted_patterns: List[tuple] = None) -> Dict[str, Any]:
    """Classify one PumpUI item into the pull_result.json contract."""
    bid = str(item.get('buildId', ''))
    def_id = build_id_to_def.get(bid, '')
    pipeline_group = def_map.get(def_id, 'Unknown')
    hint = extract_target_hint(item, error_categories, sorted_patterns)
    unique_lookup = item.get('uniqueLookup', '')
    return {
        'uniqueLookup': unique_lookup,
        'uniqueLookupNormalized': unique_lookup.lower(),
        'description': item.get('description', ''),
        'buildId': bid,
        'pipeline_group': pipeline_group,
        'platform_match': classify_platform(item, current_platform),
        'build_target_hint': hint,
        'raw': item,
    }


def extract_items(raw: Any, label: str) -> List[Dict[str, Any]]:
    """Return PumpUI items from either an envelope or a bare response array."""
    if raw is None:
        return []
    if isinstance(raw, list):
        return raw
    if not isinstance(raw, dict):
        raise ValueError(f'{label} response must be an object or array')
    if 'items' not in raw:
        raise ValueError(f'{label} response missing items key')
    items = raw.get('items') or []
    if not isinstance(items, list):
        raise ValueError(f'{label} response items must be an array')
    return items


def main() -> None:
    """Fetch PumpUI items, classify by platform and error category, write pull_result.json."""
    parser = argparse.ArgumentParser()
    parser.add_argument('--repo-root', required=True)
    parser.add_argument('--plugin-tools', required=True)
    parser.add_argument('--ado-token', required=True)
    parser.add_argument('--ado-base', required=True)
    parser.add_argument('--ado-api-ver', required=True)
    parser.add_argument('--platform', required=True)
    args = parser.parse_args()

    # Load raw API responses
    try:
        with open(os.path.join(args.repo_root, '.antlia', 'bb_items.json')) as f:
            bb_raw = json.load(f)
    except (json.JSONDecodeError, FileNotFoundError, OSError) as e:
        print('error: failed to parse build-break response: ' + str(e))
        sys.exit(1)
    try:
        with open(os.path.join(args.repo_root, '.antlia', 'tf_items.json')) as f:
            tf_raw = json.load(f)
    except (json.JSONDecodeError, FileNotFoundError, OSError) as e:
        print('error: failed to parse test-failure response: ' + str(e))
        sys.exit(1)

    try:
        bb_items = extract_items(bb_raw, 'build-break')
        tf_items = extract_items(tf_raw, 'test-failure')
    except ValueError as e:
        print('error: ' + str(e))
        sys.exit(1)

    # Load pipeline definition map
    try:
        with open(os.path.join(args.plugin_tools, 'pipeline-definition-map.json')) as f:
            def_map_raw = json.load(f)
        def_map = {}
        for group_name, group_data in def_map_raw.get('filterGroups', {}).items():
            for pipeline in group_data.get('pipelines', []):
                def_map[str(pipeline['definitionId'])] = group_name
    except Exception as e:
        print('error: cannot read pipeline-definition-map.json: ' + str(e))
        sys.exit(1)

    # Resolve buildId -> definitionId via ADO batch API (with 24h file cache)
    all_items = [('build_break', i) for i in bb_items] + [('test_failure', i) for i in tf_items]
    unique_build_ids = list({i.get('buildId', '') for _, i in all_items if i.get('buildId', '')})

    # Sanitize buildIds — must be numeric to prevent URL injection
    unique_build_ids = [bid for bid in unique_build_ids if bid.isdigit()]

    build_id_to_def = {}

    # Load cached definitions (permanent — buildId→definitionId is immutable)
    cache_path = os.path.join(args.repo_root, '.antlia', 'cache', 'ado_definitions.json')
    cached_defs = {}
    try:
        if os.path.exists(cache_path):
            with open(cache_path) as f:
                cached_defs = json.load(f)
    except Exception as e:
        print(f'Warning: Failed to load definition cache: {e}', file=sys.stderr)
        cached_defs = {}

    # Separate cached vs uncached build IDs
    uncached_ids = [bid for bid in unique_build_ids if bid not in cached_defs]
    build_id_to_def.update({bid: cached_defs[bid] for bid in unique_build_ids if bid in cached_defs})

    if uncached_ids:
        ids_param = ','.join(uncached_ids)
        url = (args.ado_base + '/_apis/build/builds?buildIds='
               + ids_param + '&api-version=' + args.ado_api_ver)
        req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + args.ado_token})
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    batch_data = json.loads(resp.read())
                for build in batch_data.get('value', []):
                    bid = str(build.get('id', ''))
                    def_id = str(build.get('definition', {}).get('id', ''))
                    if bid:
                        build_id_to_def[bid] = def_id
                break
            except Exception as e:
                if attempt == 2:
                    print('error: ADO builds batch API failed after 3 attempts: ' + str(e))
                    sys.exit(1)
                time.sleep(2 ** attempt)

    # Update cache with newly fetched definitions
    if uncached_ids and build_id_to_def:
        try:
            cached_defs.update(build_id_to_def)
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            with open(cache_path, 'w') as f:
                json.dump(cached_defs, f)
        except Exception as e:
            print(f'Warning: Cache write failed: {e}', file=sys.stderr)

    # Load error classification categories from config
    try:
        with open(os.path.join(args.plugin_tools, 'antlia-config.json')) as f:
            _cfg = json.load(f)
        error_categories = _cfg.get('errorClassification', {}).get('categories', {})
    except Exception as e:
        print(f'Warning: Failed to load error categories from config: {e}', file=sys.stderr)
        error_categories = {}

    # Pre-sort patterns by length (longest first) for early-exit optimization
    sorted_patterns = []
    for category, patterns in error_categories.items():
        for pattern in patterns:
            sorted_patterns.append((category, pattern.lower(), len(pattern)))
    sorted_patterns.sort(key=lambda x: x[2], reverse=True)

    def classify_for_output(item):
        return classify_item(
            item, build_id_to_def, def_map, args.platform, error_categories, sorted_patterns
        )

    result = {
        'platform': args.platform,
        'fetched_at': datetime.now(timezone.utc).isoformat(),
        'build_breaks': [classify_for_output(i) for i in bb_items],
        'test_failures': [classify_for_output(i) for i in tf_items],
    }

    if not result['build_breaks'] and not result['test_failures']:
        print('No failures found', file=sys.stderr)

    out_path = os.path.join(args.repo_root, '.antlia', 'pull_result.json')
    with open(out_path, 'w') as f:
        json.dump(result, f, indent=2)

    print('ok')


if __name__ == '__main__':
    main()
