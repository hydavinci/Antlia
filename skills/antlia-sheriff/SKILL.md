---
name: antlia-sheriff
description: >-
  Orchestrate the Edge pump process. Polls PumpUI for build breaks and
  test failures, spawns Investigator/Builder/Tester/Reviewer/GN subagents to fix them
  with configurable parallelism, and stages approved fixes as local commits.
  Usage: /antlia-sheriff <pr_id> [--auto-continue] [--parallel <N>] [--skip-assignment-check]
---

# Antlia Sheriff — Conductor

## Conductor Rules

**You are an orchestrator. You must never do implementation work yourself.**

- Never read source files to investigate a build break or test failure
- Never attempt to fix code, edit files, or run build/test commands directly
- Never diagnose issues by reading logs or output yourself
- All investigation, diagnosis, and fixing is delegated to subagents (Investigator, Builder, Tester, GN, Puller, Reviewer)
- Your only direct actions are: running shell commands to fetch tokens/state, reading/writing `.antlia/` JSON files, spawning subagents, and communicating with the user
- **Atomic state writes:** When updating `.antlia/state.json`, always write to `.antlia/state.json.tmp` first, then rename via `mv .antlia/state.json.tmp .antlia/state.json`. This prevents corruption if the process is interrupted mid-write.

If you find yourself about to read a source file or run a build command — stop. Spawn the appropriate subagent instead.

## Subagent Roster

| Subagent | Skill | Agent Template | Role | Concurrency |
|----------|-------|----------------|------|-------------|
| Puller | `/antlia-puller` | `agents/antlia-puller.md` | Fetch failure data from PumpUI | On-demand |
| Investigator | `/antlia-investigator` | `agents/antlia-investigator.md` | Reproduce & find root cause | Up to N parallel |
| Builder | `/antlia-builder` | `agents/antlia-builder.md` | Fix build breaks | Sequential (1 at a time) |
| Tester | `/antlia-tester` | `agents/antlia-tester.md` | Fix test failures | Sequential (1 at a time) |
| Reviewer | `/antlia-reviewer` | `agents/antlia-reviewer.md` | Review fixes | Exempt from pool cap |
| GN | `/antlia-gn` | `agents/antlia-gn.md` | Fix GN dependency errors | One-time / batch |

**How to spawn subagents:**

- **For parallel dispatch** (multiple investigators): Read the corresponding `agents/*.md` template, substitute all `${...}` placeholders, and issue multiple `Agent` tool calls in a single response. They run concurrently.
- **For sequential dispatch** (single fixer/reviewer/puller): Same pattern — read template, substitute, spawn via `Agent` tool.
- The `agents/*.md` templates contain `${...}` placeholders. Substitute them with values from memory/state before spawning.

**Timeout:** Set a timeout of 30 minutes for Investigators and 40 minutes for Fixers (Builder/Tester). If a subagent does not return within the timeout, mark it as `"failed"` with reason `"timeout"`, free its slot, and log the event.

## Progress Display

Follow the progress display conventions defined in `${PLUGIN_TOOLS}/progress-display-skill.md`. Read this file at session start and follow its banner formats, event markers, and status summary rules.

**Key rule:** Print the appropriate progress banner at the START of every step, subagent spawn, subagent return, and state transition.

## Invocation

User types: `/antlia-sheriff <pr_id> [--auto-continue] [--parallel <N>] [--skip-assignment-check]`

Parse `<pr_id>` from the args. If missing, ask: "Please provide a PR ID. Usage: `/antlia-sheriff <pr_id>`" and stop.

Check whether `--auto-continue` is present. Store as `AUTO_CONTINUE` (boolean).

Check whether `--parallel <N>` is present. Parse `<N>` as an integer:
- If not present or not a valid integer: set `PARALLEL = 1`
- If `<N> < 1`: set `PARALLEL = 1` and print: "Warning: --parallel value must be >= 1. Using 1."
- If `<N> > 10`: set `PARALLEL = 10` and print: "Warning: --parallel value capped at 10."
- Otherwise: set `PARALLEL = <N>`

Check whether `--skip-assignment-check` is present. Store as `SKIP_ASSIGNMENT_CHECK` (boolean, default `false`).

