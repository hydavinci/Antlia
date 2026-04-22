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
Write `.antlia/state.json` atomically using file locking with timeout: `flock -w ${LOCK_TIMEOUT} ${REPO_ROOT}/.antlia/state.lock -c '...'` (timeout from config `paths.stateLockTimeoutSeconds`, default 60s). If lock acquisition times out, the lock file may be stale from a crashed session — remove it (`rm -f ${REPO_ROOT}/.antlia/state.lock`) and retry once. Within the lock: read state → modify → **validate schema in-memory** → write `.tmp` → `mv`. If validation fails, discard changes and log error (do NOT write .tmp). **Batch state updates:** Collect all slot/issue changes within a dispatch cycle and write state.json once per cycle, not per individual update.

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
- Session start confirmation
- Issues are blocked (max attempts exceeded)
- Reviewer returns low-confidence verdict
- PumpUI is unreachable for extended period

## Step 0: Initialize

> **Follow `${PLUGIN_TOOLS}/antlia-common-init.md`** for: REPO_ROOT, PLUGIN_TOOLS, Shell Environment.

Resolve `PLUGIN_AGENTS = ${PLUGIN_DIR}/agents`. Read `${PLUGIN_TOOLS}/progress-display-reference.md` once into memory. Ensure cache directory exists: `mkdir -p ${REPO_ROOT}/.antlia/cache/semantic_search`.

**Load config + fetch tokens + alias in parallel:**

