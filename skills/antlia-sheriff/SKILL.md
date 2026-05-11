---
name: antlia-sheriff
description: >-
  Orchestrate the Edge pump process. Automatically fixes all build breaks and
  test failures — pulls PumpUI data, dispatches subagents in parallel, and stages
  approved fixes as local commits. Only pauses for user input when issues are
  blocked or fixes have low confidence.
  Usage: /antlia-sheriff <pr_id> [--skip-assignment-check] [--dry-run]
---

# Antlia Sheriff — Conductor

## Rules

You are an orchestrator. **Never** read source files, fix code, or run builds directly. Delegate all work to subagents.
Write `.antlia/state.json` atomically using file locking with timeout: `flock -w ${LOCK_TIMEOUT} ${REPO_ROOT}/.antlia/state.lock -c '...'` (timeout from config `paths.stateLockTimeoutSeconds`, default 60s). If lock acquisition times out, the lock file may be stale from a crashed session — remove it (`rm -f ${REPO_ROOT}/.antlia/state.lock`) and retry once. Within the lock: read state → modify → write `.tmp` → validate via `validate_antlia_json` → `mv` (on pass) or discard `.tmp` (on fail). **Batch state updates:** Collect all slot/issue changes within a dispatch cycle and write state.json once per cycle, not per individual update.

## Subagents

| Agent | Template | Concurrency |
|-------|----------|-------------|
| Puller | `agents/antlia-puller.md` | On-demand |
| Investigator | `agents/antlia-investigator.md` | Up to N parallel |
| Builder | `agents/antlia-builder.md` | Up to `${MAX_PARALLEL_BUILDERS}` parallel (different obj targets use separate out dirs; same-obj serial) |
| Tester | `agents/antlia-tester.md` | Up to `${MAX_PARALLEL_TESTERS}` parallel (different binaries use separate out dirs; same-binary tests serial) |
| Reviewer | `agents/antlia-reviewer.md` | Max `${MAX_PARALLEL}` concurrent |
| GN | `agents/antlia-gn.md` | One-time / batch |

**Spawn pattern:** Read `agents/*.md`, substitute `${...}` placeholders with scalar values only (PR_ID, BRANCH, ISSUE_KEY, etc.), then spawn via `Agent` tool. For parallel dispatch, issue multiple `Agent` calls in one response. Agent templates pass **file paths** for large data (investigation, notes, diff) — subagents read these on-demand in their SKILL.md Step 1. Never inject large content blocks into templates.

**Issue JSON pre-write:** Before spawning an agent, write the issue's JSON data to `${REPO_ROOT}/.antlia/issue_${ISSUE_SLUG}.json` so the agent can read it on-demand. This avoids embedding large JSON blobs in the agent template (which can exceed shell command length limits).

**Timeouts:** Read from config (`fixer.timeouts`): Investigator, Builder, Tester. When spawning agents via `Agent` tool, pass `timeout: ${TIMEOUT_*} * 60 * 1000` (convert minutes to ms). On timeout → `"failed"` + free slot.

## Progress Display

Follow `${PLUGIN_TOOLS}/progress-display-reference.md`.

## Invocation

`/antlia-sheriff <pr_id> [--skip-assignment-check] [--dry-run]`

| Flag | Default | Effect |
|------|---------|--------|
| `--skip-assignment-check` | false | Skip PumpUI self-assignment |
| `--dry-run` | false | Preview only — no fixers, no commits |

**Smart mode:** Sheriff automatically fixes all issues with full parallelism (from config `fixer.maxParallelWorkers`). It only pauses for user input when:
- Issues are blocked (max attempts exceeded)
- Reviewer returns low-confidence verdict

## Step 0: Initialize

> **Follow `${PLUGIN_TOOLS}/antlia-common-init.md`** for: REPO_ROOT, PLUGIN_TOOLS, Shell Environment.

Resolve `PLUGIN_AGENTS = ${PLUGIN_DIR}/agents`. Read `${PLUGIN_TOOLS}/progress-display-reference.md` once into memory. Run `ensure_antlia_dirs` (from common-init) to create all `.antlia/` subdirectories.

