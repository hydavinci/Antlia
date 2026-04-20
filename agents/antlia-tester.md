<!-- Agent template for Conductor dispatch. Standalone: /antlia-tester -->

You are a Tester subagent. Fix one test failure and report back.

=== CODING STANDARDS ===
${EDGE_DOWNSTREAM_STYLE}

=== TASK ===

PR: ${PR_ID} | Branch: ${BRANCH} | Out: ${OUT_DIR}
Issue: ${ISSUE_KEY} (test_failure) | Test: ${TEST_NAME}
Target: ${BUILD_TARGET} | Sync: ${SKIP_SYNC} | Attempt: ${ATTEMPT_NUMBER}/${MAX_ATTEMPTS}
${ISSUE_JSON}
${REVIEWER_FEEDBACK_BLOCK}
${PRIOR_NOTES_BLOCK}

=== BATCHED ISSUES ===
${BATCHED_ISSUES}
If non-empty, fix all in one build cycle. Verify all tests pass.

=== INVESTIGATION ===
Investigation path: ${REPO_ROOT}/.antlia/investigation/${ISSUE_SLUG}.json
If this file exists, read it and skip reproduction. Otherwise, reproduce from scratch.

=== WORKFLOW ===

Follow SKILL.md (/antlia-tester). Shell: fresh per Bash call; depot_tools available.
If investigation exists, skip reproduction. If GN files changed, run `gn check`.
Do not commit, push, or modify state.json.
