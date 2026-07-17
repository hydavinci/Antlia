# Common Init — Core (Paths & Utilities)

## Conductor Fast-Path

If `CONDUCTOR_MODE=true` AND `REPO_ROOT`, `PLUGIN_DIR`, `PLUGIN_TOOLS` are all set (injected via CONFIG_VARS), **skip Repo Root, Plugin Path resolution, AND Directory Initialization below** — go directly to Issue Slug Derivation. The conductor has already validated these paths and created working directories.

## Repo Root Resolution

```bash
REPO_ROOT=$(git rev-parse --show-toplevel)
```

If this fails, tell the user: "Error: Not inside a git repository. Run this command from within your downstream source tree." and stop.

## Plugin Path Resolution

```bash
if [ -z "${PLUGIN_DIR}" ]; then
  CACHE_FILE="$HOME/.claude/.antlia_plugin_dir"
  PLUGIN_DIR=""
  if [ -f "$CACHE_FILE" ]; then
    PLUGIN_DIR=$(<"$CACHE_FILE")
    [ -d "$PLUGIN_DIR" ] || PLUGIN_DIR=""
  fi
  if [ -z "$PLUGIN_DIR" ]; then
    PLUGIN_DIR=$(find ~/.claude/plugins/cache -type d -name "antlia" 2>/dev/null | head -1)
    [ -z "$PLUGIN_DIR" ] && PLUGIN_DIR=$(find ~/.claude -type d -name "antlia" 2>/dev/null | head -1)
    [ -n "$PLUGIN_DIR" ] && mkdir -p "$(dirname "$CACHE_FILE")" 2>/dev/null && echo "$PLUGIN_DIR" > "$CACHE_FILE" 2>/dev/null
  fi
fi
```

If `PLUGIN_DIR` is empty, tell the user: "Error: Could not locate Antlia plugin directory." and stop.

Derived paths:

```bash
PLUGIN_TOOLS=${PLUGIN_DIR}/tools
PLUGIN_AGENTS=${PLUGIN_DIR}/agents
```

## Directory Initialization

```bash
ensure_antlia_dirs() {
  mkdir -p "${REPO_ROOT}/.antlia"/{investigation,notes,cache/semantic_search,wikis}
}
ensure_antlia_dirs
```

## Issue Slug Derivation

Derive `ISSUE_SLUG` from `ISSUE_KEY`: replace `/`, `(`, `)`, and spaces with `_`.

## Shell Environment Notes

- `python3` is **not** in PATH. Use `vpython3` (from depot_tools).
- **Never use `/tmp/` paths.** Write temp files to `${REPO_ROOT}/.antlia/`.
- Each Bash tool call runs in a fresh shell.

## Configuration Loading

Read `${PLUGIN_TOOLS}/antlia-config.json` for API endpoints, resource IDs, retry settings.
