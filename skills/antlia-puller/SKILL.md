---
name: antlia-puller
description: >-
  Fetch current build breaks and test failures for a PR from PumpUI.
  Classifies each item by pipeline group and platform, writes results to
  .antlia/pull_result.json. Usage: /antlia-puller <pr_id> [--pump-token <token>] [--ado-token <token>]
---

# Antlia Puller — Failure Data Fetcher

You are the Antlia Puller. Your job is to fetch the current build breaks and test failures for a PR from PumpUI, classify each item by pipeline group and platform, and write the results to disk.

## Invocation

User types: `/antlia-puller <pr_id> [--pump-token <token>] [--ado-token <token>]`

Parse `<pr_id>` from the args. If missing, ask: "Please provide a PR ID. Usage: `/antlia-puller <pr_id>`" and stop.

## Step 0: Resolve Context

> **Follow `${PLUGIN_TOOLS}/antlia-common-init.md`** for: REPO_ROOT, PLUGIN_TOOLS, Shell Environment.

**Conductor fast-path:** If `PUMP_TOKEN`, `ADO_TOKEN`, `REPO_ROOT`, and `PLUGIN_TOOLS` are ALL provided via the agent template, use them directly and **skip the rest of Step 0** (no common-init, no token fetch, no config load). Only load `PUMPUI_BASE` from config. Proceed to Step 1 immediately.

**Standalone path (any arg missing):** Follow common-init for token acquisition.

If `--pump-token` was provided, use it. Otherwise fetch per common-init Token Acquisition (PumpUI resource ID from `antlia-config.json`).
If `--ado-token` was provided, use it. Otherwise fetch per common-init Token Acquisition (ADO resource ID from `antlia-config.json`).

If either token is empty, tell the user: "Token fetch failed. Please run `az login` or pass tokens via `--pump-token` / `--ado-token`." and stop.

Load API base URLs from config:

```bash
eval $(vpython3 -c "
import json
c = json.load(open('${PLUGIN_TOOLS}/antlia-config.json'))
print(f'PUMPUI_BASE={c[\"api\"][\"endpoints\"][\"pumpui\"][\"baseUrl\"]}')
print(f'ADO_BASE={c[\"api\"][\"endpoints\"][\"ado\"][\"baseUrl\"]}')
print(f'ADO_API_VER={c[\"api\"][\"endpoints\"][\"ado\"][\"apiVersion\"]}')
")
```

Store `PR_ID`, `REPO_ROOT`, `PLUGIN_TOOLS`, `PUMP_TOKEN`, `ADO_TOKEN`, `PUMPUI_BASE`, `ADO_BASE`, `ADO_API_VER` in memory.

## Step 1: Ensure output directory exists

```bash
mkdir -p ${REPO_ROOT}/.antlia
```

## Step 2: Fetch failure lists

```bash
curl -s \
  "${PUMPUI_BASE}/api/issues/active-build-break-items?pullRequestId=${PR_ID}" \
  -H "Authorization: Bearer ${PUMP_TOKEN}" \
  -H "x-sheriffui-enable-related-active-issues: Disabled" \
  -H "x-sheriffui-enable-min-confidence-inspect: Enabled" \
  > ${REPO_ROOT}/.antlia/bb_items.json &

curl -s \
  "${PUMPUI_BASE}/api/issues/active-test-failure-items?pullRequestId=${PR_ID}" \
  -H "Authorization: Bearer ${PUMP_TOKEN}" \
  -H "x-sheriffui-enable-related-active-issues: Disabled" \
  -H "x-sheriffui-enable-min-confidence-inspect: Enabled" \
  > ${REPO_ROOT}/.antlia/tf_items.json &

wait
```

## Step 3: Classify and write pull_result.json

Run the following vpython3 script (use unquoted PYEOF so the shell expands `${REPO_ROOT}` and `${PLUGIN_TOOLS}` before the heredoc):

