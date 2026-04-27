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
  # Fast path: read from cache file
  CACHE_FILE="$HOME/.claude/.antlia_plugin_dir"
  if [ -f "$CACHE_FILE" ] && [ -d "$(cat "$CACHE_FILE" 2>/dev/null)" ]; then
    PLUGIN_DIR=$(cat "$CACHE_FILE")
  else
    # Slow path: find and cache for next time
    PLUGIN_DIR=$(find ~/.claude/plugins/cache -type d -name "antlia" 2>/dev/null | head -1)
    if [ -z "$PLUGIN_DIR" ]; then
      PLUGIN_DIR=$(find ~/.claude -type d -name "antlia" 2>/dev/null | head -1)
    fi
    if [ -n "$PLUGIN_DIR" ]; then
      mkdir -p "$(dirname "$CACHE_FILE")" 2>/dev/null
      echo "$PLUGIN_DIR" > "$CACHE_FILE" 2>/dev/null
    fi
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

## Error Output Truncation

Shared function to truncate long error output. Used when writing investigation/notes JSON and when loading investigation data for review. The 50/150 split favors the tail because error context (actual errors, assertions, stack traces) typically appears at the end, while the head captures build setup and initial context.

```bash
# truncate_error_output <text> [max_head] [max_tail]
# Keeps first max_head (default 50) + last max_tail (default 150) lines.
truncate_error_output() {
  local text="$1" max_head="${2:-50}" max_tail="${3:-150}"
  local total=$(echo "$text" | wc -l)
  local threshold=$((max_head + max_tail))
  if [ "$total" -gt "$threshold" ]; then
    local omitted=$((total - max_head - max_tail))
    echo "$text" | head -n "$max_head"
    echo ""
    echo "... [${omitted} lines truncated] ..."
    echo ""
    echo "$text" | tail -n "$max_tail"
  else
    echo "$text"
  fi
}
```

All agents should use this function (via common-init) instead of inline truncation logic.

## Configuration Loading

Read `${PLUGIN_TOOLS}/antlia-config.json` for API endpoints, resource IDs, retry settings, and other configuration values. Prefer config values over hardcoded constants.

## Shell Environment Notes

- `python3` is **not** in PATH. Use `vpython3` (from depot_tools) for all Python and JSON parsing.
- `vpython3` heredocs run with a different working directory than the bash shell. **Never use `/tmp/` paths.** Write temp files to `${REPO_ROOT}/.antlia/`.
- Each Bash tool call runs in a fresh shell. `autoninja`, `gn`, and other depot_tools commands are available directly.

## JSON Schema Validation

All agents MUST validate JSON files against their schemas before writing. Use the extracted validation script:

```bash
validate_antlia_json() {
  local file="$1"
  local schema_name="$2"  # e.g. "investigation", "notes", "pull_result", "state"
  local schema_path="${PLUGIN_DIR}/schemas/${schema_name}.schema.json"

  vpython3 ${PLUGIN_TOOLS}/scripts/validate_json.py \
    --file "$file" --schema "$schema_path"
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

If `${CONDUCTOR_MODE}` is `"true"`, skip sync entirely. Otherwise, check for upstream changes before syncing:

```bash
# Fast check: skip sync if HEAD matches remote (saves 60-600s)
git fetch origin ${BRANCH} --quiet 2>/dev/null
if [ "$(git rev-parse HEAD)" = "$(git rev-parse origin/${BRANCH} 2>/dev/null)" ]; then
  echo "No upstream changes, skipping gclient sync"
else
  timeout 600 gclient sync -D
fi
```

If `gclient sync` times out (exit code 124), return `{"status": "failed", "reason": "gclient_sync_timeout"}`.
If `gclient sync` fails (non-zero exit code), retry once. If it fails again, return `{"status": "failed", "reason": "gclient_sync_failed"}`.

Wait for full completion before proceeding.

d. Resolve out dir:

```bash
OUT_DIR=$(vpython3 -c "import json,sys; print(json.load(sys.stdin).get('out_dir',''))" < "${REPO_ROOT}/.github/.edge-agent-state" 2>/dev/null)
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

When loading investigation findings, use pure bash to avoid vpython3 cold start overhead:

```bash
INVESTIGATION_FILE="${REPO_ROOT}/.antlia/investigation/${ISSUE_SLUG}.json"
if [ -f "$INVESTIGATION_FILE" ]; then
  INVESTIGATION_BLOCK=$(cat "$INVESTIGATION_FILE")
  # Validate JSON (only on error path — fast check)
  if ! echo "$INVESTIGATION_BLOCK" | vpython3 -c "import json,sys; json.load(sys.stdin)" 2>/dev/null; then
    echo "Warning: ${INVESTIGATION_FILE} contains invalid JSON" >&2
    INVESTIGATION_BLOCK='{"error": "investigation_corrupted"}'
  fi
else
  INVESTIGATION_BLOCK=""
fi
```