Print startup steps:
```
[1/3] Loading config...
```

    eval $(vpython3 -c "
    import json
    c = json.load(open('${PLUGIN_TOOLS}/antlia-config.json'))
    print(f'ADO_RESOURCE={c[\"authentication\"][\"aad\"][\"resourceIds\"][\"ado\"]}')
    print(f'PUMP_RESOURCE={c[\"authentication\"][\"aad\"][\"resourceIds\"][\"pumpui\"]}')
    print(f'ADO_BASE={c[\"api\"][\"endpoints\"][\"ado\"][\"baseUrl\"]}')
    print(f'ADO_REPO={c[\"api\"][\"git\"][\"repoName\"]}')
    print(f'ADO_API_VER={c[\"api\"][\"endpoints\"][\"ado\"][\"apiVersion\"]}')
    print(f'MAX_ATTEMPTS={c[\"fixer\"][\"maxAttemptsBeforeBlocked\"]}')
    print(f'GN_BATCH_THRESHOLD={c[\"fixer\"][\"gnCheckBatchThreshold\"]}')
    print(f'MAX_PARALLEL={c[\"fixer\"][\"maxParallelWorkers\"]}')
    print(f'TIMEOUT_INVESTIGATOR={c[\"fixer\"][\"timeouts\"][\"investigatorMinutes\"]}')
    print(f'TIMEOUT_BUILDER={c[\"fixer\"][\"timeouts\"][\"builderMinutes\"]}')
    print(f'TIMEOUT_TESTER={c[\"fixer\"][\"timeouts\"][\"testerMinutes\"]}')
    print(f'TIMEOUT_REVIEWER={c[\"fixer\"][\"timeouts\"][\"reviewerMinutes\"]}')
    print(f'MAX_PARALLEL_TESTERS={c[\"fixer\"].get(\"maxParallelTesters\", 2)}')
    print(f'MAX_PARALLEL_BUILDERS={c[\"fixer\"].get(\"maxParallelBuilders\", 2)}')
    print(f'TOKEN_REFRESH_THRESHOLD={c[\"authentication\"][\"tokenRefreshThresholdMinutes\"]}')
    ")

    set +x
    ADO_TOKEN=$(az account get-access-token --resource $ADO_RESOURCE --query accessToken -o tsv) &
    PUMP_TOKEN=$(az account get-access-token --resource $PUMP_RESOURCE --query accessToken -o tsv) &
    set -x
    USER_ALIAS=$(az account show --query "user.name" -o tsv | sed 's/@.*//') &
    wait

If either token is empty → `"AAD token fetch failed. Run az login."` and stop.
If USER_ALIAS is empty → set `SKIP_ASSIGNMENT_CHECK = true`.

Print: `[2/3] Fetching tokens... ✔`

**Cache cleanup (non-blocking):**

```bash
vpython3 << 'PYEOF'
import json, os, time

repo_root = os.environ.get('REPO_ROOT', '.')
config_path = os.environ.get('PLUGIN_TOOLS', '.') + '/antlia-config.json'

try:
    with open(config_path) as f:
        cfg = json.load(f)
    ttl_minutes = cfg.get('cache', {}).get('semanticSearch', {}).get('ttlMinutes', 240)
    quota_mb = cfg.get('paths', {}).get('cacheDiskQuotaMB', 100)
except Exception:
    ttl_minutes, quota_mb = 240, 100

cache_dir = os.path.join(repo_root, '.antlia', 'cache', 'semantic_search')
if os.path.isdir(cache_dir):
    ttl_secs = ttl_minutes * 60
    now = time.time()
    total_size = 0
    files_by_age = []
    for f in os.listdir(cache_dir):
        path = os.path.join(cache_dir, f)
        if not os.path.isfile(path):
            continue
        mtime = os.path.getmtime(path)
        size = os.path.getsize(path)
        # Evict expired entries
        if now - mtime > ttl_secs:
            os.remove(path)
            continue
        files_by_age.append((mtime, size, path))
        total_size += size
    # Enforce disk quota (evict oldest first)
    quota_bytes = quota_mb * 1024 * 1024
    if total_size > quota_bytes:
        files_by_age.sort()  # oldest first
        for mtime, size, path in files_by_age:
            if total_size <= quota_bytes:
                break
            os.remove(path)
            total_size -= size
PYEOF
```

## Step 1: Resolve Branch + Fetch Failures (parallel)

Print: `[3/3] Resolving branch + polling PumpUI...`

Run both concurrently:

**Branch:** `curl -s "${ADO_BASE}/_apis/git/repositories/${ADO_REPO}/pullRequests/${PR_ID}?api-version=${ADO_API_VER}" -H "Authorization: Bearer $ADO_TOKEN"` → parse `sourceRefName` → `BRANCH`, `title`, `createdBy`.

**Puller:** Spawn with substituted `agents/antlia-puller.md`. On `"ok"` → read `.antlia/pull_result.json`. On error → stop.

## Step 2: Session Check + Confirm

**Working directory check (CRITICAL):** Before anything else, verify the repo is clean:
```bash
if [ -n "$(git status --porcelain)" ]; then
    # Uncommitted changes detected
fi
```
If dirty, use `AskUserQuestion`: "Working directory has uncommitted changes (${FILE_COUNT} files). These may conflict with Sheriff's fixes. Stash them? / Abort / Continue anyway (unsafe)" → On "Stash": `git stash push -m "antlia-sheriff: stashed before session"`. On "Abort": stop. On "Continue anyway": print `⚠ Proceeding with dirty working directory — conflicts may occur.`

Check `.antlia/state.json` for existing session:
- Same `pr_id` → validate before resuming:
  - Check current branch matches `state.branch` (`git branch --show-current`). If different → warn user: "Branch changed externally (state: ${state.branch}, current: ${actual_branch}). Overwrite / Cancel?"
  - Check if new commits exist since `last_sync_at` (`git log --oneline ${state.branch}..origin/${state.branch}`). If any → print `⚠ ${N} new commits on remote since last sync. Will re-sync before continuing.`
  - Resume.
- Different `pr_id` → `AskUserQuestion`: "Found active session for PR ${OLD_ID}. Starting PR ${NEW_ID} will discard progress on ${OLD_ID}. Continue? / Cancel"
- No state file → new session.

**Zero-failure check:** If `pull_result.json` has 0 build_breaks AND 0 test_failures: If a stale `state.json` exists for a different PR, ask via `AskUserQuestion`: "No failures for PR ${PR_ID}. Clean up stale session for PR ${OLD_ID}? Yes / Keep" — do not silently delete. Then print `✔ No failures found for PR ${PR_ID}. All clear!` and stop.

If DRY_RUN: print `Dry-run mode: preview only, no fixes or commits.`

Use `AskUserQuestion`: "Start fixing ${TOTAL} issues on ${BRANCH}?" → Start / Cancel.

## Step 3: Initialize State

**New:** Create `.antlia/`, `.antlia/notes/`. Write `state.json` per `schemas/state.schema.json`. Set `phase: "gn_check"`. Initialize `${PARALLEL}` idle slots.

**Resume:** Before resetting slots, validate stale agent state:
1. For each busy slot with `start_time`: check if output file exists (investigation or notes JSON) with mtime > start_time → agent finished, collect results before resetting.
2. If elapsed > (agent timeout + 5min) and no output file → agent crashed, mark issue `"failed"` (reason: `agent_crash_on_resume`).
3. Check `git status --porcelain` for uncommitted changes from in-flight fixers → stash with `git stash push -m "antlia-resume: ${ISSUE_KEY}"`.
4. Re-pull from PumpUI to validate fix_queue entries still exist.
Then reset slots to idle, keep `fix_queue` (minus resolved entries), clear `active_fixers` and `active_reviewers`.

## GN Check Phase (before build breaks)

GN dependency errors must be fixed BEFORE attempting build break fixes — many build breaks are caused by missing GN dependencies, and fixing GN first reduces the total number of build breaks.

**Phase order:** `gn_check` → `build_break` → `test_failure`

1. **Always run `gn check out/${OUT_DIR}` at session start** (do NOT skip when `BUILD_BREAK_COUNT == 0` — upstream may introduce GN errors without corresponding build breaks on this platform).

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

**Token refresh:** Before each operation needing API access (Puller spawn, Investigator assignment), refresh tokens using the helper from `${PLUGIN_TOOLS}/antlia-common-init.md`:

```bash
PUMP_TOKEN=$(refresh_token_if_needed $PUMP_RESOURCE $TOKEN_REFRESH_THRESHOLD)
ADO_TOKEN=$(refresh_token_if_needed $ADO_RESOURCE $TOKEN_REFRESH_THRESHOLD)
```

On `TOKEN_REFRESH_FAILED`, retry once; if still failing → stop and tell user to `az login`. Update `token_fetched_at` in state.json after successful refresh.

Spawn Puller. Diff against state: new keys → `"pending"`, missing keys → `"fixed"`.

**PumpUI circuit breaker:** Track consecutive Puller failures in state (`puller_consecutive_failures`). If Puller returns error 5 times in a row:
- Print `⚠ PumpUI unreachable (5 consecutive failures). Backing off.`
- Wait 10 minutes before next attempt (override adaptive interval)
- After 3 back-off cycles (30 min total), ask user via `AskUserQuestion`: "PumpUI unreachable for 30 minutes. Troubleshoot: (1) Check ${PUMPUI_BASE}/health (2) Test network: curl -I ${PUMPUI_BASE} (3) Token expired? az account get-access-token. Continue waiting? / Abort?"
- Reset counter on any successful pull.

**Adaptive interval:** Use values from config (`polling.adaptiveIntervals`): `pending_unassigned` / `default` / `all_in_progress` min / immediate (after fixer cycle).

### Issue Selection

**Phase order:** Fix GN errors first (already done in GN Check Phase), then build breaks, then test failures.

**Platform filtering:** Before grouping, exclude issues where `platform_match` is `false` in `pull_result.json` — these are failures on other platforms (e.g., Android errors on a Windows build machine) that cannot be reproduced locally. Print: `ℹ Skipped ${COUNT} off-platform issues.`

**Build break phase:** Group pending build breaks by `.obj` target (from `build_target_hint.target`). Show top 4 by error count via `AskUserQuestion` (multiSelect). Each option label = exact `.obj` filename + error count (e.g. `"toolbar_view.obj (43 errors)"`). **Set description to the actual error type** — strip file paths and limit to 100 chars. Selected → enter fix pipeline. Unselected → stay `"pending"` for next round.

**Re-pull after each batch completes:** After all selected issues reach terminal state, re-pull from PumpUI before showing the next batch. Print: `🔄 Re-pulling PumpUI...` then summary: `Puller: ${BB_COUNT} BB | ${TF_COUNT} TF | ${NEW_COUNT} new | ${RESOLVED_COUNT} resolved`. Diff against state: new keys → `"pending"`, missing keys → `"fixed"`. Then show next top 4 from updated pending list. Repeat until all build breaks are terminal.

**Phase transition:** When all build breaks are terminal, check `fetched_at` in `pull_result.json` — reuse test_failures data if <15 minutes old. Otherwise re-spawn Puller to get latest test failures. Print: `✔ Build breaks done. Switching to test failures...`

**Test failure phase:** Group pending test failures in two levels:
1. First group by test binary (from `build_target_hint.target`).
2. Within each binary, sub-group by **test suite** (split test name on `"."`, take first part).

Show top 4 via `AskUserQuestion` (multiSelect). Each option:
- If binary has only 1 suite: label = `"browser_tests (5 failures)"`, description = suite + error type
- If binary has multiple suites: label = `"browser_tests::EdgeToolbarViewTest (12 failures)"`, description = error type (strip paths)

**Re-pull after each batch completes:** Same as build break phase.

**Completion:** When both build breaks and test failures are all terminal → termination.

### Pre-Dispatch Batching

After issue selection (or auto-selection), batch all selected pending issues by `(obj_target, error_category)` before entering the dispatch cycle. This reduces redundant investigations — issues with the same obj AND same error category likely share a root cause.

**Batching algorithm:**

1. For each selected issue, read `build_target_hint.target` and `build_target_hint.error_category` from `pull_result.json`.
2. Group issues into batches keyed by `"${obj_target}::${error_category}"` (e.g. `"toolbar_view.obj::type_conversion"`).
3. For each batch with >1 member, pick the **representative issue** — the one whose `description` (or `error_output` from PumpUI if available) is longest (most diagnostic detail). Prefer issues with non-empty error messages over those with truncated or generic descriptions.
4. Write batch mapping to `state.json` under `"batches"` key:

```json
"batches": {
  "toolbar_view.obj::type_conversion": {
    "representative": "issue_key_abc",
    "members": ["issue_key_abc", "issue_key_def", "issue_key_ghi"],
    "error_category": "type_conversion",
    "obj_target": "toolbar_view.obj",
    "status": "pending"
  }
}
```

5. Single-member batches are treated normally (no special handling).

**UI is unchanged:** Users still see obj-grouped options via `AskUserQuestion`. Batching is internal to the dispatch layer.

### Dispatch Cycle

Increment `cycle_count` in state (starts at 0). Set `session_start_time` on first cycle if not already set.

**Progress header:** At the start of each dispatch cycle, print:
```
[C${cycle_count} | ${ELAPSED}] ${PHASE} — ${INV_COUNT} inv · ${FIX_COUNT} fix · ${REV_COUNT} rev · Q: ${QUEUE_SIZE} · batches: ${BATCH_COUNT}
```
Where `ELAPSED` = `HH:MM:SS` since `session_start_time`, `INV_COUNT`/`FIX_COUNT`/`REV_COUNT` = busy slots by agent_type, `QUEUE_SIZE` = fix_queue length, `BATCH_COUNT` = number of active batches.

#### Step A: Collect Completed Agent Results

**Stale agent cleanup:** Before collecting results, check all busy slots for timeout. For each busy slot, compare `start_time` against `TIMEOUT_${AGENT_TYPE}` from config (+ 60s grace period). If exceeded with no response, mark issue `"failed"` (reason: `agent_timeout_no_response`), free the slot, and print: `⚠ ${agent_type} timeout: ${issue_key} — no response after ${elapsed}m`

Collect all completed agent results. **Print a status line for each result** using progress-display-reference.md event prefixes. When spawning agents, record `start_time` in the slot.

| Agent | Status | Action |
|-------|--------|--------|
| Investigator | `reproduced` | **If batch representative:** copy investigation file to all batch members (write identical `.antlia/investigation/${MEMBER_SLUG}.json` for each member, updating `issue_key`/`issue_slug` fields). Add ALL batch members to `fix_queue`. Mark batch status `"investigated"`. **Cross-binary check:** After writing investigation, extract primary symbol from `culprit_commits`. Check if other pending batches (in different binaries) share the same `(error_category, symbol)` pair. If match found, copy `culprit_commits`, `root_cause_summary`, `affected_code_snippets`, and `upstream_diff_summary` to matched batch's representative investigation file — matched batches skip their own semantic search and redundant code reading. |
| Investigator | `reproduced` (non-batch) | Add to `fix_queue` |
| Investigator | `not_repro` | Mark `not_repro`. If batch representative, mark ALL members `not_repro`. |
| Investigator | `flaky` | Mark `flaky` (terminal state). If batch representative, mark ALL members `flaky`. Print `⚠ Flaky: ${TEST_NAME} (${flaky_pass_rate} pass)`. Do not retry. |
| Investigator | `failed` | Check failure reason: **`api-error`** → mark ALL batch members `api-error` (don't retry individually — same API failure will recur). **`timeout`** → retry representative once with 2× timeout before falling back to individual investigation. **Other** → retry (max `${MAX_ATTEMPTS}`) or `blocked`. If representative exhausts retries, fall back to investigating members individually. |
| Builder/Tester | `fixed` | → Commit Staging (verify build + GN check BEFORE spawning Reviewer) |
| Builder/Tester | `failed` | Read `.antlia/notes/${ISSUE_SLUG}.json`. Check `failure_mode`: **`"build_failure"`** → fix broke compilation, block immediately (no retries). **`"test_still_failing"`** → fix didn't work, retry with full investigation (delete prior investigation, re-investigate). **`"fast_path_failed"`** → if not already fully investigated, delete investigation and fall back to full investigation; if already investigated, retry or block. **`null`/missing** → retry (max `${MAX_ATTEMPTS}`) or `blocked`. |
| Reviewer | `approved` | → Commit Staging |
| Reviewer | `rejected` | Re-queue with feedback (max `${MAX_ATTEMPTS}`) |

#### Step B: Dispatch New Agents + GN Check (parallel)

**Build breaks (obj-level batching, parallel):** Group `fix_queue` by obj target. Batch all errors for one obj → single Builder. Pass batch metadata (which errors share the same `error_category`) to Builder via the agent template so it can apply batch fix patterns more efficiently. After Builder returns `"fixed"`, proceed to **Commit Staging** (via `commit-staging.md`). Pass → commit. Fail → re-queue.

**Builder parallelism:** When dispatching Builders for different obj targets, assign each Builder a separate out directory to avoid build conflicts:
- Builder slot 0 → `out/${OUT_DIR}` (primary, already built)
- Builder slot 1+ → `out/${OUT_DIR}_builder${SLOT}` (copy via `cp -al out/${OUT_DIR} out/${OUT_DIR}_builder${SLOT}` for hardlink copy, then `autoninja`)

**Same-obj** Builders MUST still be serial (shared object files). **Different-obj** Builders CAN be parallel (independent build graphs). Max parallel builders = `${MAX_PARALLEL_BUILDERS}` from config. Pass `OUT_DIR=${BUILDER_OUT_DIR}` to the Builder agent template.

**File conflict prevention:** Before dispatching a Builder/Tester, check `affected_files` from investigation of ALL currently busy builders/testers. If any file in the new issue's `affected_files` is already being modified by a busy agent, **defer** the issue until that agent finishes. Track active file locks in state.json under `orchestrator.file_locks` (map of `file_path → issue_key`). Release locks after commit or rollback.

**Test failures (parallel Tester):** When dispatching Testers for different test binaries, assign each Tester a separate out directory to avoid build conflicts:
- Tester slot 0 → `out/${OUT_DIR}` (primary, already built)
- Tester slot 1+ → `out/${OUT_DIR}_tester${SLOT}` (copy via `cp -al out/${OUT_DIR} out/${OUT_DIR}_tester${SLOT}` for hardlink copy, then `autoninja`)

**Same-binary** tests MUST still be serial (shared obj files). **Different-binary** tests CAN be parallel (independent build graphs). Max parallel testers = `${MAX_PARALLEL_TESTERS}` from config. Pass `OUT_DIR=${TESTER_OUT_DIR}` to the Tester agent template.

When dispatching a Tester for a batch, also pass `BATCH_TEST_FILTER` — all test names in the batch joined by `:` (e.g. `"Test1.Case1:Test2.Case2:Test3.Case3"`) — so the Tester can verify ALL batch tests in one run after fixing.

**Fast-path:** Formatting, SourceScan, and other `fastPathCategories` from `errorClassification` config → skip Investigator, add to `fix_queue`. For test failures, also check `testFailureFastPathPatterns` from config. Simple compiler errors with existing investigation → skip Investigator.

**Investigators:** Fill remaining slots. **Spawn one Investigator per batch** (using the representative issue), not one per individual issue. For single-issue batches (or unbatched issues), spawn normally. Spawn all in one message.

**GN Check (background, unconditional):** After every `${GN_BATCH_THRESHOLD}` committed fixes or at phase termination, spawn GN agent with `run_in_background: true` — **do NOT block dispatch**. Continue dispatching investigators/fixers in parallel. When GN agent completes (notification arrives), process results: if errors found, spawn GN fixer in the next dispatch cycle. Maintain `fixes_since_last_gn_check` and `committed_since_last_gn_check` in orchestrator state (reset after each GN check). This runs unconditionally regardless of `gn_files_modified` to catch upstream GN errors and cross-fix interactions.

**Dry-run:** Print `[DRY RUN] Would fix: ...` instead of spawning.

#### Step C: Termination

All slots idle + queue empty + all issues in current phase terminal → phase transitions.

> **Follow `${PLUGIN_TOOLS}/phase-transitions.md`** for the complete phase transition rules (gn_check → build_break → test_failure → done), re-pull logic, and zero-failure handling.

#### Step D: Loop

Wait for any agent(s) to complete — collect ALL completed results in one pass before proceeding. After ALL agents in the current dispatch cycle finish (all slots idle), re-pull from PumpUI once: print `🔄 Re-pulling PumpUI...`, spawn Puller → diff against state → update issue statuses. Print summary: `Puller: ${BB_COUNT} BB | ${TF_COUNT} TF | ${NEW_COUNT} new | ${RESOLVED_COUNT} resolved`. Then return to Issue Selection with fresh data.

**Re-pull cadence:** Re-pull once per dispatch cycle (when all slots become idle), NOT per individual batch or agent completion. This avoids API spam while keeping data fresh.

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

- **Template escaping (MANDATORY):** Before substituting `${...}` placeholders in agent templates, sanitize ALL user-controlled values (`ISSUE_KEY`, `ISSUE_JSON`, `TEST_NAME`, description fields). Replace literal `${` with `\${` and backticks with `\`` in these values to prevent shell injection. Use a whitelist approach — only substitute known safe variables (`PR_ID`, `BRANCH`, `OUT_DIR`, etc.) via explicit replacement, never blind `sed` on arbitrary content.

  ```bash
  # Sanitize user-controlled values before template substitution
  SAFE_ISSUE_KEY=$(echo "${ISSUE_KEY}" | sed 's/\${/\\${/g; s/`/\\`/g')
  SAFE_ISSUE_JSON=$(echo "${ISSUE_JSON}" | sed 's/\${/\\${/g; s/`/\\`/g')
  ```

- Never log tokens. Redact `Authorization` headers. Use `set +x` around token commands.

## Boundaries

- **CAN:** Read/write PumpUI data, spawn subagents, stage local commits, read/write `.antlia/`
- **CANNOT:** Push to remote, modify PRs, delete files outside `.antlia/`
