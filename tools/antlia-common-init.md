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
  CACHE_FILE="$HOME/.claude/.antlia_plugin_dir"
  PLUGIN_DIR=""
  # Fast path: read cached path in one step
  if [ -f "$CACHE_FILE" ]; then
    PLUGIN_DIR=$(<"$CACHE_FILE")
    [ -d "$PLUGIN_DIR" ] || PLUGIN_DIR=""
  fi
  # Slow path: find and cache for next time
  if [ -z "$PLUGIN_DIR" ]; then
    PLUGIN_DIR=$(find ~/.claude/plugins/cache -type d -name "antlia" 2>/dev/null | head -1)
    [ -z "$PLUGIN_DIR" ] && PLUGIN_DIR=$(find ~/.claude -type d -name "antlia" 2>/dev/null | head -1)
    [ -n "$PLUGIN_DIR" ] && mkdir -p "$(dirname "$CACHE_FILE")" 2>/dev/null && echo "$PLUGIN_DIR" > "$CACHE_FILE" 2>/dev/null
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
# Uses head/tail for O(1) memory instead of storing all lines in awk.
truncate_error_output() {
  local text="$1" max_head="${2:-50}" max_tail="${3:-150}"
  local threshold=$((max_head + max_tail))
  local total=$(echo "$text" | wc -l)
  if [ "$total" -le "$threshold" ]; then
    echo "$text"
    return
  fi
  echo "$text" | head -n "$max_head"
  echo ""
  echo "... [$((total - max_head - max_tail)) lines truncated] ..."
  echo ""
  echo "$text" | tail -n "$max_tail"
}
```

All agents should use this function (via common-init) instead of inline truncation logic.

## Platform Detection

Shared functions to detect OS platform and platform-specific flags. All agents should use these instead of inline `uname` parsing.

```bash
# detect_platform
# Sets: PLATFORM (windows|mac|linux)
detect_platform() {
  local UNAME=$(uname -s)
  case "$UNAME" in
    MINGW*|MSYS*|CYGWIN*) PLATFORM="windows" ;;
    Darwin) PLATFORM="mac" ;;
    *) PLATFORM="linux" ;;
  esac
}

# detect_stat_mtime_flag
# Sets: STAT_MTIME_FLAG (-c %Y for GNU, -f %m for BSD)
# Used by cache age checks to avoid failed subprocess per check
detect_stat_mtime_flag() {
  if stat --version 2>/dev/null | grep -q GNU; then
    STAT_MTIME_FLAG="-c %Y"
  else
    STAT_MTIME_FLAG="-f %m"
  fi
}
```

Sheriff detects these once during init and passes them to subagents via `CONFIG_VARS` (avoiding repeated detection). Standalone agents should call both functions in Step 0.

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

### Batch Validation (Sheriff only)

For the Sheriff conductor, validate multiple files in one vpython3 call to avoid N cold starts (saves 400-700ms per file):

```bash
validate_antlia_json_batch() {
  local schema_dir="${PLUGIN_DIR}/schemas"
  # $@ = list of "file:schema_name" pairs
  vpython3 ${PLUGIN_TOOLS}/scripts/validate_json_batch.py \
    --pairs "$@" --schema-dir "$schema_dir"
}
```

Usage in dispatch cycle Step A (after collecting all agent results):
```bash
# Collect all newly written files this cycle
VALIDATE_PAIRS=()
for slug in "${COMPLETED_SLUGS[@]}"; do
  if [ -f "${REPO_ROOT}/.antlia/investigation/${slug}.json" ]; then
    VALIDATE_PAIRS+=("${REPO_ROOT}/.antlia/investigation/${slug}.json:investigation")
  fi
  if [ -f "${REPO_ROOT}/.antlia/notes/${slug}.json" ]; then
    VALIDATE_PAIRS+=("${REPO_ROOT}/.antlia/notes/${slug}.json:notes")
  fi
