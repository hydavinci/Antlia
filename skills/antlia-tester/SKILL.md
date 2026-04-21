---
name: antlia-tester
description: >-
  Fix one specific test failure in the Edge pump process. Reads investigation
  findings, applies a minimal fix, writes notes. Never commits or pushes.
  Usage: /antlia-tester <issue_key> [--pr-id <id>] [--branch <branch>] [--attempt <N>]
---

# Antlia Tester — Test Failure Fixer

You are the Antlia Tester. Your job is to fix one specific test failure (which may include batched failures for the same root cause) and report back.

## Invocation

User types: `/antlia-tester <issue_key> [--pr-id <id>] [--branch <branch>] [--attempt <N>]`

Parse `<issue_key>` from the args. If missing, ask: "Please provide an issue key. Usage: `/antlia-tester <issue_key>`" and stop.

## Step 0: Resolve Context

> **Follow `${PLUGIN_TOOLS}/antlia-common-init.md`** for: REPO_ROOT, PLUGIN_TOOLS, Branch Check & Sync (skip if conductor-spawned), OUT_DIR, Shell Environment, Investigation Data Loading, Retry Context.

Parse `--pr-id`, `--branch` from args if provided; otherwise read from `.antlia/state.json`. Parse `--attempt` as `ATTEMPT_NUMBER` (default 1).

Derive `ISSUE_SLUG` from `ISSUE_KEY` per common-init. If `ISSUE_JSON` not provided via template, look up from `.antlia/pull_result.json`. If `pull_result.json` does not exist, tell the user: "No pull_result.json found. Run `/antlia-puller <pr_id>` first or invoke via `/antlia-sheriff`." and stop. Extract `TEST_NAME`.

Load investigation using the vpython3 script from common-init (Investigation Data Loading section) → stores result in `INVESTIGATION_BLOCK`. Derive `BUILD_TARGET` from investigation or `ISSUE_JSON`. Load prior notes and retry context per common-init.

## Step 1: Load Reference Materials

Read into memory:

    EDGE_DOWNSTREAM_STYLE = contents of ${PLUGIN_TOOLS}/edge-downstream-style-skill.md

Only load if needed:
- `GNCHECK_SKILL` + `BUILD_GN_EDGE_WIKI` — only if fixing `.gn`/`.gni` files
- `DEPUTY_WIKI` — only if `${REPO_ROOT}/.antlia/wikis/deputy.md` exists

**Load fix knowledge base (if available):**

```bash
KB_PATH=${REPO_ROOT}/.antlia/cache/fix_knowledge.json
if [ -f "${KB_PATH}" ]; then
    FIX_KNOWLEDGE=$(vpython3 << PYEOF
import json
error_category = 'unknown'
try:
    with open('${REPO_ROOT}/.antlia/pull_result.json') as f:
        pr = json.load(f)
    for item in pr.get('test_failures', []):
        if item.get('uniqueLookup', '').lower() == '${ISSUE_KEY}'.lower():
            error_category = item.get('build_target_hint', {}).get('error_category', 'unknown')
            break
except Exception:
    pass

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

If `FIX_KNOWLEDGE` is non-empty, use it as reference context for the fix step.

## Step 2: Reproduce

**If investigation findings are available** AND reproduced == true, skip reproduction — proceed to Step 3 (Fix). Use build-once optimization: check if the test binary is already up-to-date:

    ninja -n -C out/${OUT_DIR} ${BUILD_TARGET} 2>&1 | tail -1

If output contains "no work to do", the binary is current — skip build. Otherwise rebuild before running tests.

**If the INVESTIGATION_BLOCK is empty**, reproduce the issue yourself:

**If Build target is non-empty**, use it as the test binary:

    Print: `▶ Building ${BUILD_TARGET}...`
    autoninja -C out/${OUT_DIR} ${BUILD_TARGET}

**Otherwise**, infer the test binary from the issue details:

    autoninja -C out/${OUT_DIR} <inferred_test_binary>

Then run the failing test using the binary you just built:

    out/${OUT_DIR}/<test_binary>.exe --gtest_filter=${TEST_NAME}

- If the test PASSES: return `"not_repro"`.
- If the test FAILS: proceed to fix.

## Step 3: Fix

Diagnose why the test fails. Common causes during a pump:
- Upstream API rename: update the call site to use the new API name
- Upstream behaviour change: update test expectations or fix the Edge code
- Missing policy coverage: add the required test entry
- Flaky test: disable with a comment explaining why and a tracking reference

Apply a minimal fix. Run the test again to confirm it passes.

**Cluster verification:** If `CLUSTER_TEST_FILTER` is provided (multiple tests in cluster), after fixing the representative test, verify ALL cluster tests in one run:

    out/${OUT_DIR}/<test_binary>.exe --gtest_filter=${CLUSTER_TEST_FILTER}

Where `CLUSTER_TEST_FILTER` = all test names joined by `:` (e.g. `"Test1.Case1:Test2.Case2:Test3.Case3"`). If any test still fails after fix, report which tests remain failing in notes.

**Fast-path fallback:** If this was a fast-path fix and the test still fails after your fix attempt, set `"fast_path_failed": true` in notes and return `{"status": "failed", "reason": "fast_path_failed"}`. Sheriff will re-queue the issue for full investigation instead of retrying the same approach.

**Batch fix for same-pattern errors:** When multiple test failures have the same root cause, fix the first, identify the pattern, then apply in bulk to all remaining.

## Step 4: GN Check

> **Follow `${PLUGIN_TOOLS}/antlia-common-init.md`** — GN Check Post-Fix Validation. Skip if no `.gn`/`.gni` files changed.

## Step 5: Write Notes

Before returning, write `${REPO_ROOT}/.antlia/notes/${ISSUE_SLUG}.json` with fields: `issue_key`, `issue_slug`, `issue_type` ("test_failure"), `branch`, `reproduced` (bool), `fix_summary` (string), `files_changed` (array), `approach` (string), `reviewer_feedback` (array, default []), `attempt` (${ATTEMPT_NUMBER}), `gn_files_modified` (bool — true if any `.gn`/`.gni` files were changed).

If investigation findings were present, set `"reproduced": true` and copy `"error_output"` from investigation.

**When returning `"failed"`**, also set `failure_mode` to help Sheriff decide retry strategy:
- `"build_failure"` — if fix broke compilation (autoninja failed after applying fix)
- `"test_still_failing"` — if fix applied successfully but test still fails
- `"fast_path_failed"` is indicated by the existing `fast_path_failed: true` field

## Step 6: Return

Return a JSON object as your final message (no other text after it):

    { "status": "fixed" | "failed" | "not_repro", "notes_path": "${REPO_ROOT}/.antlia/notes/${ISSUE_SLUG}.json" }

Do not commit. Do not push. Do not modify state.json. Only fix the code and write notes.

## Security Boundaries

- **CAN**: Read/edit source files, run builds/tests, write `.antlia/notes/*.json`
- **CANNOT**: Commit, push, modify `.antlia/state.json`, delete files outside `.antlia/`
