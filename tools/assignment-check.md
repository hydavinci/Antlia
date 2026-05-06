# Assignment Check & Self-Assign — Shared Reference

This reference defines the PumpUI assignment check workflow used by the Investigator (and potentially other agents that need to claim issues).

## MCP Fast-Path

If the `antlia_check_assignment` MCP tool is available, use it instead of the bash curl workflow below. It handles retries internally and returns a clean status:

```
Call antlia_check_assignment with:
  pr_id, issue_key, issue_type, user_alias, pump_token
Returns: { status: "ok"|"skip-already-assigned"|"api-error", action?: "self-assigned"|"already-assigned-self" }
```

If using MCP, skip all sections below.

## Prerequisites

The following variables must be set before calling this workflow:
- `ISSUE_KEY` — the issue's uniqueLookup value
- `ISSUE_TYPE` — `"build_break"` or `"test_failure"`
- `PR_ID` — the pull request ID
- `USER_ALIAS` — the current user's alias
- `PUMP_TOKEN` — PumpUI bearer token
- `PUMPUI_BASE` — PumpUI API base URL
- `REPO_ROOT` — repository root path
- `SKIP_ASSIGNMENT_CHECK` — set to `"true"` to skip entirely

## Retry Configuration

The following variables must already be set by the caller's config loading (e.g., `load_config.py --profile investigator`):
- `RETRY_MAX_ATTEMPTS` — max retry attempts
- `RETRY_TOTAL_TIMEOUT` — total timeout in seconds
- `RETRY_TIMEOUT_PER` — per-attempt timeout in seconds
- `RETRY_MAX_DELAY` — max backoff delay in seconds
- `PUMPUI_BASE` — PumpUI API base URL

If any are missing, use defaults:

```bash
RETRY_MAX_ATTEMPTS=${RETRY_MAX_ATTEMPTS:-10}
RETRY_TOTAL_TIMEOUT=${RETRY_TOTAL_TIMEOUT:-60}
RETRY_TIMEOUT_PER=${RETRY_TIMEOUT_PER:-10}
RETRY_MAX_DELAY=${RETRY_MAX_DELAY:-16}
PUMPUI_BASE=${PUMPUI_BASE:-https://pumpui.azurewebsites.net}
```

## Retry Helper Function

Define this once; both the assignment check and self-assign use it:

```bash
# retry_with_backoff <label> <curl_args...>
# Sets RESPONSE to the curl output. Returns 0 on success, 1 on timeout/failure.
retry_with_backoff() {
  local LABEL="$1"; shift
  local START_TIME=$(date +%s)
  local ATTEMPT=0 DELAY=1
  RESPONSE=""
  while [ $ATTEMPT -lt $RETRY_MAX_ATTEMPTS ]; do
    local ELAPSED=$(( $(date +%s) - START_TIME ))
    if [ $ELAPSED -ge $RETRY_TOTAL_TIMEOUT ]; then
      echo "${LABEL} timed out after ${ELAPSED}s"
      return 1
    fi
    local REMAINING=$(( RETRY_TOTAL_TIMEOUT - ELAPSED ))
    local CURL_TIMEOUT=$REMAINING
    if [ $CURL_TIMEOUT -gt $RETRY_TIMEOUT_PER ]; then CURL_TIMEOUT=$RETRY_TIMEOUT_PER; fi
    if [ $CURL_TIMEOUT -le 0 ]; then return 1; fi
    echo "${LABEL} attempt $((ATTEMPT + 1))/${RETRY_MAX_ATTEMPTS}..."
    RESPONSE=$(curl -s --max-time $CURL_TIMEOUT "$@")
    if [ $? -eq 0 ] && [ -n "$RESPONSE" ]; then
      return 0
    fi
    ATTEMPT=$((ATTEMPT + 1))
    local JITTER=$(( RANDOM % (DELAY / 2 + 1) ))
    sleep $((DELAY + JITTER))
    DELAY=$((DELAY * 2))
    if [ $DELAY -gt $RETRY_MAX_DELAY ]; then DELAY=$RETRY_MAX_DELAY; fi
  done
  return 1
}
```

## Check Current Assignment

If `SKIP_ASSIGNMENT_CHECK` is `true`: skip this entire workflow.

Call the retry helper:

```bash
retry_with_backoff "Assignment check" \
  "${PUMPUI_BASE}/api/editable/assignment?issueTypes=${ISSUE_TYPE}&pullRequestId=${PR_ID}" \
  -H "Authorization: Bearer ${PUMP_TOKEN}" \
  -H "Content-Type: application/json"
```

If all attempts fail (RESPONSE is empty or all curl calls exited non-zero):
Print: `Error: PumpUI assignment check timed out after ${RETRY_TOTAL_TIMEOUT}s. Check network or PumpUI status at ${PUMPUI_BASE}.`
Return immediately:
`{ "status": "api-error", "notes": "Failed to reach PumpUI assignment API after ${RETRY_MAX_ATTEMPTS} retries" }`

## Parse Assignment Response

Save response to `${REPO_ROOT}/.antlia/assignment_check.json` and parse with bash (avoids vpython3 cold start):

```bash
# Parse JSON array to find matching issue key
ISSUE_KEY_LOWER=$(echo "${ISSUE_KEY}" | tr '[:upper:]' '[:lower:]')

# Extract key-value pairs: look for our issue key and get its assignment value
# Response is a JSON array of {key, value, fullName} objects
ASSIGNMENT_STATUS="UNASSIGNED"
ASSIGNED_ALIAS=""
ASSIGNED_FULLNAME=""

# Use grep to find the line containing our issue key (case-insensitive)
MATCH_BLOCK=$(grep -i "\"key\"[[:space:]]*:[[:space:]]*\"${ISSUE_KEY_LOWER}\"" "${REPO_ROOT}/.antlia/assignment_check.json" -A 5 2>/dev/null || true)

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

Check `ASSIGNMENT_STATUS`:

- **`ASSIGNED_OTHER:<alias>:<fullName>`:** Return immediately: `{ "status": "skip-already-assigned", "assigned_to": "<alias>", "assigned_to_full_name": "<fullName>" }`

- **`ASSIGNED_SELF`:** Do NOT call the set API. Proceed to the next step.

- **`UNASSIGNED`:** Self-assign via POST using the retry helper:

```bash
retry_with_backoff "Self-assign" -X POST \
  "${PUMPUI_BASE}/api/editable/set?type=assignment&issueType=${ISSUE_TYPE}&pullRequestId=${PR_ID}&key=${ISSUE_KEY}&value=${USER_ALIAS}" \
  -H "Authorization: Bearer ${PUMP_TOKEN}" \
  -H "Content-Type: application/json"
```

If all attempts fail:
Return immediately: `{ "status": "api-error", "notes": "Failed to self-assign via PumpUI after ${RETRY_MAX_ATTEMPTS} retries" }`

Otherwise, proceed to the next step.
