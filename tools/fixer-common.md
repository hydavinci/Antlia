# Fixer Common — Context Resolution & Initialization for Builder and Tester

This file handles context resolution and parallel initialization. For workflow steps (GN check, build optimization, style loading, path validation), see `fixer-workflow.md`. For notes writing and return format, see `fixer-return.md`.

## Error Output Truncation

> **Use `truncate_error_output` from `${PLUGIN_TOOLS}/common-init-utils.md`** (first 50 + last 150 lines, tail-biased for error context).

Use this whenever writing `error_output` to JSON or loading investigation data for review.

## Context Resolution (Step 0 — shared portion)

Parse `--pr-id`, `--branch` from args if provided; otherwise read from `.antlia/state.json`. Parse `--attempt` as `ATTEMPT_NUMBER` (default 1).

Derive `ISSUE_SLUG` from `ISSUE_KEY` per common-init. Load `ISSUE_JSON` from `${REPO_ROOT}/.antlia/issue_${ISSUE_SLUG}.json` if it exists. If the file does not exist, look up from `.antlia/pull_result.json`. If neither exists, tell the user: "No issue data found. Run `/antlia-puller <pr_id>` first or invoke via `/antlia-sheriff`." and stop.

**Parallel initialization (config + investigation + fix knowledge):**

Run config loading, investigation loading, and fix knowledge loading concurrently (saves 500-1500ms by overlapping vpython3 cold starts):

```bash
# Skip config loading if conductor already provided config vars
if [ "${CONDUCTOR_MODE}" = "true" ] && [ -n "${CONFIG_OUT_DIR}" ]; then
  echo "Config pre-loaded by conductor — skipping load_config.py"
else
  # Start config loading in background
  CONFIG_TMP="${REPO_ROOT}/.antlia/.config_env_$$"
  vpython3 ${PLUGIN_TOOLS}/scripts/load_config.py --config ${PLUGIN_TOOLS}/antlia-config.json --profile fixer > "$CONFIG_TMP" &
  CONFIG_PID=$!
fi

# Load investigation (uses pattern from common-init-utils.md § Investigation Data Loading)
INVESTIGATION_FILE="${REPO_ROOT}/.antlia/investigation/${ISSUE_SLUG}.json"
if [ -f "$INVESTIGATION_FILE" ]; then
  INVESTIGATION_BLOCK=$(cat "$INVESTIGATION_FILE")
else
  INVESTIGATION_BLOCK=""
fi

# Start fix knowledge loading in background (with pre-check to avoid unnecessary vpython3 cold start)
KB_PATH=${REPO_ROOT}/.antlia/cache/fix_knowledge.json
KB_TMP="${REPO_ROOT}/.antlia/.kb_result_$$"
if [ -f "${KB_PATH}" ] && grep -q "\"${ERROR_CATEGORY}\"" "${KB_PATH}" 2>/dev/null; then
  vpython3 ${PLUGIN_TOOLS}/scripts/load_fix_knowledge.py \
    --kb-path "${KB_PATH}" \
    --pr-path "${REPO_ROOT}/.antlia/pull_result.json" \
    --issue-key "${ISSUE_KEY}" \
    --issue-type "${ISSUE_TYPE}" \
    --error-category "${ERROR_CATEGORY}" > "$KB_TMP" &
  KB_PID=$!
else
  KB_PID=""
fi

# Wait for all background tasks
if [ -n "${CONFIG_PID:-}" ]; then
  wait $CONFIG_PID
  eval $(cat "$CONFIG_TMP")
  rm -f "$CONFIG_TMP"
fi

if [ -n "$KB_PID" ]; then
  wait $KB_PID
  FIX_KNOWLEDGE=$(cat "$KB_TMP" 2>/dev/null)
  rm -f "$KB_TMP"
fi
```

If `INVESTIGATION_BLOCK` is empty, the investigation file does not exist — proceed without it.

Derive `BUILD_TARGET` from investigation or `ISSUE_JSON`. Load prior notes and retry context per common-init.

If `FIX_KNOWLEDGE` is non-empty, use it as reference context: "Historical fix patterns for similar `${error_category}` errors:" followed by the matched patterns. These are proven fix approaches — prefer them when the current error matches a known pattern.
