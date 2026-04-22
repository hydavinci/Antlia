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
Write `.antlia/state.json` atomically using file locking with timeout: `flock -w ${LOCK_TIMEOUT} ${REPO_ROOT}/.antlia/state.lock -c '...'` (timeout from config `paths.stateLockTimeoutSeconds`, default 60s). If lock acquisition times out, the lock file may be stale from a crashed session — remove it (`rm -f ${REPO_ROOT}/.antlia/state.lock`) and retry once. Within the lock: read state → modify → write `.tmp` → validate schema → `mv`. **Batch state updates:** Collect all slot/issue changes within a dispatch cycle and write state.json once per cycle, not per individual update.

## Subagents

| Agent | Template | Concurrency |
|-------|----------|-------------|
| Puller | `agents/antlia-puller.md` | On-demand |
| Investigator | `agents/antlia-investigator.md` | Up to N parallel |
| Builder | `agents/antlia-builder.md` | 1 at a time |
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

Resolve `PLUGIN_AGENTS = ${PLUGIN_DIR}/agents`. Read `${PLUGIN_TOOLS}/progress-display-reference.md` once into memory.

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

Check `.antlia/state.json` for existing session:
- Same `pr_id` → validate before resuming:
  - Check current branch matches `state.branch` (`git branch --show-current`). If different → warn user: "Branch changed externally (state: ${state.branch}, current: ${actual_branch}). Overwrite / Cancel?"
  - Check if new commits exist since `last_sync_at` (`git log --oneline ${state.branch}..origin/${state.branch}`). If any → print `⚠ ${N} new commits on remote since last sync. Will re-sync before continuing.`
  - Resume.
- Different `pr_id` → `AskUserQuestion`: "Found active session for PR ${OLD_ID}. Starting PR ${NEW_ID} will discard progress on ${OLD_ID}. Continue? / Cancel"
- No state file → new session.

**Zero-failure check:** If `pull_result.json` has 0 build_breaks AND 0 test_failures, print `✔ No failures found for PR ${PR_ID}. All clear!` If a stale `state.json` exists for a different PR, ask via `AskUserQuestion`: "No failures for PR ${PR_ID}. Clean up stale session for PR ${OLD_ID}? Yes / Keep" — do not silently delete.

If DRY_RUN: print `Dry-run mode: preview only, no fixes or commits.`

Use `AskUserQuestion`: "Start fixing ${TOTAL} issues on ${BRANCH}?" → Start / Cancel.

## Step 3: Initialize State

**New:** Create `.antlia/`, `.antlia/notes/`. Write `state.json` per `schemas/state.schema.json`. Set `phase: "gn_check"`. Initialize `${PARALLEL}` idle slots.

**Resume:** Reset slots to idle, keep `fix_queue`, clear `active_fixers` and `active_reviewers`.

## GN Check Phase (before build breaks)

GN dependency errors must be fixed BEFORE attempting build break fixes — many build breaks are caused by missing GN dependencies, and fixing GN first reduces the total number of build breaks.

**Phase order:** `gn_check` → `build_break` → `test_failure`

1. **Always run `gn check out/${OUT_DIR}` at session start** (do NOT skip when `BUILD_BREAK_COUNT == 0` — upstream may introduce GN errors without corresponding build breaks on this platform).

2. If `gn check` reports errors:
   - Spawn GN subagent (`agents/antlia-gn.md`) to fix all errors.
   - On `"clean"` → set `gn_check_passed = true` in state. Print `✔ GN check clean.`
   - On `"failed"` → ask user via `AskUserQuestion`: "GN check has unfixable errors. Continue to build breaks anyway? / I'll fix manually / Abort"

3. After GN fixes are applied, **re-pull from PumpUI** — some build breaks may now be resolved by the GN fixes. Diff against state to update issue statuses.

4. **Also identify GN-related build breaks from pull_result:** Scan `build_breaks` for items where `build_target_hint.error_category` is `"link_error"` or `build_target_hint.error` contains `"dependency"`, `"deps"`, or `"gn"`. These are candidates for GN root cause — during the build_break phase, prioritize them for fast-path routing to the GN subagent instead of the normal Builder.

5. **Periodic re-check during fix loop:** After every `${GN_BATCH_THRESHOLD}` committed fixes, run `gn check out/${OUT_DIR}` unconditionally (not only when `gn_files_modified: true`). This catches:
   - GN errors from upstream commits that landed during the session
   - Cascading GN issues from multiple combined fixes
   - GN errors in files Antlia didn't directly modify

