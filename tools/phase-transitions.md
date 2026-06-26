# Phase Transitions — Sheriff Reference

This reference defines the phase transition logic used by the Sheriff conductor.

## Phase Order

```
gn_check → build_break → test_failure → done
```

## Transition Rules

### GN Check → Build Break

**Trigger:** GN check completes (clean or user chose to continue despite errors).

**Actions:**
1. Set `phase: "build_break"` in state.json.
2. Re-pull from PumpUI — GN fixes may have resolved some build breaks.
3. Diff new pull_result against state: new keys → `"pending"`, missing keys → `"fixed"`.
4. Print: `✔ GN check done. Switching to build breaks...`

### Build Break → Test Failure

**Trigger:** All build break issues are in terminal state (`fixed`, `not_repro`, `blocked`, `skipped`, `skip-already-assigned`, `api-error`, `disabled_test`), **OR** stuck detection triggered (build break count unchanged for `stableCyclesBeforePivot` consecutive re-pull cycles — see `sheriff-dispatch-cycle.md` Step D).

**Actions:**
1. If `overlapped_tf_active` was true: reuse test_failures data from `pull_result.json` unconditionally (already validated during overlapped dispatch — skip re-pull to save 500-1500ms). Otherwise, check `fetched_at` in `pull_result.json` — reuse test_failures data if younger than `polling.pullResultFreshnessMinutes` from config (default 10 min), else re-spawn Puller. **Always prefer reuse** — re-pulling at phase transition is only needed when data is stale, not as a default action.
2. Set `phase: "test_failure"` in state.json.
3. If `overlapped_tf_active` was true: merge overlapped test failure progress into the main phase. Already-investigated or in-progress test failures retain their state. Set `overlapped_tf_active: false`. Print: `✔ Build breaks done. Merging ${N} overlapped test failures into main phase...`
4. Print: `✔ Build breaks done. Switching to test failures...` (or `⚠ Build breaks stuck — pivoting to test failures...` if triggered by stuck detection).

**Phase pivot-back (stuck detection only):** If the transition was triggered by stuck detection (not all-terminal), build breaks remain `"pending"` or `"in_progress"`. After each re-pull in the test_failure phase, check if pending build break count has dropped to 0. If so, reset `phase: "build_break"`, `build_break_stable_count: 0`, and print `✔ Build breaks resolved — returning to build_break phase`. This allows the session to recover when blocked build breaks are resolved externally.

### Test Failure → Done

**Trigger:** All test failure issues are in terminal state.

**Actions:**
1. Run final GN check only if GN-related files were modified during the session (`gn_files_modified_in_session` in state.json) AND there are commits since the last GN check (`committed_since_last_gn_check` is non-empty). If no GN files were modified, skip and print `✔ Skipping final GN check (no GN files modified this session).` If GN files were modified but the last GN check already covered all commits, skip and print `✔ Skipping final GN check (last check already covered all commits).`
2. If running: `gn check out/${OUT_DIR}`. If GN errors found → spawn GN subagent. Wait for completion.
3. Print final summary (from progress-display-reference.md).
4. **Clean up batch symlinks:** Remove investigation symlinks created during batching: `find ${REPO_ROOT}/.antlia/investigation -type l -delete 2>/dev/null`. This prevents stale symlinks from accumulating across sessions.
5. **Session audit report:** Generate and print review audit:
   - Count issues by terminal status (fixed, not_repro, blocked, skipped, flaky, disabled_test)
   - Count issues by review type (independent review / auto-reviewed / light-reviewed)
   - List all commits with `review_skipped: true` and their skip reason
   - Write audit to `.antlia/audit_${PR_ID}_$(date +%Y%m%d_%H%M%S).json`
   - Print: `📋 Audit: ${REVIEWED} reviewed · ${AUTO} auto-reviewed · ${LIGHT} light-reviewed · ${SKIPPED} review-skipped`
6. Print: `✔ All issues resolved. Local commits still need push. Review with: git log --oneline origin/${BRANCH}..HEAD · Push when ready: git push origin ${BRANCH}`

## Re-Pull After Batch Completion

After all selected issues in a batch reach terminal state:
1. Print: `🔄 Re-pulling PumpUI (batch complete)...`
2. Spawn Puller → diff against state → update issue statuses.
3. Print summary: `Puller: ${BB_COUNT} BB | ${TF_COUNT} TF | ${NEW_COUNT} new | ${RESOLVED_COUNT} resolved`
4. Return to Issue Selection to show next batch with fresh data.

## Zero-Failure Handling

If after a re-pull, the current phase has 0 pending issues:
- If other phases remain → transition to next phase.
- If all phases exhausted → done.
