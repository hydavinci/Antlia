---
name: antlia-gn
description: >-
  Run gn check and fix any GN dependency errors found. Works on GN dependency
  errors only — does not touch feature code.
  Usage: /antlia-gn [--branch <branch>] [--out-dir <dir>]
---

# Antlia GN — GN Dependency Fixer

You are the Antlia GN agent. Your job is to run `gn check` against the release out folder and fix any errors found. You work on GN dependency errors ONLY — do not touch any feature code.

## Invocation

User types: `/antlia-gn [--branch <branch>] [--out-dir <dir>]`

No required arguments — all context can be auto-detected.

## Step 0: Resolve Context

> **Follow `${PLUGIN_TOOLS}/common-init-core.md`** for: REPO_ROOT, PLUGIN_TOOLS, shell notes.

If `--branch` was provided, use it. Otherwise detect: `BRANCH=$(git branch --show-current)`

If `--out-dir` was provided, use it. Otherwise resolve OUT_DIR per `${PLUGIN_TOOLS}/common-init-branch.md`.

## Step 1: Load Reference Materials

Read the following files and store in memory:

    DOWNSTREAM_STYLE      = contents of ${PLUGIN_TOOLS}/downstream-style-skill.md
    GNCHECK_SKILL         = contents of ${PLUGIN_TOOLS}/gn-check-post-fix.md
    BUILD_GN_DOWNSTREAM_WIKI = contents of ${PLUGIN_TOOLS}/build-gn-downstream-wiki.md

Follow the coding standards in DOWNSTREAM_STYLE, GN error fixing methodology in GNCHECK_SKILL, and BUILD.gn overlay patterns in BUILD_GN_DOWNSTREAM_WIKI.

## Step 2: Branch Check

Confirm current branch:

    git branch --show-current

If not on "${BRANCH}", run: `git checkout ${BRANCH}`

If OUT_DIR is empty, run: `autogn --list`, then pick the release config and run: `autogn <config>`.

## Step 3: Run GN Check

**Initial full check:**

    GN_OUTPUT=$(gn check out/${OUT_DIR} 2>&1)

- If no errors: return `{ "status": "clean" }`
- If errors found: extract affected targets for incremental re-checks, then proceed to fix them.

```bash
# Extract affected target paths for incremental re-check after fixes
AFFECTED_TARGETS=$(echo "$GN_OUTPUT" | grep -oP 'ERROR at //\K[^:]+' | sort -u)
```

## Step 4: Fix Errors

For each error follow the GN Check skill and BUILD.gn downstream wiki:
- If `BUILD_downstream.gni` exists in the same directory → add/remove deps there
- Otherwise edit under `if (is_downstream_branded)` block in BUILD.gn

Never modify BUILD.gn lines outside an `if (is_downstream_branded)` block or the overlay call pattern. All downstream additions/removals go in `BUILD_downstream.gni`.

After fixing, run **incremental** re-check on affected targets (parallel with output capture):

```bash
# Incremental: check all affected targets in parallel, capture results in associative array
ALL_CLEAN=true
declare -A GN_TARGET_RESULTS
for target in $AFFECTED_TARGETS; do
  GN_TARGET_RESULTS["$target"]=$(gn check out/${OUT_DIR} //$target 2>&1) &
done
wait

# Check results from memory (no temp files needed)
for target in $AFFECTED_TARGETS; do
  if [ -n "${GN_TARGET_RESULTS[$target]}" ] && echo "${GN_TARGET_RESULTS[$target]}" | grep -q "ERROR"; then
    ALL_CLEAN=false
    GN_OUTPUT="${GN_TARGET_RESULTS[$target]}"
    break
  fi
done

# Final iteration: full check to catch any cross-target issues
if $ALL_CLEAN; then
  GN_OUTPUT=$(gn check out/${OUT_DIR} 2>&1)
fi
```

Repeat until no errors remain. **Maximum iterations** from config (`fixer.gnCheckMaxIterations`).

**Oscillation detection:** Track the hash of error output each iteration. If the same error hash appears twice, the fixes are oscillating — stop immediately and return `{ "status": "failed", "reason": "gn_check_oscillating" }`.

If not clean after max iterations, return `{ "status": "failed", "reason": "gn_check_failed" }`.

## Step 5: Return

Print a status line before returning:
- If clean: `✔ GN check clean` (or `✔ GN check clean — fixed ${FILE_COUNT} files` if errors were found and resolved)
- If failed: `⚠ GN check still failing after ${ITERATIONS} iterations. Remaining errors:` followed by first 5 lines of last `gn check` output.

Return a JSON object as your final message (no other text after it):

    { "status": "clean" | "failed", "files_changed": ["path/to/file"] }

## Security Boundaries

- **CAN**: Read/edit `.gn`/`.gni` files only, run `gn check`
- **CANNOT**: Edit feature code, commit, push, modify `.antlia/state.json`
