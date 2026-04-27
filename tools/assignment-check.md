# Assignment Check & Self-Assign — Shared Reference

This reference defines the PumpUI assignment check workflow used by the Investigator (and potentially other agents that need to claim issues).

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

Load retry settings from config (single vpython3 call):

```bash
eval $(vpython3 -c "
import json
c = json.load(open('${PLUGIN_TOOLS}/antlia-config.json'))
r = c['retry']['assignmentCheck']
print(f\"RETRY_MAX_ATTEMPTS={r['maxAttempts']}\")
print(f\"RETRY_TOTAL_TIMEOUT={r['totalTimeoutSeconds']}\")
print(f\"RETRY_TIMEOUT_PER={r['timeoutPerAttemptSeconds']}\")
print(f\"RETRY_MAX_DELAY={r['maxDelaySeconds']}\")
print(f\"PUMPUI_BASE={c['api']['endpoints']['pumpui']['baseUrl']}\")
")
```

This also loads `PUMPUI_BASE` to avoid a separate config read.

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

Save response to `${REPO_ROOT}/.antlia/assignment_check.json` and parse with vpython3:

```bash
vpython3 << PYEOF
import json, sys
with open('${REPO_ROOT}/.antlia/assignment_check.json') as f:
    data = json.load(f)
issue_key = '${ISSUE_KEY}'.lower()
for item in data:
    if item.get('key', '').lower() == issue_key:
        value = item.get('value', '')
        if value and value != '${USER_ALIAS}':
            full_name = item.get('fullName', '')
            print(f'ASSIGNED_OTHER:{value}:{full_name}')
            sys.exit(0)
        elif value == '${USER_ALIAS}':
            print('ASSIGNED_SELF')
            sys.exit(0)
print('UNASSIGNED')
PYEOF
```

## Handle Result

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
