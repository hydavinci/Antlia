# Antlia Reference Codes

## Issue Lifecycle (State Machine)

```
pending → in_progress → fixed
                      → not_repro
                      → blocked (after `maxAttemptsBeforeBlocked` from config)
                      → skipped (user chose to skip)
       → skip-already-assigned (another user owns it)
       → api-error (PumpUI unreachable)
```

**Terminal states:** `fixed`, `not_repro`, `blocked`, `skipped`, `skip-already-assigned`, `api-error`, `flaky`, `disabled_test`

**Phase transitions:** `gn_check` → `build_break` → `test_failure`

## Failure Reason Codes

| Code | Source | Meaning |
|------|--------|---------|
| `rebase_conflict` | Branch sync | `git pull --rebase` had conflicts |
| `gclient_sync_failed` | Dependency sync | `gclient sync -D` failed after retry |
| `gn_check_failed` | GN validation | GN errors persist after 5 iterations |
| `timeout` | Sheriff | Subagent exceeded time limit |
| `api-error` | PumpUI API | Assignment API unreachable after retries |
| `verification_failed` | Pre-commit build | Fix doesn't compile after reviewer approval |
| `fast_path_failed` | Builder/Tester | Fast-path fix didn't resolve issue; needs full investigation |
| `no_changes` | Commit staging | Fixer returned "fixed" but diff is empty |
| `disallowed_file_type` | File safety | Fix requires modifying a disallowed file type |
| `agent_timeout_no_response` | Sheriff | Subagent timed out with no output |
| `agent_crash_circuit_breaker` | Sheriff | Blocked after 3 consecutive agent timeouts |
| `agent_crash_on_resume` | Sheriff | Agent was in-flight when session was interrupted |
| `schema_validation_failed` | All | JSON output failed schema validation |

## Subagent Return Status Codes

| Status | Used By | Meaning |
|--------|---------|---------|
| `reproduced` | Investigator | Issue confirmed and root cause found |
| `not_repro` | Investigator, Builder, Tester | Issue could not be reproduced |
| `fixed` | Builder, Tester | Fix applied successfully |
| `partial` | Builder, Tester | Batch partially fixed — some members succeeded, some failed |
| `failed` | All | Unexpected error during execution |
| `approved` | Reviewer | Fix passes review |
| `rejected` | Reviewer | Fix has must-fix issues |
| `clean` | GN | No GN dependency errors |
| `skip-already-assigned` | Investigator | Another user owns this issue |
| `api-error` | Investigator | PumpUI API unreachable |
| `ok` | Puller | Data fetched successfully |
| `error: <reason>` | Puller | Data fetch failed |