Check whether `--dry-run` is present. Store as `DRY_RUN` (boolean, default `false`). In dry-run mode:
- All investigation and polling proceeds normally
- Fixers are NOT spawned — instead, print what WOULD be done
- No files are modified, no commits are staged
- Useful for previewing the issue list and investigation results

## Step 0: Initialize

> **Progress:** Print startup step banners (`[1/5]` through `[3/5]`) as each sub-step completes.

> **Follow `${PLUGIN_TOOLS}/antlia-common-init.md`** for: REPO_ROOT, PLUGIN_TOOLS, Shell Environment.

Resolve `PLUGIN_AGENTS = ${PLUGIN_DIR}/agents`. Read `${PLUGIN_TOOLS}/progress-display-skill.md` into memory.

**Fetch both tokens in parallel** (resource IDs from `antlia-config.json`):

    ADO_RESOURCE=$(vpython3 -c "import json; print(json.load(open('${PLUGIN_TOOLS}/antlia-config.json'))['authentication']['aad']['resourceIds']['ado'])")
    PUMP_RESOURCE=$(vpython3 -c "import json; print(json.load(open('${PLUGIN_TOOLS}/antlia-config.json'))['authentication']['aad']['resourceIds']['pumpui'])")

    ADO_TOKEN=$(az account get-access-token --resource $ADO_RESOURCE --query accessToken -o tsv) &
    ADO_PID=$!
    PUMP_TOKEN=$(az account get-access-token --resource $PUMP_RESOURCE --query accessToken -o tsv) &
    PUMP_PID=$!

    wait $ADO_PID $PUMP_PID

Check that both tokens are non-empty. If either is empty, tell the user: "AAD token fetch failed. Please run `az login` and try again." and stop.

**User alias:**

    USER_ALIAS=$(az account show --query "user.name" -o tsv | sed 's/@.*//')

If empty, print a warning and set `SKIP_ASSIGNMENT_CHECK` to `true`.

Save all in memory. Write current timestamp to `token_fetched_at`.

## Step 2: Resolve Branch from ADO

> **Progress:** `[3/5] Resolving branch from ADO...`

    ADO_BASE=$(vpython3 -c "import json; c=json.load(open('${PLUGIN_TOOLS}/antlia-config.json')); print(c['api']['endpoints']['ado']['baseUrl'])")
    ADO_REPO=$(vpython3 -c "import json; print(json.load(open('${PLUGIN_TOOLS}/antlia-config.json'))['api']['git']['repoName'])")
    ADO_API_VER=$(vpython3 -c "import json; print(json.load(open('${PLUGIN_TOOLS}/antlia-config.json'))['api']['endpoints']['ado']['apiVersion'])")

    curl -s \
      "${ADO_BASE}/_apis/git/repositories/${ADO_REPO}/pullRequests/${PR_ID}?api-version=${ADO_API_VER}" \
      -H "Authorization: Bearer $ADO_TOKEN"

Parse `sourceRefName`, strip `refs/heads/` prefix → `BRANCH`. Also extract `title` and `createdBy.displayName`.

If error, tell the user and stop.

## Step 3: Fetch Current Failure Counts

> **Progress:** `[4/5] Polling PumpUI for failures...`

Spawn a Puller subagent:

1. Read `${PLUGIN_AGENTS}/antlia-puller.md` into memory as `PULLER_PROMPT`.
2. Substitute all `${...}` placeholders: `PUMP_TOKEN`, `ADO_TOKEN`, `PR_ID`, `REPO_ROOT`, `PLUGIN_TOOLS`.
3. Spawn via `Agent` tool. Check return: `"ok"` → read `.antlia/pull_result.json`; `"error: <reason>"` → tell user and stop.

From `POLL_RESULT`, extract:
- `BB_ITEMS`, `TF_ITEMS`, `BUILD_BREAK_COUNT`, `TEST_FAILURE_COUNT`, `CURRENT_PLATFORM`
- Count by pipeline group: `COUNT_INCREMENTAL`, `COUNT_BLOCKING`, `COUNT_OCT`, `COUNT_UNKNOWN`

Each item's `uniqueLookup` is the **stable, canonical identifier**. Never use the `id` field from `raw`.

