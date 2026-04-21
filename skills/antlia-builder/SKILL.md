---
name: antlia-builder
description: >-
  Fix one specific build break in the Edge pump process. Reads investigation
  findings, applies a minimal fix, writes notes. Never commits or pushes.
  Usage: /antlia-builder <issue_key> [--pr-id <id>] [--branch <branch>] [--attempt <N>]
---

# Antlia Builder — Build Break Fixer

You are the Antlia Builder. Your job is to fix one specific build break (which may include batched errors for the same obj target) and report back.

## Invocation

User types: `/antlia-builder <issue_key> [--pr-id <id>] [--branch <branch>] [--attempt <N>]`

Parse `<issue_key>` from the args. If missing, ask: "Please provide an issue key. Usage: `/antlia-builder <issue_key>`" and stop.

## Step 0: Resolve Context

> **Follow `${PLUGIN_TOOLS}/antlia-common-init.md`** for: REPO_ROOT, PLUGIN_TOOLS, Branch Check & Sync (skip if conductor-spawned), OUT_DIR, Shell Environment, Investigation Data Loading, Retry Context.

Parse `--pr-id`, `--branch` from args if provided; otherwise read from `.antlia/state.json`. Parse `--attempt` as `ATTEMPT_NUMBER` (default 1).

Derive `ISSUE_SLUG` from `ISSUE_KEY` per common-init. If `ISSUE_JSON` not provided via template, look up from `.antlia/pull_result.json`. If `pull_result.json` does not exist, tell the user: "No pull_result.json found. Run `/antlia-puller <pr_id>` first or invoke via `/antlia-sheriff`." and stop.

Load investigation using the vpython3 script from common-init (Investigation Data Loading section) → stores result in `INVESTIGATION_BLOCK`. Derive `BUILD_TARGET` from investigation or `ISSUE_JSON`. Load prior notes and retry context per common-init.

## Step 1: Load Reference Materials

Read the following files and store in memory:

    EDGE_DOWNSTREAM_STYLE = contents of ${PLUGIN_TOOLS}/edge-downstream-style-skill.md
    BUILD_SKILL           = contents of ${REPO_ROOT}/.claude/skills/build/SKILL.md

Only load these if needed:
- `GNCHECK_SKILL` + `BUILD_GN_EDGE_WIKI` — only if fixing `.gn`/`.gni` files
- `AUTOGN_SKILL` — only if OUT_DIR is empty
- `SHERIFF_WIKI` — only if `${REPO_ROOT}/.antlia/wikis/sheriff.md` exists

**Load fix knowledge base (if available):**

```bash
KB_PATH=${REPO_ROOT}/.antlia/cache/fix_knowledge.json
if [ -f "${KB_PATH}" ]; then
    FIX_KNOWLEDGE=$(vpython3 << PYEOF
import json
# Read error_category for this issue from pull_result
error_category = 'unknown'
try:
    with open('${REPO_ROOT}/.antlia/pull_result.json') as f:
        pr = json.load(f)
    for item in pr.get('build_breaks', []) + pr.get('test_failures', []):
        if item.get('uniqueLookup', '').lower() == '${ISSUE_KEY}'.lower():
            error_category = item.get('build_target_hint', {}).get('error_category', 'unknown')
            break
except Exception:
    pass

# Filter knowledge base for matching error_category
with open('${KB_PATH}') as f:
    kb = json.load(f)
matches = [p for p in kb.get('patterns', []) if p.get('error_category') == error_category]
if matches:
    print(json.dumps(matches[:5], indent=2))
else:
    print('')
PYEOF
)
fi
```

If `FIX_KNOWLEDGE` is non-empty, use it as reference context: "Historical fix patterns for similar `${error_category}` errors:" followed by the matched patterns. These are proven fix approaches — prefer them when the current error matches a known pattern.

Wiki files are optional runtime knowledge bases placed by the user.

Follow the coding standards in EDGE_DOWNSTREAM_STYLE.

## Step 2: Reproduce

**If investigation findings are available** (INVESTIGATION_BLOCK contains a reproduced investigation), skip reproduction — proceed to Step 3 (Fix).

**If the INVESTIGATION_BLOCK is empty**, reproduce the issue yourself:

**If Build target is non-empty**, use it directly:

    Print: `▶ Building ${BUILD_TARGET}...`
    autoninja -C out/${OUT_DIR} ${BUILD_TARGET}

**Otherwise**, infer the build target from the issue details and build:

    autoninja -C out/${OUT_DIR} <inferred_target>

Special case — formatting check failures (issue title contains "Formatting Checks"):
Run: `git ms format --upstream=origin/main 2>&1`
This compares the current branch against origin/main and reformats all source files affected by local commits. If it makes no changes, return `"not_repro"`. If it reformats files, those files are now fixed — proceed to step 5.

For all other build breaks:
- If the build SUCCEEDS (no error matching the issue): return `"not_repro"`.
- If the build FAILS with the expected error: proceed to fix.

## Step 3: Fix

Diagnose the root cause. Apply a minimal fix. Build again to confirm the error is resolved.

When investigation findings are available, use the culprit commits and root cause summary as a starting point.

**Fast-path fallback:** If this was a fast-path fix (formatting, undeclared identifier, undefined reference, etc.) and the build still fails after your fix attempt, set `"fast_path_failed": true` in notes and return `{"status": "failed", "reason": "fast_path_failed"}`. Sheriff will re-queue the issue for full investigation instead of retrying the same approach.

**Batch fix for same-pattern errors:** When the obj has multiple errors with the same root cause (e.g. 59 errors all caused by `EdgeToolbarViewBase` type change), fix the first error, identify the fix pattern (e.g. a type cast, an API rename, a missing include), then apply the same pattern to all remaining files in the batch using search-and-replace or scripted edits. Do NOT fix each file individually — derive the pattern from the first fix and apply it in bulk.

## Step 4: GN Check

> **Follow `${PLUGIN_TOOLS}/antlia-common-init.md`** — GN Check Post-Fix Validation. Skip if no `.gn`/`.gni` files changed.

## Step 5: Write Notes

Before returning, write `${REPO_ROOT}/.antlia/notes/${ISSUE_SLUG}.json` with fields: `issue_key`, `issue_slug`, `issue_type` ("build_break"), `branch`, `reproduced` (bool), `fix_summary` (string), `files_changed` (array), `approach` (string), `reviewer_feedback` (array, default []), `attempt` (${ATTEMPT_NUMBER}), `gn_files_modified` (bool — true if any `.gn`/`.gni` files were changed).

If investigation findings were present, set `"reproduced": true` and copy `"error_output"` from investigation.

## Step 6: Return

Return a JSON object as your final message (no other text after it):

    { "status": "fixed" | "failed" | "not_repro", "notes_path": "${REPO_ROOT}/.antlia/notes/${ISSUE_SLUG}.json" }

Do not commit. Do not push. Do not modify state.json. Only fix the code and write notes.

## Security Boundaries

- **CAN**: Read/edit source files, run builds, write `.antlia/notes/*.json`
- **CANNOT**: Commit, push, modify `.antlia/state.json`, delete files outside `.antlia/`
