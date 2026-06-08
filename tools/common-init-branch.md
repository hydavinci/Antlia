# Common Init — Branch Check, Sync & OUT_DIR

**Skip entirely** if `${CONDUCTOR_MODE}` is `"true"`. Only for standalone invocations.

## Platform Detection

Canonical platform detection for all agents. Python-side equivalent is in
`scripts/platform_utils.py` — keep both in sync.

```bash
detect_platform() {
  local UNAME=$(uname -s)
  case "$UNAME" in
    MINGW*|MSYS*|CYGWIN*) PLATFORM="windows" ;;
    Darwin) PLATFORM="mac" ;;
    *) PLATFORM="linux" ;;
  esac
}

detect_stat_mtime_flag() {
  if stat --version 2>/dev/null | grep -q GNU; then
    STAT_MTIME_FLAG="-c %Y"
  else
    STAT_MTIME_FLAG="-f %m"
  fi
}
```

## Branch Check

```bash
git branch --show-current 2>/dev/null
```

If not on `${BRANCH}`, run: `git checkout ${BRANCH}`

## Pull and Rebase

```bash
timeout 300 git pull --rebase origin ${BRANCH}
```

Exit 124 → `{"status": "failed", "reason": "git_pull_timeout"}`.
Rebase conflicts → `git rebase --abort` and `{"status": "failed", "reason": "rebase_conflict"}`.

## Dependency Sync

```bash
if [ "${CONDUCTOR_MODE}" = "true" ]; then
  echo "Conductor mode — skipping gclient sync"
else
  git fetch origin ${BRANCH} --quiet 2>/dev/null
  LOCAL_HEAD=$(git rev-parse HEAD)
  REMOTE_HEAD=$(git rev-parse origin/${BRANCH} 2>/dev/null || echo "unknown")
  if [ "$LOCAL_HEAD" = "$REMOTE_HEAD" ]; then
    echo "No upstream changes, skipping gclient sync"
  else
    timeout 600 gclient sync -D
  fi
fi
```

Timeout 124 → `{"status": "failed", "reason": "gclient_sync_timeout"}`. Failure → retry once.

## OUT_DIR Resolution

```bash
OUT_DIR="${CONFIG_OUT_DIR:-}"
if [ -z "$OUT_DIR" ] && [ -f "${REPO_ROOT}/.github/.edge-agent-state" ]; then
  OUT_DIR=$(vpython3 -c "import json,sys; print(json.load(sys.stdin).get('out_dir',''))" < "${REPO_ROOT}/.github/.edge-agent-state" 2>/dev/null)
fi
OUT_DIR=${OUT_DIR:-Release}
```

If still empty, run `autogn --list`, pick a config, and run `autogn <config>`.

```bash
if [ -z "$OUT_DIR" ]; then
  echo "Error: OUT_DIR could not be resolved."
  exit 1
fi
```
