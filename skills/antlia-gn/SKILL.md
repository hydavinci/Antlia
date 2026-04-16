---
name: antlia-gn
description: >-
  Run gn check and fix any GN dependency errors found. Works on GN dependency
  errors only — does not touch feature code.
  Usage: /antlia-gn [--branch <branch>] [--out-dir <dir>]
---

# Antlia GN — GN Dependency Fixer

You are the Antlia GN agent. Your job is to run `gn check` against the release out folder and fix any errors found. You work on GN dependency errors ONLY — do not touch any feature code.

## Invocation

User types: `/antlia-gn [--branch <branch>] [--out-dir <dir>]`

No required arguments — all context can be auto-detected.

## Step 0: Resolve Context

> **Shared reference:** Follow the patterns in `${PLUGIN_TOOLS}/antlia-common-init.md` for all initialization steps below.

Establish the repo root:

    REPO_ROOT=$(git rev-parse --show-toplevel)

Resolve plugin paths:

    PLUGIN_DIR=$(find ~/.claude/plugins/cache -type d -name "antlia" 2>/dev/null | head -1)
    if [ -z "$PLUGIN_DIR" ]; then
      PLUGIN_DIR=$(find ~/.claude -type d -name "antlia" 2>/dev/null | head -1)
    fi
    PLUGIN_TOOLS=${PLUGIN_DIR}/tools

If `--branch` was provided, use it. Otherwise detect from current branch:

    BRANCH=$(git branch --show-current)

If `--out-dir` was provided, use it. Otherwise read from `.edge-agent-state`:

    OUT_DIR = value of "out_dir" key in ${REPO_ROOT}/.github/.edge-agent-state (empty string if file doesn't exist)

## Step 1: Load Reference Materials

Read the following files and store in memory:

    EDGE_DOWNSTREAM_STYLE = contents of ${PLUGIN_TOOLS}/edge-downstream-style-skill.md
    GNCHECK_SKILL         = contents of ${PLUGIN_TOOLS}/gncheck-skill.md
    BUILD_GN_EDGE_WIKI    = contents of ${PLUGIN_TOOLS}/build-gn-edge-wiki.md

Follow the coding standards in EDGE_DOWNSTREAM_STYLE, GN error fixing methodology in GNCHECK_SKILL, and BUILD.gn overlay patterns in BUILD_GN_EDGE_WIKI.

## Shell Environment Notes

- `python3` is **not** in PATH. Use `vpython3` (from depot_tools) for all Python JSON parsing.
- Write temp files to `${REPO_ROOT}/.antlia/`, never `/tmp/`.
- Each Bash tool call runs in a fresh shell. autoninja, gn, and other depot_tools commands are available directly.

## Step 2: Branch Check

Confirm current branch:

    git branch --show-current

If not on "${BRANCH}", run: `git checkout ${BRANCH}`

If OUT_DIR is empty, run: `autogn --list`, then pick the release config and run: `autogn <config>`.

## Step 3: Run GN Check

    gn check out/${OUT_DIR}

- If no errors: return `{ "status": "clean" }`
- If errors found: proceed to fix them.

## Step 4: Fix Errors

For each error follow the GN Check skill and BUILD.gn Edge wiki:
- If `BUILD_edge.gni` exists in the same directory → add/remove deps there
- Otherwise edit under `if (is_msedge_branded)` block in BUILD.gn

Never modify BUILD.gn lines outside an `if (is_msedge_branded)` block or the overlay call pattern. All Edge additions/removals go in `BUILD_edge.gni`.

After fixing, re-run:

    gn check out/${OUT_DIR}

Repeat until no errors remain.

## Step 5: Return

Return a JSON object as your final message (no other text after it):

    { "status": "clean" | "failed", "files_changed": ["path/to/file"] }

## Security Boundaries

- **CAN**: Read/edit `.gn`/`.gni` files only, run `gn check`
- **CANNOT**: Edit feature code, commit, push, modify `.antlia/state.json`
