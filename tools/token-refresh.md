# Token Refresh — Sheriff-Only Reference

For long-running sessions, tokens may expire mid-operation. Use this helper to refresh tokens proactively.

```bash
refresh_token_if_needed() {
  local resource="$1"
  local threshold="${2:-${TOKEN_REFRESH_THRESHOLD:-45}}"  # from config via load_config.py, fallback 45 min
  local max_retries=3
  local retry=0

  # Fast path: check file-based token cache (avoids az CLI call entirely, saves 200-400ms)
  # TTL from config: authentication.tokenFileCacheTtlSeconds (default 600)
  # STAT_MTIME_FLAG is pre-detected by sheriff-init (detect_stat_mtime_flag) and exported in CONFIG_VARS
  local resource_hash=$(echo -n "$resource" | md5sum | cut -c1-8)
  local cache_file="${REPO_ROOT}/.antlia/.token_cache_${resource_hash}"
  local token_file_cache_ttl="${TOKEN_FILE_CACHE_TTL:-600}"  # from config via load_config.py
  if [ -f "$cache_file" ]; then
    local cache_age=$(( $(date +%s) - $(stat ${STAT_MTIME_FLAG} "$cache_file" 2>/dev/null || echo 0) ))
    if [ $cache_age -lt $token_file_cache_ttl ]; then
      cat "$cache_file"
      return 0
    fi
  fi

  set +x
  while [ $retry -lt $max_retries ]; do
    # Single az call to get both token and expiry (saves ~200-400ms vs two separate calls)
    local token_json=$(az account get-access-token --resource "$resource" -o json 2>/dev/null)

    if [ -z "$token_json" ]; then
      retry=$((retry + 1))
      if [ $retry -lt $max_retries ]; then
        sleep $((2 ** retry))
      fi
      continue
    fi

    # Parse with bash grep/sed (no vpython3 needed)
    local current_token=$(echo "$token_json" | grep -o '"accessToken"[[:space:]]*:[[:space:]]*"[^"]*"' | sed 's/.*"accessToken"[[:space:]]*:[[:space:]]*"//;s/"$//')
    local expiry=$(echo "$token_json" | grep -o '"expiresOn"[[:space:]]*:[[:space:]]*"[^"]*"' | sed 's/.*"expiresOn"[[:space:]]*:[[:space:]]*"//;s/"$//')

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
      # Try GNU date, then BSD date for cross-platform parsing
      exp_epoch=$(date -d "$expiry" +%s 2>/dev/null \
        || date -j -f "%Y-%m-%d %H:%M:%S" "$expiry" +%s 2>/dev/null \
        || echo 0)
      if [ "$exp_epoch" = "0" ]; then
        echo "Warning: Could not parse token expiry '$expiry', forcing refresh" >&2
      fi
    fi
    local remaining=$(( (exp_epoch - now) / 60 ))
    if [ "$remaining" -ge "$threshold" ]; then
      echo -n "$current_token" > "$cache_file" 2>/dev/null
      echo "$current_token"
      set -x
      return 0
    fi
    # Token near expiry — force refresh with single az call (get both new token + expiry)
    token_json=$(az account get-access-token --resource "$resource" -o json --force 2>/dev/null)
    current_token=$(echo "$token_json" | grep -o '"accessToken"[[:space:]]*:[[:space:]]*"[^"]*"' | sed 's/.*"accessToken"[[:space:]]*:[[:space:]]*"//;s/"$//')
    if [ -n "$current_token" ]; then
      echo -n "$current_token" > "$cache_file" 2>/dev/null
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
