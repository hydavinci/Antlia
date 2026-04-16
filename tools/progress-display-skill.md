# Progress Display Skill

This reference defines how Antlia and its subagents display progress to the user.
All agents in the Antlia system **must** follow these conventions when printing status output.

## Design Principles

- The user should **always** know what step the agent is on
- Progress output must be **concise** — no verbose explanations
- Use consistent visual markers so the user can scan quickly
- Print progress **before** starting each action, not after
- **Prefer selection over typing** — use `AskUserQuestion` with predefined options whenever the user must decide
- Keep banners to **3 lines or fewer** when possible — avoid repeating information already visible in the dashboard

## Banner Types

### 1. Startup Step Banner

Used during the sequential startup sequence (Steps 0–6, mapped to display steps 1–7).

Format:
```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[Step N/T] Step Title
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```

- `N` = current step number (1-based for display)
- `T` = total steps in the sequence
- `Step Title` = short action-oriented description

Print at the **start** of each step, before doing any work.

### 2. Cycle Action Banner

Used during the poll loop for ongoing operations (polling, syncing, dispatching, batch GN check).

Format:
```
━━━ [Cycle C | HH:MM:SS elapsed] Action Description ━━━
```

- `C` = poll cycle number (starts at 1, increments each poll)
- `HH:MM:SS` = wall-clock time elapsed since session start
- `Action Description` = what is happening (e.g., "Polling PumpUI for updates", "Syncing repo", "Running batch GN check")

### 3. Initializer Banner

Used for one-time setup actions that aren't part of the numbered startup or the poll loop.

Format:
```
━━━ [Pre-loop] Action Description ━━━
```

or

```
━━━ Initializing session... ━━━
```

## Event Markers

Single-line indicators for discrete events. Always indented with 2 spaces.

### Subagent Spawned
```
  ▶ Spawning ${AGENT_TYPE}: ${ISSUE_KEY}
```
- `AGENT_TYPE` = Investigator, Sheriff, Deputy, Reviewer, GN Check, Poller
- `ISSUE_KEY` = the issue's `uniqueLookup` value (or brief description for non-issue agents)

### Subagent Returned
```
  ◀ ${AGENT_TYPE} returned: ${STATUS} (${ISSUE_KEY})
```
- `STATUS` = the result status (reproduced, not_repro, fixed, failed, approved, rejected, clean, etc.)

### Fast-Path Skip
```
  ⚡ Fast-path: ${ISSUE_KEY} → queued directly for fix (${PATTERN})
```
- `PATTERN` = the matched fast-path pattern name (e.g., "Formatting Checks", "undeclared identifier")

### Commit Success
```
  ✔ Committing fix: ${ISSUE_KEY}
    Summary: ${FIX_SUMMARY}
    Files: ${FILE_COUNT} changed
```

### Issue Blocked
```
  ⚠️ Issue blocked after ${ATTEMPTS} attempts: ${ISSUE_KEY}
```

## Status Summary Line

Print after each startup step completion, after each dispatch cycle iteration, and after each commit.

Format:
```
📊 Issues: N total | F fixed | S skipped | B blocked | P pending | I in-progress
```

All counts come from `state.json["issues"]`. If state.json does not yet exist (early startup steps), skip this line.

## Dispatch Dashboard

Print at the top of each dispatch cycle iteration. Keep it compact.

Format:
```
━━━ [Cycle C | HH:MM:SS] ${PHASE} ━━━
  🔧 ${X}/${PARALLEL} inv | ${Y} fix | ${Z} rev | Queue: ${Q} fix ${P} inv
  📊 ${N} total | ${F}✔ | ${S}⏭ | ${B}⚠ | ${R}❓ | ${I}⏳
```

- `X` = count of slots with agent_type "investigator"
- `Y` = 1 if fixer_active, else 0
- `Z` = count of active_reviewers
- `Q` = length of fix_queue
- `P` = count of issues with status "pending" and no `investigation_completed_at`

Only expand individual slot details when `PARALLEL >= 3`:

## Completion Banner

Print when all issues are resolved and the session is done.

Format:
```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
✅ Done! ${F} fixed | ${S} skipped | ${B} blocked | ${R} not repro
   ${HH:MM:SS} elapsed | ${C} cycles
   Commits staged locally — push when ready.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```

## When to Print What

| Trigger | Banner / Marker |
|---|---|
| Starting a startup step | Startup Step Banner |
| Entering poll loop phase | Cycle Action Banner |
| One-time pre-loop action (GN check) | Initializer Banner |
| Spawning any subagent | `▶` Subagent Spawned |
| Subagent returns a result | `◀` Subagent Returned |
| Fast-path skip of Investigator | `⚡` Fast-Path Skip |
| Committing a fix | `✔` Commit Success |
| Issue hits max attempts | `⚠️` Issue Blocked |
| Startup step or dispatch iteration ends | `📊` Status Summary Line |
| Dispatch cycle starts | Dispatch Dashboard |
| All issues resolved | Completion Banner |

## User Interaction Rules

All user-facing decisions **must** use `AskUserQuestion` with predefined options. Never ask the user to type free-form text unless they choose an option that explicitly requires follow-up input (e.g., "Retry with guidance").

**Principles:**
- **Select over type** — always present clickable options
- **Show, don't tell** — keep context in banners, keep questions short
- **One question at a time** — never combine multiple decisions
- **No redundancy** — don't repeat information already visible in the latest banner
