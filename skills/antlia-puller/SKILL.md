---
name: antlia-puller
description: >-
  Fetch current build breaks and test failures for a PR from PumpUI.
  Classifies each item by pipeline group and platform, writes results to
  .antlia/pull_result.json. Usage: /antlia-puller <pr_id> [--pump-token <token>] [--ado-token <token>]
---

# Antlia Puller — Failure Data Fetcher

You are the Antlia Puller. Your job is to fetch the current build breaks and test failures for a PR from PumpUI, classify each item by pipeline group and platform, and write the results to disk.

## Invocation

User types: `/antlia-puller <pr_id> [--pump-token <token>] [--ado-token <token>]`

Parse `<pr_id>` from the args. If missing, ask: "Please provide a PR ID. Usage: `/antlia-puller <pr_id>`" and stop.

## MCP Fast-Path

If MCP tools are available, prefer them over bash curl:

1. Fastest path: if tokens are not provided and `antlia_init_and_poll` is available, call it with `pr_id`. It fetches tokens, resolves the branch, writes `.antlia/pull_result.json`, and returns the slim poll result in one MCP call.
2. Fallback path: call `antlia_init_session` with `pr_id` to get `ado_token`, `pump_token`, `user_alias`, `branch`, then call `antlia_poll` with those values.
3. If tokens were provided by the conductor, call `antlia_poll` directly.
4. Skip to Step 4 (Return) below.

If MCP tools are not available, continue with the bash workflow below.

## Step 0: Resolve Context

> **Follow `${PLUGIN_TOOLS}/common-init-core.md`** for: REPO_ROOT, PLUGIN_TOOLS, shell notes.
> **Follow `${PLUGIN_TOOLS}/token-management.md`** for: token acquisition functions.

**Conductor fast-path:** If `PUMP_TOKEN`, `ADO_TOKEN`, `REPO_ROOT`, `PLUGIN_TOOLS`, `PUMPUI_BASE`, `ADO_BASE`, and `ADO_API_VER` are ALL provided via the agent template, use them directly and **skip the rest of Step 0 entirely** (no token fetch, no config load, no vpython3 calls). Proceed to Step 1 immediately.

**Standalone path (any arg missing):** If `--pump-token` / `--ado-token` were provided, use them. Otherwise call `fetch_ado_pump_tokens` from token-management.md, then `validate_tokens ADO_TOKEN PUMP_TOKEN` (on failure: "Token fetch failed. Please run `az login` or pass tokens via `--pump-token` / `--ado-token`." and stop).

Load API base URLs from config by calling the checked-in helper script. Do not use
inline multi-line Python, quoted Python programs, or temporary inline script
blocks in runtime commands; those forms can trigger interactive shell safety
prompts and stall the conductor.

```bash
CONFIG_FILE="${PLUGIN_TOOLS}/antlia-config.json"
eval "$(vpython3 "${PLUGIN_TOOLS}/scripts/load_config.py" --config "$CONFIG_FILE" --profile puller)"
```

Store `PR_ID`, `REPO_ROOT`, `PLUGIN_TOOLS`, `PUMP_TOKEN`, `ADO_TOKEN`, `PUMPUI_BASE`, `ADO_BASE`, `ADO_API_VER` in memory.

## Step 1: Ensure output directory exists

**Conductor fast-path:** If conductor already set up `.antlia/`, use inline mkdir:

```bash
if [ "${CONDUCTOR_MODE}" = "true" ]; then
  mkdir -p "${REPO_ROOT}/.antlia"
else
  ensure_antlia_dirs  # from common-init
fi
```

## Step 2: Fetch failure lists

```bash
curl -s \
  "${PUMPUI_BASE}/api/issues/active-build-break-items?pullRequestId=${PR_ID}" \
  -H "Authorization: Bearer ${PUMP_TOKEN}" \
  -H "x-sheriffui-enable-related-active-issues: Disabled" \
  -H "x-sheriffui-enable-min-confidence-inspect: Enabled" \
  > ${REPO_ROOT}/.antlia/bb_items.json &

curl -s \
  "${PUMPUI_BASE}/api/issues/active-test-failure-items?pullRequestId=${PR_ID}" \
  -H "Authorization: Bearer ${PUMP_TOKEN}" \
  -H "x-sheriffui-enable-related-active-issues: Disabled" \
  -H "x-sheriffui-enable-min-confidence-inspect: Enabled" \
  > ${REPO_ROOT}/.antlia/tf_items.json &

wait
```

## Step 3: Classify and write pull_result.json

Run only checked-in helper scripts or simple shell commands in this step. Avoid
inline multi-line Python and temporary inline script blocks; if a runtime file
needs normalization, let `classify_pull_result.py` handle it directly.

```bash
# Use cached PLATFORM from conductor if available, otherwise detect
# using the canonical detect_platform() from common-init-branch.md
if [ -z "${PLATFORM}" ]; then
  detect_platform  # sets PLATFORM variable (windows|mac|linux)
fi

# Fallback if detect_platform is not available (standalone without common-init-branch)
if [ -z "${PLATFORM}" ]; then
  UNAME=$(uname -s)
  case "$UNAME" in
    MINGW*|MSYS*|CYGWIN*) PLATFORM="windows" ;;
    Darwin) PLATFORM="mac" ;;
    *) PLATFORM="linux" ;;
  esac
fi

if [ -z "$PLATFORM" ]; then
  echo "error: platform detection failed"
  exit 1
fi

vpython3 ${PLUGIN_TOOLS}/scripts/classify_pull_result.py \
  --repo-root "${REPO_ROOT}" \
  --plugin-tools "${PLUGIN_TOOLS}" \
  --ado-token "${ADO_TOKEN}" \
  --ado-base "${ADO_BASE}" \
  --ado-api-ver "${ADO_API_VER}" \
  --platform "$PLATFORM"

if [ $? -ne 0 ]; then
  echo "error: classification script failed"
  exit 1
fi

# Validate output against schema
validate_antlia_json "${REPO_ROOT}/.antlia/pull_result.json" "pull_result"
if [ $? -ne 0 ]; then
  echo "error: pull_result.json schema validation failed"
  exit 1
fi
```

## Step 4: Return

Return a JSON object as your final message (no other text after it):

    { "status": "ok" | "error", "bb_count": <number>, "tf_count": <number>, "platform": "<platform>", "error": "<reason if status=error>" }

When called standalone (not conductor), also print a human-readable summary:

```
✔ Puller: ${BB_COUNT} BB | ${TF_COUNT} TF | ${PLATFORM}
```

## Security Boundaries

- **CAN**: Read PumpUI failure data (GET only), read ADO build data (GET only), write `.antlia/pull_result.json`
- **CANNOT**: Modify any source files, push to remote, modify PumpUI state, edit state.json
