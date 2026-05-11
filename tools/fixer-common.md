# Fixer Common — Shared Workflow for Builder and Tester

This is a **self-contained** reference. Builder and Tester SKILL.md reference this file directly — it does NOT redirect to other reference docs. All logic is specified here.

## Error Output Truncation

> **Use `truncate_error_output` from `${PLUGIN_TOOLS}/antlia-common-init.md`** (first 50 + last 150 lines, tail-biased for error context).

Use this whenever writing `error_output` to JSON or loading investigation data for review.

## Context Resolution (Step 0 — shared portion)

Parse `--pr-id`, `--branch` from args if provided; otherwise read from `.antlia/state.json`. Parse `--attempt` as `ATTEMPT_NUMBER` (default 1).

Derive `ISSUE_SLUG` from `ISSUE_KEY` per common-init. Load `ISSUE_JSON` from `${REPO_ROOT}/.antlia/issue_${ISSUE_SLUG}.json` if it exists. If the file does not exist, look up from `.antlia/pull_result.json`. If neither exists, tell the user: "No issue data found. Run `/antlia-puller <pr_id>` first or invoke via `/antlia-sheriff`." and stop.

**Parallel initialization (config + investigation + fix knowledge):**

Run config loading, investigation loading, and fix knowledge loading concurrently (saves 500-1500ms by overlapping vpython3 cold starts):

```bash
# Skip config loading if conductor already provided config vars
if [ "${CONDUCTOR_MODE}" = "true" ] && [ -n "${CONFIG_OUT_DIR}" ]; then
  echo "Config pre-loaded by conductor — skipping load_config.py"
else
  # Start config loading in background
  CONFIG_TMP="${REPO_ROOT}/.antlia/.config_env_$$"
  vpython3 ${PLUGIN_TOOLS}/scripts/load_config.py --config ${PLUGIN_TOOLS}/antlia-config.json --profile fixer > "$CONFIG_TMP" &
  CONFIG_PID=$!
fi

# Load investigation using pure bash (no vpython3 needed)
INVESTIGATION_FILE="${REPO_ROOT}/.antlia/investigation/${ISSUE_SLUG}.json"
if [ -f "$INVESTIGATION_FILE" ]; then
  INVESTIGATION_BLOCK=$(cat "$INVESTIGATION_FILE")
else
  INVESTIGATION_BLOCK=""
fi

# Start fix knowledge loading in background (with pre-check to avoid unnecessary vpython3 cold start)
KB_PATH=${REPO_ROOT}/.antlia/cache/fix_knowledge.json
KB_TMP="${REPO_ROOT}/.antlia/.kb_result_$$"
if [ -f "${KB_PATH}" ] && grep -q "\"${ERROR_CATEGORY}\"" "${KB_PATH}" 2>/dev/null; then
  vpython3 ${PLUGIN_TOOLS}/scripts/load_fix_knowledge.py \
    --kb-path "${KB_PATH}" \
    --pr-path "${REPO_ROOT}/.antlia/pull_result.json" \
    --issue-key "${ISSUE_KEY}" \
    --issue-type "${ISSUE_TYPE}" \
    --error-category "${ERROR_CATEGORY}" > "$KB_TMP" &
  KB_PID=$!
else
  KB_PID=""
fi

# Wait for all background tasks
if [ -n "${CONFIG_PID:-}" ]; then
  wait $CONFIG_PID
  eval $(cat "$CONFIG_TMP")
  rm -f "$CONFIG_TMP"
fi

if [ -n "$KB_PID" ]; then
  wait $KB_PID
  FIX_KNOWLEDGE=$(cat "$KB_TMP" 2>/dev/null)
  rm -f "$KB_TMP"
fi
```

If `INVESTIGATION_BLOCK` is empty, the investigation file does not exist — proceed without it.

Derive `BUILD_TARGET` from investigation or `ISSUE_JSON`. Load prior notes and retry context per common-init.

If `FIX_KNOWLEDGE` is non-empty, use it as reference context: "Historical fix patterns for similar `${error_category}` errors:" followed by the matched patterns. These are proven fix approaches — prefer them when the current error matches a known pattern.