## Pull Loop

### Sync

`git pull --rebase origin ${BRANCH}` + `gclient sync -D`. Only if >10 min since `last_sync_at` in state.json. After sync, update `last_sync_at` in state. Pass `SKIP_SYNC = "true"` to subagents.

### Pull + Diff

**Token refresh:** Use `refresh_token_if_needed` from `${PLUGIN_TOOLS}/antlia-common-init.md` — Token Refresh section. Call before each operation needing API access (Puller spawn, Investigator assignment). Pass the resource ID and `${TOKEN_REFRESH_THRESHOLD}` minutes. On `TOKEN_REFRESH_FAILED`, retry once; if still failing → stop and tell user to `az login`.

Spawn Puller. Diff against state: new keys → `"pending"`, missing keys → `"fixed"`.

**PumpUI circuit breaker:** Track consecutive Puller failures in state (`puller_consecutive_failures`). If Puller returns error 5 times in a row:
- Print `⚠ PumpUI unreachable (5 consecutive failures). Backing off.`
- Wait 10 minutes before next attempt (override adaptive interval)
- After 3 back-off cycles (30 min total), ask user via `AskUserQuestion`: "PumpUI has been unreachable for 30 minutes. Continue waiting? / Abort?"
- Reset counter on any successful pull.

**Adaptive interval:** Use values from config (`polling.adaptiveIntervals`): `pending_unassigned` / `default` / `all_in_progress` min / immediate (after fixer cycle).

### Issue Selection

**Phase order:** Fix GN errors first (already done in GN Check Phase), then build breaks, then test failures.

**Build break phase:** Group pending build breaks by `.obj` target (from `build_target_hint.target`). Show top 4 by error count via `AskUserQuestion` (multiSelect). Each option label = exact `.obj` filename + error count (e.g. `"toolbar_view.obj (43 errors)"`). **Set description to the actual error type** — strip file paths and limit to 100 chars. Selected → enter fix pipeline. Unselected → stay `"pending"` for next round.

**Re-pull after each batch completes:** After all selected issues reach terminal state, re-pull from PumpUI before showing the next batch. Print: `🔄 Re-polling PumpUI...` then summary: `Puller: ${BB_COUNT} BB | ${TF_COUNT} TF | ${NEW_COUNT} new | ${RESOLVED_COUNT} resolved`. Diff against state: new keys → `"pending"`, missing keys → `"fixed"`. Then show next top 4 from updated pending list. Repeat until all build breaks are terminal.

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

#### Step A: Collect Results + Fill Slots (parallel where possible)

Collect all completed agent results first. **Print a status line for each result** using progress-display-reference.md event prefixes, then fill slots — investigators and GN check can be dispatched in parallel:

| Agent | Status | Action |
|-------|--------|--------|
| Investigator | `reproduced` | **If batch representative:** copy investigation file to all batch members (write identical `.antlia/investigation/${MEMBER_SLUG}.json` for each member, updating `issue_key`/`issue_slug` fields). Add ALL batch members to `fix_queue`. Mark batch status `"investigated"`. **Cross-binary check:** After writing investigation, extract primary symbol from `culprit_commits`. Check if other pending batches (in different binaries) share the same `(error_category, symbol)` pair. If match found, copy `culprit_commits` and `root_cause_summary` to matched batch's representative investigation file — matched batches skip their own semantic search. |
| Investigator | `reproduced` (non-batch) | Add to `fix_queue` |
| Investigator | `not_repro` | Mark `not_repro`. If batch representative, mark ALL members `not_repro`. |
| Investigator | `flaky` | Mark `flaky` (terminal state). If batch representative, mark ALL members `flaky`. Print `⚠ Flaky: ${TEST_NAME} (${flaky_pass_rate} pass)`. Do not retry. |
| Investigator | `failed` | Retry (max `${MAX_ATTEMPTS}`) or `blocked`. If batch representative fails, fall back to investigating members individually. |
| Builder/Tester | `fixed` | → Commit Staging (verify build + GN check BEFORE spawning Reviewer) |
| Builder/Tester | `failed` | Read `.antlia/notes/${ISSUE_SLUG}.json`. Check `failure_mode`: **`"build_failure"`** → fix broke compilation, block immediately (no retries). **`"test_still_failing"`** → fix didn't work, retry with full investigation (delete prior investigation, re-investigate). **`"fast_path_failed"`** → if not already fully investigated, delete investigation and fall back to full investigation; if already investigated, retry or block. **`null`/missing** → retry (max `${MAX_ATTEMPTS}`) or `blocked`. |
| Reviewer | `approved` | → Commit Staging |
| Reviewer | `rejected` | Re-queue with feedback (max `${MAX_ATTEMPTS}`) |

