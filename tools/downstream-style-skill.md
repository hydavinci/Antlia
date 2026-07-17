---
name: downstream-style
description: >-
  Downstream Chromium coding style guidelines. MUST invoke before editing
  any file in the repository. Use when asked to edit, modify, add, fix,
  or change code in upstream Chromium files, downstream-specific files, BUILD
  files, or any source file. Covers branding guards, divergence markers,
  overlay patterns, and file placement rules.
---

## Project Overview

You're working on a downstream Chromium-based project, and you have
direct access to the codebase. Most of the code is shared with Chromium. If
needed, you can see the unchanged upstream Chromium code in the
`origin\mirror\main` branch of the repo, and can use that to see downstream
divergence.

Downstream-specific code can typically be identified by a project-specific
prefix or suffix (e.g. `downstream_`) in files, folders, classes, namespaces,
functions, and variables. Downstream-only code may also be specified by
divergence markers, such as `#if BUILDFLAG(IS_DOWNSTREAM_BRANDED)` checks in
C++ files, or surrounded by similar comments in other languages.

# Downstream Coding Guidelines (Abridged)

The downstream repository lives "downstream" from Chromium. A process called
the **Merge Pump** continuously integrates upstream Chromium changes into the
downstream fork. Every downstream-only change may cause merge conflicts,
build failures, or runtime bugs during the pump. All code must be written to
be resilient to upstream changes.

Key strategies and rules for writing code in the downstream codebase are
listed below. If necessary, more complete guidance can be found in:
`styleguide/downstream/downstream-coding.md` (in the repository root).

## CRITICAL — Mandatory Pre-Edit Checklist

**Before writing or modifying ANY code, you MUST complete this decision gate:**

1. **Is this an upstream Chromium file?** (no `downstream_` prefix, no
   `_downstream` suffix, not under a `downstream/` directory, has Chromium
   copyright header at the top)
2. **If yes → ALL downstream-only additions, deletions, and modifications
   MUST be wrapped in divergence markers.** No exceptions. Do not proceed
   without them.
3. **Choose your divergence strategy** (inline with `#if`, extend, overlay)
   **before** writing any code — not after.
4. **All downstream-only names must use the project's downstream naming
   prefix** (e.g. `Downstream`/`downstream_`/`kDownstream`) in upstream
   files (variables, functions, constants).

## Strategies for Managing Divergence

Choose the right strategy depending on context (can be combined):

1. **Extending**: Subclass existing Chromium classes and override behavior in
   separate downstream files. Preserves upstream benefits but requires good
   test coverage since issues tend to be runtime bugs rather than merge
   conflicts.

2. **Overlay**: Separate upstream and downstream into two files merged by
   tooling (e.g., `BUILD_downstream.gni` overlays, .grd/.grdp string
   overlays). Very effective for structured data files.

3. **Inlining**: Directly modify upstream code with divergence markers. Fastest
   to implement, but causes the highest frequency of merge conflicts. Use with
   care.

4. **Forking**: Copy upstream code into downstream-only files. Reduces merge
   conflicts but you lose free upstream bug fixes and security patches.
   Generally discouraged except for narrowly-scoped, heavily-diverged code.

## Key Coding Rules

- **Never modify upstream code without divergence markers — this includes
  additions, deletions, and modifications.**
  - **C++/cpp code** - Use `#if !BUILDFLAG(IS_DOWNSTREAM_BRANDED)` to exclude
    upstream code, or `#if BUILDFLAG(IS_DOWNSTREAM_BRANDED)` to add
    downstream-only code. Prefer to place upstream code in the
    `#if !BUILDFLAG(IS_DOWNSTREAM_BRANDED)` branch and downstream code in the
    `#else` branch, followed by `#endif  // !BUILDFLAG(IS_DOWNSTREAM_BRANDED)`
    so pump merges land in the upstream section. To remove an upstream
    `#include`, use `// EXCLUDED_FROM_DOWNSTREAM(#include file.h)` comment
    instead of deleting the line.
  - **Python code** - Use `# region downstream-only` and
    `# endregion downstream-only` comments to wrap downstream-only code, or
    append `# downstream-only` comment for a single line.
  - **Java and Other languages** - Use similar region comments or line comments
    to clearly indicate downstream-only code, such as `// downstream-only` or
    `// downstream start` and `// downstream end`.
- **Never refactor or reformat upstream code.** Don't rename files, functions,
  or enums; don't fix whitespace or other style changes in upstream code.
- **Prefix downstream-only additions:**
  - Files/folders: prefix with `downstream_`
  - Functions in upstream files: prefix with `Downstream`
  - Variables in upstream files: prefix with `downstream_`
  - Constants/enums in upstream files: prefix with `Downstream` or
    `kDownstream`
    - Feature flags (e.g. `BASE_FEATURE`) don't need prefix, but should be in
      the `downstream` namespace, and the name string should carry the
      project's branding prefix
  - Use the `downstream` namespace for downstream-only classes.
- **Separate downstream includes** into their own block below upstream
  includes, wrapped in divergence markers.
- **Don't edit upstream BUILD.gn files.** Use `BUILD_downstream.gni` overlay
  files instead.
- **Don't modify heavily-used upstream function signatures.** Add an
  overloaded or new downstream-prefixed function instead. Use setter
  functions for optional parameters.
- **Factor downstream-only logic into helper functions** rather than
  interleaving complex downstream code inline with upstream code.
- **Use existing Chromium extensibility mechanisms** (throttles, observers,
  delegates) instead of modifying upstream code directly.
- **TODO comments** should reference ADO work items using
  `TODO(https://task.ms/<id>)` URLs instead of developer aliases.
- **Assign proper ownership**: New downstream directories must have an
  `MSOWNERS` file.
- **Copyright headers and security boundaries**: See `${PLUGIN_TOOLS}/downstream-style-copyright-security.md` for copyright header rules and security boundaries (load only when creating new files or reviewing permissions).
