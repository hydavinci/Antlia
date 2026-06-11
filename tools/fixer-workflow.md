# Fixer Workflow — Build & Validation Steps for Builder and Tester

This file covers the workflow steps between context resolution and final return: GN validation, build optimization, style loading, and path safety.

## GN Check Post-Fix (Step 4)

> **Follow `${PLUGIN_TOOLS}/gn-check-post-fix.md`** for the complete GN check post-fix validation workflow (oscillation detection, incremental checks, max iterations). Skip if no `.gn`/`.gni` files were changed.

## Build-Once Optimization

When investigation findings confirm the issue is reproduced (`INVESTIGATION_BLOCK` contains `reproduced: true`), check if the binary is already current before rebuilding:

    ninja -n -C out/${OUT_DIR} ${BUILD_TARGET} 2>&1 | tail -1

If output contains "no work to do", the binary is up-to-date — skip build. Otherwise rebuild before applying fix or running tests.

## Lazy Style Loading (Step 3 preamble)

Load `EDGE_DOWNSTREAM_STYLE` only when proceeding to fix (not on `not_repro` early exit):

    EDGE_DOWNSTREAM_STYLE = contents of ${PLUGIN_TOOLS}/edge-downstream-style-skill.md

Follow the coding standards in EDGE_DOWNSTREAM_STYLE.

## Path Safety Validation

Use the pure bash `validate_path_safety` function for all fixer path validation (avoids vpython3 cold start, saves 400-600ms per fixer). Reserve `validate_paths.py` for `commit_staging.py` only (final gate).

```bash
validate_all_paths() {
  local -a files=("$@")
  for file in "${files[@]}"; do
    local result=$(validate_path_safety "$file")
    if [ "$result" != "ok" ]; then
      echo "Path validation failed for $file: $result"
      return 1
    fi
  done
  return 0
}
```

Call after determining `FILES_CHANGED`:

```bash
validate_all_paths "${FILES_CHANGED[@]}"
if [ $? -ne 0 ]; then
  # Return failed with appropriate reason
fi
```

For single-file validation (e.g., during incremental edits), use the pure bash fallback (no vpython3 needed).
**Note:** Extension whitelist and blocked patterns below are duplicated from `antlia-config.json`
(`fixer.allowedFileExtensions` and `fixer.blockedFilePatterns`). If config values change,
update this function to match — or prefer `validate_paths_batch` (Python) which reads from config directly.

```bash
validate_path_safety() {
  local file="$1"
  local repo_root="${REPO_ROOT}"

  # Reject empty file paths
  if [ -z "$file" ]; then
    echo "PATH_VIOLATION: empty file path"
    return 1
  fi

  # Resolve to absolute path and check repo boundary (cross-platform: realpath -m is GNU-only)
  REAL=$(realpath -m "$file" 2>/dev/null || readlink -f "$file" 2>/dev/null || echo "$(cd "$(dirname "$file")" 2>/dev/null && pwd)/$(basename "$file")")
  if [[ "$REAL" != "${repo_root}/"* ]]; then
    echo "PATH_VIOLATION: $file is outside REPO_ROOT"
    return 1
  fi

  # Reject symlinks
  if [ -L "$file" ]; then
    echo "PATH_VIOLATION: $file is a symlink"
    return 1
  fi

  # Extension whitelist — MUST match antlia-config.json fixer.allowedFileExtensions
  local ext="${file##*.}"
  if [ -n "$ext" ] && [ "$ext" != "$file" ]; then
    ext=".$ext"
    case "$ext" in
      .cc|.cpp|.h|.mm|.m|.gn|.gni|.grd|.grdp|.py|.pyl|.mojom|.idl|.proto|.typemap|.patch|.ts|.js)
        ;; # allowed
      *)
        echo "BLOCKED_EXT: $ext"
        return 1
        ;;
    esac
  fi

  # Blocked patterns — MUST match antlia-config.json fixer.blockedFilePatterns
  case "$file" in
    *.env*|*credentials*|*secrets*|*.key|*.pem|*.pfx|*token*)
      echo "BLOCKED_PATTERN: matched in $file"
      return 1
      ;;
  esac

  echo "ok"
}
```

**Prefer `validate_paths_batch`** for commit-time validation (all files at once). Use `validate_path_safety` only for real-time single-file checks during editing.
