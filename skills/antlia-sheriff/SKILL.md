---
name: antlia-sheriff
description: >-
  Orchestrate the Edge pump process. Pulls PumpUI for build breaks and
  test failures, spawns subagents to fix them, stages approved fixes as local commits.
  Usage: /antlia-sheriff <pr_id> [--auto-continue] [--parallel <N>] [--skip-assignment-check] [--dry-run]
---

# Antlia Sheriff — Conductor

## Rules

You are an orchestrator. **Never** read source files, fix code, or run builds directly. Delegate all work to subagents.
Write `.antlia/state.json` atomically using file locking: `flock ${REPO_ROOT}/.antlia/state.lock -c '...'` to prevent race conditions. Within the lock: read state → modify → write `.tmp` → `mv`. **Batch state updates:** Collect all slot/issue changes within a dispatch cycle and write state.json once per cycle, not per individual update.

## Subagents

| Agent | Template | Concurrency |
|-------|----------|-------------|
| Puller | `agents/antlia-puller.md` | On-demand |
| Investigator | `agents/antlia-investigator.md` | Up to N parallel |
| Builder | `agents/antlia-builder.md` | 1 at a time |
| Tester | `agents/antlia-tester.md` | 1 at a time |
| Reviewer | `agents/antlia-reviewer.md` | Max `${MAX_PARALLEL}` concurrent |
| GN | `agents/antlia-gn.md` | One-time / batch |

**Spawn pattern:** Read `agents/*.md`, substitute `${...}` placeholders with scalar values only (PR_ID, BRANCH, ISSUE_KEY, etc.), then spawn via `Agent` tool. For parallel dispatch, issue multiple `Agent` calls in one response. Agent templates pass **file paths** for large data (investigation, notes, diff) — subagents read these on-demand in their SKILL.md Step 1. Never inject large content blocks into templates.

**Timeouts:** Read from config (`fixer.timeouts`): Investigator, Builder, Tester. When spawning agents via `Agent` tool, pass `timeout: ${TIMEOUT_*} * 60 * 1000` (convert minutes to ms). On timeout → `"failed"` + free slot.

## Progress Display

Follow `${PLUGIN_TOOLS}/progress-display-skill.md`.

## Invocation

`/antlia-sheriff <pr_id> [--auto-continue] [--parallel <N>] [--skip-assignment-check] [--dry-run]`

| Flag | Default | Effect |
|------|---------|--------|
| `--auto-continue` | false | Skip issue selection, fix all automatically |
| `--parallel <N>` | 1 (max from config `fixer.maxParallelWorkers`) | Parallel investigator slots |
| `--skip-assignment-check` | false | Skip PumpUI self-assignment |
| `--dry-run` | false | Preview only — no fixers, no commits |

## Step 0: Initialize

> **Follow `${PLUGIN_TOOLS}/antlia-common-init.md`** for: REPO_ROOT, PLUGIN_TOOLS, Shell Environment.

Resolve `PLUGIN_AGENTS = ${PLUGIN_DIR}/agents`. Read `${PLUGIN_TOOLS}/progress-display-skill.md` once into memory.

**Load config + fetch tokens + alias in parallel:**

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

## Step 1: Resolve Branch + Fetch Failures (parallel)

Run both concurrently:

**Branch:** `curl -s "${ADO_BASE}/_apis/git/repositories/${ADO_REPO}/pullRequests/${PR_ID}?api-version=${ADO_API_VER}" -H "Authorization: Bearer $ADO_TOKEN"` → parse `sourceRefName` → `BRANCH`, `title`, `createdBy`.

**Puller:** Spawn with substituted `agents/antlia-puller.md`. On `"ok"` → read `.antlia/pull_result.json`. On error → stop.

## Step 2: Session Check + Confirm

Check `.antlia/state.json` for existing session:
- Same `pr_id` → resume.
- Different `pr_id` → `AskUserQuestion`: "Found session for PR ${OLD_ID}, now working on ${NEW_ID}. Overwrite / Cancel?"
- No state file → new session.

**Zero-failure check:** If `pull_result.json` has 0 build_breaks AND 0 test_failures, print `✅ No failures found for PR ${PR_ID}. All clear!` and exit immediately. If a stale `state.json` exists for a different PR, clean it up: `rm -f ${REPO_ROOT}/.antlia/state.json ${REPO_ROOT}/.antlia/state.lock`.