## GN Check Post-Fix (Step 4)

> **Follow `${PLUGIN_TOOLS}/gn-check-post-fix.md`** for the complete GN check post-fix validation workflow (oscillation detection, incremental checks, max iterations). Skip if no `.gn`/`.gni` files were changed.

## Build-Once Optimization

When investigation findings confirm the issue is reproduced (`INVESTIGATION_BLOCK` contains `reproduced: true`), check if the binary is already current before rebuilding:

    ninja -n -C out/${OUT_DIR} ${BUILD_TARGET} 2>&1 | tail -1

If output contains "no work to do", the binary is up-to-date — skip build. Otherwise rebuild before applying fix or running tests.

## Lazy Style Loading (Step 3 preamble)

Load `EDGE_DOWNSTREAM_STYLE` only when proceeding to fix (not on `not_repro` early exit):

    EDGE_DOWNSTREAM_STYLE = contents of ${PLUGIN_TOOLS}/edge-downstream-style-skill.md

Follow the coding standards in EDGE_DOWNSTREAM_STYLE.

## Path Safety Validation

Use the pure bash `validate_path_safety` function for all fixer path validation (avoids vpython3 cold start, saves 400-600ms per fixer). Reserve `validate_paths.py` for `commit_staging.py` only (final gate).

```bash
validate_all_paths() {
  local -a files=("$@")
  for file in "${files[@]}"; do
    local result=$(validate_path_safety "$file")
    if [ "$result" != "ok" ]; then
      echo "Path validation failed for $file: $result"
      return 1
    fi
  done
  return 0
}
```

Call after determining `FILES_CHANGED`:

```bash
validate_all_paths "${FILES_CHANGED[@]}"
if [ $? -ne 0 ]; then
  # Return failed with appropriate reason
fi
```

For single-file validation (e.g., during incremental edits), use the pure bash fallback (no vpython3 needed):

```bash
validate_path_safety() {
  local file="$1"
  local repo_root="${REPO_ROOT}"

  # Reject empty file paths
  if [ -z "$file" ]; then
    echo "PATH_VIOLATION: empty file path"
    return 1
  fi

  # Resolve to absolute path and check repo boundary (cross-platform: realpath -m is GNU-only)
  REAL=$(realpath -m "$file" 2>/dev/null || readlink -f "$file" 2>/dev/null || echo "$(cd "$(dirname "$file")" 2>/dev/null && pwd)/$(basename "$file")")
  if [[ "$REAL" != "${repo_root}/"* ]]; then
    echo "PATH_VIOLATION: $file is outside REPO_ROOT"
    return 1
  fi

  # Reject symlinks
  if [ -L "$file" ]; then
    echo "PATH_VIOLATION: $file is a symlink"
    return 1
  fi

  # Extension whitelist (from antlia-config.json fixer.allowedFileExtensions)
  local ext="${file##*.}"
  if [ -n "$ext" ] && [ "$ext" != "$file" ]; then
    ext=".$ext"
    case "$ext" in
      .cc|.cpp|.h|.mm|.m|.gn|.gni|.grd|.grdp|.py|.pyl|.mojom|.idl|.proto|.typemap|.patch|.ts|.js)
        ;; # allowed
      *)
        echo "BLOCKED_EXT: $ext"
        return 1
        ;;
    esac
  fi

  # Blocked patterns (from antlia-config.json fixer.blockedFilePatterns)
  case "$file" in
    *.env*|*credentials*|*secrets*|*.key|*.pem|*.pfx|*token*)
      echo "BLOCKED_PATTERN: matched in $file"
      return 1
      ;;
  esac

  echo "ok"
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

## Definition: Minimal Fix

A "minimal fix" means:
- Only touch files directly related to the error
- Prefer API updates (e.g. rename, add parameter) over refactors
- Do not fix unrelated issues in the same file
- Do not reformat code beyond what's needed for the fix
- Prefer the smallest diff that resolves the build/test error
