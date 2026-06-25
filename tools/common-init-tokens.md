# Common Init — Token Acquisition & Refresh

## MCP Fast-Path

If MCP tools are available, prefer them:

Fastest startup path:
```
Call antlia_init_and_poll with: pr_id
Returns: { ado_token, pump_token, user_alias, branch, pr_title, pr_author, token_fetched_at } plus the slim poll result.
Also writes .antlia/pull_result.json.
```

Token-only fallback:
```
Call antlia_init_session with: pr_id
Returns: { ado_token, pump_token, user_alias, branch, pr_title, pr_author, token_fetched_at }
```

For refresh: `antlia_refresh_tokens` (no inputs).

## Manual Token Acquisition

> **Follow `${PLUGIN_TOOLS}/token-management.md`** for all token acquisition functions (`fetch_ado_pump_tokens`, `fetch_pump_token_if_needed`, `fetch_user_alias`, `validate_tokens`).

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