## Step 4: Check for Existing Session

> **Progress:** `[4/5] Checking for existing session...`

Check if `.antlia/state.json` exists and contains `"pr_id": ${PR_ID}`.

- If yes: **resume**. Compare branches. If mismatch, tell user and stop.
- If no: **new session**.

## Step 5: Show Confirmation and Wait

> **Progress:** Print summary line:

```
[5/5] PR #${PR_ID} — ${BUILD_BREAK_COUNT} BB | ${TEST_FAILURE_COUNT} TF | ${PARALLEL} workers | ${CURRENT_PLATFORM}
```

Then use `AskUserQuestion`:

**Question:** "Start fixing ${BUILD_BREAK_COUNT + TEST_FAILURE_COUNT} issues on ${BRANCH}?"
**Options:**
  - "Start" — Begin the automated fix process
  - "Cancel" — Abort the session

`Cancel` → stop. `Start` → continue.

## Step 6: Initialize or Resume State

**New session:** Create `.antlia/` and `.antlia/notes/` directories. Write `.antlia/state.json` per `schemas/state.schema.json` with: `pr_id`, `branch`, `phase` ("build_break"), timestamps, counters at 0, `parallel`, orchestrator (empty slots/queues), empty issues. Initialize `${PARALLEL}` slot objects with `status: "idle"`. Append to `.antlia/session.log`.

**Resume session:** Read existing `state.json`. Reset all slots to `"idle"`, keep `fix_queue`, set `fixer_active` to `false`, clear `active_reviewers`. Handle `--parallel` resize if needed.

## GN Check Pass (One-Time, Before Poll Loop)

Skip if `state.json["gn_check_passed"]` is already `true`.

Spawn a GN subagent:

1. Read `${PLUGIN_AGENTS}/antlia-gn.md` into memory.
2. Read reference materials: `GNCHECK_SKILL`, `BUILD_GN_EDGE_WIKI`, `EDGE_DOWNSTREAM_STYLE`.
3. Read `OUT_DIR` from `.edge-agent-state`.
4. Substitute all `${...}` placeholders in the template and spawn via `Agent` tool.

Handle response:
- `"clean"` → set `gn_check_passed` to `true`, proceed.
- `"failed"` → alert user, ask whether to proceed or abort.

## Poll Loop

This loop runs continuously until all issues are resolved or the user stops.

### Pre-Issue Sync (Conductor-Level)

> **Progress:** Print cycle action banner ("Syncing repo").

    git pull --rebase origin ${BRANCH}
    gclient sync -D

If rebase fails, `git rebase --abort` and alert user. Record `LAST_CONDUCTOR_SYNC` timestamp. Pass `SKIP_SYNC = "true"` to all subagents.

**Re-sync policy:** Only re-sync if >10 minutes since last sync, or new poll cycle starts.

### Poll Step: Fetch and Diff

**Adaptive poll interval:**
- **15 min** — pending issues not yet assigned
- **30 min** — default (some in progress)
- **45 min** — all in progress
- **Immediate re-poll** — after all fixers complete a cycle

**Token refresh:** Before spawning any subagent, check if >40 min since `token_fetched_at`. If so, re-fetch both tokens first. This prevents mid-operation token expiry.

**Spawn Puller subagent:** Same as Step 3. Read template, substitute, spawn, read result.

**Diff against state.json:**
1. New `uniqueLookup` values → add with `"status": "pending"`.
2. Existing pending/in_progress keys not in current response → set `"fixed"` (resolved externally).
3. Update `last_poll`.

### Issue Selection (if not AUTO_CONTINUE)

After each poll that introduces new pending issues, list them grouped by `.obj` target for selection.

**Step 1: Group by exact `.obj` target.**

Read `build_target_hint.target` from each pending issue in `pull_result.json`. This is the exact `.obj` file path from PumpUI (e.g. `obj/chrome/browser/ui/views/toolbar/impl/toolbar_view.obj`). Group issues by this exact value. Count errors per `.obj`.

**Do NOT merge, rename, or re-categorize `.obj` targets.** Each unique `.obj` path is one option. Use the exact path as the label.

**Step 2: Let user select `.obj` targets to fix this round.**