If `INVESTIGATION_BLOCK` is empty, the investigation file does not exist — proceed without it.

All agents that load investigation data (Builder, Tester, Reviewer) MUST use this pattern.

## Retry Context

For retry attempts (ATTEMPT_NUMBER > 1):

    REVIEWER_FEEDBACK_BLOCK = "Previous reviewer feedback:\n" + NOTES["reviewer_feedback"]
    PRIOR_NOTES_BLOCK = "Prior attempt notes:\n" + NOTES content

Both empty on first attempt.

## Token Acquisition

**Important:** Always wrap token commands in `set +x` / `set -x` to prevent token leakage in shell logs.

**ADO + PumpUI tokens (parallel):**

```bash
set +x
eval $(vpython3 ${PLUGIN_TOOLS}/scripts/load_config.py --config ${PLUGIN_TOOLS}/antlia-config.json --profile minimal)
ADO_TOKEN=$(az account get-access-token \
  --resource $ADO_RESOURCE \
  --query accessToken -o tsv) &
PUMP_TOKEN=$(az account get-access-token \
  --resource $PUMP_RESOURCE \
  --query accessToken -o tsv) &
wait
set -x
```

If either token is empty, tell the user: "Error: AAD token fetch failed. Run `az login` and try again." and stop.

## File Write Safety

Before writing any source file, verify it matches allowed extensions from config (`fixer.allowedFileExtensions`). **Never modify** files matching blocked patterns from config (`fixer.blockedFilePatterns`), or any file outside `${REPO_ROOT}`. If a fix requires modifying a disallowed file type, return `{"status": "failed", "reason": "disallowed_file_type"}`.

Path safety validation is defined in `${PLUGIN_TOOLS}/fixer-common.md` (for Builder/Tester) and enforced authoritatively by `scripts/commit_staging.py` (for commit gating).

## Token Refresh

For long-running sessions (Sheriff), tokens may expire mid-operation.

> **Follow `${PLUGIN_TOOLS}/token-refresh.md`** for the `refresh_token_if_needed` function definition and usage.

Sheriff should call this before each dispatch cycle that requires API access. On failure, retry once; if still failing, stop and tell user to `az login`.

## GN Check Post-Fix Validation

**Skip this step** if none of the files changed are `BUILD.gn`, `BUILD_edge.gni`, or other `.gn`/`.gni` files.

If any GN files were changed:

```bash
GN_ERROR_HASHES=""
for i in $(seq 1 ${GN_MAX_ITERATIONS:-5}); do
  # First iteration or final verification: full check
  # Middle iterations: incremental check on affected targets only
  if [ $i -eq 1 ] || [ $i -eq ${GN_MAX_ITERATIONS:-5} ]; then
    GN_OUTPUT=$(gn check out/${OUT_DIR} 2>&1)
  else
    # Incremental: only re-check targets that had errors
    AFFECTED_TARGETS=$(echo "$LAST_GN_OUTPUT" | grep -oP 'ERROR at //\K[^:]+' | sort -u)
    GN_OUTPUT=""
    for target in $AFFECTED_TARGETS; do
      TARGET_OUT=$(gn check out/${OUT_DIR} //$target 2>&1)
      if [ $? -ne 0 ]; then
        GN_OUTPUT="${GN_OUTPUT}${TARGET_OUT}\n"
      fi
    done
  fi
  LAST_GN_OUTPUT="$GN_OUTPUT"

  if [ -z "$GN_OUTPUT" ] || echo "$GN_OUTPUT" | grep -q "^$"; then
    echo "GN check clean after $i iteration(s)"
    break
  fi

  # Oscillation detection: hash the error output and check for repeats
  GN_HASH=$(echo "$GN_OUTPUT" | sort | md5sum | cut -d' ' -f1)
  if echo "$GN_ERROR_HASHES" | grep -q "$GN_HASH"; then
    echo "GN check oscillating (same errors repeating). Stopping."
    # Return failed with error sample for debugging
    GN_SAMPLE=$(echo "$GN_OUTPUT" | head -10)
    echo "{\"status\": \"failed\", \"reason\": \"gn_check_oscillating\", \"error_sample\": $(echo "$GN_SAMPLE" | vpython3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')}"
    break
  fi
  GN_ERROR_HASHES="$GN_ERROR_HASHES $GN_HASH"

  # Fix the errors...
  # (agent applies fixes here)

  if [ $i -eq ${GN_MAX_ITERATIONS:-5} ]; then
    GN_SAMPLE=$(echo "$GN_OUTPUT" | head -10)
    echo "{\"status\": \"failed\", \"reason\": \"gn_check_failed\", \"error_sample\": $(echo "$GN_SAMPLE" | vpython3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')}"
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
