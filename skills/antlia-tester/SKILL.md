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

> **Follow `${PLUGIN_TOOLS}/common-init-core.md`** for: REPO_ROOT, PLUGIN_TOOLS, ISSUE_SLUG, shell notes.
> If standalone (not conductor-spawned): **Follow `${PLUGIN_TOOLS}/common-init-branch.md`** for: Branch Check & Sync, OUT_DIR.
> **Follow `${PLUGIN_TOOLS}/common-init-utils.md`** for: load_issue_json, investigation loading, retry context, file write safety.

> **Follow `${PLUGIN_TOOLS}/fixer-common.md`** for: Context Resolution (args, ISSUE_SLUG, pull_result lookup, Investigation Data Loading, Retry Context), Fix Knowledge Base Loading.

Set `ISSUE_TYPE = "test_failure"`. Extract `TEST_NAME` from issue details.

## Step 1: Load Reference Materials

Only load if needed:
- `GNCHECK_SKILL` + `BUILD_GN_EDGE_WIKI` — only if fixing `.gn`/`.gni` files
- `DEPUTY_WIKI` — only if `${REPO_ROOT}/.antlia/wikis/deputy.md` exists

**Note:** `EDGE_DOWNSTREAM_STYLE` (`${PLUGIN_TOOLS}/edge-downstream-style-skill.md`) is loaded lazily — only read it at the start of Step 3 (Fix) if the issue is reproduced. Skip loading if returning `not_repro` in Step 2.

## Step 2: Reproduce

**If investigation findings are available** AND reproduced == true, skip reproduction — proceed to Step 3 (Fix). Use **build-once optimization** per `${PLUGIN_TOOLS}/fixer-common.md` § Build-Once Optimization.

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

**Flaky detection on final retry only (ATTEMPT_NUMBER == MAX_ATTEMPTS):** On intermediate retries, run once — if passes return `"not_repro"`, if fails proceed to fix. On final retry, use `run_flaky_detection` from `common-init-utils.md`:

    MAX_ATTEMPTS=${MAX_ATTEMPTS:-3}
    if [ "${ATTEMPT_NUMBER}" -eq "${MAX_ATTEMPTS}" ]; then
      FLAKY_RUNS=${FLAKY_RUNS:-3}
      run_flaky_detection <test_binary> ${TEST_NAME} $FLAKY_RUNS ${OUT_DIR}

      # Evaluate: All PASS → "not_repro", Mixed → flaky (set "flaky": true, "flaky_pass_rate"), All FAIL → proceed to fix
    fi

## Step 3: Fix

> **Follow `${PLUGIN_TOOLS}/fixer-common.md` § Lazy Style Loading** before applying fixes.

Diagnose why the test fails. Common causes during a pump:
- Upstream API rename: update the call site to use the new API name
- Upstream behaviour change: update test expectations or fix the Edge code
- Missing policy coverage: add the required test entry
- Flaky test: disable with a comment explaining why and a tracking reference

When investigation findings are available:
- Use `affected_code_snippets` directly — **do not re-read these files** unless you need context beyond the snippets.
- Use `upstream_diff_summary` to understand the upstream change without running git log/diff.
- Use `suggested_fix_direction` as your starting approach.

Apply a minimal fix. Run the test again to confirm it passes.

**Batch verification:** For batched test failures (when `BATCH_TEST_FILTER` contains multiple tests separated by `:`), after fixing the representative test, verify ALL batch tests in one run:

    out/${OUT_DIR}/<test_binary>.exe --gtest_filter=${BATCH_TEST_FILTER}

Where `BATCH_TEST_FILTER` = all test names joined by `:` (e.g. `"Test1.Case1:Test2.Case2:Test3.Case3"`). If any test still fails after fix, report which tests remain failing in notes.

**Fast-path fallback:** If this was a fast-path fix and the test still fails after your fix attempt, set `"fast_path_failed": true` in notes and return `{"status": "failed", "reason": "fast_path_failed"}`. Sheriff will re-queue the issue for full investigation instead of retrying the same approach.

**Batch fix for same-pattern errors:** When multiple test failures have the same root cause, fix the first, identify the pattern, then apply in bulk to all remaining.

## Step 3b: Auto-Disable (last resort)

If this is the final attempt (`ATTEMPT_NUMBER == MAX_ATTEMPTS`) and the fix still fails (test_still_failing after applying fix), or if the test was identified as flaky in Step 2, consider auto-disabling the test instead of marking it blocked:

**Criteria for auto-disable (ALL must be true):**
- The test has failed on all retry attempts, OR was detected as flaky
- The failure is NOT a product bug (i.e., it's a test-infrastructure issue, upstream API change broke test expectations, or flaky behavior)
- No production code needs fixing — only the test itself is broken

**If criteria met:**

```bash
git pump-sheriff disable-tests \
  --pr-id ${PR_ID} \
  --test-defs "<test_file>;<TestSuite.TestName>" \
  --disable-platform ${PLATFORM}
```

This command auto-disables the test and creates a tracking bug in ADO. If the command is not available (Edge tooling missing), fall back to marking the test as `"blocked"`.

**After successful disable:** Write notes with `"status": "disabled_test"` and `"disable_reason"` explaining why. Return:

```json
{ "status": "disabled_test", "notes_path": "${REPO_ROOT}/.antlia/notes/${ISSUE_SLUG}.json" }
```

The Sheriff will skip the Reviewer for disabled tests (the auto-disabler output is authoritative) and proceed directly to Commit Staging.

## Steps 4–6: GN Check, Notes, Return

> **Follow `${PLUGIN_TOOLS}/fixer-common.md`** for: GN Check Post-Fix, Notes Writing (set `ISSUE_TYPE = "test_failure"`), Return Format, Security Boundaries.

**Tester-specific `failure_mode` values:** When returning `"failed"`, set `failure_mode` to:
- `"build_failure"` — fix broke compilation (autoninja failed after applying fix)
- `"test_still_failing"` — fix applied successfully but test still fails
