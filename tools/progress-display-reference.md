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
  ▶ Building browser_tests...
  ◀ Investigator returned: reproduced
  ⚡ Fast-path: TestFailure_2 → fix queue (formatting)
  🔔 Committed: TestFailure_2 — "Pump Sheriff: added missing include" (3 file(s)) · git push origin ${BRANCH}
  ✔ Build complete (42s)
  ⚠ Blocked: BuildBreak_3 (3/3 attempts) — type conversion error
  ⚠ Flaky: EdgeToolbarViewTest.VerifyLayout (1/3 pass) — skipped
  🔄 Re-pulling PumpUI (batch complete)...
  🔄 Refreshing AAD tokens...
```

## Status Line

Print after key state changes (dispatch cycle, commit, completion):

```
📊 12 total · 4 fixed · 1 skipped · 1 blocked · 6 pending
```

`📊` = stats rollup after state changes. Skip if state.json doesn't exist yet.

## Dispatch Status

One line at the top of each dispatch cycle:

```
[C3 | 01:23:45] build_break — 2/5 inv · 1 fix · 1 rev · Q: 3 · batches: 2
```

No multi-line dashboards. No boxes.

## Completion

One line:

```
✅ Done — 8 fixed · 2 skipped · 1 blocked · 02:15:30
```

## Errors

Plain text with actionable guidance — always tell user WHAT happened and WHAT TO DO:

```
Error: AAD token fetch failed. Run `az login` and try again.
Error: PumpUI unreachable after 5 retries. Check network or PumpUI status.
Error: Build still failing after fix — re-investigating with full analysis.
```

## Agent Result Messages

When collecting agent results, print clear status to keep user informed:

```
  ◀ Investigator: ${ISSUE_KEY} reproduced — root cause: ${ROOT_CAUSE_SUMMARY_FIRST_50_CHARS}
  ◀ Investigator: ${ISSUE_KEY} not reproducible — may be resolved upstream
  ◀ Builder: ${ISSUE_KEY} fixed — ${FIX_SUMMARY} (${FILE_COUNT} files)
  ◀ Builder: ${ISSUE_KEY} failed (build_failure) — fix broke compilation, blocking
  ◀ Builder: ${ISSUE_KEY} failed (test_still_failing) — re-investigating
  ◀ Reviewer: ${ISSUE_KEY} approved (${SCORE}/100, ${CONFIDENCE} confidence)
  ◀ Reviewer: ${ISSUE_KEY} rejected (${SCORE}/100) — ${MUST_FIX_COUNT} must-fix issues
  ⚠ ${ISSUE_KEY} already assigned to ${FULL_NAME} — skipped
  ⚠ ${ISSUE_KEY} fast-path failed — re-investigating with full analysis
  ⚠ Batch ${BATCH_ID} investigation failed — investigating ${MEMBER_COUNT} members individually
```

## User Interaction

All decisions via `AskUserQuestion` with predefined options, but **minimize prompts**:
- Auto-proceed for safe defaults (stash, start, select all targets)
- Only prompt when human judgment is needed (blocked issues, low-confidence reviews, GN failures)
- One question at a time when prompting
- No redundancy with recent output
- Free-text only when user explicitly chooses "Retry with guidance"

## What NOT to Do

- No `━━━` separator lines
- No `┌──┐ │ │ └──┘` box drawing
- No multi-line banners for single events
- No `> **Progress:**` blockquotes — just print the status line directly
- No verbose explanations in output — keep it to the facts
