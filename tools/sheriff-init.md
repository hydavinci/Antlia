# Sheriff Initialization — Steps 0-3

This file contains the complete initialization sequence for the Sheriff conductor: config/token loading, branch resolution, failure fetching, session management, and state initialization.

## Step 0: Initialize

> **Follow `${PLUGIN_TOOLS}/common-init-core.md`** for: REPO_ROOT, PLUGIN_TOOLS, dirs, shell notes.
> **Follow `${PLUGIN_TOOLS}/common-init-branch.md`** for: Platform Detection, Branch Check & Sync, OUT_DIR.
> **Follow `${PLUGIN_TOOLS}/common-init-tokens.md`** for: Token acquisition, refresh, observability.
> **Follow `${PLUGIN_TOOLS}/common-init-utils.md`** for: validate_antlia_json_batch, write_issue_json.
> **Follow `${PLUGIN_TOOLS}/token-management.md`** for: token acquisition functions.

Resolve `PLUGIN_AGENTS = ${PLUGIN_DIR}/agents`. Read `${PLUGIN_TOOLS}/progress-display-reference.md` once into memory. Run `ensure_antlia_dirs` to create all `.antlia/` subdirectories.

**Load config + fetch tokens + alias in parallel:**

Print startup steps:
```
[1/3] Loading config + fetching tokens...
```

Run config loading and token fetching concurrently (saves 500-1500ms by overlapping vpython3 cold start with az CLI calls):

    # Start all in parallel
    CONFIG_TMP="${REPO_ROOT}/.antlia/.config_env_$$"
    vpython3 ${PLUGIN_TOOLS}/scripts/load_config.py --config ${PLUGIN_TOOLS}/antlia-config.json --profile sheriff \
      --cleanup --repo-root "${REPO_ROOT}" > "$CONFIG_TMP" &
    CONFIG_PID=$!

    fetch_ado_pump_tokens &
    TOKENS_PID=$!
    fetch_user_alias &
    ALIAS_PID=$!

    # Wait for all, then apply config
    wait $CONFIG_PID $TOKENS_PID $ALIAS_PID
    eval $(cat "$CONFIG_TMP")
    rm -f "$CONFIG_TMP"
    validate_tokens ADO_TOKEN PUMP_TOKEN || exit 1

**Export config vars for subagents:** After loading config, build a `CONFIG_VARS` block that will be injected into agent templates. This allows subagents to skip `load_config.py` entirely when spawned by conductor (saves ~500ms vpython3 cold start per subagent):

```bash
# Build CONFIG_VARS string for template substitution
# Include all fixer-relevant config values + shared context (avoids subagent re-detection)
detect_platform
detect_stat_mtime_flag

CONFIG_VARS="CONFIG_OUT_DIR=${CONFIG_OUT_DIR} MAX_ATTEMPTS=${MAX_ATTEMPTS} GN_MAX_ITERATIONS=${GN_MAX_ITERATIONS} FLAKY_RUNS=${FLAKY_RUNS} CACHE_TTL_MINUTES=${CACHE_TTL_MINUTES} PLATFORM=${PLATFORM} STAT_MTIME_FLAG='${STAT_MTIME_FLAG}' REPO_ROOT=${REPO_ROOT} PLUGIN_DIR=${PLUGIN_DIR} PLUGIN_TOOLS=${PLUGIN_TOOLS}"
```

If either token is empty → `"AAD token fetch failed. Run az login."` and stop.
If USER_ALIAS is empty → set `SKIP_ASSIGNMENT_CHECK = true`.

Print: `[2/3] Fetching tokens... ✔`

## Step 1: Resolve Branch + Fetch Failures + GN Pre-check (parallel)

Print: `[3/3] Resolving branch + polling PumpUI + GN pre-check...`

Run all three concurrently:

**Branch:** `curl -s "${ADO_BASE}/_apis/git/repositories/${ADO_REPO}/pullRequests/${PR_ID}?api-version=${ADO_API_VER}" -H "Authorization: Bearer $ADO_TOKEN"` → parse `sourceRefName` → `BRANCH`, `title`, `createdBy`.

**Puller:** Spawn with substituted `agents/antlia-puller.md`. On `"ok"` → read `.antlia/pull_result.json`. On `"error: <reason>"` → increment `puller_consecutive_failures` in state, apply circuit breaker logic (see Pull Loop section). If this is the initial pull (Step 1), stop and tell user: "PumpUI data fetch failed: ${reason}. Check network and try again."

