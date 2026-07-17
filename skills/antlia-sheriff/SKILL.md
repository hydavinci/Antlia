---
name: antlia-sheriff
description: >-
  Orchestrate the downstream Chromium pump process. Pulls PumpUI data, lets the user choose
  build break targets one by one, dispatches subagents, and stages approved
  fixes as local commits. Pauses after each build break target so the user can
  decide whether to continue.
  Usage: /antlia-sheriff <pr_id> [--skip-assignment-check] [--dry-run]
---

# Antlia Sheriff — Conductor

## Rules

You are an orchestrator. **Never** read source files, fix code, or run builds directly. Delegate all work to subagents.
Write `.antlia/state.json` atomically using cross-platform file locking: call `vpython3 -c "from file_lock import FileLock; ..."` with `sys.path` pointing to `${PLUGIN_TOOLS}/scripts/`, or wrap the lock-update cycle in a helper script. The lock timeout comes from config `paths.stateLockTimeoutSeconds` (default 60s). If lock acquisition times out, the lock file may be stale from a crashed session — `file_lock.py` handles stale lock detection automatically (auto-cleans after 60s). Within the lock: read state → modify → write `.tmp` → validate via `validate_antlia_json` → `mv` (on pass) or discard `.tmp` (on fail). **Batch state updates:** Collect all slot/issue changes within a dispatch cycle and write state.json once per cycle, not per individual update.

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

**Fixer shared context:** Builder and Tester templates use a `${FIXER_SHARED_CONTEXT}` placeholder for shared sections. Before spawning, build the shared block:

```bash
FIXER_SHARED_CONTEXT="PRE-LOADED TOKENS:
PUMP_TOKEN=${PUMP_TOKEN}
ADO_TOKEN=${ADO_TOKEN}
If non-empty: reuse these tokens — skip az account get-access-token in init.

Retry context path: ${REPO_ROOT}/.antlia/notes/${ISSUE_SLUG}.json (read for reviewer_feedback and prior notes if attempt > 1)

PRE-LOADED CONFIG:
${CONFIG_VARS}
If non-empty: these env vars are already set by conductor — skip load_config.py in init."
```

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

**Smart mode:** Sheriff uses operator-friendly defaults from config:
- `BUILD_BREAK_SELECTION_MODE="one_by_one"`: show build break targets as a single-select prompt and only work on one target group per round.
- `PAUSE_AFTER_BUILD_BREAK_FIX="true"`: pause after each completed build break target (after commit or terminal result) and ask whether to continue to the next target.
- `OVERLAP_TF_DURING_BUILD_BREAKS="false"`: do not start test failure work while build break targets are still being confirmed.

It also pauses when issues are blocked (max attempts exceeded) or the Reviewer returns a low-confidence verdict.

## Steps 0-3: Initialize

> **Follow `${PLUGIN_TOOLS}/sheriff-init.md`** for the complete initialization sequence: config/token loading (parallel), branch resolution, PumpUI data fetch, GN pre-check, session management, and state initialization.

## GN Check Phase (before build breaks)

GN dependency errors must be fixed BEFORE attempting build break fixes — many build breaks are caused by missing GN dependencies, and fixing GN first reduces the total number of build breaks.

**Phase order:** `gn_check` → `build_break` → `test_failure`

**Initial GN pre-check:** `GN_PRECHECK_MODE="when_gn_related"` (default) only starts the background GN pre-check when `pull_result.json` contains GN-related build breaks. Use `"always"` for the old eager behavior or `"skip_initial"` to defer all GN work until the GN Check Phase needs it.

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

**Phase order:** Fix GN errors first (already done in GN Check Phase), then build breaks, then test failures. By default, while phase is `build_break`, do not dispatch overlapped test failures; only enable the old eager idle-slot overlap when `OVERLAP_TF_DURING_BUILD_BREAKS="true"`.

**Phase state:** The `phase` field in state.json tracks the PRIMARY phase. The `overlapped_tf_active` boolean (default false) tracks whether test failures are being worked on in parallel with build breaks. With the default `OVERLAP_TF_DURING_BUILD_BREAKS="false"`, keep it false until the primary phase transitions to `"test_failure"`.

