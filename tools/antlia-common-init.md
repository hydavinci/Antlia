# Common Initialization — Shared Reference

This reference defines the common initialization steps shared by all Antlia subagents. Each skill's Step 0 should follow these patterns.

## Repo Root Resolution

```bash
REPO_ROOT=$(git rev-parse --show-toplevel)
```

If this fails, tell the user: "Error: Not inside a git repository. Run this command from within your Edge source tree." and stop.

## Plugin Path Resolution

```bash
# Prefer environment variable if already set (e.g., by conductor)
if [ -z "${PLUGIN_DIR}" ]; then
  PLUGIN_DIR=$(find ~/.claude/plugins/cache -type d -name "antlia" 2>/dev/null | head -1)
  if [ -z "$PLUGIN_DIR" ]; then
    PLUGIN_DIR=$(find ~/.claude -type d -name "antlia" 2>/dev/null | head -1)
  fi
fi
```

If `PLUGIN_DIR` is empty, tell the user: "Error: Could not locate Antlia plugin directory. Ensure the plugin is installed via `claude --plugin-dir /path/to/Antlia`." and stop.

Derived paths:

```bash
PLUGIN_TOOLS=${PLUGIN_DIR}/tools
PLUGIN_AGENTS=${PLUGIN_DIR}/agents
```

**Important:** `PLUGIN_TOOLS` always points to the `tools/` subdirectory.

## Configuration Loading

Read `${PLUGIN_TOOLS}/antlia-config.json` for API endpoints, resource IDs, retry settings, and other configuration values. Prefer config values over hardcoded constants.

## Shell Environment Notes

- `python3` is **not** in PATH. Use `vpython3` (from depot_tools) for all Python and JSON parsing.
- `vpython3` heredocs run with a different working directory than the bash shell. **Never use `/tmp/` paths.** Write temp files to `${REPO_ROOT}/.antlia/`.
- Each Bash tool call runs in a fresh shell. `autoninja`, `gn`, and other depot_tools commands are available directly.

## JSON Schema Validation

All agents MUST validate JSON files against their schemas before writing. Use this shared validation function:

```bash
validate_antlia_json() {
  local file="$1"
  local schema_name="$2"  # e.g. "investigation", "notes", "pull_result", "state"
  local schema_path="${PLUGIN_DIR}/schemas/${schema_name}.schema.json"

  vpython3 << PYEOF
import json, sys

TYPE_MAP = {
    'string': str, 'integer': int, 'boolean': bool,
    'array': list, 'object': dict, 'number': (int, float),
}

def validate(data, schema, path=''):
    errors = []
    # Required fields
    for r in schema.get('required', []):
        if r not in data:
            errors.append(f'{path}.{r}: missing required field')
    # Property validation
    props = schema.get('properties', {})
    for key, prop in props.items():
        if key not in data:
            continue
        val = data[key]
        field_path = f'{path}.{key}'
        # Enum check
        if 'enum' in prop and val not in prop['enum']:
            errors.append(f'{field_path}={val} not in {prop["enum"]}')
        # Type check (supports union types via list)
        type_spec = prop.get('type')
        if type_spec:
            types = type_spec if isinstance(type_spec, list) else [type_spec]
            allowed_types = tuple(
                t for name in types if name != 'null'
                for t in (TYPE_MAP.get(name, ()),)
                if t  # skip unknown type names
            )
            allow_null = 'null' in types
            if val is None and not allow_null:
                errors.append(f'{field_path}: got null but null not allowed')
            elif val is not None and allowed_types and not isinstance(val, allowed_types):
                errors.append(f'{field_path}: expected {types}, got {type(val).__name__}')
        # Recurse into nested objects
        if isinstance(val, dict) and 'properties' in prop:
            errors.extend(validate(val, prop, field_path))
        # Validate array items
        if isinstance(val, list) and 'items' in prop:
            item_schema = prop['items']
            for i, item in enumerate(val):
                if isinstance(item, dict) and 'properties' in item_schema:
                    errors.extend(validate(item, item_schema, f'{field_path}[{i}]'))
    return errors

try:
    with open('${file}') as f:
        data = json.load(f)
    with open('${schema_path}') as f:
        schema = json.load(f)
except Exception as e:
    print(f'VALIDATION_ERROR: Cannot read files: {e}', file=sys.stderr)
    sys.exit(1)

errors = validate(data, schema)
if errors:
    for e in errors[:10]:
        print(f'VALIDATION_ERROR: {e}', file=sys.stderr)
    sys.exit(1)

print('ok')
PYEOF
}
```