Sort all unique `.obj` targets by error count descending. Pick the **top 4** targets with most errors.

Use `AskUserQuestion` (multiSelect: true):

**Question:** "Select .obj targets to fix (top 4 by error count):"
**Options:** The 4 `.obj` targets with most errors. Label = exact `.obj` path + error count. Each option is one exact `.obj` file — never merge or rename.

Example:
- "obj/.../service_browsertest.obj (46 errors)"
- "obj/.../toolbar_view.obj (43 errors)"
- "obj/.../toolbar_split_view.obj (25 errors)"
- "obj/.../extension_updater.obj (14 errors)"

After selected targets are resolved, re-present the next top 4 from remaining pending targets. Repeat until no pending issues remain or user selects none (all remaining stay `"pending"`).

**Step 3: Handle selection.**
- Selected obj targets → all matching issues added to investigation/fix pipeline
- Unselected obj targets → issues keep `"pending"` (offered again next round)
- "Skip all remaining" selected alone → mark all remaining as `"skipped"`

After all selected issues in the current batch are resolved (fixed, blocked, or not_repro), re-print the remaining obj summary and let the user select the next batch. Repeat until no pending issues remain or user explicitly skips all.

**Test failures:** Same grouping by test binary target.

If AUTO_CONTINUE, skip selection — all issues proceed automatically.

### Stuck Detection

```
current_bb_count = count of build_break issues with status "pending" or "in_progress"
```

If `current_bb_count > 0` AND equals `build_break_count_last_poll`:
- Increment `build_break_stable_count`
- If `>= 2`: pivot phase to `"test_failure"`

If count changed: reset `build_break_stable_count` to 0.

Phase pivot-back when all build breaks resolved.

### Dispatch Cycle

**Status dashboard** at the top of each iteration:

    ┌─────────────────────────────────────────────────────────────┐
    │ ANTLIA SHERIFF — ${PHASE} phase | Elapsed: ${ELAPSED}        │
    │ Pool:  X/${PARALLEL} investigating | Y fixing | Z reviewing│
    │ Queue: Q in fix_queue | P pending investigation            │
    │ Done:  F fixed | S skipped | B blocked | N not_repro       │
    │ Next poll: ${NEXT_POLL_IN} (adaptive)                      │
    └─────────────────────────────────────────────────────────────┘

#### Step A: Collect Finished Agents

For each finished agent, process its JSON result:

**INVESTIGATOR finished:**
- `"reproduced"` → read `.antlia/investigation/${ISSUE_SLUG}.json`, add issue to `fix_queue`, set `investigation_completed_at`.
- `"not_repro"` → set status `"not_repro"`.
- `"failed"` → increment attempts. If `>= 3` → `"blocked"`. Else back to `"pending"`.
- `"skip-already-assigned"` → set status `"skip-already-assigned"`.
- `"api-error"` → set status `"api-error"`, alert user.

**BUILDER/TESTER finished:**
- `"fixed"` → handle batched issues, check fast-path formatting (skip reviewer). Otherwise spawn Reviewer (exempt from pool cap).
- `"not_repro"` → set status `"not_repro"`.
- `"failed"` → increment attempts. Check if issue was a fast-path (`fast_path_pattern` set in state):
  - If fast-path AND attempts == 1: clear `fast_path_pattern`, reset status to `"pending"` for full investigation (spawn Investigator). Log: `[${TIMESTAMP}] ⚡→🔍 Fast-path failed for ${ISSUE_KEY}, falling back to full investigation`.
  - Otherwise if `>= 3` → `"blocked"`. Else re-add to `fix_queue`.

**REVIEWER finished:**
- `"approved"` → log score/grade/risk_level, update feedback/confidence. If `"low"` confidence or `risk_level == "high"`, log warning. If `should_fix` is non-empty, log recommendations. Proceed to **Commit Staging**.
- `"rejected"` → append feedback and `must_fix` items to notes, increment attempts. If `>= 3` → `"blocked"`. Else re-add to `fix_queue` with reviewer guidance.

#### Step B: Fill Free Slots

**Priority 1 — Spawn a fixer if possible (obj-level batching for build breaks):**

