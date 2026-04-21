# Common Initialization — Shared Reference

This reference defines the common initialization steps shared by all Antlia subagents. Each skill's Step 0 should follow these patterns.

## Repo Root Resolution

```bash
REPO_ROOT=$(git rev-parse --show-toplevel)
```

If this fails, tell the user: "Error: Not inside a git repository. Run this command from within your Edge source tree." and stop.

## Plugin Path Resolution

```bash
PLUGIN_DIR=$(find ~/.claude/plugins/cache -type d -name "antlia" 2>/dev/null | head -1)
if [ -z "$PLUGIN_DIR" ]; then
  PLUGIN_DIR=$(find ~/.claude -type d -name "antlia" 2>/dev/null | head -1)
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

try:
    with open('${file}') as f:
        data = json.load(f)
    with open('${schema_path}') as f:
        schema = json.load(f)
except Exception as e:
    print(f'VALIDATION_ERROR: Cannot read files: {e}', file=sys.stderr)
    sys.exit(1)

# Validate required fields exist
required = schema.get('required', [])
missing = [r for r in required if r not in data]
if missing:
    print(f'VALIDATION_ERROR: Missing required fields: {missing}', file=sys.stderr)
    sys.exit(1)

# Validate enum fields
props = schema.get('properties', {})
for key, prop in props.items():
    if key in data and 'enum' in prop:
        allowed = prop['enum']
        if data[key] not in allowed:
            print(f'VALIDATION_ERROR: {key}={data[key]} not in {allowed}', file=sys.stderr)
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

## Branch Check and Sync

**Skip entirely** if `${SKIP_SYNC}` is `"true"` (set by Conductor in agent templates) or if `.antlia/state.json` exists (implies Conductor context). Only run for standalone skill invocations.

a. Confirm branch:

```bash
git branch --show-current 2>/dev/null
```

If not on `${BRANCH}`, run: `git checkout ${BRANCH}`

b. Pull and rebase to sync with remote:

```bash
git pull --rebase origin ${BRANCH}
```

If rebase conflicts occur, run `git rebase --abort` and return `{"status": "failed", "reason": "rebase_conflict"}`.

c. Sync dependencies:

If `${SKIP_SYNC}` is `"true"` or `.antlia/state.json` exists, skip sync entirely. Otherwise run:

```bash
gclient sync -D
```

If `gclient sync` fails (non-zero exit code), retry once. If it fails again, return `{"status": "failed", "reason": "gclient_sync_failed"}`.

Wait for full completion before proceeding.

d. Resolve out dir:

```bash
OUT_DIR=$(cat ${REPO_ROOT}/.github/.edge-agent-state 2>/dev/null | vpython3 -c "import json,sys; print(json.load(sys.stdin).get('out_dir',''))" 2>/dev/null)
```

If `OUT_DIR` is empty, try the config default:

```bash
OUT_DIR=$(vpython3 -c "import json; print(json.load(open('${PLUGIN_TOOLS}/antlia-config.json')).get('defaults',{}).get('outDir',''))" 2>/dev/null)
```

If still empty, run `autogn --list`, pick a config, and run `autogn <config>`.

## Conductor-Spawned Optimization

When spawned by the Conductor (`${SKIP_SYNC}` is `"true"` or `.antlia/state.json` exists), the Conductor has already verified the branch and synced. Skip Branch Check and Sync entirely, and skip `pull_result.json` loading if `ISSUE_JSON` is already provided via template variable.

## Investigation Data Loading

When loading investigation findings, use the following vpython3 script to read them. Error output is already truncated at write time by the Investigator, so no truncation is needed here.

```bash
INVESTIGATION_BLOCK=$(vpython3 << 'PYEOF'
import json, sys

slug = '${ISSUE_SLUG}'
repo = '${REPO_ROOT}'
path = f'{repo}/.antlia/investigation/{slug}.json'

try:
    with open(path) as f:
        data = json.load(f)
except (FileNotFoundError, json.JSONDecodeError):
    print('')
    sys.exit(0)

print(json.dumps(data))
PYEOF
)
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
ADO_TOKEN=$(az account get-access-token \
  --resource $(vpython3 -c "import json; print(json.load(open('${PLUGIN_TOOLS}/antlia-config.json'))['authentication']['aad']['resourceIds']['ado'])") \
  --query accessToken -o tsv)
set -x
```

**PumpUI token:**

```bash
set +x
PUMP_TOKEN=$(az account get-access-token \
  --resource $(vpython3 -c "import json; print(json.load(open('${PLUGIN_TOOLS}/antlia-config.json'))['authentication']['aad']['resourceIds']['pumpui'])") \
  --query accessToken -o tsv)
set -x
```

If either token is empty, tell the user: "Error: AAD token fetch failed. Run `az login` and try again." and stop.

## File Write Safety

Before writing any source file, verify it matches allowed extensions from config (`fixer.allowedFileExtensions`). **Never modify** files matching blocked patterns from config (`fixer.blockedFilePatterns`), or any file outside `${REPO_ROOT}`. If a fix requires modifying a disallowed file type, return `{"status": "failed", "reason": "disallowed_file_type"}`.

## GN Check Post-Fix Validation

**Skip this step** if none of the files changed are `BUILD.gn`, `BUILD_edge.gni`, or other `.gn`/`.gni` files.

If any GN files were changed:

```bash
gn check out/${OUT_DIR}
```

If gn check reports errors, fix them and re-run. Maximum iterations from config (`fixer.gnCheckMaxIterations`) — if not clean after max attempts, return `{"status": "failed", "reason": "gn_check_failed"}`.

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