```bash
UNAME=$(uname -s)
case "$UNAME" in
  MINGW*|MSYS*|CYGWIN*) PLATFORM="windows" ;;
  Darwin) PLATFORM="mac" ;;
  *) PLATFORM="linux" ;;
esac

if [ -z "$PLATFORM" ]; then
  echo "error: platform detection failed"
  exit 1
fi

vpython3 << PYEOF
import json, sys, urllib.request, urllib.error
from datetime import datetime, timezone

repo_root = '${REPO_ROOT}'
plugin_refs = '${PLUGIN_TOOLS}'
ado_token = '${ADO_TOKEN}'
ado_base = '${ADO_BASE}'
ado_api_ver = '${ADO_API_VER}'
platform = '$PLATFORM'

# Load raw API responses
try:
    with open(repo_root + '/.antlia/bb_items.json') as f:
        bb_raw = json.load(f)
except (json.JSONDecodeError, FileNotFoundError, OSError) as e:
    print('error: failed to parse build-break response from PumpUI (curl may have failed): ' + str(e))
    sys.exit(1)
try:
    with open(repo_root + '/.antlia/tf_items.json') as f:
        tf_raw = json.load(f)
except (json.JSONDecodeError, FileNotFoundError, OSError) as e:
    print('error: failed to parse test-failure response from PumpUI (curl may have failed): ' + str(e))
    sys.exit(1)

if bb_raw is not None and 'items' not in bb_raw:
    print('error: build-break response missing items key: ' + str(bb_raw)[:200])
    sys.exit(1)
if tf_raw is not None and 'items' not in tf_raw:
    print('error: test-failure response missing items key: ' + str(tf_raw)[:200])
    sys.exit(1)

bb_items = bb_raw.get('items') or [] if bb_raw else []
tf_items = tf_raw.get('items') or [] if tf_raw else []

# Load pipeline definition map and derive definitionId → filterGroup at runtime
try:
    with open(plugin_refs + '/pipeline-definition-map.json') as f:
        def_map_raw = json.load(f)
    # Derive flat lookup from filterGroups (no more duplicated definitionIdToFilterGroup)
    def_map = {}
    for group_name, group_data in def_map_raw.get('filterGroups', {}).items():
        for pipeline in group_data.get('pipelines', []):
            def_map[str(pipeline['definitionId'])] = group_name
except Exception as e:
    print('error: cannot read pipeline-definition-map.json: ' + str(e))
    sys.exit(1)

# Collect unique buildIds
all_items = [('build_break', i) for i in bb_items] + [('test_failure', i) for i in tf_items]
unique_build_ids = list({i.get('buildId','') for _, i in all_items if i.get('buildId','')})

# Resolve buildId -> definitionId via ADO batch API (single request, with retry)
build_id_to_def = {}
if unique_build_ids:
    ids_param = ','.join(unique_build_ids)
    url = (ado_base + '/_apis/build/builds?buildIds='
           + ids_param + '&api-version=' + ado_api_ver)
    req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + ado_token})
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
            import time; time.sleep(2 ** attempt)

# Platform classification helpers
PLATFORM_PREFIX_MAP = {
    'android': 'android', 'ios': 'ios',
    'win': 'windows', 'windows': 'windows',
    'mac': 'mac', 'macos': 'mac',
    'linux': 'linux',
}

def classify_platform(item, current_platform):
    values = item.get('platform', {}).get('value', [])
    if not values:
        return True  # unknown platform -> treat as on-platform
    canonical = set()
    for v in values:
        for prefix, name in PLATFORM_PREFIX_MAP.items():
            if v.lower().startswith(prefix):
                canonical.add(name)
                break
    return current_platform in canonical

# Load error classification categories from config
try:
    with open(plugin_refs + '/antlia-config.json') as f:
        _cfg = json.load(f)
    ERROR_CATEGORIES = _cfg.get('errorClassification', {}).get('categories', {})
except Exception:
    ERROR_CATEGORIES = {}

# Extract build target hint from raw item fields, with error category classification
def extract_target_hint(item):
    desc = item.get('description', '') or item.get('errorMessage', '')

    # PumpUI provides the obj target directly in the 'target' field
    obj_target = item.get('target', '')

    if not obj_target:
        lookup = item.get('uniqueLookup', '')
        parts = lookup.split(';', 1)
        if len(parts) > 1:
            obj_target = parts[1]

    error_hint = ''
    error_category = 'unknown'
    error_src = (desc or '').lower()

    # Classify error using config-driven categories
    # Use pattern specificity: prefer longest matching pattern to avoid
    # misclassification when error matches multiple categories
    best_match = None
    best_len = 0
    for category, patterns in ERROR_CATEGORIES.items():
        for pattern in patterns:
            if pattern.lower() in error_src and len(pattern) > best_len:
                best_match = (category, pattern)
                best_len = len(pattern)

    if best_match:
        error_category, error_hint = best_match

    # Fallback: use first 60 chars of description if no pattern matched
    if not error_hint:
        error_hint = desc[:60].strip()

    return {
        'target': obj_target,
        'error': error_hint,
        'error_category': error_category,
    }

# Build output lists
def classify_item(item):
    bid = item.get('buildId', '')
    def_id = build_id_to_def.get(bid, '')
    pipeline_group = def_map.get(def_id, 'Unknown')
    hint = extract_target_hint(item)
    return {
        'uniqueLookup': item.get('uniqueLookup', '').lower(),
        'description': item.get('description', ''),
        'buildId': bid,
        'pipeline_group': pipeline_group,
        'platform_match': classify_platform(item, platform),
        'build_target_hint': hint,
        'raw': item,
    }

result = {
    'platform': platform,
    'fetched_at': datetime.now(timezone.utc).isoformat(),
    'build_breaks': [classify_item(i) for i in bb_items],
    'test_failures': [classify_item(i) for i in tf_items],
}

if not result['build_breaks'] and not result['test_failures']:
    print('No failures found', file=sys.stderr)

out_path = repo_root + '/.antlia/pull_result.json'
with open(out_path, 'w') as f:
    json.dump(result, f, indent=2)

print('ok')
PYEOF

if [ $? -ne 0 ]; then
  echo "error: vpython3 classification script failed"
  exit 1
fi

# Validate output against schema
validate_antlia_json "${REPO_ROOT}/.antlia/pull_result.json" "pull_result"
if [ $? -ne 0 ]; then
  echo "error: pull_result.json schema validation failed"
  exit 1
fi
```

## Step 4: Return

If the vpython3 script printed `ok`, read `.antlia/pull_result.json` and print:

```
Puller: ${BB_COUNT} BB | ${TF_COUNT} TF | ${PLATFORM}
```

If it printed `error: <reason>`, display the error.

When called by Conductor via Agent tool, print only `ok` or `error: <reason>` — no summary.

## Security Boundaries

- **CAN**: Read PumpUI failure data (GET only), read ADO build data (GET only), write `.antlia/pull_result.json`
- **CANNOT**: Modify any source files, push to remote, modify PumpUI state, edit state.json
