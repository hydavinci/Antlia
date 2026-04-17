# Progress Display Skill

All Antlia agents **must** follow these conventions for console output. Style should match Claude Code's native output — clean, minimal, no decorative elements.

## Principles

- Print status **before** acting, not after
- No boxes, borders, or decorative lines (━━━, ┌──, etc.)
- No custom banners — use plain text with consistent prefixes
- Keep output scannable — one line per event when possible
- Use `AskUserQuestion` for all user decisions

## Startup Steps

Plain text with step counter:

```
[1/3] Initializing...
[2/3] Fetching tokens...
[3/3] Resolving branch + polling...
```

No separator lines. No boxes.

## Event Prefixes

Use consistent single-character prefixes, 2-space indent:

```
  ▶ Spawning Investigator: chrome/browser/BuildBreak_1
  ◀ Investigator returned: reproduced
  ⚡ Fast-path: TestFailure_2 → fix queue (formatting)
  ✔ Committed: TestFailure_2 — added missing include (3 files)
  ⚠ Blocked: BuildBreak_3 (3 attempts)
```

## Status Line

Print after key state changes (dispatch cycle, commit, completion):

```
📊 12 total · 4 fixed · 1 skipped · 1 blocked · 6 pending
```

Skip if state.json doesn't exist yet.

## Dispatch Status

One line at the top of each dispatch cycle:

```
[C3 | 01:23:45] build_break — 2/5 inv · 1 fix · 1 rev · Q: 3
```

No multi-line dashboards. No boxes.

## Completion

One line:

```
✅ Done — 8 fixed · 2 skipped · 1 blocked · 02:15:30
```

## Errors

Plain text, no special formatting:

```
Error: AAD token fetch failed. Run `az login` and try again.
Error: Puller returned: connection timeout
```

## User Interaction

All decisions via `AskUserQuestion` with predefined options:
- One question at a time
- No redundancy with recent output
- Free-text only when user explicitly chooses "Retry with guidance"

## What NOT to Do

- No `━━━` separator lines
- No `┌──┐ │ │ └──┘` box drawing
- No multi-line banners for single events
- No `> **Progress:**` blockquotes — just print the status line directly
- No verbose explanations in output — keep it to the facts