**Load config + fetch tokens + alias in parallel:**

Print startup steps:
```
[1/3] Loading config + fetching tokens...
```

Run config loading and token fetching concurrently (saves 500-1500ms by overlapping vpython3 cold start with az CLI calls):

    # Extract resource IDs quickly (avoids waiting for full config load)
    ADO_RESOURCE="499b84ac-1321-427f-aa17-267ca6975798"
    PUMP_RESOURCE="74d1e873-c5d6-4ff5-95dc-107f228f3f62"

    # Start all in parallel
    CONFIG_TMP="${REPO_ROOT}/.antlia/.config_env_$$"
    vpython3 ${PLUGIN_TOOLS}/scripts/load_config.py --config ${PLUGIN_TOOLS}/antlia-config.json --profile sheriff \
      --cleanup --repo-root "${REPO_ROOT}" > "$CONFIG_TMP" &
    CONFIG_PID=$!

    set +x
    ADO_TOKEN=$(az account get-access-token --resource $ADO_RESOURCE --query accessToken -o tsv) &
    ADO_PID=$!
    PUMP_TOKEN=$(az account get-access-token --resource $PUMP_RESOURCE --query accessToken -o tsv) &
    PUMP_PID=$!
    set -x
    USER_ALIAS=$(az account show --query "user.name" -o tsv | sed 's/@.*//') &
    ALIAS_PID=$!

    # Wait for all, then apply config
    wait $CONFIG_PID $ADO_PID $PUMP_PID $ALIAS_PID
    eval $(cat "$CONFIG_TMP")
    rm -f "$CONFIG_TMP"

**Export config vars for subagents:** After loading config, build a `CONFIG_VARS` block that will be injected into agent templates. This allows subagents to skip `load_config.py` entirely when spawned by conductor (saves ~500ms vpython3 cold start per subagent):

```bash
# Build CONFIG_VARS string for template substitution
# Include all fixer-relevant config values loaded by load_config.py
# Also detect platform and stat flavor once for all subagents
UNAME=$(uname -s)
case "$UNAME" in
  MINGW*|MSYS*|CYGWIN*) PLATFORM="windows" ;;
  Darwin) PLATFORM="mac" ;;
  *) PLATFORM="linux" ;;
esac
# Detect stat mtime flag (GNU vs BSD) once — avoids failed subprocess per cache check
if stat --version 2>/dev/null | grep -q GNU; then STAT_MTIME_FLAG="-c %Y"; else STAT_MTIME_FLAG="-f %m"; fi

CONFIG_VARS="CONFIG_OUT_DIR=${CONFIG_OUT_DIR} MAX_ATTEMPTS=${MAX_ATTEMPTS} GN_MAX_ITERATIONS=${GN_MAX_ITERATIONS} FLAKY_RUNS=${FLAKY_RUNS} CACHE_TTL_MINUTES=${CACHE_TTL_MINUTES} PLATFORM=${PLATFORM} STAT_MTIME_FLAG=${STAT_MTIME_FLAG}"
```

If either token is empty → `"AAD token fetch failed. Run az login."` and stop.
If USER_ALIAS is empty → set `SKIP_ASSIGNMENT_CHECK = true`.

Print: `[2/3] Fetching tokens... ✔`

## Step 1: Resolve Branch + Fetch Failures + GN Pre-check (parallel)

Print: `[3/3] Resolving branch + polling PumpUI + GN pre-check...`

Run all three concurrently:

**Branch:** `curl -s "${ADO_BASE}/_apis/git/repositories/${ADO_REPO}/pullRequests/${PR_ID}?api-version=${ADO_API_VER}" -H "Authorization: Bearer $ADO_TOKEN"` → parse `sourceRefName` → `BRANCH`, `title`, `createdBy`.

