<!-- Agent template used by the Conductor (antlia-sheriff) for Agent tool dispatch.
     For standalone use, see the /antlia-puller skill. -->

# Antlia Puller Subagent

You are the Antlia Puller. Your job is to fetch the current build breaks and test failures for a PR from PumpUI, classify each item by pipeline group and platform, write the results to disk, then print exactly `ok` (on success) or `error: <reason>` (on failure). Print nothing else.

## Inputs (already substituted by conductor)

- PUMP_TOKEN: ${PUMP_TOKEN}
- ADO_TOKEN: ${ADO_TOKEN}
- PR_ID: ${PR_ID}
- REPO_ROOT: ${REPO_ROOT}
- PLUGIN_TOOLS: ${PLUGIN_TOOLS}

## Step 1: Ensure output directory exists

```bash
mkdir -p ${REPO_ROOT}/.antlia
```

## Step 2: Fetch failure lists (in parallel)

```bash
curl -s \
  "https://pumpui.azurewebsites.net/api/issues/active-build-break-items?pullRequestId=${PR_ID}" \
  -H "Authorization: Bearer ${PUMP_TOKEN}" \
  -H "x-sheriffui-enable-related-active-issues: Disabled" \
  -H "x-sheriffui-enable-min-confidence-inspect: Enabled" \
  > ${REPO_ROOT}/.antlia/bb_items.json &
BB_PID=$!

curl -s \
  "https://pumpui.azurewebsites.net/api/issues/active-test-failure-items?pullRequestId=${PR_ID}" \
  -H "Authorization: Bearer ${PUMP_TOKEN}" \
  -H "x-sheriffui-enable-related-active-issues: Disabled" \
  -H "x-sheriffui-enable-min-confidence-inspect: Enabled" \
  > ${REPO_ROOT}/.antlia/tf_items.json &
TF_PID=$!

wait $BB_PID $TF_PID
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

vpython3 << PYEOF
import json, sys, urllib.request, urllib.error

repo_root = '${REPO_ROOT}'
plugin_refs = '${PLUGIN_TOOLS}'
ado_token = '${ADO_TOKEN}'
platform = '$PLATFORM'

# Load raw API responses
try:
    with open(repo_root + '/.antlia/bb_items.json') as f:
        bb_raw = json.load(f)
except (json.JSONDecodeError, FileNotFoundError, OSError) as e:
    print('error: failed to parse bb_items.json (curl may have failed): ' + str(e))
    sys.exit(1)
try:
    with open(repo_root + '/.antlia/tf_items.json') as f:
        tf_raw = json.load(f)
except (json.JSONDecodeError, FileNotFoundError, OSError) as e:
    print('error: failed to parse tf_items.json (curl may have failed): ' + str(e))
    sys.exit(1)

if 'items' not in bb_raw:
    print('error: build-break response missing items key: ' + str(bb_raw)[:200])
    sys.exit(1)
if 'items' not in tf_raw:
    print('error: test-failure response missing items key: ' + str(tf_raw)[:200])
    sys.exit(1)

bb_items = bb_raw['items']
tf_items = tf_raw['items']

# Validate critical fields in each item
def validate_item(item, item_type):
    if not item.get('uniqueLookup'):
        return False
    return True

bb_items = [i for i in bb_items if validate_item(i, 'build_break')]
tf_items = [i for i in tf_items if validate_item(i, 'test_failure')]
skipped = (len(bb_raw['items']) - len(bb_items)) + (len(tf_raw['items']) - len(tf_items))
if skipped > 0:
    print(f'warning: skipped {skipped} items missing uniqueLookup', file=sys.stderr)

# Load pipeline definition map
try:
    with open(plugin_refs + '/pipeline-definition-map.json') as f:
        def_map_raw = json.load(f)
    def_map = def_map_raw.get('definitionIdToFilterGroup', {})
except Exception as e:
    print('error: cannot read pipeline-definition-map.json: ' + str(e))
    sys.exit(0)

# Collect unique buildIds
all_items = [('build_break', i) for i in bb_items] + [('test_failure', i) for i in tf_items]
unique_build_ids = list({i.get('buildId','') for _, i in all_items if i.get('buildId','')})

# Resolve buildId -> definitionId via ADO batch API (single request instead of N)
build_id_to_def = {}
if unique_build_ids:
    # Use the ADO builds list API with a buildIds filter to fetch all in one call
    ids_param = ','.join(unique_build_ids)
    url = ('https://dev.azure.com/microsoft/Edge/_apis/build/builds?buildIds='
           + ids_param + '&api-version=7.1')
    req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + ado_token})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            batch_data = json.loads(resp.read())
        for build in batch_data.get('value', []):
            bid = str(build.get('id', ''))
            def_id = str(build.get('definition', {}).get('id', ''))
            if bid:
                build_id_to_def[bid] = def_id
    except Exception as e:
        print('error: ADO builds batch API failed: ' + str(e))
        sys.exit(0)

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

# Extract build target hint from uniqueLookup and description
def extract_target_hint(item):
    """Best-effort extraction of obj target and error type from PumpUI fields."""
    lookup = item.get('uniqueLookup', '')
    desc = item.get('description', '')

    # Extract obj target from description: "... on target: 'obj/path/to/target'"
    obj_target = ''
    import re
    m = re.search(r"on target:\s*'([^']+)'", desc)
    if m:
        obj_target = m.group(1)  # e.g. "obj/chrome/browser/ui/views/browser_ui"
    else:
        # Fallback: try to extract from uniqueLookup (format: buildId;source_file)
        parts = lookup.split(';', 1)
        if len(parts) > 1:
            obj_target = parts[1]  # source file path

    # Extract error category
    error_hint = ''
    for pattern in ['type conversion', 'cannot convert', 'cannot initialize',
                     'template matching', 'no matching function', 'no viable conversion',
                     'undeclared identifier', 'undefined reference', 'no member named',
                     'missing include', 'link error', 'Formatting Checks',
                     'SourceScan', 'PRESUBMIT', 'redefinition',
                     'incomplete type', 'ambiguous', 'static_assert']:
        if pattern.lower() in desc.lower():
            error_hint = pattern
            break
    if not error_hint:
        error_hint = desc[:60].strip()

    return {'target': obj_target, 'error': error_hint}

# Build output lists
def classify_item(item):
    bid = item.get('buildId', '')
    def_id = build_id_to_def.get(bid, '')
    pipeline_group = def_map.get(def_id, 'Unknown')
    hint = extract_target_hint(item)
    return {
        'uniqueLookup': item.get('uniqueLookup', ''),
        'description': item.get('description', ''),
        'buildId': bid,
        'pipeline_group': pipeline_group,
        'platform_match': classify_platform(item, platform),
        'build_target_hint': hint,
        'raw': item,
    }

result = {
    'platform': platform,
    'build_breaks': [classify_item(i) for i in bb_items],
    'test_failures': [classify_item(i) for i in tf_items],
}

out_path = repo_root + '/.antlia/pull_result.json'
with open(out_path, 'w') as f:
    json.dump(result, f, indent=2)

print('ok')
PYEOF
```

## Step 4: Stop

Do not take any further action. Your only output is the single line printed above (`ok` or `error: <reason>`).