#### Step B: Fill Slots + GN Check (parallel)

**Build breaks (obj-level batching):** Group `fix_queue` by obj target. Batch all errors for one obj → single Builder. Pass batch metadata (which errors share the same `error_category`) to Builder via the agent template so it can apply batch fix patterns more efficiently. After Builder returns `"fixed"`, proceed to **Commit Staging** (which includes build verification, GN check, and Reviewer dispatch). Pass → commit. Fail → re-queue.

**Test failures (parallel Tester):** When dispatching Testers for different test binaries, assign each Tester a separate out directory to avoid build conflicts:
- Tester slot 0 → `out/${OUT_DIR}` (primary, already built)
- Tester slot 1+ → `out/${OUT_DIR}_tester${SLOT}` (copy via `cp -al out/${OUT_DIR} out/${OUT_DIR}_tester${SLOT}` for hardlink copy, then `autoninja`)

**Same-binary** tests MUST still be serial (shared obj files). **Different-binary** tests CAN be parallel (independent build graphs). Max parallel testers = `${MAX_PARALLEL_TESTERS}` from config. Pass `OUT_DIR=${TESTER_OUT_DIR}` to the Tester agent template.

When dispatching a Tester for a batch, also pass `BATCH_TEST_FILTER` — all test names in the batch joined by `:` (e.g. `"Test1.Case1:Test2.Case2:Test3.Case3"`) — so the Tester can verify ALL batch tests in one run after fixing.

**Fast-path:** Formatting, SourceScan, and other `fastPathCategories` from `errorClassification` config → skip Investigator, add to `fix_queue`. For test failures, also check `testFailureFastPathPatterns` from config. Simple compiler errors with existing investigation → skip Investigator.

**Investigators:** Fill remaining slots. **Spawn one Investigator per batch** (using the representative issue), not one per individual issue. For single-issue batches (or unbatched issues), spawn normally. Spawn all in one message.

**GN Check (async, unconditional):** Run `gn check out/${OUT_DIR}` every `${GN_BATCH_THRESHOLD}` fixes or at termination — **unconditionally**, regardless of `gn_files_modified`. This catches upstream GN errors and cross-fix interactions. Maintain `fixes_since_last_gn_check` and `committed_since_last_gn_check` in orchestrator state (reset after each GN check). If errors found, spawn GN subagent to fix them. Can run in parallel with investigator dispatch.

**Dry-run:** Print `[DRY RUN] Would fix: ...` instead of spawning.

#### Step C: Termination

All slots idle + queue empty + all issues in current phase terminal → phase transitions.

> **Follow `${PLUGIN_TOOLS}/phase-transitions.md`** for the complete phase transition rules (gn_check → build_break → test_failure → done), re-pull logic, and zero-failure handling.

#### Step D: Loop

Wait for any agent to complete. After all agents in current batch finish, print `🔄 Re-polling PumpUI (batch complete)...`, then re-pull from PumpUI (Spawn Puller → diff against state → update issue statuses). Print summary: `Puller: ${BB_COUNT} BB | ${TF_COUNT} TF | ${NEW_COUNT} new | ${RESOLVED_COUNT} resolved`. Then return to Issue Selection to show next batch with fresh data.

## Commit Staging

**Dry-run:** Print `[DRY RUN] Would commit: "Pump Sheriff: ${fix_summary}" (files: ${files_changed})` and skip.

