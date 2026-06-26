# Sheriff Dispatch Cycle Reference

This document details the dispatch cycle logic used by the Sheriff conductor.

## Pre-Dispatch Batching

After issue selection, batch the selected pending issues by `(obj_target, error_category)` before entering the dispatch cycle. In the default `BUILD_BREAK_SELECTION_MODE="one_by_one"` flow, there is exactly one selected obj target per round. This reduces redundant investigations — issues with the same obj AND same error category likely share a root cause.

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

Batch status values: `"pending"` → `"investigated"` → `"fixed"` | `"partial"` | `"failed"`. On `"partial"`, fixed members are committed and failed members are unbatched for individual retry.

5. Single-member batches are treated normally (no special handling).

**UI is controlled by selection mode:** With `BUILD_BREAK_SELECTION_MODE="one_by_one"`, users see a single-select `AskUserQuestion` prompt and only the selected obj target is batched. With `"batch"`, users may multi-select up to the configured batch cap. Batching is internal to the dispatch layer.

## Dispatch Cycle

Increment `cycle_count` in state (starts at 0). Set `session_start_time` on first cycle if not already set.

**Batch state writes:** Accumulate all state changes during the cycle in memory. Write `state.json` once at the end of Step A (after all results collected) and once at the end of Step B (after all dispatches). Exception: commit staging writes immediately (safety-critical). This reduces file-lock overhead from ~10 writes/cycle to 2-3.

**Progress header:** At the start of each dispatch cycle, print a compact or full header based on cycle count:

Compact (every cycle):
```
[C${cycle_count} | ${ELAPSED}] ${INV_COUNT} inv · ${FIX_COUNT} fix · Q: ${QUEUE_SIZE}
```

Full (every 5th cycle, i.e. cycle_count % 5 == 0):
```
[C${cycle_count} | ${ELAPSED}] ${PHASE} — ${INV_COUNT} inv · ${FIX_COUNT} fix · ${REV_COUNT} rev · Q: ${QUEUE_SIZE} · batches: ${BATCH_COUNT}
```
Where `ELAPSED` = `HH:MM:SS` since `session_start_time`, `INV_COUNT`/`FIX_COUNT`/`REV_COUNT` = busy slots by agent_type, `QUEUE_SIZE` = fix_queue length, `BATCH_COUNT` = number of active batches.

### Step A: Collect Completed Agent Results

**Stale agent cleanup:** Before collecting results, check all busy slots for timeout. For each busy slot, compare `start_time` against `TIMEOUT_${AGENT_TYPE}` from config (+ `agentTimeoutGracePeriodSeconds` from config, default 60s). If exceeded with no response, mark issue `"failed"` (reason: `agent_timeout_no_response`), free the slot, and print: `⚠ ${agent_type} timeout: ${issue_key} — no response after ${elapsed}m`

**Agent crash circuit breaker:** Track consecutive timeout failures per issue in `state.issues[key].consecutive_timeouts`. Increment on each `agent_timeout_no_response`. If `consecutive_timeouts >= 3`, mark issue `"blocked"` (reason: `agent_crash_circuit_breaker`) instead of retrying. Print: `⚠ Circuit breaker: ${issue_key} — blocked after 3 consecutive agent crashes. Possible agent bug.` This prevents a crashing agent from blocking the session for 90-120 min (3 × 30-40 min timeouts). Reset `consecutive_timeouts` to 0 on any non-timeout result.

Collect all completed agent results. **Print a status line for each result** using progress-display-reference.md event prefixes. When spawning agents, record `start_time` in the slot.

**Batch validation (eager, before result processing):** Immediately after detecting completed agents and BEFORE processing their results for routing, run `validate_antlia_json_batch` (from common-init) on all newly written investigation and notes files in one vpython3 call. If any file fails validation, mark the corresponding issue `"failed"` (reason: `schema_validation_failed`), free the slot, and skip result processing for that agent. This prevents corrupted JSON from entering the dispatch routing logic. Saves 400-700ms per file vs per-agent validation.