**Optional overlapped pre-batching:** Only when `OVERLAP_TF_DURING_BUILD_BREAKS="true"`, extract safe test failures while entering the `build_break` phase, pre-batch them by `(test_binary, error_category)`, and store them in `overlapped_tf_queue`. With the default `"false"`, leave test failures pending until build break targets are done or the user explicitly continues into that phase.

**Platform filtering:** Before grouping, exclude issues where `platform_match` is `false` in `pull_result.json` — these are failures on other platforms (e.g., Android errors on a Windows build machine) that cannot be reproduced locally. Print: `ℹ Skipped ${COUNT} off-platform issues.`

**Build break phase:** Group pending build breaks by `.obj` target (from `build_target_hint.target`). **Group by the `.obj` filename itself** (e.g. `toolbar_view.obj`), NOT by directory path.

**Default one-by-one selection:** With `BUILD_BREAK_SELECTION_MODE="one_by_one"` (default), always prompt before fixing build breaks, even when there is only one pending obj group. Use `AskUserQuestion` single-select and show up to `${BUILD_BREAK_GROUPS_PER_ROUND}` groups (default 1). Each option:
- **label:** exact `.obj` filename + error count, e.g. `"toolbar_view.obj (43 errors)"`
- **description:** the actual error type — strip file paths, limit to 100 chars. Pad with leading spaces to align with the label text above (e.g. `"       error C2664: type conversion failed"`)

Selected -> enter fix pipeline. Unselected -> stay `"pending"` for the next round.

**Batch override:** If `BUILD_BREAK_SELECTION_MODE="batch"`, show up to 4 groups with `AskUserQuestion` multiSelect. Never auto-select build break groups unless the user has explicitly switched to batch mode and selected them.

**Pause after each build break target:** If `PAUSE_AFTER_BUILD_BREAK_FIX="true"`, pause after each completed build break target (after commit, `not_repro`, `flaky`, `blocked`, or other terminal result). Ask whether to continue to the next target, switch to test failures, or stop.

**Re-pull on time-based trigger:** Re-pull from PumpUI when time since last pull exceeds `polling.pullResultFreshnessMinutes` from config (default 10 min), or on phase transition. Do NOT wait for all selected issues to reach terminal state — the dispatch cycle runs continuously (streaming dispatch). Print: `🔄 Re-pulling PumpUI...` then summary: `Puller: ${BB_COUNT} BB | ${TF_COUNT} TF | ${NEW_COUNT} new | ${RESOLVED_COUNT} resolved`. Diff against state: new keys → `"pending"`, missing keys → `"fixed"`. Continue dispatch with updated pending list. Repeat until all build breaks are terminal.

**Phase transition:** When all build breaks are terminal, check `fetched_at` in `pull_result.json` — reuse test_failures data if younger than `polling.pullResultFreshnessMinutes` from config. Otherwise re-spawn Puller to get latest test failures. Print: `✔ Build breaks done. Switching to test failures...`

**Test failure phase:** Group pending test failures in two levels:
1. First group by test binary (from `build_target_hint.target`).
2. Within each binary, sub-group by **test suite** (split test name on `"."`, take first part).

**Auto-select (≤4 groups):** If the total number of pending test failure groups is ≤ 4, auto-select ALL groups without prompting. Print `▶ Auto-selected all ${COUNT} test groups (≤4 groups, no selection needed).` Only show `AskUserQuestion` when > 4 groups exist.

**Manual selection (>4 groups):** Show top 4 via `AskUserQuestion` (multiSelect). Each option:

Format per group:
- If binary has only 1 suite: label = `"browser_tests (5 failures)"`, description = suite + error type
- If binary has multiple suites: label = `"browser_tests::ToolbarViewTest (12 failures)"`, description = error type (strip paths)

**Re-pull on time-based trigger:** Same as build break phase — re-pull when time since last pull exceeds `polling.pullResultFreshnessMinutes`, not on batch completion.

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