1. Read notes → extract `files_changed`, `fix_summary`.
2. Run `git diff --name-only`. If no changes, print `⚠ ${ISSUE_KEY} returned 'fixed' but no uncommitted changes found — fixer may have failed silently`, mark issue `"failed"` (reason: no_changes), free the slot, and **skip Reviewer dispatch and commit**.
3. **Build verification:** For single-file fixes, run `ninja -n -C out/${OUT_DIR} ${OBJ_TARGET}` (dry-run) first; if dry-run succeeds, proceed with `autoninja`. For multi-file or test failures: run `autoninja -C out/${OUT_DIR} ${OBJ_TARGET}` directly. Fail → **rollback** changes with `git checkout -- <files_changed>`, re-queue issue.
4. **If `.gn`/`.gni` files in `files_changed`:** Run `gn check out/${OUT_DIR}`. Fail → re-queue.
5. **Path safety validation (CRITICAL):** For every path in `files_changed`:
   a. Resolve to absolute path and verify it is under `${REPO_ROOT}` (reject `../` traversal).
   b. Check that path is NOT a symlink (`test -L <path>` → reject if true).
   c. Verify extension matches the allowed whitelist from config (`fixer.allowedFileExtensions`).
   d. Reject if path matches blocklist patterns: `.env`, `credentials`, `secrets`, `.key`, `.pem`, `token`.
   If any path fails validation, mark issue `"failed"` (reason: `disallowed_file_type`), revert changes with `git checkout -- <files>`, and skip commit.

   ```bash
   # Path sanitization
   for f in ${files_changed}; do
     REAL=$(realpath "$f" 2>/dev/null)
     if [[ "$REAL" != "${REPO_ROOT}/"* ]]; then
       echo "REJECTED: $f is outside REPO_ROOT"; exit 1
     fi
     if [ -L "$f" ]; then
       echo "REJECTED: $f is a symlink"; exit 1
     fi
   done
   ```

6. **Spawn Reviewer** with timeout `${TIMEOUT_REVIEWER}` minutes (from config `fixer.timeouts.reviewerMinutes`). On `approved` with `high` or `medium` confidence → proceed to step 7. On `approved` with `low` confidence → ask user via `AskUserQuestion`: "${ISSUE_KEY} fix approved but with low confidence (${SCORE}/100). Commit anyway? / Skip / Review diff manually" — only proceed on explicit user confirmation. On `rejected` → re-queue with feedback (max `${MAX_ATTEMPTS}`). On timeout → re-queue.
7. `git add <files>` (never `-A`) → `git commit -m "Pump Sheriff: ${fix_summary}"`. Low confidence → append `[low-confidence — please verify]`.
8. Print prominently: `🔔 Committed: ${ISSUE_KEY} — "${fix_summary}" (push when ready: git push origin ${BRANCH})`
9. Update state, log, write metrics. Increment `fixes_since_last_gn_check`. Add issue key to `committed_since_last_gn_check`.
10. **Update fix knowledge base:** Append the successful fix pattern to `.antlia/cache/fix_knowledge.json` for future reference:

```bash
mkdir -p ${REPO_ROOT}/.antlia/cache
vpython3 << PYEOF
import json, os

kb_path = '${REPO_ROOT}/.antlia/cache/fix_knowledge.json'
notes_path = '${REPO_ROOT}/.antlia/notes/${ISSUE_SLUG}.json'

try:
    with open(notes_path) as f:
        notes = json.load(f)
except Exception:
    exit(0)  # No notes, skip

kb = {"patterns": []}
if os.path.exists(kb_path):
    try:
        with open(kb_path) as f:
            kb = json.load(f)
    except Exception:
        kb = {"patterns": []}

# Read error_category from pull_result if available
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

# Deduplicate: if same error_category + similar fix_summary exists, increment success_count
merged = False
for p in kb['patterns']:
    if p.get('error_category') == error_category and p.get('fix_summary') == notes.get('fix_summary', ''):
        p['success_count'] = p.get('success_count', 1) + 1
        merged = True
        break

if not merged:
    kb['patterns'].append({
        'error_category': error_category,
        'error_sample': (notes.get('error_output', '') or '')[:100],
        'fix_summary': notes.get('fix_summary', ''),
        'files_changed': notes.get('files_changed', []),
        'approach': notes.get('approach', ''),
        'success_count': 1,
    })

# Keep top 50 by success_count
kb['patterns'].sort(key=lambda x: x.get('success_count', 0), reverse=True)
kb['patterns'] = kb['patterns'][:50]

with open(kb_path, 'w') as f:
    json.dump(kb, f, indent=2)
PYEOF
```

**Never push.** Human pushes.

## Blocked Issues

Display: `⚠ Blocked: ${ISSUE_KEY} (${ATTEMPTS}/${MAX_ATTEMPTS} attempts)` + last feedback.

`AskUserQuestion`: "Issue blocked after ${ATTEMPTS}/${MAX_ATTEMPTS} attempts. What next?" — Skip / Retry with guidance / I'll fix it manually.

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
