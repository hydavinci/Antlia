# Common Init — Token Acquisition & Refresh

## MCP Fast-Path

If the `antlia_init_session` MCP tool is available, prefer it:

```
Call antlia_init_session with: pr_id
Returns: { ado_token, pump_token, user_alias, branch, pr_title, pr_author, token_fetched_at }
```

For refresh: `antlia_refresh_tokens` (no inputs).

## Manual Token Acquisition

**Wrap in `set +x` / `set -x` to prevent token leakage.**

```bash
set +x
eval $(vpython3 ${PLUGIN_TOOLS}/scripts/load_config.py --config ${PLUGIN_TOOLS}/antlia-config.json --profile minimal)
ADO_TOKEN=$(az account get-access-token \
  --resource $ADO_RESOURCE \
  --query accessToken -o tsv) &
PUMP_TOKEN=$(az account get-access-token \
  --resource $PUMP_RESOURCE \
  --query accessToken -o tsv) &
wait
set -x
```

If either token is empty: "Error: AAD token fetch failed. Run `az login` and try again." and stop.

## Token Refresh

> **Follow `${PLUGIN_TOOLS}/token-refresh.md`** for the `refresh_token_if_needed` function.

Sheriff should call before each dispatch cycle that requires API access.

## Observability

```bash
export ANTLIA_HOOKS=1   # bash
$env:ANTLIA_HOOKS="1"   # PowerShell
```

Events: `${REPO_ROOT}/.antlia/events-YYYY-MM-DD.jsonl`. Visualize with `dashboard/index.html`.

## Reference Codes

> **See `${PLUGIN_TOOLS}/reference-codes.md`** for: Issue Lifecycle, Failure Reason Codes, Subagent Return Status Codes.

## GN Check Post-Fix Validation

> **Follow `${PLUGIN_TOOLS}/gn-check-post-fix.md`** for the complete workflow.