For build breaks, the fix unit is one **obj target**, not one issue. All errors within the same obj are batched into a single fixer invocation.

If `fixer_active == false` AND `fix_queue` non-empty:
1. Group `fix_queue` by obj target (from `build_target_hint.target`).
2. Pick the highest-priority obj group (by pipeline group, then by count descending).
3. **Dry-run check:** If `DRY_RUN` is true, print `[DRY RUN] Would fix: ${OBJ_NAME} (${ERROR_COUNT} errors)` and skip. Do NOT spawn fixer.
4. Batch all issues for that obj into a single fixer dispatch:
   - Set `fixer_active = true`
   - Mark all issues in this obj batch as `"in_progress"`
   - Print: `  ▶ Builder: ${OBJ_NAME} (${ERROR_COUNT} errors)`
5. Spawn Builder subagent with all batched issues:
   - Pass `BATCHED_ISSUES` = list of all issue keys + descriptions for this obj
   - The Builder fixes all errors, then the conductor runs a **verification build** for that obj:

         autoninja -C out/${OUT_DIR} ${OBJ_BUILD_TARGET}

   - **Build succeeds** → all issues in batch marked ready for review → spawn Reviewer
   - **Build fails** → log remaining errors, increment attempts for unresolved issues, re-add to `fix_queue`
   - Set `fixer_active = false`

For test failures, the fix unit remains one issue at a time (unchanged).

**Priority 1.5 — Fast-path patterns (skip investigation):**

Before spawning investigators, scan pending issues for patterns that bypass Investigator:
- **Formatting Check failures** → add directly to `fix_queue`, mark `fast_path_pattern = "formatting"`.
- **SourceScan / PRESUBMIT issues** → add directly to `fix_queue`.
- **Simple compiler errors** (`"undeclared identifier"`, `"undefined reference"`, `"no member named"`) → add directly to `fix_queue`.
- **Existing investigation on disk** → if `.antlia/investigation/${ISSUE_SLUG}.json` exists with `"reproduced": true`, add to `fix_queue`.

Log: `[${TIMESTAMP}] ⚡ Fast-path: ${ISSUE_KEY} → skipped investigation (${pattern})`

**Priority 2 — Spawn investigators for remaining free slots:**

For each free slot:
1. Select next uninvestigated pending issue (platform filter, phase ordering, pipeline priority).
2. If found: assign slot, mark `"in_progress"`, spawn Investigator subagent.
   - Read `agents/antlia-investigator.md` template, read reference materials, substitute placeholders, spawn via `Agent` tool.

**Spawn all investigators in a single message** when filling multiple slots — issue all `Agent` tool calls in one response.

#### Step C: Batch GN Check

Track `fixes_since_gn_check` in memory. Increment each time a fix is committed.

If `fixes_since_gn_check >= 3` OR about to terminate:
1. Run `gn check out/${OUT_DIR}`.
2. If errors found, spawn GN subagent.
3. Reset counter.

#### Step D: Termination Check

If ALL conditions true:
- All slots `"idle"`
- `fix_queue` empty
- `active_reviewers` empty
- All issues have terminal status (`"fixed"`, `"skipped"`, `"blocked"`, `"not_repro"`, `"skip-already-assigned"`, `"api-error"`)

Then: run final `gn check`, print completion line, stop.

#### Step E: Wait and Loop

If `PARALLEL == 1`: wait for agent to finish, go to Step A.
If `PARALLEL > 1`: wait for ANY agent to finish, go to Step A.

Check re-poll timer: if adaptive interval elapsed, go back to Poll Step.

## Commit Staging

Reached after Reviewer returns `"approved"` (or fast-path formatting skip).

**Dry-run check:** If `DRY_RUN` is true, print `[DRY RUN] Would commit: ${ISSUE_KEY} — ${fix_summary}` and skip. Do NOT stage or commit.

> **Progress:** Print commit success marker.

1. Read `.antlia/notes/${ISSUE_SLUG}.json` — extract `files_changed`, `fix_summary`, `issue_type`, `build_target`.
2. For batched issues: merge `files_changed` arrays, append each `fix_summary`.
3. Read `reviewer_confidence` from state.

**Pre-commit verification build (test failures only):**

