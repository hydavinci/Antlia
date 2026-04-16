# Common Initialization — Shared Reference

This reference defines the common initialization steps shared by all Antlia subagents. Each skill's Step 0 should follow these patterns.

## Repo Root Resolution

```bash
REPO_ROOT=$(git rev-parse --show-toplevel)
```

If this fails, tell the user: "Not inside a git repository." and stop.

## Plugin Path Resolution

```bash
PLUGIN_DIR=$(find ~/.claude/plugins/cache -type d -name "antlia" 2>/dev/null | head -1)
if [ -z "$PLUGIN_DIR" ]; then
  PLUGIN_DIR=$(find ~/.claude -type d -name "antlia" 2>/dev/null | head -1)
fi
```

If `PLUGIN_DIR` is empty, tell the user: "Could not locate Antlia plugin directory." and stop.

Derived paths:

```bash
PLUGIN_TOOLS=${PLUGIN_DIR}/tools
PLUGIN_AGENTS=${PLUGIN_DIR}/agents
```

**Important:** `PLUGIN_TOOLS` always points to the `tools/` subdirectory. Never use `references/`.

## Configuration Loading

Read `${PLUGIN_TOOLS}/antlia-config.json` for API endpoints, resource IDs, retry settings, and other configuration values. Prefer config values over hardcoded constants.

## Shell Environment Notes

- `python3` is **not** in PATH. Use `vpython3` (from depot_tools) for all Python and JSON parsing.
- `vpython3` heredocs run with a different working directory than the bash shell. **Never use `/tmp/` paths.** Write temp files to `${REPO_ROOT}/.antlia/`.
- Each Bash tool call runs in a fresh shell. `autoninja`, `gn`, and other depot_tools commands are available directly.

## Issue Slug Derivation

Derive `ISSUE_SLUG` from `ISSUE_KEY`: replace `/`, `(`, `)`, and spaces with `_`.

## Branch Check and Sync

a. Confirm branch:

```bash
git branch --show-current
```

If not on `${BRANCH}`, run: `git checkout ${BRANCH}`

b. Pull and rebase to sync with remote:

```bash
git pull --rebase origin ${BRANCH}
```

If rebase conflicts occur, run `git rebase --abort` and return `{"status": "failed", "reason": "rebase_conflict"}`.

c. Sync dependencies:

Check if `.antlia/state.json` exists — its presence implies Conductor context and that a recent sync was performed. If so, skip `gclient sync -D`. Otherwise run:

```bash
gclient sync -D
```

If `gclient sync` fails (non-zero exit code), retry once. If it fails again, return `{"status": "failed", "reason": "gclient_sync_failed"}`.

Wait for full completion before proceeding.

d. Resolve out dir:

```bash
OUT_DIR=$(cat ${REPO_ROOT}/.github/.edge-agent-state 2>/dev/null | vpython3 -c "import json,sys; print(json.load(sys.stdin).get('out_dir',''))" 2>/dev/null)
```

If `OUT_DIR` is empty, run `autogn --list`, pick a config, and run `autogn <config>`.

## Token Acquisition

**ADO token:**

```bash
ADO_TOKEN=$(az account get-access-token \
  --resource $(vpython3 -c "import json; print(json.load(open('${PLUGIN_TOOLS}/antlia-config.json'))['authentication']['aad']['resourceIds']['ado'])") \
  --query accessToken -o tsv)
```

**PumpUI token:**

```bash
PUMP_TOKEN=$(az account get-access-token \
  --resource $(vpython3 -c "import json; print(json.load(open('${PLUGIN_TOOLS}/antlia-config.json'))['authentication']['aad']['resourceIds']['pumpui'])") \
  --query accessToken -o tsv)
```

If either token is empty, tell the user: "Token fetch failed. Please run `az login`." and stop.

## GN Check Post-Fix Validation

**Skip this step** if none of the files changed are `BUILD.gn`, `BUILD_edge.gni`, or other `.gn`/`.gni` files.

If any GN files were changed:

```bash
gn check out/${OUT_DIR}
```

If gn check reports errors, fix them and re-run. Maximum 5 iterations — if not clean after 5 attempts, return `{"status": "failed", "reason": "gn_check_failed"}`.
