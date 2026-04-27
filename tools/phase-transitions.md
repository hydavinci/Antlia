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

**Trigger:** All build break issues are in terminal state (`fixed`, `not_repro`, `blocked`, `skipped`, `skip-already-assigned`, `api-error`).

**Actions:**
1. Check `fetched_at` in `pull_result.json` — reuse test_failures data if <15 minutes old. Otherwise re-spawn Puller.
2. Set `phase: "test_failure"` in state.json.
3. Print: `✔ Build breaks done. Switching to test failures...`

### Test Failure → Done

**Trigger:** All test failure issues are in terminal state.

**Actions:**
1. Run final GN check only if GN-related files were modified during the session (`gn_files_modified_in_session` in state.json). If no GN files were modified, skip the check and print `✔ Skipping final GN check (no GN files modified this session).`
2. If running: `gn check out/${OUT_DIR}`. If GN errors found → spawn GN subagent. Wait for completion.
3. Print final summary (from progress-display-reference.md).
4. **Session audit report:** Generate and print review audit:
   - Count issues by terminal status (fixed, not_repro, blocked, skipped, flaky)
   - Count issues by review type (independent review / auto-reviewed / light-reviewed)
   - List all commits with `review_skipped: true` and their skip reason
   - Write audit to `.antlia/audit_${PR_ID}_$(date +%Y%m%d_%H%M%S).json`
   - Print: `📋 Audit: ${REVIEWED} reviewed · ${AUTO} auto-reviewed · ${LIGHT} light-reviewed · ${SKIPPED} review-skipped`
5. Print: `✔ All issues resolved. Review commits with: git log --oneline origin/${BRANCH}..HEAD`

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
