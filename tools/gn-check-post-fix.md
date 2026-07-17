# GN Check — Fix & Post-Fix Validation

## Quick Reference

Fixes GN dependency check errors. Use when asked to "fix gn check", "fix dependency errors", or "gn check fails".

### Prerequisites

- **Out dir**: `${OUT_DIR}` must be resolved.

### Basic Workflow

1. Run `gn check out/${OUT_DIR}`
2. For each error, locate the target's BUILD.gn and add the missing `deps` entry
3. Re-run `gn check` until no errors

### Security Boundaries

- **CAN**: Run `gn check` to identify dependency errors; add missing `deps` entries to BUILD.gn files
- **CANNOT**: Remove existing dependencies without confirmation; modify files outside the current repository
- **MUST CONFIRM**: Changes to upstream Chromium BUILD.gn files (prefer overlay files)

---

## Post-Fix Validation Loop

**Skip this step** if none of the files changed are `BUILD.gn`, `BUILD_downstream.gni`, or other `.gn`/`.gni` files.

If any GN files were changed:

```bash
GN_ERROR_HASHES=""
# Collect affected targets from the files we changed (used for incremental checks)
CHANGED_GN_TARGETS=$(git diff --name-only HEAD | grep -E '\.gni?$' | sed 's|/[^/]*$||' | sort -u)
for i in $(seq 1 ${GN_MAX_ITERATIONS:-5}); do
  # Incremental check: only check affected targets when known
  # Fall back to full check only on first iteration when no prior error output exists
  if [ -n "$CHANGED_GN_TARGETS" ] || [ -n "${LAST_GN_OUTPUT:-}" ]; then
    # Determine targets to check: from changed files (first iter) or prior errors (subsequent)
    if [ -n "${LAST_GN_OUTPUT:-}" ]; then
      CHECK_TARGETS=$(echo "$LAST_GN_OUTPUT" | sed -n 's/^ERROR at \/\/\([^:]*\).*/\1/p' | sort -u)
    else
      CHECK_TARGETS="$CHANGED_GN_TARGETS"
    fi
    GN_OUTPUT=""
    for target in $CHECK_TARGETS; do
      TARGET_OUT=$(gn check out/${OUT_DIR} //$target 2>&1)
      if [ $? -ne 0 ]; then
        GN_OUTPUT="${GN_OUTPUT}${TARGET_OUT}\n"
      fi
    done
  else
    # No changed files info and no prior errors — full check as fallback
    GN_OUTPUT=$(gn check out/${OUT_DIR} 2>&1)
  fi
  LAST_GN_OUTPUT="$GN_OUTPUT"

  if [ -z "$GN_OUTPUT" ] || echo "$GN_OUTPUT" | grep -q "^$"; then
    echo "GN check clean after $i iteration(s)"
    break
  fi

  # Oscillation detection: hash the error output and check for repeats
  GN_HASH=$(echo "$GN_OUTPUT" | sort | { md5sum 2>/dev/null || md5; } | cut -d' ' -f1)
  if echo "$GN_ERROR_HASHES" | grep -q "$GN_HASH"; then
    echo "GN check oscillating (same errors repeating). Stopping."
    # Return failed with error sample for debugging (bash escaping, no vpython3)
    GN_SAMPLE=$(echo "$GN_OUTPUT" | head -10)
    GN_SAMPLE_ESC=$(printf '%s' "$GN_SAMPLE" | sed 's/\\/\\\\/g; s/"/\\"/g; s/$/\\n/' | tr -d '\n' | sed 's/\\n$//')
    echo "{\"status\": \"failed\", \"reason\": \"gn_check_oscillating\", \"error_sample\": \"$GN_SAMPLE_ESC\"}"
    break
  fi
  GN_ERROR_HASHES="$GN_ERROR_HASHES $GN_HASH"

  # Fix the errors...
  # (agent applies fixes here)

  if [ $i -eq ${GN_MAX_ITERATIONS:-5} ]; then
    GN_SAMPLE=$(echo "$GN_OUTPUT" | head -10)
    GN_SAMPLE_ESC=$(printf '%s' "$GN_SAMPLE" | sed 's/\\/\\\\/g; s/"/\\"/g; s/$/\\n/' | tr -d '\n' | sed 's/\\n$//')
    echo "{\"status\": \"failed\", \"reason\": \"gn_check_failed\", \"error_sample\": \"$GN_SAMPLE_ESC\"}"
  fi
done
```

Maximum iterations from config (`fixer.gnCheckMaxIterations`) — if not clean after max attempts or if oscillation detected, return with appropriate failure reason.