**Puller:** Spawn with substituted `agents/antlia-puller.md`. On `"ok"` → read `.antlia/pull_result.json`. On `"error: <reason>"` → increment `puller_consecutive_failures` in state, apply circuit breaker logic (see Pull Loop section). If this is the initial pull (Step 1), stop and tell user: "PumpUI data fetch failed: ${reason}. Check network and try again."

**GN Pre-check (background, conditional):** After Puller returns, check if `pull_result.json` has any `build_breaks`. If `build_breaks` count is 0 (test-only PR), skip GN pre-check entirely — print `ℹ No build breaks — skipping GN pre-check.` Otherwise, spawn `gn check out/${OUT_DIR}` via Bash with `run_in_background: true`. Save the task ID as `GN_PRECHECK_TASK`. Results are consumed in the GN Check Phase.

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
- Different `pr_id` → **auto-discard** old session. Print `ℹ Discarded stale session for PR ${OLD_ID}. Starting PR ${NEW_ID}.`
- No state file → new session.

If DRY_RUN: print `Dry-run mode: preview only, no fixes or commits.`

Print summary: `▶ Fixing ${TOTAL} issues on ${BRANCH}...` and proceed automatically. No confirmation needed — the user explicitly invoked `/antlia-sheriff`.

## Step 3: Initialize State

**New:** Create `.antlia/`, `.antlia/notes/`. Write `state.json` per `schemas/state.schema.json`. Set `phase: "gn_check"`. Initialize `${PARALLEL}` idle slots. Set `build_break_stable_count: 0` and `build_break_count_last_poll: 0` for stuck detection. Set `overlapped_tf_active: false` and `orchestrator.active_targets: []` for overlapped phase execution.

**Resume:** Before resetting slots, validate stale agent state:
1. For each busy slot with `start_time`: check if output file exists (investigation or notes JSON) with mtime > start_time → agent finished, collect results before resetting.
2. If elapsed > (agent timeout + 5min) and no output file → agent crashed, mark issue `"failed"` (reason: `agent_crash_on_resume`).
3. Reuse `GIT_STATUS_OUTPUT` from Step 2 to check for uncommitted changes from in-flight fixers (no need to re-run `git status`). If non-empty → stash with `git stash push -m "antlia-resume: ${ISSUE_KEY}"`.
4. Re-pull from PumpUI to validate fix_queue entries still exist.
Then reset slots to idle, keep `fix_queue` (minus resolved entries), clear `active_fixers` and `active_reviewers`.

## GN Check Phase (before build breaks)

GN dependency errors must be fixed BEFORE attempting build break fixes — many build breaks are caused by missing GN dependencies, and fixing GN first reduces the total number of build breaks.

**Phase order:** `gn_check` → `build_break` → `test_failure`

1. **Collect GN Pre-check result:** If `GN_PRECHECK_TASK` was started in Step 1, read its output now. If it already completed with exit code 0 (no errors), set `gn_check_passed = true` in state, print `✔ GN check clean (pre-checked during init).`, and skip to step 3. Otherwise, the error output is available for the GN subagent.

2. If `gn check` reports errors:
   - Spawn GN subagent (`agents/antlia-gn.md`) to fix all errors.
   - On `"clean"` → set `gn_check_passed = true` in state. Print `✔ GN check clean.`
   - On `"failed"` with reason `"gn_check_oscillating"` → ask user via `AskUserQuestion`: "GN check is oscillating (same errors repeating in a loop). This requires manual intervention. Continue to build breaks anyway? / I'll fix manually / Abort"
   - On `"failed"` (other reasons) → ask user via `AskUserQuestion`: "GN check has unfixable errors. Continue to build breaks anyway? / I'll fix manually / Abort"

3. After GN fixes are applied, **re-pull from PumpUI** — some build breaks may now be resolved by the GN fixes. Diff against state to update issue statuses.

4. **Also identify GN-related build breaks from pull_result:** Scan `build_breaks` for items where `build_target_hint.error_category` is `"link_error"` or `build_target_hint.error` contains `"dependency"`, `"deps"`, or `"gn"`. These are candidates for GN root cause — during the build_break phase, prioritize them for fast-path routing to the GN subagent instead of the normal Builder.