**GN Pre-check (background, conditional):** After Puller returns, use `GN_PRECHECK_MODE` from config. If `"skip_initial"`, skip and print `ℹ GN pre-check skipped by config.` If `"when_gn_related"` (default), scan `pull_result.json` build breaks for GN-related signals (`link_error`, dependency/deps/gn text); only spawn when at least one is found, otherwise print `ℹ No GN-related build breaks — skipping GN pre-check.` If `"always"`, spawn whenever build breaks exist. Save the task ID as `GN_PRECHECK_TASK`. Results are consumed in the GN Check Phase.

**Zero-failure early exit:** If `pull_result.json` has 0 build_breaks AND 0 test_failures: If a stale `state.json` exists for a different PR, auto-clean it and print `ℹ Cleaned up stale session for PR ${OLD_ID}.` Then print `✔ No failures found for PR ${PR_ID}. All clear!` and stop. This check runs BEFORE session setup (Step 2) to avoid unnecessary stash/branch operations.

## Step 2: Session Check + Confirm

**Working directory check (CRITICAL):** Before anything else, verify the repo is clean:
```bash
GIT_STATUS_OUTPUT=$(git status --porcelain)
if [ -n "$GIT_STATUS_OUTPUT" ]; then
    # Uncommitted changes detected
fi
```
If dirty, **auto-stash** without prompting: `git stash push -m "antlia-sheriff: stashed before session"`. Print `⚠ Auto-stashed ${FILE_COUNT} uncommitted files.` Reset `GIT_STATUS_OUTPUT=""` after stash.

Check `.antlia/state.json` for existing session:
- Same `pr_id` → validate before resuming:
  - Check current branch matches `state.branch` (`git branch --show-current`). If different → **auto-overwrite**: checkout `state.branch`, print `⚠ Branch changed externally (was ${actual_branch}, expected ${state.branch}). Auto-switched back to ${state.branch}.`
  - Check if new commits exist since `last_sync_at` (`git log --oneline ${state.branch}..origin/${state.branch}`). If any → print `⚠ ${N} new commits on remote since last sync. Will re-sync before continuing.`
  - Resume.
- Different `pr_id` → **auto-discard** old session. Clean up stale investigation symlinks: `find ${REPO_ROOT}/.antlia/investigation -type l -delete 2>/dev/null`. Print `ℹ Discarded stale session for PR ${OLD_ID}. Starting PR ${NEW_ID}.`
- No state file → new session.

If DRY_RUN: print `Dry-run mode: preview only, no fixes or commits.`

Print summary: `▶ Found ${TOTAL} issues on ${BRANCH}. Build breaks will be selected one by one.` Do not begin fixing build break targets before the selection prompt; the user explicitly invoked `/antlia-sheriff`, but build break target choice is still confirmed one at a time.

## Step 3: Initialize State

**New:** Create `.antlia/`, `.antlia/notes/`. Write `state.json` per `schemas/state.schema.json`. Validate immediately: `validate_antlia_json "${REPO_ROOT}/.antlia/state.json" "state"` — if validation fails, the initial state structure has a bug; print the validation error and stop. Set `phase: "gn_check"`. Initialize `${PARALLEL}` idle slots. Set `selected_build_break_target: null`, `build_break_stable_count: 0`, and `build_break_count_last_poll: 0` for controlled build break selection and stuck detection. Set `overlapped_tf_active: false` and `orchestrator.active_targets: []` for overlapped phase execution.

**Resume:** Before resetting slots, validate stale agent state:
1. For each busy slot with `start_time`: check if output file exists (investigation or notes JSON) with mtime > start_time → agent finished, collect results before resetting.
2. If elapsed > (agent timeout + 5min) and no output file → agent crashed, mark issue `"failed"` (reason: `agent_crash_on_resume`).
3. Reuse `GIT_STATUS_OUTPUT` from Step 2 to check for uncommitted changes from in-flight fixers (no need to re-run `git status`). If non-empty → stash with `git stash push -m "antlia-resume: ${ISSUE_KEY}"`.
4. Re-pull from PumpUI to validate fix_queue entries still exist.
Then reset slots to idle, keep `fix_queue` (minus resolved entries), clear `active_fixers` and `active_reviewers`.
