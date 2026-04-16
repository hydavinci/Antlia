# Antlia

Orchestrate the Edge pump process with a multi-agent architecture — polls PumpUI for build breaks and test failures, dispatches specialized sub-agents to fix them, and stages approved fixes as local commits.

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
| PumpUI & Azure DevOps access | API access for failure polling |

## Installation

### Option A: Load from local directory (development)

Use `--plugin-dir` to load the plugin directly from a local directory for the current session:

```bash
claude --plugin-dir /path/to/Antlia
```

This is the recommended approach during development. The plugin is loaded for the current session only and does not persist across sessions.

### Option B: Install from a marketplace

#### Step 1 — Add the marketplace

From the CLI:

```bash
# Add from a GitHub repo
claude plugin marketplace add https://github.com/yhe_microsoft/Antlia

# Or add from a local directory
claude plugin marketplace add /path/to/Antlia
```

By default the marketplace is added to the `user` scope. Use `--scope project` or `--scope local` to restrict to the current project:

```bash
claude plugin marketplace add https://github.com/yhe_microsoft/Antlia --scope project
```

#### Step 2 — Install the plugin

```bash
# Install from the default (or only) marketplace
claude plugin install antlia

# Install from a specific marketplace (if you have multiple)
claude plugin install antlia@antlia-marketplace
```

By default the plugin is installed to the `user` scope. Use `--scope` to change:

```bash
claude plugin install antlia --scope project
```

#### Step 3 — Verify

```bash
claude plugin list
```

You should see `antlia` listed as an installed plugin. Start a Claude Code session and run `/skills` to confirm all skills are available:

`antlia-sheriff`, `antlia-puller`, `antlia-investigator`, `antlia-builder`, `antlia-tester`, `antlia-reviewer`, `antlia-gn`

### Plugin Management

```bash
# List installed plugins
claude plugin list

# Update the plugin to the latest version (restart required)
claude plugin update antlia@antlia-marketplace

# Disable a plugin without uninstalling
claude plugin disable antlia

# Re-enable a disabled plugin
claude plugin enable antlia

# Uninstall the plugin
claude plugin uninstall antlia

# List configured marketplaces
claude plugin marketplace list

# Update marketplace catalog(s) from source
claude plugin marketplace update

# Remove a marketplace
claude plugin marketplace remove antlia-marketplace

# Validate a plugin manifest
claude plugin validate /path/to/Antlia
```

## Skills Reference

### `/antlia-sheriff` — Main Orchestrator (Conductor)

```
/antlia-sheriff <pr_id> [--auto-continue] [--parallel <N>] [--skip-assignment-check] [--dry-run]
```

| Flag | Description |
|---|---|
| `--auto-continue` | Skip issue selection prompts, fix all issues automatically |
| `--parallel <N>` | Run up to N investigator agents in parallel (default: 1, max: 10) |
| `--skip-assignment-check` | Skip PumpUI self-assignment API calls |
| `--dry-run` | Preview mode — investigate and poll normally but do not spawn fixers or commit |

The main entry point. Polls PumpUI for failures and dispatches sub-agents in a continuous loop until all issues are resolved.

### `/antlia-puller` — Failure Data Fetcher

```
/antlia-puller <pr_id> [--pump-token <token>] [--ado-token <token>]
```

Fetches current build breaks and test failures from PumpUI, classifies by pipeline group and platform, writes results to `.antlia/pull_result.json`.

### `/antlia-investigator` — Root Cause Analyzer

```
/antlia-investigator <issue_key> [--pr-id <id>] [--branch <branch>] [--issue-type <build_break|test_failure>] [--skip-assignment-check]
```

Reproduces one issue and investigates its root cause. Read-only — never edits code. Writes findings to `.antlia/investigation/<issue_slug>.json`.

### `/antlia-builder` — Build Break Fixer

```
/antlia-builder <issue_key> [--pr-id <id>] [--branch <branch>] [--attempt <N>]
```

Fixes one specific build break. Reads investigation findings, applies a minimal fix, writes notes to `.antlia/notes/<issue_slug>.json`. Never commits or pushes.

### `/antlia-tester` — Test Failure Fixer

```
/antlia-tester <issue_key> [--pr-id <id>] [--branch <branch>] [--attempt <N>]
```

Fixes one specific test failure. Same workflow as antlia-builder but specialized for test failures.

### `/antlia-reviewer` — Fix Reviewer

```
/antlia-reviewer <issue_key> [--issue-type <build_break|test_failure>]
```

Reviews a fix made by antlia-builder or antlia-tester. Read-only. Returns approved/rejected verdict with confidence level.