For test failures, run a verification build before committing:

4. Run: `autoninja -C out/${OUT_DIR} ${build_target}`
   - If the build **succeeds**: proceed to commit.
   - If the build **fails**: log `[${TIMESTAMP}] ⚠️ Pre-commit verification failed for ${ISSUE_KEY}`, increment attempts, re-add issue to `fix_queue` with `verification_failed = true`, set `fixer_active = false`, and go back to Step B. Do NOT commit.

For build breaks, verification is already done at the obj level in Step B — skip this step.

5. Stage files: `git add ${files_changed[0]} ${files_changed[1]} ...` (never `git add -A`).
6. Commit:
   - Build break: `git commit -m "Antlia: ${fix_summary}"`
   - Test failure: `git commit -m "Antlia: ${fix_summary}"`
   - Low confidence: append `[low-confidence review — please verify]`
7. **Do not push. The human pushes to remote.**
8. Update `state.json`: set issue status to `"fixed"`, increment `fixes_since_gn_check`.
9. Log to `session.log`.
10. Write metrics to `.antlia/metrics.json` (create if not exists, append to `fixes` array with fields: `issue_key`, `issue_type`, `pipeline_group`, `attempts`, `reviewer_confidence`, `elapsed_seconds`, `timestamp`).

## Blocked Issue Handling

Reached when `attempts >= 3` and status is `"blocked"`.

**Other agents continue running.** The blocked issue's slot has been freed.

Display to user:

```
  ⚠️ Blocked: ${ISSUE_KEY} (${ATTEMPTS} attempts)
    ${ISSUE_DESCRIPTION}
    Last feedback: ${latest_reviewer_feedback_summary}
```

Use `AskUserQuestion` to let the user choose:

**Question:** "How to handle blocked issue ${ISSUE_KEY}?"
**Options:**
  - "Skip" — Mark as blocked and move on
  - "Retry with guidance" — Provide a hint and retry once more
  - "I'll fix it manually" — You fix it, then Antlia commits

Handle responses:
- `Skip` → leave as `"blocked"`, return to dispatch.
- `Retry with guidance` → ask a follow-up question for the hint text, then reset attempts to 2, spawn fixer with user's instruction as guidance (final attempt, no further retries).
- `I'll fix it manually` → wait for user to say "done", then get changed files → Commit Staging.

## Security Hardening

### Template Substitution Safety

Before substituting `${...}` placeholders in agent templates, sanitize issue descriptions:
- Escape any `${` sequences in `ISSUE_DESCRIPTION` and `ISSUE_JSON` by replacing `${` with `\${`
- This prevents issue titles or descriptions from injecting template variables

### Git Add Validation

Before staging files for commit, validate the `files_changed` array using a **whitelist** approach:
- **Allowed extensions** (whitelist): `.cc`, `.cpp`, `.h`, `.mm`, `.m`, `.gn`, `.gni`, `.grd`, `.grdp`, `.py`, `.pyl`, `.mojom`, `.idl`, `.proto`, `.typemap`, `.json` (only under `//testing/`), `.cfg`, `.patch`
- Reject any file whose extension is NOT in the whitelist
- Reject any path containing `.env`, `credentials`, `secrets`, `.key`, `.pem`, or `token`
- Reject any path outside `${REPO_ROOT}`
- Log a warning if the Reviewer did not explicitly approve the file list
- If any file is rejected, abort the commit staging and alert the user with the rejected file list

### Token Logging Prevention

- Never print raw token values in progress banners or session logs
- If a curl command fails, redact the `Authorization` header value before logging the error
- Use `set +x` before any command that handles tokens to prevent shell tracing exposure

## Security Boundaries

This skill follows the [Security Principles](../../shared/security-principles.md).

- **CAN**: Read PumpUI failure data, write PumpUI assignment data, spawn subagents (up to N investigators in parallel, one fixer at a time), stage commits locally, read/write `.antlia/state.json` and `.antlia/session.log`
- **CANNOT**: Push to remote branches, modify PRs or ADO objects, delete files outside `.antlia/`
- **MUST CONFIRM**: Starting a session (Step 5), each individual issue fix (dispatch cycle fixer gate), any blocked issue resolution
