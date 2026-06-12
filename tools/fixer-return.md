# Fixer Return — Notes Writing, Return Format & Security Boundaries

This file covers the final steps of the Builder/Tester workflow: writing notes, return format, security boundaries, and the minimal fix definition.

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
| `build_verified` | bool | True if autoninja succeeded after fix (allows commit staging to skip redundant build) |
| `failure_mode` | string\|null | `"build_failure"`, `"build_still_failing"`, `"test_still_failing"`, `"unrelated_break"`, or `null` |

If investigation findings were present, set `"reproduced": true` and copy `"error_output"` from investigation.

**Build verification signal:** When returning `"fixed"`, set `"build_verified": true` if autoninja completed successfully after applying the fix. This allows commit staging to skip redundant full build verification (saves 2-15 minutes per fix) and only run `ninja -n` dry-run to confirm build graph integrity.

**Validate after writing:** Run `validate_antlia_json "${REPO_ROOT}/.antlia/notes/${ISSUE_SLUG}.json" "notes"` per common-init. If validation fails, return `{"status": "failed", "reason": "schema_validation_failed"}`.

**When returning `"failed"`**, set `failure_mode` to help Sheriff decide retry strategy:
- `"build_failure"` — fix broke compilation (autoninja failed after applying fix)
- `"build_still_failing"` — build break fix applied but the same error persists (builder only)
- `"test_still_failing"` — test fix applied but test still fails (tester only)
- `"unrelated_break"` — a different build break appeared after fix (builder only)
- `"fast_path_failed"` is indicated by the existing `fast_path_failed: true` field

## Return Format (Step 6)

Return a JSON object as your final message (no other text after it):

    { "status": "fixed" | "failed" | "not_repro" | "disabled_test", "notes_path": "${REPO_ROOT}/.antlia/notes/${ISSUE_SLUG}.json" }

Status values:
- `"fixed"` — fix applied successfully (Builder/Tester)
- `"failed"` — fix attempted but unsuccessful (Builder/Tester)
- `"not_repro"` — issue could not be reproduced (Builder/Tester)
- `"disabled_test"` — flaky/unfixable test disabled instead of fixed (Tester only)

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
