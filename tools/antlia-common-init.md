# Common Initialization — Index

This file is preserved for backward compatibility. Content has been split into focused modules for selective loading:

| Module | Content | Load when |
|--------|---------|-----------|
| `common-init-core.md` | REPO_ROOT, PLUGIN_DIR, dirs, slug, shell notes, config | **Always** (all agents) |
| `common-init-utils.md` | Error truncation, JSON validation, issue JSON, investigation loading, file safety, retry | Agents that read/write `.antlia/` data |
| `common-init-branch.md` | Platform detection, branch check, sync, OUT_DIR | **Standalone only** (skip if CONDUCTOR_MODE=true) |
| `common-init-tokens.md` | Token acquisition, refresh, observability, reference codes, GN post-fix | Agents needing API access or GN validation |

## Per-Agent Loading Guide

| Agent | Modules needed |
|-------|---------------|
| **Sheriff** | core + utils + branch + tokens |
| **Puller** | core + tokens (or skip all if conductor fast-path) |
| **Investigator** | core + utils + branch (standalone) or core + utils (conductor) |
| **Builder** | core + utils + branch (standalone) or core + utils (conductor) |
| **Tester** | core + utils + branch (standalone) or core + utils (conductor) |
| **Reviewer** | core + utils |
| **GN** | core + branch |

**Conductor-spawned agents** receive REPO_ROOT, PLUGIN_TOOLS, PLATFORM, STAT_MTIME_FLAG, OUT_DIR, and CONFIG_VARS via template injection — skip `common-init-branch.md` entirely.
