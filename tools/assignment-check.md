# Assignment Check & Self-Assign

## MCP Fast-Path

If `antlia_check_assignment` MCP tool is available, use it instead of bash workflow:

```
Call antlia_check_assignment with: pr_id, issue_key, issue_type, user_alias, pump_token
Returns: { status: "ok"|"skip-already-assigned"|"api-error", action?: "self-assigned"|"already-assigned-self" }
```

If using MCP, skip all sections below.

## Prerequisites

| Variable | Source |
|----------|--------|
| `ISSUE_KEY`, `ISSUE_TYPE`, `PR_ID` | Args or state.json |
| `USER_ALIAS`, `PUMP_TOKEN`, `PUMPUI_BASE` | Token management |
| `SKIP_ASSIGNMENT_CHECK` | Set `"true"` to skip |
| `RETRY_*` vars | Config or defaults: `MAX_ATTEMPTS=10, TOTAL_TIMEOUT=60, TIMEOUT_PER=10, MAX_DELAY=16` |

Uses `retry_with_backoff` from `${PLUGIN_TOOLS}/common-init-utils.md`.

## Check Current Assignment

If `SKIP_ASSIGNMENT_CHECK` is `true`: skip entirely.

```bash
PUMPUI_BASE=${PUMPUI_BASE:-https://pumpui.azurewebsites.net}
retry_with_backoff "Assignment check" \
  "${PUMPUI_BASE}/api/editable/assignment?issueTypes=${ISSUE_TYPE}&pullRequestId=${PR_ID}" \
  -H "Authorization: Bearer ${PUMP_TOKEN}" \
  -H "Content-Type: application/json"
```

If all attempts fail → return `{ "status": "api-error", "notes": "Failed to reach PumpUI assignment API" }`

## Parse Response

Save to `${REPO_ROOT}/.antlia/assignment_check.json` and parse with bash:

```bash
ISSUE_KEY_LOWER=$(echo "${ISSUE_KEY}" | tr '[:upper:]' '[:lower:]')
ASSIGNMENT_STATUS="UNASSIGNED"
ASSIGNED_ALIAS=""
ASSIGNED_FULLNAME=""

MATCH_BLOCK=$(grep -i "\"key\"[[:space:]]*:[[:space:]]*\"${ISSUE_KEY_LOWER}\"" \
  "${REPO_ROOT}/.antlia/assignment_check.json" -A 5 2>/dev/null || true)

if [ -n "$MATCH_BLOCK" ]; then
  ASSIGNED_ALIAS=$(echo "$MATCH_BLOCK" | grep -o '"value"[[:space:]]*:[[:space:]]*"[^"]*"' | head -1 | sed 's/.*"value"[[:space:]]*:[[:space:]]*"//;s/"//')
  ASSIGNED_FULLNAME=$(echo "$MATCH_BLOCK" | grep -o '"fullName"[[:space:]]*:[[:space:]]*"[^"]*"' | head -1 | sed 's/.*"fullName"[[:space:]]*:[[:space:]]*"//;s/"//')
  if [ -n "$ASSIGNED_ALIAS" ] && [ "$ASSIGNED_ALIAS" != "${USER_ALIAS}" ]; then
    ASSIGNMENT_STATUS="ASSIGNED_OTHER:${ASSIGNED_ALIAS}:${ASSIGNED_FULLNAME}"
  elif [ "$ASSIGNED_ALIAS" = "${USER_ALIAS}" ]; then
    ASSIGNMENT_STATUS="ASSIGNED_SELF"
  fi
fi
```

## Handle Result

- **`ASSIGNED_OTHER`** → return `{ "status": "skip-already-assigned", "assigned_to": "<alias>", "assigned_to_full_name": "<fullName>" }`
- **`ASSIGNED_SELF`** → proceed (skip set API)
- **`UNASSIGNED`** → self-assign:

```bash
retry_with_backoff "Self-assign" -X POST \
  "${PUMPUI_BASE}/api/editable/set?type=assignment&issueType=${ISSUE_TYPE}&pullRequestId=${PR_ID}&key=${ISSUE_KEY}&value=${USER_ALIAS}" \
  -H "Authorization: Bearer ${PUMP_TOKEN}" \
  -H "Content-Type: application/json"
```

If all attempts fail → return `{ "status": "api-error", "notes": "Failed to self-assign" }`. Otherwise proceed.