Call this after writing any `.antlia/*.json` file:
- Investigator: `validate_antlia_json "${REPO_ROOT}/.antlia/investigation/${ISSUE_SLUG}.json" "investigation"`
- Builder/Tester: `validate_antlia_json "${REPO_ROOT}/.antlia/notes/${ISSUE_SLUG}.json" "notes"`
- Puller: `validate_antlia_json "${REPO_ROOT}/.antlia/pull_result.json" "pull_result"`
- Sheriff: `validate_antlia_json "${REPO_ROOT}/.antlia/state.json" "state"` (after every atomic write)

If validation fails, log the error and return `{"status": "failed", "reason": "schema_validation_failed"}`.

## Issue Slug Derivation

Derive `ISSUE_SLUG` from `ISSUE_KEY`: replace `/`, `(`, `)`, and spaces with `_`.

## Directory Initialization

All agents should call this once during init to ensure the `.antlia/` directory structure exists:

```bash
ensure_antlia_dirs() {
  mkdir -p "${REPO_ROOT}/.antlia"/{investigation,notes,cache/semantic_search}
}
ensure_antlia_dirs
```

## Branch Check and Sync

**Skip entirely** if `${CONDUCTOR_MODE}` is `"true"` (set by Conductor in agent templates). Only run for standalone skill invocations.

**Note:** Previous versions used `SKIP_SYNC` and/or checked for `.antlia/state.json` existence. Use `CONDUCTOR_MODE` exclusively — it is the single, unambiguous signal that the Sheriff has already verified the branch and synced dependencies.

a. Confirm branch:

```bash
git branch --show-current 2>/dev/null
```

If not on `${BRANCH}`, run: `git checkout ${BRANCH}`

b. Pull and rebase to sync with remote (with timeout to prevent hangs):

```bash
timeout 300 git pull --rebase origin ${BRANCH}
```

If the command times out (exit code 124), return `{"status": "failed", "reason": "git_pull_timeout"}`.
If rebase conflicts occur, run `git rebase --abort` and return `{"status": "failed", "reason": "rebase_conflict"}`.

c. Sync dependencies:

If `${CONDUCTOR_MODE}` is `"true"`, skip sync entirely. Otherwise run:

```bash
timeout 600 gclient sync -D
```

If `gclient sync` times out (exit code 124), return `{"status": "failed", "reason": "gclient_sync_timeout"}`.
If `gclient sync` fails (non-zero exit code), retry once. If it fails again, return `{"status": "failed", "reason": "gclient_sync_failed"}`.

Wait for full completion before proceeding.

d. Resolve out dir:

```bash
OUT_DIR=$(vpython3 -c "import json,sys; print(json.load(sys.stdin).get('out_dir',''))" < ${REPO_ROOT}/.github/.edge-agent-state 2>/dev/null)
```

If `OUT_DIR` is empty, use `CONFIG_OUT_DIR` (loaded by `load_config.py` during init):

```bash
OUT_DIR=${CONFIG_OUT_DIR:-Release}
```

If still empty, run `autogn --list`, pick a config, and run `autogn <config>`.

**Error check:** After all resolution attempts, verify OUT_DIR is set:

```bash
if [ -z "$OUT_DIR" ]; then
  echo "Error: OUT_DIR could not be resolved. Run 'autogn --list' manually to configure a build output directory."
  exit 1
fi
```

## Conductor-Spawned Optimization

When spawned by the Conductor (`${CONDUCTOR_MODE}` is `"true"`), the Conductor has already verified the branch and synced. Skip Branch Check and Sync entirely, and skip `pull_result.json` loading if `ISSUE_JSON` is already provided via template variable.

## Investigation Data Loading

When loading investigation findings, use the extracted script:

```bash
INVESTIGATION_BLOCK=$(vpython3 ${PLUGIN_TOOLS}/scripts/load_investigation.py \
  --issue-slug "${ISSUE_SLUG}" --repo-root "${REPO_ROOT}")
```

If `INVESTIGATION_BLOCK` is empty, the investigation file does not exist — proceed without it.

