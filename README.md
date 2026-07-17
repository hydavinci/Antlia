# Antlia

Orchestrate the downstream Chromium pump process with a multi-agent architecture — pulls failure data from PumpUI, dispatches specialized sub-agents to fix build breaks and test failures, and stages approved fixes as local commits.

## Quick Start

```bash
# Install from GitHub
claude plugin marketplace add https://github.com/yhe_microsoft/Antlia
claude plugin install antlia

# Run — automatically fixes everything, only asks when it needs help
/antlia-sheriff <pr_id>

# Dry run — preview without fixing
/antlia-sheriff <pr_id> --dry-run
```

## Prerequisites

| Requirement | Purpose |
|---|---|
| **Claude Code CLI** | Plugin host |
| **Azure CLI** (`az`) | AAD token acquisition (`az login` required) |
| **depot_tools** in PATH | Provides `vpython3`, `autoninja`, `gn`, `gclient` |
| Downstream Chromium repo | Checked out and on a pump branch |
| PumpUI & Azure DevOps access | API access for failure data |

### External Dependencies (Downstream Repo)

These tools must exist in the downstream repository or PATH:

| Dependency | Used by | Purpose |
|---|---|---|
| `vpython3` (depot_tools) | All agents | Python 3 runtime |
| `autoninja` (depot_tools) | Builder, Tester, Investigator | Build system |
| `gclient` (depot_tools) | Common-init | Dependency sync |
| `git antlia semantic-search-commits` | Investigator | AI-powered commit search |
| `git antlia get-payload-commit-range` | Investigator | Upstream commit range |
| Downstream formatting command (project-specific; not shipped) | Builder | Applies downstream code formatting — configure per repository; if unavailable, Builder skips formatting and reports it explicitly |
| `autogn` | Common-init, GN agent | GN out directory setup |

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
| `/antlia-sheriff` | `<pr_id> [--dry-run] [--skip-assignment-check]` | Main orchestrator — auto-fixes all, asks only when needed |
| `/antlia-puller` | `<pr_id> [--pump-token] [--ado-token]` | Fetch failures from PumpUI |
| `/antlia-investigator` | `<issue_key> [--pr-id] [--branch] [--issue-type]` | Reproduce & find root cause (read-only) |
| `/antlia-builder` | `<issue_key> [--pr-id] [--branch] [--attempt N]` | Fix build breaks (per obj target) |
| `/antlia-tester` | `<issue_key> [--pr-id] [--branch] [--attempt N]` | Fix test failures |
| `/antlia-reviewer` | `<issue_key> [--issue-type]` | Review fixes (read-only, multi-dimensional scoring) |
| `/antlia-gn` | `[--branch] [--out-dir]` | Fix GN dependency errors |

### Sheriff Flags

| Flag | Default | Effect |
|------|---------|--------|
| `--skip-assignment-check` | false | Skip PumpUI self-assignment |
| `--dry-run` | false | Preview only — no fixers, no commits |

**Smart mode (no flags needed):** Sheriff uses operator-friendly defaults. It asks before each build break target, fixes one selected `.obj` target at a time, and pauses after that target completes so you can decide whether to continue. It also pauses when:
- An issue is blocked after max retries
- A fix has low reviewer confidence
- PumpUI is unreachable for extended period

Commits are staged locally — user reviews and pushes manually.

## Workflow

### Three-Phase Process

```
Phase 1: GN Check     Phase 2: Build Breaks     Phase 3: Test Failures
─────────────────     ────────────────────       ─────────────────────
gn check out/Release  Select .obj targets        Select test suites
  ↓ errors?           Batch by error type        Batch by error type
GN agent fixes        Investigate (1 per batch)   Detect flaky tests (3x run)
  ↓                   Fix → verify → review      Fix → verify all batch tests
Re-pull PumpUI        Commit locally              Commit locally
(GN fixes may         Re-pull PumpUI              Re-pull PumpUI
 resolve BB)          Next batch                  Next batch
```

### Detailed Flow

1. **Init** — Load config, fetch AAD tokens, resolve branch, pull failures (parallel)
2. **GN Check Phase** — Run the initial `gn check` only when config calls for it (default: when GN-related build breaks are detected). GN dependency errors are fixed first because they often cause downstream build breaks
3. **Build Break Phase:**
   - Group by `.obj` target, ask for one target at a time by default
   - **Pre-dispatch batching:** Group issues by `(obj, error_category)` — one investigation per batch instead of per issue
   - **Semantic search with caching** (8-hour TTL) to find culprit upstream commits
   - **Cross-binary cache sharing** — same error in different binaries reuses investigation
   - Batch fix: fix first error → extract pattern → apply to all batch members
   - Build verification → GN check → Reviewer → commit
   - **Pause after each selected target**, then re-pull from PumpUI when freshness rules call for it
