# Antlia — Claude Code Plugin for Downstream Chromium Pump Automation

Antlia automates the downstream Chromium pump process (merging upstream Chromium changes into a downstream repository) using a multi-agent architecture.

## Architecture

### Multi-Agent System

- **antlia-sheriff**: Main conductor/orchestrator that coordinates all agents
- **antlia-puller**: Fetches failure data from PumpUI API
- **antlia-investigator**: Reproduces issues and finds root cause (read-only)
- **antlia-builder**: Fixes build breaks
- **antlia-tester**: Fixes test failures
- **antlia-reviewer**: Reviews fixes (read-only)
- **antlia-gn**: Fixes GN dependency errors

### Data Flow

```
PumpUI API
    │
    ▼
┌─────────┐    pull_result.json    ┌──────────┐
│  Puller  │ ───────────────────▶  │  Sheriff  │ ◀── state.json (owns)
└─────────┘                        └────┬─────┘
                                        │ spawns
                    ┌───────────────────┼───────────────────┐
                    ▼                   ▼                   ▼
            ┌──────────────┐   ┌──────────────┐   ┌─────────┐
            │ Investigator │   │ Builder/     │   │   GN    │
            │  (read-only) │   │ Tester       │   │         │
            └──────┬───────┘   └──────┬───────┘   └─────────┘
                   │                  │
    investigation/*.json       notes/*.json
                   │                  │
                   ▼                  ▼
            ┌──────────────────────────────┐
            │  Reviewer (read-only)        │
            │  reads: diff, notes, invest. │
            └──────────────┬───────────────┘
                           │ approved
                           ▼
                    Sheriff commits locally
                    (never pushes)
```

### Runtime Files (`.antlia/`)

| File | Owner | Consumers | Persistence |
|------|-------|-----------|-------------|
| `state.json` | Sheriff (exclusive, file-locked) | All agents (read) | Session-only |
| `pull_result.json` | Puller | Sheriff | Session-only |
| `investigation/*.json` | Investigator | Builder, Tester, Reviewer | Session-only |
| `notes/*.json` | Builder, Tester | Sheriff, Reviewer | Session-only |
| `cache/semantic_search/*.json` | Investigator | Investigator (cache hit) | Persists across sessions (TTL-based eviction) |
| `cache/fix_knowledge.json` | Sheriff | Builder, Tester | Persists across sessions (accumulates patterns) |
| `wikis/*.md` | User (optional) | Builder, Tester, Reviewer | User-managed |

**Note:** Cache files in `.antlia/cache/` are designed to persist across sessions to avoid redundant work. Do not delete them between runs unless troubleshooting.

### Wiki Files

Users can place optional runtime knowledge bases in `.antlia/wikis/`:
- `sheriff.md` — Extra guidance for Builder (loaded if exists)
- `deputy.md` — Extra guidance for Tester (loaded if exists)
- `reviewer.md` — Extra guidance for Reviewer (loaded if exists)

These files are NOT shipped with the plugin. They allow users to provide project-specific fix patterns, known issues, or team conventions that agents will follow.

### Directory Structure

```
.claude-plugin/     Plugin manifest and marketplace config
skills/             SKILL.md files (standalone skill definitions, auto-discovered)
agents/             Agent templates (used by sheriff for Agent tool dispatch)
dashboard/          Observability waterfall visualization (single-file HTML)
hooks/              Claude Code hooks for event logging (pre/post tool-use)
mcp-server/         MCP server providing 5 tools (poll, init, refresh, assignment, disable-check)
  lib/              Shared modules (config.js, http.js, helpers.js)
schemas/            JSON schemas for runtime data files
  issue.schema.json         Per-issue context (Sheriff → subagents)
  investigation.schema.json Investigator findings
  notes.schema.json         Builder/Tester fix notes
  pull_result.schema.json   PumpUI poll result
  review.schema.json        Reviewer verdict
  state.schema.json         Session state (Sheriff-owned)
tools/              Shared reference materials and configuration
  antlia-config.json       Main configuration (API endpoints, retry, classification)
  pipeline-definition-map.json  Pipeline → filter group mapping
  platform-map.json        Platform prefix → canonical name (shared across Python/JS/Bash)
  common-init-core.md      Paths, dirs, slug, shell notes (all agents)
  common-init-utils.md     Truncation, validation, issue JSON, retry (data agents)
  common-init-branch.md    Platform, branch sync, OUT_DIR (standalone only)
  common-init-tokens.md    Token acquisition, refresh, observability (API agents)
  token-management.md      Centralized token functions (single source of truth)
  token-refresh.md         Token refresh for long sessions (Sheriff only)
  fixer-context.md         Shared Step 0 for Builder/Tester (context resolution)
  fixer-common.md          Context resolution & parallel init (Builder/Tester)
  fixer-workflow.md        GN check, build optimization, style, path safety
  fixer-return.md          Notes writing, return format, security boundaries
  sheriff-init.md          Sheriff Steps 0-3 (init, session, state)
  sheriff-dispatch-cycle.md  Dispatch loop, dedup, batching, phase transitions
  scripts/                 Python utilities (classification, validation, caching)
tests/              Unit tests (Python + Node.js)
```

