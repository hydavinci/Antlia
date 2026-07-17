# Reviewer Rubric — Multi-Dimensional Review Framework

## Review Dimensions

Dimension weights are configurable via `reviewDimensions.weights` in `antlia-config.json`. Defaults shown below. Override via `.antlia/wikis/reviewer.md` for project-specific priorities.

### Fix Accuracy + Correctness (default: 40%)
- Does the fix resolve the reported issue? Addresses root cause from investigation?
- Real fix vs workaround (e.g., disabling test)?
- Logic correctness, boundary conditions, bugs introduced?
- Build breaks: aligns with upstream Chromium API change?
- Test failures: addresses regression vs suppression?

### Safety (default: 25%)
- Could break other functionality? Blast radius assessment.
- Memory safety: use-after-free, dangling pointers, raw pointer misuse (C++)
- Smart pointer usage: `base::raw_ref`, `base::SafeRef` (C++)
- Thread safety: sequences, `base::Lock` (multi-threaded code)
- Shared/upstream code: blast radius for cross-component changes

### Minimality (default: 15%)
- Only changes needed for the fix? No unrelated refactors/formatting?
- Flag unrelated files in `files_changed`.

### Readability & Style (default: 10%)
- Follows downstream coding standards in `DOWNSTREAM_STYLE`?
- Naming, structure, comments, Chromium style guide compliance?

### Build & Platform (default: 10%)
- GN/build: dependencies correct? `BUILD_downstream.gni` overlay pattern?
- Platform: `#if` guards correct for affected platforms?
- Test impact: coverage restored (not just disabled)?
- Disabled tests: justification + tracking reference?

## Recommendation Severities

| Severity | Meaning |
|----------|---------|
| **Must Fix** | Blocks approval — correctness or safety issue |
| **Should Fix** | Recommended but doesn't block approval |
| **Nit** | Optional style/improvement suggestion |

If recommendation conflicts with project conventions (Chromium style guide, downstream style, existing patterns), defer to convention and explain.

## Cost-Effectiveness Assessment
- **Benefits**: Resolves issue cleanly? Improves codebase?
- **Risks**: Blast radius? Regression potential?
- **Conclusion**: Low risk (approve) / Medium risk (approve with caveats) / High risk (reject)

## Scoring

| Range | Grade | Meaning |
|-------|-------|---------|
| 90–100 | A | Ready to commit — only nits |
| 75–89 | B | Good fix, minor improvements |
| 60–74 | C | Acceptable but has issues |
| 40–59 | D | Significant problems |
| 0–39 | F | Critical issues, reject |

**Weights:** From `reviewDimensions.weights` in config (defaults: Accuracy 40%, Safety 25%, Minimality 15%, Style 10%, Build 10%)
