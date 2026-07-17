# Commit Staging — Shared Reference

This reference defines the complete commit staging workflow used by the Sheriff after a Builder/Tester returns `"fixed"`.

## Prerequisites

- `ISSUE_KEY`, `ISSUE_SLUG`, `OUT_DIR`, `OBJ_TARGET`, `BRANCH` must be set
- `.antlia/notes/${ISSUE_SLUG}.json` must exist (written by Builder/Tester)

## Step 1: Pre-Commit Validation

Run the validation script:

```bash
STAGING_RESULT=$(vpython3 ${PLUGIN_TOOLS}/scripts/commit_staging.py \
  --repo-root "${REPO_ROOT}" \
  --issue-key "${ISSUE_KEY}" \
  --issue-slug "${ISSUE_SLUG}" \
  --out-dir "${OUT_DIR}" \
  --config-path "${PLUGIN_TOOLS}/antlia-config.json" \
  --obj-target "${OBJ_TARGET}" \
  --error-category "${ERROR_CATEGORY}" \
  --diff-lines "${DIFF_LINES:--1}" \
  --file-count "${FILE_COUNT:--1}" \
  --update-knowledge)
```

Parse the JSON result:
- `status: "no_changes"` → print `⚠ ${ISSUE_KEY} returned 'fixed' but no uncommitted changes found`, mark issue `"failed"` (reason: no_changes), free slot, **stop**.
- `status: "failed"` → revert changes with `git checkout -- <files>`, mark issue `"failed"` (reason from result), re-queue, **stop**.
- `status: "ready"` → proceed to Step 2.

**Dry-run:** Print `[DRY RUN] Would commit: "Pump Sheriff: ${fix_summary}" (files: ${files_changed})` and skip all remaining steps.

## Step 2: Culprit Staleness Check + Build Verification

**Culprit staleness check (mandatory when investigation exists — run BEFORE build):** If investigation file exists and contains `culprit_commits`, batch-check all culprits in one git call: `printf '%s\n' "${CULPRIT_HASHES[@]}" | git cat-file --batch-check 2>/dev/null`. If ALL culprits return "missing", print `⚠ Culprit commits were reverted — issue may have auto-resolved. Re-investigating...` and re-queue for investigation instead of committing. **This runs before build verification to avoid wasting 2-15 minutes building a fix for an auto-resolved issue.**

**Build-verified fast path:** If `notes/${ISSUE_SLUG}.json` contains `"build_verified": true` (set by Builder/Tester after successful autoninja), skip the full build verification and only run `ninja -n -C out/${OUT_DIR} ${OBJ_TARGET}` dry-run to confirm build graph integrity. This avoids redundant 2-15 minute rebuilds since the Builder already verified the fix compiles. If dry-run detects work is needed (e.g. concurrent changes invalidated the build), fall through to the full autoninja path below.

**Build verification with dry-run optimization:** First run `ninja -n -C out/${OUT_DIR} ${OBJ_TARGET}` (dry-run). If exit code is 0 AND output contains `no work to do`, the build is already verified — skip the full build and proceed to Step 3. If exit code is non-zero (bad build graph), treat as build failure — rollback and re-queue. Otherwise (exit code 0 but work is needed AND `build_verified` is NOT true in notes), run `autoninja -C out/${OUT_DIR} ${OBJ_TARGET}` for full verification.

Fail → **rollback** changes with `git checkout -- <files_changed>`, re-queue issue, **stop**.

## Step 3: GN Check (conditional)

Only if `has_gn_files` is true in the staging result:

```bash
gn check out/${OUT_DIR}
```

Fail → re-queue, **stop**.

## Step 4: Review Routing

Decide whether to spawn an independent Reviewer based on fix complexity:

```
error_category = result.error_category
file_count     = result.file_count
diff_lines     = result.diff_lines
has_gn_files   = result.has_gn_files

# GN files are high-risk — always require independent review
IF has_gn_files:
  → SPAWN independent Reviewer agent (Step 5).

ELIF error_category ∈ config.reviewBypass.categories (format_check, source_scan):
  → SKIP review. Commit with tag [auto-reviewed].
  
ELIF file_count <= config.reviewBypass.autoMaxFiles (3)
  AND diff_lines <= config.reviewBypass.autoMaxDiffLines (30):
  → SKIP review. Commit with tag [auto-reviewed].
  
ELIF error_category ∈ config.reviewBypass.lightCategories (missing_include, undefined_reference, redefinition)
  AND file_count <= config.reviewBypass.lightMaxFiles (5)
  AND diff_lines <= config.reviewBypass.lightMaxDiffLines (50):
  → SKIP review. Commit with tag [light-review].
  
ELSE:
  → SPAWN independent Reviewer agent (Step 5).
```

When review is skipped, log `review_skipped: true` and `review_skip_reason` in state.json issue entry. Print: `⏩ Review skipped (${reason}) — committing directly.`

## Step 5: Independent Review (when triggered)

Spawn Reviewer with timeout `${TIMEOUT_REVIEWER}` minutes (from config `fixer.timeouts.reviewerMinutes`). **Pre-compute diff stats** and pass `DIFF_LINES` and `FILE_COUNT` from the staging result to the Reviewer template — this allows Reviewer to skip `git diff --stat` (saves 100-300ms).

- `approved` with `high` or `medium` confidence → proceed to Step 6.
- `approved` with `low` confidence → ask user via `AskUserQuestion`: "${ISSUE_KEY} fix approved but with low confidence (${SCORE}/100). Commit anyway? / Skip / Review diff manually" — only proceed on explicit confirmation.
- `rejected` → re-queue with feedback (max `${MAX_ATTEMPTS}`), **stop**.
- Timeout → re-queue, **stop**.

## Step 6: Commit

```bash
git add <files>   # never -A
git commit -m "Pump Sheriff: ${fix_summary}"
```

**CRITICAL: The commit message MUST start with "Pump Sheriff: " prefix. Never use other prefixes like "Fix build break:", "Fix test failure:", etc. The format is always `Pump Sheriff: <description>`.** Example: `Pump Sheriff: adapted Edge MICROSOFT_EDGE_BRANDING block`

**Rollback on failure:** If `git add` fails, stop and re-queue. If `git commit` fails (e.g., pre-commit hook, disk full), unstage with `git reset HEAD` to prevent stale staged files leaking into the next commit, then re-queue the issue.

If review was skipped, append the skip tag: `[auto-reviewed]` or `[light-review]`.
If low confidence, append: `[low-confidence — please verify]`.

Print: `🔔 Committed locally: ${ISSUE_KEY} — "Pump Sheriff: ${fix_summary}" (${files_changed} file(s)) · push pending: git push origin ${BRANCH}`

## Step 7: Post-Commit

1. Update state.json: mark issue status, increment `fixes_since_last_gn_check`, add to `committed_since_last_gn_check`. If `has_gn_files` was true in staging result, set `gn_files_modified_in_session: true` and increment `gn_relevant_since_last_check` in orchestrator state (used by dispatch cycle to conditionally trigger GN checks — only when GN-relevant files were actually changed).
2. Fix knowledge base was already updated by `commit_staging.py --update-knowledge` in Step 1 (no separate vpython3 call needed).

**Never push.** Human pushes. Always remind the user that local Pump Sheriff commits still need to be pushed.
