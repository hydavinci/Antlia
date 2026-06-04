# Changelog

All notable changes to this project will be documented in this file.

## [0.4.0] - 2026-04-22

### Fixed
- `notes.schema.json` missing `build_still_failing` and `unrelated_break` failure_mode enum values
- CONDUCTOR_MODE not passed to Investigator, Reviewer, and GN agent templates (caused unnecessary branch sync)
- OUT_DIR resolution silently continuing with empty value when autogn fails
- Review bypass not guarding GN file changes (high-risk changes now always require review)
- Flaky test detection only running in Investigator, not in Tester retry attempts
- GN check oscillation not handled by Sheriff (now prompts user on `gn_check_oscillating`)
- State schema missing `puller_consecutive_failures` for circuit breaker tracking
- Stale `build_break_stable_count`, `build_break_count_last_poll`, `cache_hit` fields removed from state schema

### Changed
- Replace ambiguous `SKIP_SYNC` + state.json detection with single `CONDUCTOR_MODE` signal
- Add `review_skipped` and `review_skip_reason` fields to state schema issue tracking
- Add `flaky_pass_rate` pattern validation (`^[0-3]/3$`) to investigation schema

## [0.3.0] - 2026-04-22

### Added
- **Sheriff slimming**: Extract commit staging workflow to `tools/commit-staging.md` + `tools/scripts/commit_staging.py`
- **Fix knowledge update script**: `tools/scripts/update_fix_knowledge.py` (extracted from Sheriff inline code)
- **Investigation enrichment**: `affected_code_snippets` and `upstream_diff_summary` fields in investigation schema
- **Review bypass**: `reviewBypass` config for skipping independent Reviewer on trivial fixes
- **Builder parallelization**: `maxParallelBuilders` config, separate out dirs for different obj targets

### Changed
- Sheriff SKILL.md reduced from ~440 to ~357 lines
- Commit staging references `commit-staging.md` instead of inline logic

## [0.2.0] - 2026-04-22

### Added
- **Shared fixer workflow**: `tools/fixer-common.md` for Builder/Tester common steps
- **Extracted scripts**: `tools/scripts/load_fix_knowledge.py`, `tools/scripts/load_investigation.py`
- **Assignment check reference**: `tools/assignment-check.md` (extracted from Investigator)
- **Phase transitions reference**: `tools/phase-transitions.md` (extracted from Sheriff)
- **Path safety validation**: `validate_path_safety()` function in common-init
- **Token refresh helper**: `refresh_token_if_needed()` function in common-init
- **GN oscillation detection**: Hash-based cycle detection in GN check loop
- **Cache cleanup**: TTL eviction + disk quota enforcement in Sheriff init

### Changed
- Unified terminology: `cluster` → `batch` across all files
- Renamed `tools/progress-display-skill.md` → `tools/progress-display-reference.md`
- Enhanced JSON schema validation with type checking, nested objects, array items
- Plugin path resolution prefers `PLUGIN_DIR` environment variable over `find`
- Builder notes now include `failure_mode` field (aligned with Tester)

### Removed
- Duplicated fix knowledge base loading script (~30 lines each in Builder/Tester)
- Duplicated investigation loading heredoc (~15 lines in common-init)
- Assignment check inline code (~110 lines from Investigator)

## [0.1.0] - 2026-04-15

### Added
- Multi-agent orchestration architecture with 7 specialized agents
- `/antlia-sheriff` — Main conductor with parallel dispatch and adaptive polling
- `/antlia-puller` — PumpUI failure data fetcher with pipeline classification
- `/antlia-investigator` — Root cause analyzer with semantic commit search
- `/antlia-builder` — Build break fixer
- `/antlia-tester` — Test failure fixer
- `/antlia-reviewer` — Fix reviewer with confidence scoring
- `/antlia-gn` — GN dependency fixer
- Centralized configuration (`tools/antlia-config.json`)
- Shared initialization modules (`tools/common-init-*.md`, `tools/fixer-*.md`)
- Pipeline definition mapping (`tools/pipeline-definition-map.json`)
- Resumable sessions via `.antlia/state.json`