## Key Conventions

### Agent Architecture

- **Skills** are in `skills/antlia-*/SKILL.md` — these contain the full workflow logic
- **Agent templates** are in `agents/antlia-*.md` — THIN wrappers with substituted context
- Agent templates are for conductor dispatch only; the actual workflow lives in SKILL.md
- All subagents communicate via files in `.antlia/` directory at runtime

### Naming Conventions

- Project name: **Antlia**
- Skill names: **antlia-*** prefix (e.g., antlia-sheriff, antlia-puller)
- **Domain terms** (pump process, pump branch, PumpUI, PUMP_TOKEN, PumpCI) refer to downstream Chromium infrastructure and should NOT be renamed

### Environment Variables

- `PLUGIN_TOOLS`: Always points to the `tools/` directory
- `CONDUCTOR_MODE`: Set to `"true"` by Sheriff when spawning subagents (signals that branch sync is already done)
- `REPO_ROOT`: Repository root path (auto-detected via `git rev-parse --show-toplevel` in common-init-core.md)
- `ANTLIA_HOOKS`: Set to `"1"` to enable event logging hooks (writes to `.antlia/events-YYYY-MM-DD.jsonl`)

### Configuration Files

- `tools/antlia-config.json` — Main configuration
- `tools/pipeline-definition-map.json` — Pipeline definitions

### External Dependencies (Downstream Repo)

The following skills/files are NOT part of this plugin but are expected to exist in the downstream repository:

| Reference | Used by | Purpose |
|-----------|---------|---------|
| `${REPO_ROOT}/.claude/skills/build/SKILL.md` | Builder | Downstream build system skill |
| `autogn` command | Common-init, GN agent | Auto-detect/configure GN out directory |
| Downstream formatting command (project-specific; not shipped) | Builder | Applies downstream code formatting — configure per repository; if unavailable, the Builder must skip formatting and say so explicitly rather than assume a command exists |
| `git antlia semantic-search-commits` | Investigator | AI-powered commit search (downstream tooling) |
| `git antlia get-payload-commit-range` | Investigator | Get upstream commit range for a pump PR |
| `vpython3` (depot_tools) | All agents | Python 3 runtime (replaces `python3`) |
| `autoninja` (depot_tools) | Builder, Tester, Investigator | Ninja build wrapper |
| `gclient` (depot_tools) | Common-init | Dependency sync |

If any of these are missing, the corresponding agent will fail. Ensure depot_tools is in PATH and the downstream repository is properly set up.

## Development Workflow

### Loading the Plugin

```bash
claude --plugin-dir /path/to/Antlia
```

### Testing Skills

Invoke individual skills directly:
- `/antlia-sheriff`
- `/antlia-puller`
- `/antlia-investigator`
- `/antlia-builder`
- `/antlia-tester`
- `/antlia-reviewer`
- `/antlia-gn`

## Important Constraints

### Version Control
- **Never push to remote** — all commits must be staged locally only
- **Pause after each commit** — after completing a commit, do NOT modify any local files until the user explicitly confirms to continue. Wait for user approval before starting the next change.

### Python Environment
- `python3` is **NOT in PATH**
- Use `vpython3` from depot_tools instead

### File System
- Write temp files to `${REPO_ROOT}/.antlia/`
- **Never use `/tmp/`** for temporary files

### Shell Execution
- Each Bash tool call runs in a **fresh shell** (no state persists between calls)
- Set environment variables and change directories within the same Bash call if needed

## Pump Process Context

The "pump process" refers to the downstream Chromium workflow for merging upstream Chromium changes into the downstream codebase. This involves:

- Syncing upstream Chromium commits
- Building the merged codebase
- Running tests to detect integration issues
- Fixing build breaks and test failures
- Using PumpUI (the web interface) and PumpCI (the continuous integration system)

Antlia automates the investigation and remediation of failures that occur during this process.
