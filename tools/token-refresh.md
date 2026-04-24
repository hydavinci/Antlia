# Token Refresh — Sheriff-Only Reference

For long-running sessions, tokens may expire mid-operation. Use this helper to refresh tokens proactively.

```bash
refresh_token_if_needed() {
  local resource="$1"
  local threshold="${2:-${TOKEN_REFRESH_THRESHOLD:-45}}"  # from config via load_config.py, fallback 45 min
  local max_retries=3
  local retry=0

  set +x
  while [ $retry -lt $max_retries ]; do
    # Single az call to get both token and expiry (saves 2-4s vs separate calls)
    local token_json=$(az account get-access-token --resource "$resource" -o json 2>/dev/null)
    if [ -z "$token_json" ]; then
      retry=$((retry + 1))
      if [ $retry -lt $max_retries ]; then
        sleep $((2 ** retry))
      fi
      continue
    fi

    local current_token=$(echo "$token_json" | vpython3 -c "import json,sys; print(json.load(sys.stdin)['accessToken'])" 2>/dev/null)
    local expiry=$(echo "$token_json" | vpython3 -c "import json,sys; print(json.load(sys.stdin)['expiresOn'])" 2>/dev/null)

    if [ -z "$current_token" ]; then
      retry=$((retry + 1))
      if [ $retry -lt $max_retries ]; then
        sleep $((2 ** retry))
      fi
      continue
    fi

    # Check if token is near expiry
    local now=$(date +%s)
    local exp_epoch
    if echo "$expiry" | grep -qE '^[0-9]+$'; then
      exp_epoch=$expiry
    else
      # Try GNU date, then BSD date, then Python fallback for reliable cross-platform parsing
      exp_epoch=$(date -d "$expiry" +%s 2>/dev/null \
        || date -j -f "%Y-%m-%d %H:%M:%S" "$expiry" +%s 2>/dev/null \
        || vpython3 -c "from datetime import datetime; print(int(datetime.fromisoformat('$expiry'.replace('Z','+00:00')).timestamp()))" 2>/dev/null \
        || echo 0)
      if [ "$exp_epoch" = "0" ]; then
        echo "Warning: Could not parse token expiry '$expiry', forcing refresh" >&2
      fi
    fi
    local remaining=$(( (exp_epoch - now) / 60 ))
    if [ "$remaining" -ge "$threshold" ]; then
      echo "$current_token"
      set -x
      return 0
    fi
    # Token near expiry — force refresh
    current_token=$(az account get-access-token --resource "$resource" --query accessToken -o tsv --force 2>/dev/null)
    if [ -n "$current_token" ]; then
      echo "$current_token"
      set -x
      return 0
    fi
    # Retry with exponential backoff on transient failure
    retry=$((retry + 1))
    if [ $retry -lt $max_retries ]; then
      sleep $((2 ** retry))
    fi
  done

  echo "TOKEN_REFRESH_FAILED"
  set -x
  return 1
}
```

Sheriff should call this before each dispatch cycle that requires API access. On failure, retry once; if still failing, stop and tell user to `az login`.
