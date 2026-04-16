# Progress Display Skill

All Antlia agents **must** follow these conventions for console output.

## Principles

- User always knows current step — print **before** acting
- **Concise** — no verbose explanations, no redundant info
- **Consistent** — same markers, same format, every time
- **Select over type** — use `AskUserQuestion` with options for all decisions

## Startup Banner

One line per step during initialization:

```
[1/5] Initializing repo and plugin paths...
[2/5] Fetching tokens...
[3/5] Resolving branch from ADO...
[4/5] Polling PumpUI for failures...
[5/5] Ready — 12 build breaks, 3 test failures
```

No separator lines. No boxes. Just step number + description.

## Event Markers

Single-line, 2-space indent, consistent icons:

```
  ▶ Investigator: chrome/browser/BuildBreak_1
  ◀ Investigator: reproduced (chrome/browser/BuildBreak_1)
  ⚡ Fast-path: TestFailure_2 → fix queue (formatting)
  ✔ Committed: TestFailure_2 — added missing include
  ⚠ Blocked: BuildBreak_3 (3 attempts)
```

**Rules:**
- `▶` = spawned, `◀` = returned, `⚡` = fast-path, `✔` = committed, `⚠` = blocked
- Always `icon + agent/action: issue_key` — no extra lines

## Dispatch Dashboard

Print once per dispatch cycle. Two lines max:

```
[C3 | 01:23:45] build_break — 2/5 inv | 1 fix | 1 rev | Q: 3 fix 4 inv
               12 total | 4 ✔ | 1 ⏭ | 1 ⚠ | 0 ❓ | 6 ⏳
```

- Line 1: cycle, elapsed, phase, worker status, queue sizes
- Line 2: issue counts (✔=fixed ⏭=skipped ⚠=blocked ❓=not_repro ⏳=in_progress)
- Show slot details only when `PARALLEL >= 3`

## Completion

```
✅ Done — 8 ✔ | 2 ⏭ | 1 ⚠ | 1 ❓ — 02:15:30 — push when ready
```

One line. That's it.

## Status Summary

After startup steps and commits, print:

```
📊 12 total | 4 ✔ | 1 ⏭ | 1 ⚠ | 0 ❓ | 6 ⏳
```

Skip if state.json doesn't exist yet.

## When to Print

| Event | Output |
|-------|--------|
| Startup step starts | `[N/T] description...` |
| Subagent spawned | `  ▶ Agent: issue_key` |
| Subagent returned | `  ◀ Agent: status (issue_key)` |
| Fast-path queued | `  ⚡ Fast-path: issue_key → fix queue (pattern)` |
| Fix committed | `  ✔ Committed: issue_key — summary` |
| Issue blocked | `  ⚠ Blocked: issue_key (N attempts)` |
| Dispatch cycle | Dashboard (2 lines) |
| Step/cycle/commit ends | `📊` Status summary |
| Session complete | `✅` Completion line |

## User Interaction

All decisions use `AskUserQuestion` with predefined options:
- **One question at a time**
- **No redundancy** — don't repeat what's in the latest banner
- Free-text only when user explicitly chooses "Retry with guidance"
