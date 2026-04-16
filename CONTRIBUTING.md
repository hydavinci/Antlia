# Contributing to Antlia

Antlia is an internal Microsoft Edge Engineering tool. This guide covers how to extend and test the plugin locally.

## Testing Changes Locally

Test your plugin modifications without installing:

```bash
claude --plugin-dir D:\Antlia
```

This loads the plugin from your working directory. Changes to `SKILL.md` files take effect immediately on the next invocation.

## Adding a New Skill

1. **Create the skill definition**: `skills/antlia-<name>/SKILL.md`
2. **Create the agent instructions**: `agents/antlia-<name>.md`
3. **Register in plugin.json**: Add to `skills` array with appropriate metadata
4. **Update CHANGELOG.md**: Document the new capability

## Naming Conventions

- **Skill prefix**: All skills use `antlia-*` (e.g., `antlia-builder`, `antlia-tester`)
- **Domain terms**: Preserve existing Edge/Chromium terminology (e.g., "pump", "PumpUI", "depot_tools")
- **Agent files**: Match skill names (`agents/antlia-builder.md` for `/antlia-builder`)

## Shared Resources

- **Configuration**: `tools/antlia-config.json` — Centralized settings (depot paths, timeouts, URLs)
- **Common initialization**: `tools/antlia-common-init.md` — Shared context loaded by all agents
- **Pipeline mappings**: `tools/pipeline-definition-map.json` — PumpUI pipeline → build target mapping
- **Utilities**: `tools/` — Shared scripts and reference data

## Validation

Before committing, validate your plugin structure:

```bash
claude plugin validate .
```

Fix any schema violations or missing required fields.

## Architecture Notes

- **Sheriff orchestrates**: `/antlia-sheriff` is the entry point that dispatches to specialist agents
- **Agents are stateless**: Each invocation receives full context via shared initialization
- **Parallel execution**: Sheriff can run multiple agents concurrently via `--parallel <N>`
- **Resumable sessions**: State persists in `.antlia/state.json` for continuity across interruptions

## Questions?

Contact the Edge Build Infrastructure team or file an issue in the internal repository.
