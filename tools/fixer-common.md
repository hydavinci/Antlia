# Fixer Common — Shared Workflow for Builder and Tester

This is a **self-contained** reference. Builder and Tester SKILL.md reference this file directly — it does NOT redirect to other reference docs. All logic is specified here.

## Error Output Truncation

> **Use `truncate_error_output` from `${PLUGIN_TOOLS}/antlia-common-init.md`** (first 50 + last 150 lines, tail-biased for error context).

Use this whenever writing `error_output` to JSON or loading investigation data for review.

## Context Resolution (Step 0 — shared portion)

Parse `--pr-id`, `--branch` from args if provided; otherwise read from `.antlia/state.json`. Parse `--attempt` as `ATTEMPT_NUMBER` (default 1).

Derive `ISSUE_SLUG` from `ISSUE_KEY` per common-init. If `ISSUE_JSON` not provided via template, look up from `.antlia/pull_result.json`. If `pull_result.json` does not exist, tell the user: "No pull_result.json found. Run `/antlia-puller <pr_id>` first or invoke via `/antlia-sheriff`." and stop.

Load investigation using pure bash (avoids vpython3 cold start):

```bash
INVESTIGATION_FILE="${REPO_ROOT}/.antlia/investigation/${ISSUE_SLUG}.json"
if [ -f "$INVESTIGATION_FILE" ]; then
  INVESTIGATION_BLOCK=$(cat "$INVESTIGATION_FILE")
  # Validate it's valid JSON (fast check — no vpython3 needed)
  if ! echo "$INVESTIGATION_BLOCK" | vpython3 -c "import json,sys; json.load(sys.stdin)" 2>/dev/null; then
    echo "Warning: ${INVESTIGATION_FILE} contains invalid JSON" >&2
    INVESTIGATION_BLOCK='{"error": "investigation_corrupted"}'
  fi
else
  INVESTIGATION_BLOCK=""
fi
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
      --issue-type "${ISSUE_TYPE}" \
      --error-category "${ERROR_CATEGORY}")
fi
```

If `FIX_KNOWLEDGE` is non-empty, use it as reference context: "Historical fix patterns for similar `${error_category}` errors:" followed by the matched patterns. These are proven fix approaches — prefer them when the current error matches a known pattern.

## GN Check Post-Fix (Step 4)

> **Follow `${PLUGIN_TOOLS}/antlia-common-init.md` — GN Check Post-Fix Validation section** (oscillation detection, max iterations). Skip if no `.gn`/`.gni` files were changed.

## Path Safety Validation

Use batch validation to check all file paths in one vpython3 call (avoids per-file cold start):

```bash
validate_paths_batch() {
  local files_json="$1"
  local config_path="${PLUGIN_TOOLS}/antlia-config.json"
  local repo_root="${REPO_ROOT}"

  vpython3 ${PLUGIN_TOOLS}/scripts/validate_paths.py \
    --files "$files_json" --config "$config_path" --repo-root "$repo_root"
}
```

Build the JSON array from `files_changed` and call once:

```bash
FILES_JSON=$(printf '%s\n' "${FILES_CHANGED[@]}" | vpython3 -c "import json,sys; print(json.dumps([l.strip() for l in sys.stdin if l.strip()]))")
RESULT=$(validate_paths_batch "$FILES_JSON")
if [ $? -ne 0 ]; then
  echo "Path validation failed: $RESULT"
  # Return failed with appropriate reason
fi
```

For single-file validation (e.g., during incremental edits), use the inline fallback:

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

  # Extension whitelist + blocklist check — pass path via env var to avoid injection
  FILE_TO_CHECK="$file" vpython3 -c "
import json, sys, os
file_path = os.environ['FILE_TO_CHECK']
ext = os.path.splitext(file_path)[1]
c = json.load(open('$config_path'))
allowed = c['fixer']['allowedFileExtensions']
blocked = c['fixer']['blockedFilePatterns']
if ext and ext not in allowed:
    print('BLOCKED_EXT: ' + ext); sys.exit(1)
for b in blocked:
    if b in file_path:
        print('BLOCKED_PATTERN: ' + b); sys.exit(1)
print('ok')
"
}
```

**Prefer `validate_paths_batch`** for commit-time validation (all files at once). Use `validate_path_safety` only for real-time single-file checks during editing.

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