All agents that load investigation data (Builder, Tester, Reviewer) MUST use this script.

## Retry Context

For retry attempts (ATTEMPT_NUMBER > 1):

    REVIEWER_FEEDBACK_BLOCK = "Previous reviewer feedback:\n" + NOTES["reviewer_feedback"]
    PRIOR_NOTES_BLOCK = "Prior attempt notes:\n" + NOTES content

Both empty on first attempt.

## Token Acquisition

**Important:** Always wrap token commands in `set +x` / `set -x` to prevent token leakage in shell logs.

**ADO token:**

```bash
set +x
eval $(vpython3 ${PLUGIN_TOOLS}/scripts/load_config.py --config ${PLUGIN_TOOLS}/antlia-config.json --profile minimal)
ADO_TOKEN=$(az account get-access-token \
  --resource $ADO_RESOURCE \
  --query accessToken -o tsv)
set -x
```

**PumpUI token:**

```bash
set +x
PUMP_TOKEN=$(az account get-access-token \
  --resource $PUMP_RESOURCE \
  --query accessToken -o tsv)
set -x
```

If either token is empty, tell the user: "Error: AAD token fetch failed. Run `az login` and try again." and stop.

## File Write Safety

Before writing any source file, verify it matches allowed extensions from config (`fixer.allowedFileExtensions`). **Never modify** files matching blocked patterns from config (`fixer.blockedFilePatterns`), or any file outside `${REPO_ROOT}`. If a fix requires modifying a disallowed file type, return `{"status": "failed", "reason": "disallowed_file_type"}`.

### Path Safety Validation Function

Use this function to validate every file path before writing:

```bash
validate_path_safety() {
  local file="$1"
  local repo_root="${REPO_ROOT}"
  local config_path="${PLUGIN_TOOLS}/antlia-config.json"

  # Reject empty file paths
  if [ -z "$file" ]; then
    echo "PATH_VIOLATION: empty file path"
    return 1
  fi

  # Resolve to absolute path and check repo boundary
  REAL=$(realpath -m "$file" 2>/dev/null || echo "$file")
  if [[ "$REAL" != "${repo_root}/"* ]]; then
    echo "PATH_VIOLATION: $file is outside REPO_ROOT"
    return 1
  fi

  # Reject symlinks
  if [ -L "$file" ]; then
    echo "PATH_VIOLATION: $file is a symlink"
    return 1
  fi

  # Extension whitelist + blocklist check (check full path, not just basename)
  vpython3 -c "
import json, sys, os
ext = os.path.splitext('$file')[1]
c = json.load(open('$config_path'))
allowed = c['fixer']['allowedFileExtensions']
blocked = c['fixer']['blockedFilePatterns']
if ext and ext not in allowed:
    print('BLOCKED_EXT: ' + ext); sys.exit(1)
for b in blocked:
    if b in '$file':
        print('BLOCKED_PATTERN: ' + b); sys.exit(1)
print('ok')
"
}
```

Call `validate_path_safety <file>` for every file in `files_changed` before committing. If any file fails, mark issue `"failed"` (reason: `disallowed_file_type`), revert changes, and skip commit.

## Token Refresh

For long-running sessions (Sheriff), tokens may expire mid-operation. Use this helper to refresh tokens proactively:

```bash
refresh_token_if_needed() {
  local resource="$1"
  local threshold="${2:-${TOKEN_REFRESH_THRESHOLD:-45}}"  # from config via load_config.py, fallback 45 min
  local max_retries=3
  local retry=0

  set +x
  while [ $retry -lt $max_retries ]; do
    local current_token=$(az account get-access-token --resource "$resource" --query accessToken -o tsv 2>/dev/null)
    if [ -n "$current_token" ]; then
      # Check if token is near expiry
      local expiry=$(az account get-access-token --resource "$resource" --query expiresOn -o tsv 2>/dev/null)
      local now=$(date +%s)
      local exp_epoch
      if echo "$expiry" | grep -qE '^[0-9]+$'; then
        exp_epoch=$expiry
      else
        exp_epoch=$(date -d "$expiry" +%s 2>/dev/null || date -j -f "%Y-%m-%d %H:%M:%S" "$expiry" +%s 2>/dev/null || echo 0)
      fi
      local remaining=$(( (exp_epoch - now) / 60 ))
      if [ "$remaining" -ge "$threshold" ]; then
        echo "$current_token"
        set -x
        return 0
      fi
      # Token near expiry — force refresh
      current_token=$(az account get-access-token --resource "$resource" --query accessToken -o tsv --force 2>/dev/null)
      if [ -n "$current_token" ]; then
        echo "$current_token"
        set -x
        return 0
      fi
    fi
    # Retry with exponential backoff on transient failure
    retry=$((retry + 1))
    if [ $retry -lt $max_retries ]; then
      sleep $((2 ** retry))
    fi
  done

  echo "TOKEN_REFRESH_FAILED"
  set -x
  return 1
}
```