| Agent | Status | Action |
|-------|--------|--------|
| Investigator | `reproduced` | **If batch representative:** write investigation to representative file, then **batch-symlink** all members in one pass (`printf '%s\n' "${BATCH_MEMBERS[@]}" | xargs -I{} ln -sf "${REPR_SLUG}.json" "${REPO_ROOT}/.antlia/investigation/{}.json"` — avoids N sequential subprocess calls). Add ALL batch members to `fix_queue`. Mark batch status `"investigated"`. **Defer cross-binary dedup** — collect this investigation's `(error_category, symbol)` into a per-cycle dedup queue (see "Cross-binary dedup" below). |
| Investigator | `reproduced` (non-batch) | Add to `fix_queue`. Collect `(error_category, symbol)` into the per-cycle dedup queue. |
| Investigator | `not_repro` | Mark `not_repro`. If batch representative, mark ALL members `not_repro`. |
| Investigator | `flaky` | Mark `flaky` (terminal state). If batch representative, mark ALL members `flaky`. Print `⚠ Flaky: ${TEST_NAME} (${flaky_pass_rate} pass)`. Do not retry. |
| Investigator | `skip_as_disabled` | Mark `disabled_test` (terminal state). If batch representative, mark ALL members `disabled_test`. Print `⏭ Skipped: ${ISSUE_KEY} — test already disabled`. |
| Investigator | `failed` | Check failure reason: **`api-error`** → mark ALL batch members `api-error` (don't retry individually — same API failure will recur). **`timeout`** → retry representative once with 2× timeout before falling back to individual investigation. **Other** → retry (max `${MAX_ATTEMPTS}`) or `blocked`. If representative exhausts retries, fall back to investigating members individually. |
| Builder/Tester | `fixed` | → Commit Staging (verify build + GN check BEFORE spawning Reviewer). **Batch partial success:** If the agent fixed some but not all errors in a batch, it returns `"partial"` with `fixed_members` and `failed_members` arrays in notes. Mark `fixed_members` as `"fixed"` and route to Commit Staging. Mark `failed_members` as `"pending"` for individual retry (unbatch them — each gets its own investigation/fix cycle). Update batch status to `"partial"`. This avoids re-fixing already-resolved errors on retry (saves 5-15 min per failed batch). |
| Builder/Tester | `disabled_test` | Test was auto-disabled via `git pump-sheriff disable-tests`. **Skip Reviewer** — the auto-disabler output is authoritative. Proceed directly to Commit Staging. Set `reviewer_confidence: "high"` in state. Mark issue `status: "disabled_test"`. If batch, mark all batch members `"disabled_test"`. Print `🔕 Test disabled: ${ISSUE_KEY} — tracking bug created`. |
| Builder/Tester | `failed` | Read `.antlia/notes/${ISSUE_SLUG}.json`. Check `failure_mode`: **`"build_failure"`** → fix broke compilation, mark issue `status: "blocked"` immediately with no retries (fixer introduced a new error — dangerous to retry). **`"test_still_failing"`** → fix didn't work, retry with full investigation (delete prior investigation, re-investigate). **`"fast_path_failed"`** → if not already fully investigated, delete investigation and fall back to full investigation; if already investigated, retry or mark `"blocked"`. **`"flaky"`** → mark issue `status: "flaky"` (terminal). **`null`/missing** → retry (max `${MAX_ATTEMPTS}`) or mark `"blocked"`. |
| Reviewer | `approved` | → Commit Staging |
| Reviewer | `rejected` | Re-queue with feedback (max `${MAX_ATTEMPTS}`) |

**Cross-binary dedup (batched, after all results collected):** After processing ALL completed agent results in this cycle, run cross-binary dedup in one pass over the per-cycle dedup queue. For each `reproduced` investigation collected this cycle, extract the primary symbol from `culprit_commits[0]`. Build a symbol index: `Map<(error_category, symbol) → investigation_slug>`. Then scan all pending batches (from state.json `batches`) for matching `(error_category, symbol)` pairs against the index. For each match: copy `culprit_commits`, `root_cause_summary`, `affected_code_snippets`, and `upstream_diff_summary` to the matched batch's representative investigation file. Set `cross_binary_source` in the copied investigation. Mark matched batch `"investigated"`, add members to `fix_queue`. Print `⚡ Cross-binary dedup: ${MATCHED_KEY} shares root cause with ${SOURCE_KEY} (${symbol})`. Track total in `cross_binary_dedup_count`. This batched approach replaces per-agent dedup — reduces O(N×M) batch scans to O(N+M) per cycle.

### Step B: Dispatch New Agents + GN Check (parallel)

**Build breaks (obj-level batching, controlled):** Group `fix_queue` by obj target. With `BUILD_BREAK_SELECTION_MODE="one_by_one"`, only dispatch Builders for `selected_build_break_target`; defer every other obj target until the user confirms it in the next round. Batch all errors for the selected obj -> single Builder. Pass batch metadata (which errors share the same `error_category`) to Builder via the agent template so it can apply batch fix patterns more efficiently. After Builder returns `"fixed"`, proceed to **Commit Staging** (via `commit-staging.md`). Pass -> commit. Fail -> re-queue.

**Builder parallelism:** In `one_by_one` mode, do not dispatch multiple build break Builders even when idle slots are available; preserve user-confirmed one-target-at-a-time execution. In `batch` mode, when dispatching Builders for different obj targets, assign each Builder a separate out directory to avoid build conflicts:
- Builder slot 0 → `out/${OUT_DIR}` (primary, already built)
- Builder slot 1+ → `out/${OUT_DIR}_builder${SLOT}` (copy via `cp -al out/${OUT_DIR} out/${OUT_DIR}_builder${SLOT}` for hardlink copy on Linux/Mac, or `robocopy /MIR` on Windows, then `autoninja`)

**Same-obj** Builders MUST still be serial (shared object files). **Different-obj** Builders CAN be parallel only in `batch` mode (independent build graphs). Max parallel builders = `${MAX_PARALLEL_BUILDERS}` from config. Pass `OUT_DIR=${BUILDER_OUT_DIR}` to the Builder agent template.

**File conflict prevention:** Before dispatching a Builder/Tester, check `affected_files` from investigation of ALL currently busy builders/testers. If any file in the new issue's `affected_files` is already being modified by a busy agent, **defer** the issue until that agent finishes. Track active file locks in state.json under `orchestrator.file_locks` (map of `file_path → issue_key`). Release locks after commit or rollback.

**Test failures (parallel Tester):** When dispatching Testers for different test binaries, assign each Tester a separate out directory to avoid build conflicts:
- Tester slot 0 → `out/${OUT_DIR}` (primary, already built)
- Tester slot 1+ → `out/${OUT_DIR}_tester${SLOT}` (copy via `cp -al out/${OUT_DIR} out/${OUT_DIR}_tester${SLOT}` for hardlink copy on Linux/Mac, or `robocopy /MIR` on Windows, then `autoninja`)

**Same-binary** tests MUST still be serial (shared obj files). **Different-binary** tests CAN be parallel (independent build graphs). Max parallel testers = `${MAX_PARALLEL_TESTERS}` from config. Pass `OUT_DIR=${TESTER_OUT_DIR}` to the Tester agent template.

When dispatching a Tester for a batch, also pass `BATCH_TEST_FILTER` — all test names in the batch joined by `:` (e.g. `"Test1.Case1:Test2.Case2:Test3.Case3"`) — so the Tester can verify ALL batch tests in one run after fixing.

**Fast-path:** Formatting, SourceScan, and other `fastPathCategories` from `errorClassification` config → skip Investigator, add to `fix_queue`. For test failures, also check `testFailureFastPathPatterns` from config. Simple compiler errors with existing investigation → skip Investigator.

**Investigators:** Fill remaining slots. **Spawn one Investigator per batch** (using the representative issue), not one per individual issue. For single-issue batches (or unbatched issues), spawn normally. Spawn all in one message.

**Overlapped test failure dispatch (disabled by default):** If `OVERLAP_TF_DURING_BUILD_BREAKS="false"`, do not dispatch overlapped test failures while phase is `"build_break"`; leave idle slots idle rather than starting unrelated test-failure work before the user confirms the next build break target.

If `OVERLAP_TF_DURING_BUILD_BREAKS="true"`, in every dispatch cycle (not just after build breaks are fully dispatched), if idle slots remain AND phase is `"build_break"`:
1. Check if `pull_result.json` contains test failures.
2. For each pending test failure, extract its test binary (`build_target_hint.target`).
3. Collect all obj targets currently being worked on by active build break agents (from `orchestrator.active_targets`).
4. If the test binary does NOT appear in active build break targets → safe to dispatch.
5. Dispatch test failure investigators into idle slots (respecting `maxParallelWorkers`).
6. Set `overlapped_tf_active: true` in state.json.
7. Print: `📋 Overlapped: dispatching ${COUNT} test failure investigators into idle slots`

This runs from the **first dispatch cycle**, not after all build break agents are dispatched. Idle slots are filled immediately rather than waiting.

**Conflict tracking:** Maintain `orchestrator.active_targets` as a set of obj/binary targets currently being built. Add target when dispatching agent, remove when agent completes. Overlapped test failures are only dispatched when their binary is NOT in this set.

**GN Check (background, conditional):** After every `${GN_BATCH_THRESHOLD}` committed fixes or at phase termination, check if any committed fix since last GN check modified `.gn`, `.gni`, or `BUILD.gn` files (tracked via `gn_relevant_since_last_check` counter in orchestrator state). **Only spawn GN agent if `gn_relevant_since_last_check > 0` OR at phase termination (mandatory).** Spawn with `run_in_background: true` — **do NOT block dispatch**. Continue dispatching investigators/fixers in parallel. **When GN agent completes (notification arrives), process results immediately** — do NOT wait for the next dispatch cycle boundary. If errors found, spawn GN fixer right away (interrupt the current wait if needed). Maintain `fixes_since_last_gn_check`, `committed_since_last_gn_check`, and `gn_relevant_since_last_check` in orchestrator state (reset all after each GN check).

**Build break target pause:** When `PAUSE_AFTER_BUILD_BREAK_FIX="true"` and all issues for `selected_build_break_target` are terminal, clear `selected_build_break_target`, pause the dispatch loop, and ask whether to continue with the next build break target, switch to test failures, or stop. Do this after commit staging or terminal result processing and before selecting or dispatching another build break target.

**Dry-run:** Print `[DRY RUN] Would fix: ...` instead of spawning.

### Step C: Termination

All slots idle + queue empty + all issues in current phase terminal → phase transitions.

> **Follow `${PLUGIN_TOOLS}/phase-transitions.md`** for the complete phase transition rules (gn_check → build_break → test_failure → done), re-pull logic, and zero-failure handling.

### Step D: Loop + Stuck Detection

Wait for **any** agent(s) to complete — collect ALL completed results in one pass before proceeding. **Do NOT wait for all agents in the current dispatch cycle to finish.** As soon as any agent completes and frees a slot, loop back to Step A → Step B to fill idle slots immediately. This is **streaming dispatch** — the dispatch cycle runs continuously, not in synchronized batches.

**Re-pull decision (time-based, not batch-based):** After collecting results in Step A, decide whether to re-pull from PumpUI based on elapsed time since last pull:

**Skip re-pull if ALL of the following are true:**
- Cycle elapsed time < `polling.fastCycleThresholdMinutes` from config (`cycle_start_time` to now)
- Time since last pull < `polling.pullResultFreshnessMinutes` minutes

**Trigger re-pull if ANY of the following are true:**
- Time since last pull ≥ `polling.pullResultFreshnessMinutes` minutes
- Phase transition just occurred
- Blocked issue resolution
- Explicit user request
- All slots idle AND queue empty (potential phase transition check)

When re-pulling: print `🔄 Re-pulling PumpUI...`, spawn Puller → diff against state → update issue statuses. Print summary: `Puller: ${BB_COUNT} BB | ${TF_COUNT} TF | ${NEW_COUNT} new | ${RESOLVED_COUNT} resolved`. Then continue dispatch with fresh data.

**Re-pull cadence:** At most once per `pullResultFreshnessMinutes` (default 10 min), NOT per batch completion. This avoids API spam while keeping data fresh.

**Stuck detection (after re-pull diff):** Track build break progress to detect when fixes are stalling:

```
current_bb_pending = count of issues where type="build_break" AND status in ("pending", "in_progress")
prev_bb_pending = state.build_break_count_last_poll (default 0)

if current_bb_pending > 0 AND current_bb_pending >= prev_bb_pending:
  increment state.build_break_stable_count
  if build_break_stable_count >= ${STUCK_CYCLES_BEFORE_PIVOT} (from config fixer.stuckDetection.stableCyclesBeforePivot, default 2):
    set phase = "test_failure"
    print "⚠ Build breaks stuck at ${current_bb_pending} for ${build_break_stable_count} cycles — pivoting to test failures"
    # Don't abandon build breaks — they remain pending and will be retried
    # Test failures can proceed in parallel since they use different build targets
else:
  reset state.build_break_stable_count = 0

update state.build_break_count_last_poll = current_bb_pending
```

**Phase pivot-back:** If `phase` is `"test_failure"` due to stuck detection AND `current_bb_pending` drops to 0 (build breaks resolved externally or by prior fixes taking effect):
```
set phase = "build_break"
reset build_break_stable_count = 0
print "✔ Build breaks resolved — returning to build_break phase"
```

This prevents the session from being permanently stuck in the build_break phase when some issues are blocked or awaiting external resolution, while still returning to them when possible.