done
if [ ${#VALIDATE_PAIRS[@]} -gt 0 ]; then
  validate_antlia_json_batch "${VALIDATE_PAIRS[@]}"
fi
```

## Issue Slug Derivation

Derive `ISSUE_SLUG` from `ISSUE_KEY`: replace `/`, `(`, `)`, and spaces with `_`.

## Issue JSON Write & Load

Sheriff writes individual issue JSON files before dispatching subagents. Subagents load them on startup.

```bash
# write_issue_json <issue_key> <issue_slug>
# Extracts issue data from pull_result.json and writes to .antlia/issue_<slug>.json
# Called by Sheriff before each agent dispatch
write_issue_json() {
  local issue_key="$1"
  local issue_slug="$2"
  local target="${REPO_ROOT}/.antlia/issue_${issue_slug}.json"
  vpython3 -c "
import json, sys
pr = json.load(open('${REPO_ROOT}/.antlia/pull_result.json'))
for section in ['build_breaks', 'test_failures']:
    for item in pr.get(section, []):
        if item.get('uniqueLookup') == sys.argv[1]:
            json.dump(item, open(sys.argv[2], 'w'), indent=2)
            sys.exit(0)
print(f'Warning: issue {sys.argv[1]} not found in pull_result.json', file=sys.stderr)
sys.exit(1)
" "$issue_key" "$target"
}

# load_issue_json <issue_slug>
# Loads issue JSON with defensive check. Sets ISSUE_JSON variable.
load_issue_json() {
  local issue_slug="$1"
  local target="${REPO_ROOT}/.antlia/issue_${issue_slug}.json"
  if [ ! -f "$target" ]; then
    echo "error: Issue JSON not found at $target — Sheriff failed pre-write or standalone mode requires pull_result.json"
    return 1
  fi
  ISSUE_JSON=$(cat "$target")
}
```

All subagents should call `load_issue_json` at the start of their workflow. If it fails, fall back to looking up from `pull_result.json` directly.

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
# Sync dependencies (conductor-spawned agents skip entirely)
if [ "${CONDUCTOR_MODE}" = "true" ]; then
  echo "Conductor mode — skipping gclient sync"
else
  # Fetch first, then compare to decide if sync is needed
  git fetch origin ${BRANCH} --quiet 2>/dev/null
  LOCAL_HEAD=$(git rev-parse HEAD)
  REMOTE_HEAD=$(git rev-parse origin/${BRANCH} 2>/dev/null || echo "unknown")
  if [ "$LOCAL_HEAD" = "$REMOTE_HEAD" ]; then
    echo "No upstream changes, skipping gclient sync"
  else
    timeout 600 gclient sync -D
  fi
fi
```

If `gclient sync` times out (exit code 124), return `{"status": "failed", "reason": "gclient_sync_timeout"}`.
If `gclient sync` fails (non-zero exit code), retry once. If it fails again, return `{"status": "failed", "reason": "gclient_sync_failed"}`.

Wait for full completion before proceeding.

d. Resolve out dir:

```bash
# Fast path: use conductor-provided config value first (no subprocess needed)
OUT_DIR="${CONFIG_OUT_DIR:-}"

# Fallback: parse from .edge-agent-state if config didn't provide it
if [ -z "$OUT_DIR" ] && [ -f "${REPO_ROOT}/.github/.edge-agent-state" ]; then
  OUT_DIR=$(vpython3 -c "import json,sys; print(json.load(sys.stdin).get('out_dir',''))" < "${REPO_ROOT}/.github/.edge-agent-state" 2>/dev/null)
fi

# Default fallback
OUT_DIR=${OUT_DIR:-Release}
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

When spawned by the Conductor (`${CONDUCTOR_MODE}` is `"true"`), the Conductor has already verified the branch and synced. Skip Branch Check and Sync entirely. Load `ISSUE_JSON` from `${REPO_ROOT}/.antlia/issue_${ISSUE_SLUG}.json` (written by Conductor before dispatch).

## Investigation Data Loading

When loading investigation findings, use pure bash to avoid vpython3 cold start overhead:

```bash
INVESTIGATION_FILE="${REPO_ROOT}/.antlia/investigation/${ISSUE_SLUG}.json"
if [ -f "$INVESTIGATION_FILE" ]; then
  INVESTIGATION_BLOCK=$(cat "$INVESTIGATION_FILE")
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

### MCP Fast-Path

If the `antlia_init_session` MCP tool is available, prefer it over manual `az` calls:

```
Call antlia_init_session with: pr_id
Returns: { ado_token, pump_token, user_alias, branch, pr_title, pr_author, token_fetched_at }
```

For token refresh, use `antlia_refresh_tokens` (no inputs) instead of the manual refresh workflow.

If MCP tools are not available, continue with the bash workflow below.

### Manual Token Acquisition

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

> **Follow `${PLUGIN_TOOLS}/gn-check-post-fix.md`** for the complete GN check post-fix validation workflow (oscillation detection, incremental checks, max iterations).

## Reference Codes

> **See `${PLUGIN_TOOLS}/reference-codes.md`** for: Issue Lifecycle (State Machine), Failure Reason Codes, Subagent Return Status Codes.

## Observability

To enable tool-call logging for debugging and performance analysis:

```bash
export ANTLIA_HOOKS=1   # bash
$env:ANTLIA_HOOKS="1"   # PowerShell
```

Events are written to `${REPO_ROOT}/.antlia/events-YYYY-MM-DD.jsonl` (JSONL format with pre/post phases, timestamps, and tool-specific metadata).

To visualize execution timelines, open `dashboard/index.html` in a browser and drag-and-drop the JSONL file. The waterfall dashboard shows:
- Tool call sequence with duration bars
- Bottleneck detection (configurable threshold)
- Filtering by type (Command, Subagent, MCP, Other)
- Drill-down detail panel for each tool call
