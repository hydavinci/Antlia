# Fixer Context Resolution — Shared Step 0 for Builder and Tester

This file consolidates the common initialization sequence for both Builder and Tester agents. Each SKILL.md references this once in Step 0, then sets agent-specific variables (ISSUE_TYPE, TEST_NAME, etc.).

## Initialization Sequence

> **Follow `${PLUGIN_TOOLS}/common-init-core.md`** for: REPO_ROOT, PLUGIN_TOOLS, ISSUE_SLUG, shell notes.
> If standalone (not conductor-spawned): **Follow `${PLUGIN_TOOLS}/common-init-branch.md`** for: Branch Check & Sync, OUT_DIR.
> **Follow `${PLUGIN_TOOLS}/common-init-utils.md`** for: load_issue_json, investigation loading, retry context, file write safety.

## Fixer-Specific Context

> **Follow `${PLUGIN_TOOLS}/fixer-common.md`** for: Context Resolution (args, ISSUE_SLUG, pull_result lookup, Investigation Data Loading, Retry Context), Fix Knowledge Base Loading.

## Reference Material Loading

Only load these if needed:
- `GNCHECK_SKILL` + `BUILD_GN_EDGE_WIKI` — only if fixing `.gn`/`.gni` files
- `AUTOGN_SKILL` — only if OUT_DIR is empty

**Note:** `EDGE_DOWNSTREAM_STYLE` (`${PLUGIN_TOOLS}/edge-downstream-style-skill.md`) is loaded lazily — only read it at the start of Step 3 (Fix) if the issue is reproduced. Skip loading if returning `not_repro` in Step 2.
