# Progress Display Reference

Match Claude Code's native output style — clean, minimal, no decorative elements. Print status **before** acting. No boxes, borders, banners, or `━━━` separator lines.

## Startup Steps

```
[1/3] Initializing...
[2/3] Fetching tokens...
[3/3] Resolving branch + polling...
```

## Event Prefixes (2-space indent)

```
  ▶ Spawning Investigator: chrome/browser/BuildBreak_1
  ◀ Investigator returned: reproduced
  ⚡ Fast-path: TestFailure_2 → fix queue (formatting)
  🔔 Committed: TestFailure_2 — "Pump Sheriff: added missing include" (3 files)
  ✔ Build complete (42s)
  ⚠ Blocked: BuildBreak_3 (3/3 attempts) — type conversion error
  ⚠ Flaky: EdgeToolbarViewTest.VerifyLayout (1/3 pass) — skipped
  🔄 Re-pulling PumpUI (batch complete)...
```

## Status Line (after key state changes)

```
📊 12 total · 4 fixed · 1 skipped · 1 blocked · 6 pending
```

## Dispatch Cycle Header

```
[C3 | 01:23:45] build_break — 2/5 inv · 1 fix · 1 rev · Q: 3 · batches: 2
```

## Agent Results

```
  ◀ Investigator: ${ISSUE_KEY} reproduced — root cause: ${ROOT_CAUSE_FIRST_50}
  ◀ Builder: ${ISSUE_KEY} fixed — ${FIX_SUMMARY} (${FILE_COUNT} files)
  ◀ Reviewer: ${ISSUE_KEY} approved (${SCORE}/100, ${CONFIDENCE})
  ⚠ ${ISSUE_KEY} already assigned to ${FULL_NAME} — skipped
```

## Completion

```
✅ Done — 8 fixed · 2 skipped · 1 blocked · 02:15:30
```

## Errors (always actionable)

```
Error: AAD token fetch failed. Run `az login` and try again.
Error: PumpUI unreachable after 5 retries. Check network.
```

## User Interaction

All decisions via `AskUserQuestion`. Auto-proceed for safe defaults. Only prompt when human judgment needed (blocked issues, low-confidence reviews). One question at a time, no redundancy.
