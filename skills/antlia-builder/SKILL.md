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

> **Follow `${PLUGIN_TOOLS}/common-init-core.md`** for: REPO_ROOT, PLUGIN_TOOLS, ISSUE_SLUG, shell notes.
> If standalone (not conductor-spawned): **Follow `${PLUGIN_TOOLS}/common-init-branch.md`** for: Branch Check & Sync, OUT_DIR.
> **Follow `${PLUGIN_TOOLS}/common-init-utils.md`** for: load_issue_json, investigation loading, retry context, file write safety.

> **Follow `${PLUGIN_TOOLS}/fixer-common.md`** for: Context Resolution (args, ISSUE_SLUG, pull_result lookup, Investigation Data Loading, Retry Context), Fix Knowledge Base Loading.

Set `ISSUE_TYPE = "build_break"`.

## Step 1: Load Reference Materials

Only load these if needed:
- `BUILD_SKILL` — only if `${REPO_ROOT}/.claude/skills/build/SKILL.md` exists (Edge repo build skill)
- `GNCHECK_SKILL` + `BUILD_GN_EDGE_WIKI` — only if fixing `.gn`/`.gni` files
- `AUTOGN_SKILL` — only if OUT_DIR is empty
- `SHERIFF_WIKI` — only if `${REPO_ROOT}/.antlia/wikis/sheriff.md` exists

Wiki files are optional runtime knowledge bases placed by the user.

**Note:** `EDGE_DOWNSTREAM_STYLE` (`${PLUGIN_TOOLS}/edge-downstream-style-skill.md`) is loaded lazily — only read it at the start of Step 3 (Fix) if the issue is reproduced. Skip loading if returning `not_repro` in Step 2.

## Step 2: Reproduce

**If investigation findings are available** (INVESTIGATION_BLOCK contains a reproduced investigation), skip reproduction — proceed to Step 3 (Fix). Use **build-once optimization** per `${PLUGIN_TOOLS}/fixer-common.md` § Build-Once Optimization.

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

> **Follow `${PLUGIN_TOOLS}/fixer-common.md` § Lazy Style Loading** before applying fixes.

Diagnose the root cause. Apply a minimal fix. Build again to confirm the error is resolved.

When investigation findings are available:
- Use `root_cause_summary` and `culprit_commits` to understand what changed upstream.
- Use `affected_code_snippets` directly — these are the exact code locations that need modification. **Do not re-read these files** unless you need additional context beyond what the snippets provide.
- Use `upstream_diff_summary` to understand the upstream API/type change without running git log/diff yourself.
- Use `suggested_fix_direction` as your starting approach.

**Fast-path fallback:** If this was a fast-path fix (formatting, undeclared identifier, undefined reference, etc.) and the build still fails after your fix attempt, set `"fast_path_failed": true` and `"failure_mode": "build_still_failing"` in notes (include truncated `error_output` from the failed build), then return `{"status": "failed", "reason": "fast_path_failed"}`. Sheriff will re-queue the issue for full investigation instead of retrying the same approach.

**Batch fix for same-pattern errors:** First, check if investigation contains `batch_fix_pattern` — if present, apply it directly to all batch members using search-and-replace or scripted edits. Verify by rebuilding. If `batch_fix_pattern` is not present or doesn't apply cleanly, fall back to: fix the first error, identify the fix pattern (e.g. a type cast, an API rename, a missing include), then apply the same pattern to all remaining files in the batch. Do NOT fix each file individually — derive the pattern from the first fix and apply it in bulk.

## Steps 4–6: GN Check, Notes, Return

> **Follow `${PLUGIN_TOOLS}/fixer-common.md`** for: GN Check Post-Fix, Notes Writing (set `ISSUE_TYPE = "build_break"`), Return Format, Security Boundaries.

**Builder-specific `failure_mode` values:** When returning `"failed"`, set `failure_mode` to:
- `"build_still_failing"` — build break fix applied but the same error persists
- `"build_failure"` — fix broke compilation (a different error appeared)
- `"unrelated_break"` — a completely unrelated build break appeared after fix