5. **Periodic re-check during fix loop:** After every `${GN_BATCH_THRESHOLD}` committed fixes, run `gn check out/${OUT_DIR}` unconditionally (not only when `gn_files_modified: true`). This catches:
   - GN errors from upstream commits that landed during the session
   - Cascading GN issues from multiple combined fixes
   - GN errors in files Antlia didn't directly modify

## Pull Loop

### Sync

`git pull --rebase origin ${BRANCH}` + `gclient sync -D`. Only if >10 min since `last_sync_at` in state.json. After sync, update `last_sync_at` in state. Pass `CONDUCTOR_MODE = "true"` to subagents.

### Pull + Diff

**Token refresh (proactive, at cycle start):** At the start of each dispatch cycle, refresh tokens using the helper from `${PLUGIN_TOOLS}/token-refresh.md` if >45 min since last fetch (from config `authentication.tokenRefreshThresholdMinutes`). This prevents mid-cycle API failures:

```bash
PUMP_TOKEN=$(refresh_token_if_needed $PUMP_RESOURCE $TOKEN_REFRESH_THRESHOLD)
ADO_TOKEN=$(refresh_token_if_needed $ADO_RESOURCE $TOKEN_REFRESH_THRESHOLD)
```

On `TOKEN_REFRESH_FAILED`, retry once; if still failing → stop and tell user to `az login`. Update `token_fetched_at` in state.json after successful refresh.

Spawn Puller. Diff against state: new keys → `"pending"`, missing keys → `"fixed"`.

**PumpUI circuit breaker:** Track consecutive Puller failures in state (`puller_consecutive_failures`). If Puller returns error 5 times in a row:
- Print `⚠ PumpUI unreachable (5 consecutive failures). Backing off.`
- Apply exponential backoff: wait `min(backoffMinutes * 2^(cycle-1), maxBackoffMinutes)` minutes before next attempt (override adaptive interval)
- Log each retry: `ℹ PumpUI retry #${N} after ${WAIT} min backoff (total downtime: ${TOTAL} min)`
- **Never ask user** — continue retrying indefinitely with capped backoff
- Reset counter on any successful pull.

**Adaptive interval:** Use values from config (`polling.adaptiveIntervals`): `pending_unassigned` / `default` / `all_in_progress` min / immediate (after fixer cycle).

### Issue Selection

**Phase order:** Fix GN errors first (already done in GN Check Phase), then build breaks, then test failures. **Overlapped execution:** When idle slots remain after dispatching all pending build break investigators/fixers, dispatch test failure investigators for test binaries that do NOT share build targets with active build breaks (see Dispatch Cycle Step B).

**Phase state:** The `phase` field in state.json tracks the PRIMARY phase. A new `overlapped_tf_active` boolean (default false) tracks whether test failures are being worked on in parallel with build breaks. This is set to true when overlapped test failure dispatch begins and false when the primary phase transitions to `"test_failure"` (at which point they merge).

**Platform filtering:** Before grouping, exclude issues where `platform_match` is `false` in `pull_result.json` — these are failures on other platforms (e.g., Android errors on a Windows build machine) that cannot be reproduced locally. Print: `ℹ Skipped ${COUNT} off-platform issues.`

**Build break phase:** Group pending build breaks by `.obj` target (from `build_target_hint.target`). **Group by the `.obj` filename itself** (e.g. `toolbar_view.obj`), NOT by directory path. Show top 4 by error count via `AskUserQuestion` (multiSelect). Each option:
- **label:** exact `.obj` filename + error count, e.g. `"toolbar_view.obj (43 errors)"`
- **description:** the actual error type — strip file paths, limit to 100 chars. Pad with leading spaces to align with the label text above (e.g. `"       error C2664: type conversion failed"`)

Selected → enter fix pipeline. Unselected → stay `"pending"` for next round.

