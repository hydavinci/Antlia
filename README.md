# Antlia

Orchestrate the Edge pump process with a multi-agent architecture — pulls failure data from PumpUI, dispatches specialized sub-agents to fix build breaks and test failures, and stages approved fixes as local commits.

## Quick Start

```bash
# Install from GitHub
claude plugin marketplace add https://github.com/yhe_microsoft/Antlia
claude plugin install antlia

# Run the main orchestrator (from Edge Chromium src/ directory)
/antlia-sheriff <pr_id>

# Or run in auto mode with parallel investigators
/antlia-sheriff <pr_id> --auto-continue --parallel 5
```

## Prerequisites

| Requirement | Purpose |
|---|---|
| **Claude Code CLI** | Plugin host |
| **Azure CLI** (`az`) | AAD token acquisition (`az login` required) |
| **depot_tools** in PATH | Provides `vpython3`, `autoninja`, `gn`, `gclient` |
| Edge Chromium repo | Checked out and on a pump branch |
| PumpUI & Azure DevOps access | API access for failure data |

## Installation

### Option A: Load from local directory (development)

```bash
claude --plugin-dir /path/to/Antlia
```

Loads for current session only. Recommended during development.

### Option B: Install from marketplace

```bash
# Add marketplace
claude plugin marketplace add https://github.com/yhe_microsoft/Antlia

# Install plugin
claude plugin install antlia

# Verify
claude plugin list
```

Use `--scope project` to restrict to current project.

### Plugin Management

```bash
claude plugin update antlia@antlia-marketplace   # Update
claude plugin disable antlia                      # Disable
claude plugin enable antlia                       # Re-enable
claude plugin uninstall antlia                    # Uninstall
claude plugin marketplace remove antlia-marketplace  # Remove marketplace
```

## Skills

| Skill | Usage | Description |
|-------|-------|-------------|
| `/antlia-sheriff` | `<pr_id> [--auto-continue] [--parallel N] [--skip-assignment-check] [--dry-run]` | Main orchestrator |
| `/antlia-puller` | `<pr_id> [--pump-token] [--ado-token]` | Fetch failures from PumpUI |
| `/antlia-investigator` | `<issue_key> [--pr-id] [--branch] [--issue-type]` | Reproduce & find root cause |
| `/antlia-builder` | `<issue_key> [--pr-id] [--branch] [--attempt N]` | Fix build breaks (per obj target) |
| `/antlia-tester` | `<issue_key> [--pr-id] [--branch] [--attempt N]` | Fix test failures |
| `/antlia-reviewer` | `<issue_key> [--issue-type]` | Review fixes (read-only) |
| `/antlia-gn` | `[--branch] [--out-dir]` | Fix GN dependency errors |

### Sheriff Flags

| Flag | Default | Effect |
|------|---------|--------|
| `--auto-continue` | false | Skip issue selection, fix all automatically |
| `--parallel <N>` | 1 (max 10) | Parallel investigator slots |
| `--skip-assignment-check` | false | Skip PumpUI self-assignment |
| `--dry-run` | false | Preview only — no fixers, no commits |

## Workflow

```
Init → Pull Failures → Select .obj targets → Fix → Review → Commit → Next target
                                                                         ↓
                                              All build breaks done → Pull test failures → Fix → ...
```

1. **Init** — Fetch tokens + resolve branch + pull failures (parallel)
2. **Confirm** — Show summary, select Start/Cancel
3. **Build break phase:**
   - Group by `.obj` target, show top 4 for user selection
   - For each selected obj: batch all errors → Builder → verify build → Reviewer → commit
   - Same-pattern errors fixed in bulk (fix first → extract pattern → apply to all)
   - Repeat until all build breaks resolved
4. **Test failure phase:**
   - Re-pull from PumpUI for latest test failures
   - Group by test binary, show top 4 for selection
   - Fix → verify → review → commit
5. **Completion** — Final GN check, print summary

### Interactive Controls

All decisions are selectable options:

| Prompt | Options |
|---|---|
| Start session | Start / Cancel |
| Select targets to fix | Top 4 `.obj` targets by error count (multi-select) |
| Blocked issue | Skip / Retry with guidance / Fix manually |

### Safety

- **No remote pushes** — commits staged locally with `Pump Sheriff:` prefix
- **Resumable** — state in `.antlia/state.json`
- **File whitelist** — only `.cc`, `.h`, `.gn`, `.gni`, etc.
- **Logged** — `.antlia/session.log`

## Architecture

```
┌──────────────────────────────────────────────────────────┐
│   antlia-sheriff (Conductor)                             │
│   Dispatch Cycle: N parallel slots                       │
│   Fixer: sequential | Reviewer: exempt from pool cap     │
└────────┬─────────────────────────────────────────────────┘
         │
    ┌────┼──────────┬──────────────┬────────────┬──────────┐
    ▼    ▼          ▼              ▼            ▼          ▼
 Puller  Investigator  Builder    Tester     Reviewer   GN
 (fetch  (reproduce &  (fix       (fix test  (review    (fix GN
 data)   root cause)   build      failures)  fixes,     deps)
         [parallel]    breaks)               read-only)
                       [sequential]          [exempt]
```

Each sub-agent works standalone (`/antlia-*`) or orchestrated by Sheriff.

## Directory Structure

```
Antlia/
├── .claude-plugin/          # Plugin manifest + marketplace config
├── agents/                  # Agent templates (Conductor dispatch)
├── tools/                   # Shared knowledge base + config
│   ├── antlia-common-init.md
│   ├── antlia-config.json
│   ├── progress-display-skill.md
│   └── ...
├── schemas/                 # JSON schemas for runtime state
└── skills/                  # Independent skills (auto-discovered)
    ├── antlia-sheriff/
    ├── antlia-puller/
    ├── antlia-investigator/
    ├── antlia-builder/
    ├── antlia-tester/
    ├── antlia-reviewer/
    └── antlia-gn/
```

## Communication

Agents communicate via `.antlia/` files:

| File | Writer → Reader | Purpose |
|------|-----------------|---------|
| `state.json` | Conductor → All | Session state |
| `pull_result.json` | Puller → Conductor | Failure list |
| `investigation/<slug>.json` | Investigator → Builder/Tester | Root cause |
| `notes/<slug>.json` | Builder/Tester → Reviewer | Fix details |
| `session.log` | Conductor → Human | Event log |

## License

Internal Microsoft Edge Engineering Team tool.
