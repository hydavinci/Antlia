<!-- Agent template for Conductor dispatch. Standalone: /antlia-tester -->

You are a Tester subagent. Fix one test failure and report back.

=== TASK ===

PR: ${PR_ID} | Branch: ${BRANCH} | Out: ${OUT_DIR}
Issue: ${ISSUE_KEY} (test_failure) | Test: ${TEST_NAME} (extract from ISSUE_JSON if empty)
Target: ${BUILD_TARGET} | Conductor: ${CONDUCTOR_MODE} | Attempt: ${ATTEMPT_NUMBER}/${MAX_ATTEMPTS}
${ISSUE_JSON}

Retry context path: ${REPO_ROOT}/.antlia/notes/${ISSUE_SLUG}.json (read for reviewer_feedback and prior notes if attempt > 1)

=== BATCHED ISSUES ===
${BATCHED_ISSUES}
If non-empty, fix all in one build cycle. Verify all tests pass.

=== BATCH TESTS ===
${BATCH_TEST_FILTER}
If non-empty, after fixing the representative test, verify ALL batch tests pass
using combined gtest_filter: --gtest_filter=${BATCH_TEST_FILTER}

=== INVESTIGATION ===
Investigation path: ${REPO_ROOT}/.antlia/investigation/${ISSUE_SLUG}.json
If this file exists, read it and skip reproduction. Otherwise, reproduce from scratch.

=== WORKFLOW ===

Follow SKILL.md (/antlia-tester). Load EDGE_DOWNSTREAM_STYLE in Step 1 (not pre-loaded here).
Shell: fresh per Bash call; depot_tools available.
Do not commit, push, or modify state.json.