If AUTO_CONTINUE: print `Auto-continue mode: fixing all issues automatically.`
If DRY_RUN: print `Dry-run mode: preview only, no fixes or commits.`

Use `AskUserQuestion`: "Start fixing ${TOTAL} issues on ${BRANCH}?" → Start / Cancel.

**Single-issue shortcut:** If `--auto-continue` is ON and only 1 pending issue exists in the current phase, auto-select it without showing `AskUserQuestion`. If `--auto-continue` is OFF, always show `AskUserQuestion` even for a single issue (user may want to skip it).

## Step 3: Initialize State

**New:** Create `.antlia/`, `.antlia/notes/`. Write `state.json` per `schemas/state.schema.json`. Set `phase: "build_break"`. Initialize `${PARALLEL}` idle slots.

**Resume:** Reset slots to idle, keep `fix_queue`, clear `active_fixers` and `active_reviewers`.

## GN Check (one-time, before loop)

Skip if `gn_check_passed == true` or `BUILD_BREAK_COUNT == 0`. Otherwise spawn GN subagent. On `"clean"` → set flag. On `"failed"` → ask user.

## Pull Loop

### Sync

`git pull --rebase origin ${BRANCH}` + `gclient sync -D`. Only if >10 min since `last_sync_at` in state.json. After sync, update `last_sync_at` in state. Pass `SKIP_SYNC = "true"` to subagents.

### Pull + Diff

**Token refresh:** Only re-fetch tokens when the next operation needs them (Puller spawn, Investigator assignment). Check if >`${TOKEN_REFRESH_THRESHOLD}` min since `token_fetched_at`. Use `set +x` around token commands. On refresh failure, retry once; if still failing → stop and tell user to `az login`.

Spawn Puller. Diff against state: new keys → `"pending"`, missing keys → `"fixed"`.

**Adaptive interval:** Use values from config (`polling.adaptiveIntervals`): `pending_unassigned` / `default` / `all_in_progress` min / immediate (after fixer cycle).

### Issue Selection (if not AUTO_CONTINUE)

**Phase order:** Fix build breaks first, then test failures.

**Build break phase:** Group pending build breaks by `.obj` target (from `build_target_hint.target`). Show top 4 by error count via `AskUserQuestion` (multiSelect). Each option label = exact `.obj` filename + error count (e.g. `"toolbar_view.obj (43 errors)"`). **Set description to the actual error type** — strip file paths from the error message and show the diagnostic (e.g. `"cannot convert 'EdgeToolbarViewBase' to 'ToolbarViewBase'"` not `"C:\src\edge\browser\ui\toolbar_view.cc:123: cannot convert..."`). Never merge or rename targets. Selected → enter fix pipeline. Unselected → stay `"pending"` for next round. After batch resolves, show next top 4. Repeat until all build breaks are terminal (fixed/blocked/not_repro/skipped).

**Phase transition:** When all build breaks are terminal, check `fetched_at` in `pull_result.json` — reuse test_failures data if <15 minutes old. Otherwise re-spawn Puller to get latest test failures. Print: `✔ Build breaks done. Switching to test failures...`

**Test failure phase:** Group pending test failures by test binary (from `build_target_hint.target`). Show top 4 via `AskUserQuestion` (multiSelect). Same format — label = binary + count, description = actual error type (strip paths).

**Completion:** When both build breaks and test failures are all terminal → termination.

### Dispatch Cycle

Increment `cycle_count` in state (starts at 0). Set `session_start_time` on first cycle if not already set.

**Progress header:** At the start of each dispatch cycle, print:
```
[C${cycle_count} | ${ELAPSED}] ${PHASE} — ${INV_COUNT} inv · ${FIX_COUNT} fix · ${REV_COUNT} rev · Q: ${QUEUE_SIZE}
```
Where `ELAPSED` = `HH:MM:SS` since `session_start_time`, `INV_COUNT`/`FIX_COUNT`/`REV_COUNT` = busy slots by agent_type, `QUEUE_SIZE` = fix_queue length.

#### Step A: Collect Results + Fill Slots (parallel where possible)

Collect all completed agent results first. Then fill slots — investigators and GN check can be dispatched in parallel:

