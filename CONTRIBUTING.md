# Contributing to Antlia

Antlia is an internal tool for the downstream Chromium pump process. This guide covers how to extend and test the plugin locally.

## Testing Changes Locally

Test your plugin modifications without installing:

```bash
claude --plugin-dir D:\Antlia
```

This loads the plugin from your working directory. Changes to `SKILL.md` files take effect immediately on the next invocation.

## Adding a New Skill

1. **Create the skill definition**: `skills/antlia-<name>/SKILL.md`
2. **Create the agent instructions**: `agents/antlia-<name>.md`
3. **Update CHANGELOG.md**: Document the new capability

Skills are auto-discovered from `skills/*/SKILL.md` — no registration in `plugin.json` needed.

## Naming Conventions

- **Skill prefix**: All skills use `antlia-*` (e.g., `antlia-builder`, `antlia-tester`)
- **Domain terms**: Preserve existing downstream/Chromium terminology (e.g., "pump", "PumpUI", "depot_tools")
- **Agent files**: Match skill names (`agents/antlia-builder.md` for `/antlia-builder`)

## Shared Resources

- **Configuration**: `tools/antlia-config.json` — Centralized settings (depot paths, timeouts, URLs)
- **Common initialization**: `tools/common-init-*.md` — Modular init (core, utils, branch, tokens)
- **Fixer shared logic**: `tools/fixer-context.md`, `fixer-common.md`, `fixer-workflow.md`, `fixer-return.md`
- **Pipeline mappings**: `tools/pipeline-definition-map.json` — PumpUI pipeline → build target mapping
- **Utilities**: `tools/` — Shared scripts and reference data

## Validation

Before committing, run the local unit tests and validate your plugin structure:

```bash
python3 tools/scripts/check_all.py
# On Windows, tools\scripts\check_all.cmd uses python3, then vpython3 as fallback.
claude plugin validate .
```

Fix any schema violations or missing required fields.

## Architecture Notes

- **Sheriff orchestrates**: `/antlia-sheriff` is the entry point that dispatches to specialist agents
- **Agents are stateless**: Each invocation receives full context via agent templates and shared initialization
- **Conductor mode**: Sheriff passes `CONDUCTOR_MODE=true` to all subagents, signaling that branch sync is already done
- **Parallel execution**: Sheriff dispatches multiple agents concurrently (configurable via `maxParallelWorkers`)
- **Resumable sessions**: State persists in `.antlia/state.json` for continuity across interruptions
- **Cache persists**: `.antlia/cache/` files survive across sessions (TTL-based eviction); session files (`state.json`, `notes/`, `investigation/`) are session-only

## Wiki Files (Optional)

Users can place runtime knowledge bases in `.antlia/wikis/` to provide project-specific guidance to agents:

| File | Loaded by | Purpose |
|------|-----------|---------|
| `sheriff.md` | Builder | Extra fix patterns, known issues, team conventions |
| `deputy.md` | Tester | Test-specific guidance, known flaky tests |
| `reviewer.md` | Reviewer | Review standards, project-specific rules |

These files are **not** shipped with the plugin. Create them in your downstream repo's `.antlia/wikis/` directory as needed.

## Questions?

Contact the downstream build infrastructure team or file an issue in the internal repository.