Sheriff should call this before each dispatch cycle that requires API access. On failure, retry once; if still failing, stop and tell user to `az login`.

## GN Check Post-Fix Validation

**Skip this step** if none of the files changed are `BUILD.gn`, `BUILD_edge.gni`, or other `.gn`/`.gni` files.

If any GN files were changed:

```bash
GN_ERROR_HASHES=""
for i in $(seq 1 ${GN_MAX_ITERATIONS:-5}); do
  GN_OUTPUT=$(gn check out/${OUT_DIR} 2>&1)
  if [ $? -eq 0 ]; then
    echo "GN check clean after $i iteration(s)"
    break
  fi

  # Oscillation detection: hash the error output and check for repeats
  GN_HASH=$(echo "$GN_OUTPUT" | sort | md5sum | cut -d' ' -f1)
  if echo "$GN_ERROR_HASHES" | grep -q "$GN_HASH"; then
    echo "GN check oscillating (same errors repeating). Stopping."
    # Return failed with oscillation reason
    echo '{"status": "failed", "reason": "gn_check_oscillating"}'
    break
  fi
  GN_ERROR_HASHES="$GN_ERROR_HASHES $GN_HASH"

  # Fix the errors...
  # (agent applies fixes here)

  if [ $i -eq ${GN_MAX_ITERATIONS:-5} ]; then
    echo '{"status": "failed", "reason": "gn_check_failed"}'
  fi
done
```

Maximum iterations from config (`fixer.gnCheckMaxIterations`) — if not clean after max attempts or if oscillation detected, return with appropriate failure reason.

## Issue Lifecycle (State Machine)

```
pending → in_progress → fixed
                      → not_repro
                      → blocked (after `maxAttemptsBeforeBlocked` from config)
                      → skipped (user chose to skip)
       → skip-already-assigned (another user owns it)
       → api-error (PumpUI unreachable)
```

**Terminal states:** `fixed`, `not_repro`, `blocked`, `skipped`, `skip-already-assigned`, `api-error`, `flaky`

**Phase transitions:** `gn_check` → `build_break` → `test_failure`

## Failure Reason Codes

| Code | Source | Meaning |
|------|--------|---------|
| `rebase_conflict` | Branch sync | `git pull --rebase` had conflicts |
| `gclient_sync_failed` | Dependency sync | `gclient sync -D` failed after retry |
| `gn_check_failed` | GN validation | GN errors persist after 5 iterations |
| `timeout` | Sheriff | Subagent exceeded time limit |
| `api-error` | PumpUI API | Assignment API unreachable after retries |
| `verification_failed` | Pre-commit build | Fix doesn't compile after reviewer approval |
| `fast_path_failed` | Builder/Tester | Fast-path fix didn't resolve issue; needs full investigation |
| `no_changes` | Commit staging | Fixer returned "fixed" but diff is empty |
| `disallowed_file_type` | File safety | Fix requires modifying a disallowed file type |

## Subagent Return Status Codes

| Status | Used By | Meaning |
|--------|---------|---------|
| `reproduced` | Investigator | Issue confirmed and root cause found |
| `not_repro` | Investigator, Builder, Tester | Issue could not be reproduced |
| `fixed` | Builder, Tester | Fix applied successfully |
| `failed` | All | Unexpected error during execution |
| `approved` | Reviewer | Fix passes review |
| `rejected` | Reviewer | Fix has must-fix issues |
| `clean` | GN | No GN dependency errors |
| `skip-already-assigned` | Investigator | Another user owns this issue |
| `api-error` | Investigator | PumpUI API unreachable |
| `ok` | Puller | Data fetched successfully |
| `error: <reason>` | Puller | Data fetch failed |
