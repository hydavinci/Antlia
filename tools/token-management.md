# Token Management — Shared Reference

Centralized token acquisition functions for all Antlia agents. Avoids duplicating `az account get-access-token` logic across skills.

## Resource IDs

From `antlia-config.json` → `authentication.aad.resourceIds`:
- ADO: `499b84ac-1321-427f-aa17-267ca6975798`
- PumpUI: `74d1e873-c5d6-4ff5-95dc-107f228f3f62`

## Functions

### `fetch_ado_pump_tokens`

Fetches ADO and PumpUI tokens in parallel. Used by Sheriff and standalone Puller/Investigator.

```bash
# fetch_ado_pump_tokens
# Sets: ADO_TOKEN, PUMP_TOKEN
# Resource IDs are inlined for speed (avoids JSON parse at runtime).
# Canonical values: antlia-config.json → authentication.aad.resourceIds
# If config values change, update the constants below to match.
fetch_ado_pump_tokens() {
  local ADO_RESOURCE="499b84ac-1321-427f-aa17-267ca6975798"
  local PUMP_RESOURCE="74d1e873-c5d6-4ff5-95dc-107f228f3f62"
  set +x
  ADO_TOKEN=$(az account get-access-token --resource $ADO_RESOURCE --query accessToken -o tsv) &
  local ADO_PID=$!
  PUMP_TOKEN=$(az account get-access-token --resource $PUMP_RESOURCE --query accessToken -o tsv) &
  local PUMP_PID=$!
  wait $ADO_PID $PUMP_PID
  set -x
}
```

### `fetch_pump_token_if_needed`

Conditionally fetches PumpUI token. Skips if already provided (e.g., by conductor). Used by Investigator.

```bash
# fetch_pump_token_if_needed
# Sets: PUMP_TOKEN (only if not already set)
# Requires: PUMP_TOKEN may be pre-set by conductor
fetch_pump_token_if_needed() {
  if [ -n "${PUMP_TOKEN}" ]; then
    return 0  # Reuse conductor-provided token (saves 500-1200ms)
  fi
  # Resource ID inlined for speed — canonical value: antlia-config.json → authentication.aad.resourceIds.pumpui
  local PUMP_RESOURCE="74d1e873-c5d6-4ff5-95dc-107f228f3f62"
  set +x
  PUMP_TOKEN=$(az account get-access-token --resource $PUMP_RESOURCE --query accessToken -o tsv)
  set -x
}
```

### `fetch_user_alias`

Fetches the current user's alias from Azure AD. Used by Sheriff and standalone Investigator.

```bash
# fetch_user_alias
# Sets: USER_ALIAS
fetch_user_alias() {
  USER_ALIAS=$(az account show --query "user.name" -o tsv | sed 's/@.*//')
}
```

### `validate_tokens`

Validates that required tokens are non-empty.

```bash
# validate_tokens <token_names...>
# Example: validate_tokens ADO_TOKEN PUMP_TOKEN
validate_tokens() {
  for name in "$@"; do
    eval "local val=\$$name"
    if [ -z "$val" ]; then
      echo "Error: $name is empty. AAD token fetch failed. Run \`az login\` and try again."
      return 1
    fi
  done
}
```

## Usage Patterns

### Sheriff (full parallel init)

```bash
# Start config + tokens + alias in parallel
vpython3 ${PLUGIN_TOOLS}/scripts/load_config.py ... > "$CONFIG_TMP" &
CONFIG_PID=$!
fetch_ado_pump_tokens &
TOKENS_PID=$!
fetch_user_alias &
ALIAS_PID=$!
wait $CONFIG_PID $TOKENS_PID $ALIAS_PID
eval $(cat "$CONFIG_TMP"); rm -f "$CONFIG_TMP"
validate_tokens ADO_TOKEN PUMP_TOKEN || exit 1
```

### Investigator (conditional, cache-aware)

```bash
if [ "${CACHE_HIT}" = "false" ] || [ "${SKIP_ASSIGNMENT_CHECK}" != "true" ]; then
  fetch_pump_token_if_needed
fi
validate_tokens PUMP_TOKEN || exit 1
```

### Puller (standalone or conductor)

```bash
# Conductor fast-path: all tokens pre-set, skip entirely
if [ -z "${PUMP_TOKEN}" ]; then
  fetch_ado_pump_tokens
  validate_tokens ADO_TOKEN PUMP_TOKEN || exit 1
fi
```

## Security

**MANDATORY:** All token fetch functions wrap `az` calls in `set +x` / `set -x` to prevent token leakage in shell logs. Do NOT add `echo`, `printf`, or other output of raw tokens outside these guards.

## Token Refresh

For long-running sessions, use `refresh_token_if_needed` from `${PLUGIN_TOOLS}/token-refresh.md`. This module handles initial acquisition only.