4. **Test Failure Phase:**
   - Group by test binary, sub-group by test suite for finer selection
   - **Flaky test detection** — run 3x, mixed results → mark flaky (skip investigation)
   - **Parallel Testers** — different binaries use separate out dirs (max 3)
   - **Batch gtest_filter** — verify all batch tests in one run (`Test1:Test2:Test3`)
   - **Build-once optimization** — `ninja -n` dry-run to skip redundant builds
5. **Completion** — Final GN check, print summary

### User Prompts

Sheriff pauses for these decisions:

| When | Prompt |
|---|---|
| Session start | "Found 50 issues on branch X. Build breaks will be selected one by one." |
| Select build break target | One `.obj` target at a time (single-select) |
| Continue after build break fix | Continue to next target / Switch to test failures / Stop |
| Select test targets to fix | Top test suites by error count (multi-select when needed) |
| Issue blocked (3/3 attempts) | Skip / Retry with guidance / Fix manually |
| Low-confidence fix (score < 70) | Commit anyway / Skip / Review diff manually |
| PumpUI unreachable (30 min) | Continue waiting / Abort |
| Session overwrite | "Discard progress on PR 123?" → Continue / Cancel |

### Safety & Security

- **No remote pushes** — commits staged locally with `Pump Sheriff:` prefix
- **Resumable** — state in `.antlia/state.json` with session validation on resume
- **File whitelist** — only allowed extensions (`.cc`, `.h`, `.gn`, `.gni`, etc.) from config
- **Path sanitization** — `files_changed` validated (realpath under repo root, no symlinks)
- **Template escaping** — `${` and backticks sanitized before agent template substitution
- **Token security** — AAD tokens wrapped in `set +x`, expiry-based refresh (not timestamp)
- **Schema validation** — JSON files validated against schemas before write
- **Cross-platform file locking** — stale locks auto-cleaned after configurable timeout (via `file_lock.py`)
- **Circuit breaker** — PumpUI polling backs off after 5 consecutive failures

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│  antlia-sheriff (Conductor)                                  │
│  Phase: gn_check → build_break → test_failure                │
│  Dispatch: N parallel investigators, M parallel testers      │
│  Batching: (target, error_category) → 1 investigation each  │
└──────┬───────────────────────────────────────────────────────┘
       │ spawns
  ┌────┼──────────┬──────────────┬────────────┬──────────┐
  ▼    ▼          ▼              ▼            ▼          ▼
Puller Investigator Builder    Tester     Reviewer    GN
(fetch  (reproduce & (fix       (fix test  (review    (fix GN
data)   root cause)  build      failures)  fixes,     deps)
        [parallel]   breaks)   [parallel]  read-only)
        [batching]  [batched]  [flaky     [scoring]
        [caching]              detection]