### `/antlia-gn` — GN Dependency Fixer

```
/antlia-gn [--branch <branch>] [--out-dir <dir>]
```

Runs `gn check` and fixes any GN dependency errors found. Works on `.gn`/`.gni` files only — does not touch feature code.

## Orchestrator Workflow

```
Authentication → Branch Resolution → Poll Failures → [Confirm] → GN Check → Poll Loop → Done
                                                                               ↓
                                                          Investigator → Builder/Tester → Reviewer → Commit
```

1. **Authentication** — Fetches AAD tokens for Azure DevOps and PumpUI
2. **Branch resolution** — Resolves the pump branch from the PR ID
3. **Failure polling** — Fetches current failures via antlia-puller
4. **Confirmation** — Shows summary; select "Start" to proceed
5. **GN check pass** — One-time GN dependency cleanup via antlia-gn
6. **Poll loop** — Dispatches sub-agents in a continuous cycle:
   - Up to N **Investigators** run concurrently (read-only)
   - **Builder** (build breaks) or **Tester** (test failures) → one at a time
   - **Reviewer** → review fix (exempt from pool cap)
   - If approved → commit locally
7. **Completion** — Prints summary when all issues are resolved

### Issue Priority

| Priority | Pipeline Group |
|---|---|
| 1 (highest) | Incremental PumpCI |
| 2 | Blocking |
| 3 | Official Candidate Try |
| 4 (lowest) | Unknown |

> Off-platform issues are auto-skipped. SourceScan/Presubmit issues are deferred until all others are resolved.

### Interactive Controls

All decisions are presented as selectable options (no typing required):

| Prompt | Options |
|---|---|
| Start session | Start / Cancel |
| Select issues to fix | Multi-select from target + error list |
| Blocked issue | Skip / Retry with guidance / Fix manually |

### Safety Guarantees

- **No remote pushes** — all commits are staged locally for your review
- **Resumable** — state persisted in `.antlia/state.json`
- **Logged** — session activity in `.antlia/session.log`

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

**Dual-mode operation:** Each sub-agent can be invoked standalone (via `/antlia-*` skill) or orchestrated by the Conductor (via Agent tool dispatch with `agents/*.md` templates).

## Directory Structure

```
Antlia/
├── .claude-plugin/
│   ├── plugin.json                # Plugin manifest (name, description)
│   └── marketplace.json           # Local marketplace config
├── agents/                        # Agent templates (for Conductor dispatch via Agent tool)
│   ├── antlia-puller.md             # Puller template
│   ├── antlia-investigator.md       # Investigator template
│   ├── antlia-builder.md            # Builder template
│   ├── antlia-tester.md             # Tester template
│   ├── antlia-reviewer.md           # Reviewer template
│   └── antlia-gn.md                 # GN template
├── tools/                         # Shared knowledge base
│   ├── antlia-common-init.md        # Common initialization patterns
│   ├── antlia-config.json           # Centralized configuration
│   ├── antlia-issue-investigation-skill.md
│   ├── build-gn-edge-wiki.md
│   ├── edge-downstream-style-skill.md
│   ├── gncheck-skill.md
│   ├── pipeline-definition-map.json
│   └── progress-display-skill.md
├── schemas/                       # JSON schemas for runtime state
│   ├── state.schema.json
│   ├── pull_result.schema.json
│   ├── investigation.schema.json
│   ├── notes.schema.json
│   └── review.schema.json
├── skills/                        # Independent Skills (auto-discovered)
│   ├── antlia-sheriff/SKILL.md      # Main Conductor
│   ├── antlia-puller/SKILL.md       # Failure data fetcher
│   ├── antlia-investigator/SKILL.md # Root cause analyzer
│   ├── antlia-builder/SKILL.md      # Build break fixer
│   ├── antlia-tester/SKILL.md       # Test failure fixer
│   ├── antlia-reviewer/SKILL.md     # Fix reviewer
│   └── antlia-gn/SKILL.md           # GN dependency fixer
```

## Communication Protocol

All sub-agents communicate via files in the `.antlia/` directory:

| File | Writer | Reader | Purpose |
|---|---|---|---|
| `.antlia/state.json` | Conductor | All (read context) | Session state, slots, queue |
| `.antlia/pull_result.json` | Puller | Conductor, Investigator | Current failure list |
| `.antlia/investigation/<slug>.json` | Investigator | Builder, Tester | Root cause findings |
| `.antlia/notes/<slug>.json` | Builder, Tester | Reviewer, Conductor | Fix details & feedback |
| `.antlia/session.log` | Conductor | Human | Timestamped event log |

## License

Internal Microsoft Edge Engineering Team tool.
