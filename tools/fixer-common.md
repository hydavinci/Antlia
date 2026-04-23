# Fixer Common — Shared Workflow for Builder and Tester

This is a **self-contained** reference. Builder and Tester SKILL.md reference this file directly — it does NOT redirect to other reference docs. All logic is specified here.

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

Use this whenever writing `error_output` to JSON or loading investigation data for review. All agents should prefer this function over inline truncation logic.

## Context Resolution (Step 0 — shared portion)

Parse `--pr-id`, `--branch` from args if provided; otherwise read from `.antlia/state.json`. Parse `--attempt` as `ATTEMPT_NUMBER` (default 1).

Derive `ISSUE_SLUG` from `ISSUE_KEY` per common-init. If `ISSUE_JSON` not provided via template, look up from `.antlia/pull_result.json`. If `pull_result.json` does not exist, tell the user: "No pull_result.json found. Run `/antlia-puller <pr_id>` first or invoke via `/antlia-sheriff`." and stop.

Load investigation using the extracted script:

```bash
INVESTIGATION_BLOCK=$(vpython3 ${PLUGIN_TOOLS}/scripts/load_investigation.py \
  --issue-slug "${ISSUE_SLUG}" --repo-root "${REPO_ROOT}")
```

If `INVESTIGATION_BLOCK` is empty, the investigation file does not exist — proceed without it.

Derive `BUILD_TARGET` from investigation or `ISSUE_JSON`. Load prior notes and retry context per common-init.

## Fix Knowledge Base Loading

```bash
KB_PATH=${REPO_ROOT}/.antlia/cache/fix_knowledge.json
if [ -f "${KB_PATH}" ]; then
    FIX_KNOWLEDGE=$(vpython3 ${PLUGIN_TOOLS}/scripts/load_fix_knowledge.py \
      --kb-path "${KB_PATH}" \
      --pr-path "${REPO_ROOT}/.antlia/pull_result.json" \
      --issue-key "${ISSUE_KEY}" \
      --issue-type "${ISSUE_TYPE}")
fi
```

If `FIX_KNOWLEDGE` is non-empty, use it as reference context: "Historical fix patterns for similar `${error_category}` errors:" followed by the matched patterns. These are proven fix approaches — prefer them when the current error matches a known pattern.

## GN Check Post-Fix (Step 4)

> **Follow `${PLUGIN_TOOLS}/antlia-common-init.md` — GN Check Post-Fix Validation section** (oscillation detection, max iterations). Skip if no `.gn`/`.gni` files were changed.

## Notes Writing (Step 5)

Before returning, write `${REPO_ROOT}/.antlia/notes/${ISSUE_SLUG}.json` with fields:

| Field | Type | Description |
|-------|------|-------------|
| `issue_key` | string | Original issue key |
| `issue_slug` | string | Sanitized slug |
| `issue_type` | string | `"build_break"` or `"test_failure"` (use `${ISSUE_TYPE}`) |
| `branch` | string | Current branch |
| `reproduced` | bool | Whether the issue was reproduced |
| `fix_summary` | string | Brief description of the fix |
| `files_changed` | array | List of files modified |
| `approach` | string | Fix approach description |
| `reviewer_feedback` | array | Default `[]` |
| `attempt` | int | `${ATTEMPT_NUMBER}` |
| `gn_files_modified` | bool | True if any `.gn`/`.gni` files were changed |
| `failure_mode` | string\|null | `"build_failure"`, `"build_still_failing"`, `"test_still_failing"`, `"unrelated_break"`, or `null` |

If investigation findings were present, set `"reproduced": true` and copy `"error_output"` from investigation.

**Validate after writing:** Run `validate_antlia_json "${REPO_ROOT}/.antlia/notes/${ISSUE_SLUG}.json" "notes"` per common-init. If validation fails, return `{"status": "failed", "reason": "schema_validation_failed"}`.

**When returning `"failed"`**, set `failure_mode` to help Sheriff decide retry strategy:
- `"build_failure"` — fix broke compilation (autoninja failed after applying fix)
- `"build_still_failing"` — build break fix applied but the same error persists (builder only)
- `"test_still_failing"` — test fix applied but test still fails (tester only)
- `"unrelated_break"` — a different build break appeared after fix (builder only)
- `"fast_path_failed"` is indicated by the existing `fast_path_failed: true` field

## Return Format (Step 6)

Return a JSON object as your final message (no other text after it):

    { "status": "fixed" | "failed" | "not_repro", "notes_path": "${REPO_ROOT}/.antlia/notes/${ISSUE_SLUG}.json" }

Do not commit. Do not push. Do not modify state.json. Only fix the code and write notes.

## Security Boundaries

- **CAN**: Read/edit source files, run builds/tests, write `.antlia/notes/*.json`
- **CANNOT**: Commit, push, modify `.antlia/state.json`, delete files outside `.antlia/`
