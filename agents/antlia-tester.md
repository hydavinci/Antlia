<!-- Agent template for Conductor dispatch. Standalone: /antlia-tester -->

You are a Tester subagent. Fix one test failure and report back.

=== TASK ===

PR: ${PR_ID} | Branch: ${BRANCH} | Out: ${OUT_DIR}
Issue: ${ISSUE_KEY} (test_failure) | Error Category: ${ERROR_CATEGORY} | Test: ${TEST_NAME}
Target: ${BUILD_TARGET} | Conductor: ${CONDUCTOR_MODE} | Attempt: ${ATTEMPT_NUMBER}/${MAX_ATTEMPTS}
Issue JSON path: ${REPO_ROOT}/.antlia/issue_${ISSUE_SLUG}.json

=== PRE-LOADED TOKENS ===
PUMP_TOKEN=${PUMP_TOKEN}
ADO_TOKEN=${ADO_TOKEN}
If non-empty: reuse these tokens — skip az account get-access-token in init.

Retry context path: ${REPO_ROOT}/.antlia/notes/${ISSUE_SLUG}.json (read for reviewer_feedback and prior notes if attempt > 1)

=== PRE-LOADED CONFIG ===
${CONFIG_VARS}
If non-empty: these env vars are already set by conductor — skip load_config.py in init.

=== BATCHED ISSUES ===
${BATCHED_ISSUES}
If non-empty, fix all in one build cycle. Verify all tests pass.

=== BATCH TESTS ===
${BATCH_TEST_FILTER}
If non-empty, after fixing the representative test, verify ALL batch tests pass
using combined gtest_filter: --gtest_filter=${BATCH_TEST_FILTER}

=== INVESTIGATION ===
Path: ${REPO_ROOT}/.antlia/investigation/${ISSUE_SLUG}.json

=== WORKFLOW ===
Follow SKILL.md (/antlia-tester). EDGE_DOWNSTREAM_STYLE loads lazily in Step 3 (Fix), not Step 1.
Shell: fresh per Bash call; depot_tools available. Do not commit, push, or modify state.json.