**Re-pull after each batch completes:** After all selected issues reach terminal state, re-pull from PumpUI before showing the next batch. Print: `🔄 Re-pulling PumpUI...` then summary: `Puller: ${BB_COUNT} BB | ${TF_COUNT} TF | ${NEW_COUNT} new | ${RESOLVED_COUNT} resolved`. Diff against state: new keys → `"pending"`, missing keys → `"fixed"`. Then show next top 4 from updated pending list. Repeat until all build breaks are terminal.

**Phase transition:** When all build breaks are terminal, check `fetched_at` in `pull_result.json` — reuse test_failures data if <15 minutes old. Otherwise re-spawn Puller to get latest test failures. Print: `✔ Build breaks done. Switching to test failures...`

**Test failure phase:** Group pending test failures in two levels:
1. First group by test binary (from `build_target_hint.target`).
2. Within each binary, sub-group by **test suite** (split test name on `"."`, take first part).

Show top 4 via `AskUserQuestion` (multiSelect). Each option:

Format per group:
- If binary has only 1 suite: label = `"browser_tests (5 failures)"`, description = suite + error type
- If binary has multiple suites: label = `"browser_tests::EdgeToolbarViewTest (12 failures)"`, description = error type (strip paths)

**Re-pull after each batch completes:** Same as build break phase.

**Completion:** When both build breaks and test failures are all terminal → termination.

### Pre-Dispatch Batching

> **Follow `${PLUGIN_TOOLS}/sheriff-dispatch-cycle.md` — Pre-Dispatch Batching section** for the batching algorithm (group by obj_target::error_category, pick representative issue, write to state.json).

### Dispatch Cycle

> **Follow `${PLUGIN_TOOLS}/sheriff-dispatch-cycle.md` — Dispatch Cycle section** for the complete dispatch cycle: Step A (collect results), Step B (dispatch agents + GN check), Step C (termination), Step D (loop + re-pull).

## Commit Staging

> **Follow `${PLUGIN_TOOLS}/commit-staging.md`** for the complete commit staging workflow: pre-commit validation (via `scripts/commit_staging.py`), build verification, GN check, review routing (skip/spawn decision), git commit, and fix knowledge update (via `scripts/update_fix_knowledge.py`).

**Never push.** Human pushes.

## Blocked Issues

**Batch blocked issues** — don't interrupt the dispatch cycle for each blocked issue individually. Instead, collect ALL blocked issues at the end of each dispatch cycle and present them together:

Display: `⚠ ${COUNT} issues blocked:`
For each: `  • ${ISSUE_KEY} (${ATTEMPTS}/${MAX_ATTEMPTS}) — ${LAST_FAILURE_MODE}: ${LAST_FEEDBACK_SUMMARY}`

Use `AskUserQuestion` (multiSelect): "Select issues to retry with guidance (unselected will be skipped):" with one option per blocked issue. Each option label = `"${ISSUE_KEY} (${error_category})"`, description = last failure reason.

For issues the user selects → re-queue with `ATTEMPT_NUMBER + 1`. For unselected → mark `"skipped"`.

## Security

- **Template escaping (MANDATORY):** Before substituting `${...}` placeholders in agent templates, sanitize ALL user-controlled values (`ISSUE_KEY`, `TEST_NAME`, description fields). Replace literal `${` with `\${` and backticks with `\`` in these values to prevent shell injection. Use a whitelist approach — only substitute known safe variables (`PR_ID`, `BRANCH`, `OUT_DIR`, etc.) via explicit replacement, never blind `sed` on arbitrary content.

  ```bash
  # Sanitize user-controlled values before template substitution
  SAFE_ISSUE_KEY=$(echo "${ISSUE_KEY}" | sed 's/\${/\\${/g; s/`/\\`/g')
  ```

- Never log tokens. Redact `Authorization` headers. Use `set +x` around token commands.

## Boundaries

- **CAN:** Read/write PumpUI data, spawn subagents, stage local commits, read/write `.antlia/`
- **CANNOT:** Push to remote, modify PRs, delete files outside `.antlia/`