```

Each sub-agent works standalone (`/antlia-*`) or orchestrated by Sheriff.

## Key Optimizations

| Optimization | Effect |
|---|---|
| **MCP Server** | Node.js MCP tools replace bash curl + vpython3 for API calls (zero token cost, no cold starts) |
| **Error classification** | Config-driven pattern matching categorizes errors at pull time |
| **Pre-dispatch batching** | Issues with same `(target, error_category)` share one investigation |
| **Semantic search caching** | Cache key = `hash(branch, category, file, symbol)`, 8-hour TTL |
| **Cross-binary sharing** | Same upstream API change across binaries shares investigation results |
| **Fix knowledge base** | Historical fix patterns (up to 200 recent patterns) guide future fixes |
| **Flaky test detection** | Run 3x before investigating — mixed results → terminal state |
| **Batch gtest_filter** | Verify all batch tests in one run after fixing representative |
| **Build-once** | `ninja -n` dry-run skips redundant binary builds |
| **Failure mode routing** | `build_failure` → block; `build_still_failing` / `test_still_failing` → re-investigate; `unrelated_break` → block |
| **GN-first strategy** | Fix GN deps before build breaks — reduces total failure count |
| **Re-pull after batch** | Fresh PumpUI data between batches catches resolved/new issues |
| **Builder parallelization** | Different obj targets use separate out dirs (`max 3`), serial within same obj |
| **Tester parallelization** | Different test binaries use separate out dirs (`max 3`), serial within same binary |
| **Review bypass** | Skip independent Reviewer for trivial fixes (format, single-line, small diffs) |

## MCP Server

Antlia includes a Node.js MCP server that provides tools callable by Claude without consuming model tokens. The server starts automatically when the plugin loads (configured in `.mcp.json`).

### Setup

```bash
cd mcp-server && npm install
```

At runtime, MCP tools resolve the downstream repository root from `REPO_ROOT` first,
then fall back to `git rev-parse --show-toplevel` from the MCP server working
directory. Set `REPO_ROOT` when the MCP server starts from the plugin directory
but should write runtime files under the downstream checkout.

Use `.mcp.json.example` as the template and replace `REPO_ROOT` with the
absolute path to your downstream checkout. If you intentionally want to run MCP tools
against the Antlia plugin checkout itself, set `ANTLIA_ALLOW_PLUGIN_REPO_ROOT=1`
explicitly.

### Available MCP Tools

| Tool | Description | Key Inputs |
|------|-------------|------------|
| `antlia_init_and_poll` | Fetch tokens, resolve PR branch, poll PumpUI, and write `.antlia/pull_result.json` in one startup call | `pr_id` |
| `antlia_init_session` | Fetch AAD tokens + resolve PR branch | `pr_id` |
| `antlia_poll` | Fetch build breaks + test failures from PumpUI | `pr_id`, `ado_token`, `pump_token?`, `user_alias?` |
| `antlia_refresh_tokens` | Re-fetch expired AAD tokens | (none) |
| `antlia_check_assignment` | Check/self-assign a PumpUI issue | `pr_id`, `issue_key`, `issue_type`, `user_alias`, `pump_token` |
| `antlia_check_test_disabled` | Check if test already disabled | `pr_id`, `issue_key`, `pump_token` |

**Benefits over bash curl:**
- No vpython3 cold start (~500ms saved per call)
- API responses processed in-process (no token cost for JSON parsing)
- Config-driven: all URLs and resource IDs read from `antlia-config.json`
- Automatic retries with exponential backoff (settings from config)

Skills fall back to bash curl if MCP tools are unavailable.

## Observability

### Event Logging

Enable tool-call logging by setting an environment variable:

```bash
export ANTLIA_HOOKS=1   # bash
$env:ANTLIA_HOOKS="1"   # PowerShell
```

Every tool call (Bash, Agent, MCP, etc.) is logged as JSONL events to `.antlia/events-YYYY-MM-DD.jsonl` with pre/post phases, timestamps, and tool-specific metadata.

### Waterfall Dashboard

Open `dashboard/index.html` in a browser and drag-and-drop a JSONL file to visualize:

- **Waterfall chart** — tool calls as colored bars on a timeline (blue=Command, purple=Subagent, teal=MCP)
- **Summary stats** — wall time, tool time, operation count
- **Bottleneck detection** — top 10 slowest operations (configurable threshold)
- **Detail panel** — click any bar for full input/output drill-down
- **Filters** — by type, search text, duration; hide sub-50ms calls

## Directory Structure

```
Antlia/
├── .claude-plugin/          # Plugin manifest + marketplace config
├── .mcp.json                # MCP server auto-start configuration
├── agents/                  # Agent templates (thin wrappers for Conductor dispatch)
│   ├── antlia-builder.md
│   ├── antlia-gn.md
│   ├── antlia-investigator.md
│   ├── antlia-puller.md
│   ├── antlia-reviewer.md
│   ├── antlia-sheriff.md
│   └── antlia-tester.md
├── dashboard/               # Observability dashboard
│   └── index.html           # Waterfall timeline visualization (single-file)
├── hooks/                   # Claude Code hooks for observability
│   ├── hooks.json           # Hook registration (PreToolUse, PostToolUse)
│   ├── run-hook.cmd         # Cross-platform polyglot bash/cmd wrapper
│   ├── pre-tool-use         # JSONL event logger (tool invocations)
│   └── post-tool-use        # JSONL event logger (tool results)
├── mcp-server/              # MCP server (Node.js)
│   ├── antlia-tools.js      # 5 MCP tools (poll, init, refresh, assign, disable check)
│   ├── antlia-tools.test.js # Unit tests (Node.js built-in test runner)
│   ├── package.json         # Dependencies (@modelcontextprotocol/sdk)
│   └── lib/                 # Shared modules
│       ├── config.js        # Config loading, repo root, platform detection
│       ├── helpers.js       # File I/O, MCP response formatting
│       └── http.js          # HTTPS utilities, PumpUI API wrappers
├── schemas/                 # JSON schemas for runtime files
│   ├── investigation.schema.json
│   ├── issue.schema.json
│   ├── notes.schema.json
│   ├── pull_result.schema.json
│   ├── review.schema.json
│   └── state.schema.json
├── skills/                  # Skill definitions (auto-discovered, full workflow logic)
│   ├── antlia-sheriff/SKILL.md
│   ├── antlia-puller/SKILL.md
│   ├── antlia-investigator/SKILL.md
│   ├── antlia-builder/SKILL.md
│   ├── antlia-tester/SKILL.md
│   ├── antlia-reviewer/SKILL.md
│   └── antlia-gn/SKILL.md
├── tools/                   # Shared config, reference materials, helpers
│   ├── fixer-context.md                # Shared Step 0 for Builder/Tester
│   ├── fixer-common.md                 # Context resolution & parallel init
│   ├── fixer-workflow.md               # GN check, build optimization, path safety
│   ├── fixer-return.md                 # Notes writing, return format, boundaries
│   ├── sheriff-init.md                 # Sheriff Steps 0-3 initialization
│   ├── antlia-config.json               # Centralized configuration
│   ├── antlia-issue-investigation-skill.md  # Investigation methodology
│   ├── assignment-check.md              # PumpUI assignment check workflow
│   ├── build-gn-downstream-wiki.md      # BUILD.gn overlay patterns
│   ├── downstream-style-skill.md        # Downstream coding standards
│   ├── commit-staging.md                # Commit staging workflow
│   ├── fixer-common.md                  # Shared workflow for Builder/Tester
│   ├── gn-check-post-fix.md             # GN error fixing methodology
│   ├── phase-transitions.md             # Sheriff phase transition logic
│   ├── pipeline-definition-map.json     # ADO pipeline → PumpUI group mapping
│   ├── platform-map.json               # Platform prefix → canonical name (shared across Python/JS/Bash)
│   ├── progress-display-reference.md    # Console output conventions
│   ├── sheriff-dispatch-cycle.md        # Sheriff dispatch cycle logic
│   ├── token-refresh.md                 # Token refresh helper (Sheriff-only)
│   └── scripts/                         # Reusable Python helper scripts
│       ├── classify_pull_result.py      # Classify PumpUI failures by platform/category
│       ├── cleanup_cache.py             # Evict expired cache + trim knowledge base
│       ├── commit_staging.py            # Pre-commit validation (path safety, diff)
│       ├── error_category.py            # Shared error category resolution
│       ├── file_lock.py                 # File-based locking (context manager)
│       ├── load_config.py               # Profile-based config loader
│       ├── load_fix_knowledge.py        # Load fix knowledge base entries
│       ├── load_investigation.py        # Load investigation findings
│       ├── path_utils.py                # Path validation and slug sanitization
│       ├── update_fix_knowledge.py      # Update knowledge base after fix
│       ├── validate_json.py             # Schema validation for runtime JSON
│       ├── validate_paths.py            # File path whitelist validation
│       └── test_*.py                    # Unit tests
├── CLAUDE.md                # Project instructions for Claude Code
├── CHANGELOG.md
├── CONTRIBUTING.md
└── LICENSE
```

## Communication

Agents communicate via `.antlia/` files:

| File | Writer → Reader | Persistence |
|------|-----------------|-------------|
| `state.json` | Sheriff (exclusive, file-locked) → All agents | Session-only |
| `pull_result.json` | Puller → Sheriff | Session-only |
| `investigation/<slug>.json` | Investigator → Builder/Tester/Reviewer | Session-only |
| `notes/<slug>.json` | Builder/Tester → Sheriff/Reviewer | Session-only |
| `cache/semantic_search/*.json` | Investigator → Investigator | Persists (TTL-based) |
| `cache/fix_knowledge.json` | Sheriff → Builder/Tester | Persists (accumulates) |
| `wikis/*.md` | User (optional) → Builder/Tester/Reviewer | User-managed |

### Configuration

All tunable values are centralized in `tools/antlia-config.json` (this file is the source of truth for current defaults):

| Section | Key settings |
|---|---|
| `api` | PumpUI and ADO endpoints |
| `authentication` | AAD resource IDs, token refresh threshold (45 min) |
| `retry` | Assignment check: 5 attempts, 30s total, exponential backoff |
| `errorClassification` | 15 error categories, fast-path patterns, test-specific patterns |
| `cache` | Semantic search TTL (480 min), fix knowledge max (200 patterns) |
| `fixer` | GN batch threshold (8), max parallel workers (10), builders/testers (3 each), timeouts |
| `polling` | Adaptive intervals (10/30/45 min), circuit breaker (5 failures) |
| `paths` | Working dir, lock timeout (60s), cache quota (100 MB) |

## License

Internal downstream Chromium engineering team tool.