| Agent | Status | Action |
|-------|--------|--------|
| Investigator | `reproduced` | Add to `fix_queue` |
| Investigator | `not_repro` | Mark `not_repro` |
| Investigator | `failed` | Retry (max `${MAX_ATTEMPTS}`) or `blocked` |
| Builder/Tester | `fixed` | → Commit Staging (verify build + GN check BEFORE spawning Reviewer) |
| Builder/Tester | `failed` | Read `.antlia/notes/${ISSUE_SLUG}.json`. If `fast_path_failed: true` AND issue has NOT already been through full investigation: delete `.antlia/investigation/${ISSUE_SLUG}.json` and fall back to full investigation. If already investigated or not fast-path: retry (max `${MAX_ATTEMPTS}`) or mark `blocked` |
| Reviewer | `approved` | → Commit Staging |
| Reviewer | `rejected` | Re-queue with feedback (max `${MAX_ATTEMPTS}`) |

#### Step B: Fill Slots + GN Check (parallel)

**Build breaks (obj-level batching):** Group `fix_queue` by obj target. Batch all errors for one obj → single Builder. After Builder returns `"fixed"`, proceed to **Commit Staging** (which includes build verification, GN check, and Reviewer dispatch). Pass → commit. Fail → re-queue.

**Fast-path:** Formatting, SourceScan, simple compiler errors, existing investigation → skip Investigator, add to `fix_queue`.

**Investigators:** Fill remaining slots. Spawn all in one message.

**GN Check (async):** Run `gn check` every `${GN_BATCH_THRESHOLD}` fixes or at termination. Maintain `fixes_since_last_gn_check` and `committed_since_last_gn_check` in orchestrator state (reset after each GN check). When counter reaches threshold, read notes for all committed issues — if notes file is missing for any issue, assume GN check is needed (safe default). **Only run `gn check` if any has `gn_files_modified: true` or notes are missing.** Can run in parallel with investigator dispatch.

**Dry-run:** Print `[DRY RUN] Would fix: ...` instead of spawning.

#### Step C: Termination

All slots idle + queue empty + all issues in current phase terminal → if `phase == "build_break"`, switch to `"test_failure"` and re-pull. If `phase == "test_failure"`, final GN check → done.

#### Step D: Loop

Wait for any agent. Check re-pull timer.

## Commit Staging

**Dry-run:** Print `[DRY RUN] Would commit: "Pump Sheriff: ${fix_summary}" (files: ${files_changed})` and skip.

1. Read notes → extract `files_changed`, `fix_summary`.
2. Run `git diff --name-only`. If no changes, mark issue `"failed"` (reason: no_changes), free the slot, and **skip Reviewer dispatch and commit**.
3. **Build verification:** For single-file fixes, run `ninja -n -C out/${OUT_DIR} ${OBJ_TARGET}` (dry-run) first; if dry-run succeeds, proceed with `autoninja`. For multi-file or test failures: run `autoninja -C out/${OUT_DIR} ${OBJ_TARGET}` directly. Fail → re-queue.
4. **If `.gn`/`.gni` files in `files_changed`:** Run `gn check out/${OUT_DIR}`. Fail → re-queue.
5. Validate files (whitelist: `.cc`, `.cpp`, `.h`, `.mm`, `.m`, `.gn`, `.gni`, `.grd`, `.grdp`, `.py`, `.pyl`, `.mojom`, `.idl`, `.proto`, `.typemap`, `.patch`). Reject `.env`, `credentials`, `secrets`, `.key`, `.pem`, `token`. Reject paths outside `${REPO_ROOT}`.
6. **Spawn Reviewer.** On `approved` → proceed to step 7. On `rejected` → re-queue with feedback (max `${MAX_ATTEMPTS}`).
7. `git add <files>` (never `-A`) → `git commit -m "Pump Sheriff: ${fix_summary}"`. Low confidence → append `[low-confidence — please verify]`.
8. Print prominently: `🔔 New commit staged: "Pump Sheriff: ${fix_summary}" — push when ready (git push origin ${BRANCH})`
9. Update state, log, write metrics. Increment `fixes_since_last_gn_check`. Add issue key to `committed_since_last_gn_check`.

**Never push.** Human pushes.

## Blocked Issues

Display: `⚠ Blocked: ${ISSUE_KEY} (${ATTEMPTS} attempts)` + last feedback.

`AskUserQuestion`: Skip / Retry with guidance / I'll fix it manually.

## Security

- Escape `${` in issue descriptions before template substitution.
- Never log tokens. Redact `Authorization` headers. Use `set +x` around token commands.

## Boundaries

- **CAN:** Read/write PumpUI data, spawn subagents, stage local commits, read/write `.antlia/`
- **CANNOT:** Push to remote, modify PRs, delete files outside `.antlia/`
