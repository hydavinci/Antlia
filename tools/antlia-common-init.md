# Common Initialization — Shared Reference

This reference defines the common initialization steps shared by all Antlia subagents. Each skill's Step 0 should follow these patterns.

## Repo Root Resolution

```bash
REPO_ROOT=$(git rev-parse --show-toplevel)
```

If this fails, tell the user: "Not inside a git repository." and stop.

## Plugin Path Resolution

```bash
PLUGIN_DIR=$(find ~/.claude/plugins/cache -type d -name "antlia" 2>/dev/null | head -1)
if [ -z "$PLUGIN_DIR" ]; then
  PLUGIN_DIR=$(find ~/.claude -type d -name "antlia" 2>/dev/null | head -1)
fi
```

If `PLUGIN_DIR` is empty, tell the user: "Could not locate Antlia plugin directory." and stop.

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

## Issue Slug Derivation

Derive `ISSUE_SLUG` from `ISSUE_KEY`: replace `/`, `(`, `)`, and spaces with `_`.

## Branch Check and Sync

a. Confirm branch:

```bash
git branch --show-current
```

If not on `${BRANCH}`, run: `git checkout ${BRANCH}`

b. Pull and rebase to sync with remote:

```bash
git pull --rebase origin ${BRANCH}
```

If rebase conflicts occur, run `git rebase --abort` and return `{"status": "failed", "reason": "rebase_conflict"}`.

c. Sync dependencies:

Check if `.antlia/state.json` exists — its presence implies Conductor context and that a recent sync was performed. If so, skip `gclient sync -D`. Alternatively, if `${SKIP_SYNC}` is set to `"true"` (passed by Conductor via template variable), skip sync entirely. Otherwise run:

```bash
gclient sync -D
```

If `gclient sync` fails (non-zero exit code), retry once. If it fails again, return `{"status": "failed", "reason": "gclient_sync_failed"}`.

Wait for full completion before proceeding.

d. Resolve out dir:

```bash
OUT_DIR=$(cat ${REPO_ROOT}/.github/.edge-agent-state 2>/dev/null | vpython3 -c "import json,sys; print(json.load(sys.stdin).get('out_dir',''))" 2>/dev/null)
```

If `OUT_DIR` is empty, run `autogn --list`, pick a config, and run `autogn <config>`.

## Conductor-Spawned Optimization

When spawned by the Conductor (`.antlia/state.json` exists), the Conductor has already verified the branch and synced. Skip branch check, `gclient sync -D`, and `pull_result.json` loading if `ISSUE_JSON` is already provided via template variable.

## Investigation Data Loading

When loading investigation findings:

    INVESTIGATION_BLOCK = contents of ${REPO_ROOT}/.antlia/investigation/${ISSUE_SLUG}.json (empty if not found)

If non-empty and contains `"error_output"`, use smart truncation: keep the **first 50 lines** and **last 150 lines** of the `error_output` value. If total lines ≤ 200, keep as-is. Otherwise, join as: `first_50_lines + "\n\n... [" + str(total - 200) + " lines truncated] ...\n\n" + last_150_lines`. This preserves header/symbol information while showing recent context.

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

If either token is empty, tell the user: "Token fetch failed. Please run `az login`." and stop.

## GN Check Post-Fix Validation

**Skip this step** if none of the files changed are `BUILD.gn`, `BUILD_edge.gni`, or other `.gn`/`.gni` files.

## File Write Safety

Before writing any source file, verify it matches allowed extensions: `.cc`, `.cpp`, `.h`, `.mm`, `.m`, `.gn`, `.gni`, `.grd`, `.grdp`, `.py`, `.pyl`, `.mojom`, `.idl`, `.proto`, `.typemap`, `.patch`, `.ts`, `.js`. **Never modify** `.env`, `credentials.json`, `*.key`, `*.pem`, `*.pfx`, `secrets.*`, or any file outside `${REPO_ROOT}`. If a fix requires modifying a disallowed file type, return `{"status": "failed", "reason": "disallowed_file_type"}`.

If any GN files were changed:

```bash
gn check out/${OUT_DIR}
```

If gn check reports errors, fix them and re-run. Maximum 5 iterations — if not clean after 5 attempts, return `{"status": "failed", "reason": "gn_check_failed"}`.

## Issue Lifecycle (State Machine)

```
pending → in_progress → fixed
                      → not_repro
                      → blocked (after 3 failed attempts)
                      → skipped (user chose to skip)
       → skip-already-assigned (another user owns it)
       → api-error (PumpUI unreachable)
```

**Terminal states:** `fixed`, `not_repro`, `blocked`, `skipped`, `skip-already-assigned`, `api-error`

**Phase transitions:** `build_break` → `test_failure` (when build breaks stable for 2 polls)

## Fast-Path Patterns

Issues matching these patterns bypass investigation and go directly to fix_queue:

| Pattern | Match Criteria | Fix Strategy |
|---------|---------------|-------------|
| Formatting Check | Issue title contains "Formatting Checks" | `git ms format --upstream=origin/main` |
| SourceScan / PRESUBMIT | Issue title contains "SourceScan" or "PRESUBMIT" | Follow PRESUBMIT error guidance |
| Undeclared identifier | Error contains `"undeclared identifier"` | Add missing `#include` or forward declaration |
| Undefined reference | Error contains `"undefined reference"` | Add missing dep to BUILD.gn/BUILD_edge.gni |
| No member named | Error contains `"no member named"` | Update API call to match upstream rename |
| Existing investigation | `.antlia/investigation/${SLUG}.json` exists with `reproduced: true` | Reuse prior findings |

If a fast-path fix fails on first attempt, fall back to full investigation.

## Failure Reason Codes

| Code | Source | Meaning |
|------|--------|---------|
| `rebase_conflict` | Branch sync | `git pull --rebase` had conflicts |
| `gclient_sync_failed` | Dependency sync | `gclient sync -D` failed after retry |
| `gn_check_failed` | GN validation | GN errors persist after 5 iterations |
| `timeout` | Sheriff | Subagent exceeded time limit |
| `api-error` | PumpUI API | Assignment API unreachable after retries |
| `verification_failed` | Pre-commit build | Fix doesn't compile after reviewer approval |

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
