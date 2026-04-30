# GN Check Post-Fix Validation

**Skip this step** if none of the files changed are `BUILD.gn`, `BUILD_edge.gni`, or other `.gn`/`.gni` files.

If any GN files were changed:

```bash
GN_ERROR_HASHES=""
for i in $(seq 1 ${GN_MAX_ITERATIONS:-5}); do
  # First iteration or final verification: full check
  # Middle iterations: incremental check on affected targets only
  if [ $i -eq 1 ] || [ $i -eq ${GN_MAX_ITERATIONS:-5} ]; then
    GN_OUTPUT=$(gn check out/${OUT_DIR} 2>&1)
  else
    # Incremental: only re-check targets that had errors
    AFFECTED_TARGETS=$(echo "$LAST_GN_OUTPUT" | grep -oP 'ERROR at //\K[^:]+' | sort -u)
    GN_OUTPUT=""
    for target in $AFFECTED_TARGETS; do
      TARGET_OUT=$(gn check out/${OUT_DIR} //$target 2>&1)
      if [ $? -ne 0 ]; then
        GN_OUTPUT="${GN_OUTPUT}${TARGET_OUT}\n"
      fi
    done
  fi
  LAST_GN_OUTPUT="$GN_OUTPUT"

  if [ -z "$GN_OUTPUT" ] || echo "$GN_OUTPUT" | grep -q "^$"; then
    echo "GN check clean after $i iteration(s)"
    break
  fi

  # Oscillation detection: hash the error output and check for repeats
  GN_HASH=$(echo "$GN_OUTPUT" | sort | md5sum | cut -d' ' -f1)
  if echo "$GN_ERROR_HASHES" | grep -q "$GN_HASH"; then
    echo "GN check oscillating (same errors repeating). Stopping."
    # Return failed with error sample for debugging
    GN_SAMPLE=$(echo "$GN_OUTPUT" | head -10)
    echo "{\"status\": \"failed\", \"reason\": \"gn_check_oscillating\", \"error_sample\": $(echo "$GN_SAMPLE" | vpython3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')}"
    break
  fi
  GN_ERROR_HASHES="$GN_ERROR_HASHES $GN_HASH"

  # Fix the errors...
  # (agent applies fixes here)

  if [ $i -eq ${GN_MAX_ITERATIONS:-5} ]; then
    GN_SAMPLE=$(echo "$GN_OUTPUT" | head -10)
    echo "{\"status\": \"failed\", \"reason\": \"gn_check_failed\", \"error_sample\": $(echo "$GN_SAMPLE" | vpython3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')}"
  fi
done
```

Maximum iterations from config (`fixer.gnCheckMaxIterations`) — if not clean after max attempts or if oscillation detected, return with appropriate failure reason.
