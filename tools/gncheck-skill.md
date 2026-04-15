---
name: gncheck
description: >-
  Fix GN check errors. Use when asked to "fix gn check", "fix
  dependency errors", or "gn check fails".
---

# GN Check

Fixes GN dependency check errors.

## Prerequisites

- **Out dir**: `${out_dir}` must be resolved. Follow the Developer Prompt
  Variables resolution order in the embedder instructions.

## Run GN Check

```bash
gn check out/${out_dir}
```

## Fix Errors

For each error, locate the target's BUILD.gn and add the missing `deps`
entry. Re-run `gn check` until no errors.

## Security Boundaries

### CAN
- Run `gn check` to identify dependency errors
- Add missing `deps` entries to BUILD.gn files

### CANNOT
- Remove existing dependencies without confirmation
- Modify files outside the current repository

### MUST CONFIRM
- Changes to upstream Chromium BUILD.gn files (prefer overlay files)
