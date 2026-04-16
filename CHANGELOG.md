# Changelog

All notable changes to this project will be documented in this file.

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
- Shared initialization reference (`tools/antlia-common-init.md`)
- Pipeline definition mapping (`tools/pipeline-definition-map.json`)
- `--auto-continue` and `--parallel <N>` modes for hands-free operation
- Resumable sessions via `.antlia/state.json`
- Session logging via `.antlia/session.log`
