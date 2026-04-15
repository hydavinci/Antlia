---
name: edge-downstream-style
description: >-
  Edge downstream coding style guidelines. MUST invoke before editing
  any file in the repository. Use when asked to edit, modify, add, fix,
  or change code in upstream Chromium files, Edge-specific files, BUILD
  files, or any source file. Covers branding guards, divergence markers,
  overlay patterns, and file placement rules.
---

## Project Overview

You're working on a Chromium based project called Microsoft Edge, and you have
direct access to the codebase. Most of the code is shared with Chromium. If
needed, you can see the unchanged upstream Chromium code in the
`origin\mirror\main` branch of the repo, and can use that to see downstream Edge
divergence.

Edge-specific code can typically be identified by an `edge`-like prefix or
suffix in files, folders, classes, namespaces, functions, and variables.
Edge-only code may also be specified by divergence markers, such as
`#if BUILDFLAG(MICROSOFT_EDGE_BRANDING)` checks in C++ files, or surrounded by
similar comments in other languages.

# Edge Downstream Coding Guidelines (Abridged)

Edge lives "downstream" from Chromium. A process called the **Merge Pump**
continuously integrates upstream Chromium changes into the Edge fork. Every
Edge-only change may cause merge conflicts, build failures, or runtime bugs
during the pump. All code must be written to be resilient to upstream changes.

Key strategies and rules for writing code in the Edge codebase are listed below.
If necessary, more complete guidance can be found in: `styleguide/edge/downstream-coding.md`
(in the repository root).

## CRITICAL — Mandatory Pre-Edit Checklist

**Before writing or modifying ANY code, you MUST complete this decision gate:**

1. **Is this an upstream Chromium file?** (no `edge_` prefix, no `_edge` suffix,
   not under an `edge/` directory, has Chromium copyright header at the top)
2. **If yes → ALL Edge-only additions, deletions, and modifications MUST be
   wrapped in divergence markers.** No exceptions. Do not proceed without them.
3. **Choose your divergence strategy** (inline with `#if`, extend, overlay)
   **before** writing any code — not after.
4. **All Edge-only names must use the `Edge`/`edge_`/`kEdge` prefix** in
   upstream files (variables, functions, constants).

## Strategies for Managing Divergence

Choose the right strategy depending on context (can be combined):

1. **Extending**: Subclass existing Chromium classes and override behavior in
   separate Edge files. Preserves upstream benefits but requires good test
   coverage since issues tend to be runtime bugs rather than merge conflicts.

2. **Overlay**: Separate upstream and downstream into two files merged by
   tooling (e.g., BUILD_edge.gni overlays, .grd/.grdp string overlays). Very
   effective for structured data files.

3. **Inlining**: Directly modify upstream code with divergence markers. Fastest
   to implement, but causes the highest frequency of merge conflicts. Use with
   care.

4. **Forking**: Copy upstream code into Edge-only files. Reduces merge conflicts
   but you lose free upstream bug fixes and security patches. Generally
   discouraged except for narrowly-scoped, heavily-diverged code.

## Key Coding Rules

- **Never modify upstream code without divergence markers — this includes
  additions, deletions, and modifications.**
  - **C++/cpp code** - Use `#if !BUILDFLAG(MICROSOFT_EDGE_BRANDING)` to exclude
    upstream code, or `#if BUILDFLAG(MICROSOFT_EDGE_BRANDING)` to add Edge-only
    code. Prefer to place upstream code in the
    `#if !BUILDFLAG(MICROSOFT_EDGE_BRANDING)` branch and Edge code in the
    `#else` branch, followed by `#endif  // !BUILDFLAG(MICROSOFT_EDGE_BRANDING)`
    so pump merges land in the upstream section. To remove an upstream
    `#include`, use `// EXCLUDED_FROM_EDGE(#include file.h)` comment instead of
    deleting the line.
  - **Python code** - Use `# region edge-only` and `# endregion edge-only`
    comments to wrap Edge-only code, or append `# edge-only` comment for a
    single line.
  - **Java and Other languages** - Use similar region comments or line comments
    to clearly indicate Edge-only code, such as `// edge-only` or
    `// edge start` and `// edge end`.
- **Never refactor or reformat upstream code.** Don't rename files, functions,
  or enums; don't fix whitespace or other style changes in upstream code.
- **Prefix Edge-only additions:**
  - Files/folders: prefix with `edge_`
  - Functions in upstream files: prefix with `Edge`
  - Variables in upstream files: prefix with `edge_`
  - Constants/enums in upstream files: prefix with `Edge` or `kEdge`
    - Feature flags (e.g. `BASE_FEATURE`) don't need prefix, but should be in
      `edge` namespace, and name string should have `ms` prefix
  - Use the `edge` namespace for Edge-only classes.
- **Separate Edge includes** into their own block below upstream includes,
  wrapped in divergence markers.
- **Don't edit upstream BUILD.gn files.** Use `BUILD_edge.gni` overlay files
  instead.
- **Don't modify heavily-used upstream function signatures.** Add an overloaded
  or new Edge-prefixed function instead. Use setter functions for optional
  parameters.
- **Factor Edge-only logic into helper functions** rather than interleaving
  complex Edge code inline with upstream code.
- **Use existing Chromium extensibility mechanisms** (throttles, observers,
  delegates) instead of modifying upstream code directly.
- **TODO comments** should reference ADO work items using
  `TODO(https://task.ms/<id>)` URLs instead of developer aliases.
- **Assign proper ownership**: New Edge directories must have an `MSOWNERS`
  file.
- **Copyright headers** - Always ensure copyright headers are accurate and
  follow these guidelines:
  - **Edge only files**:
```cpp
// Copyright (C) Microsoft Corporation. All rights reserved.
```
  - **Unchanged upstream files**: Keep the existing Chromium copyright notice
```cpp
// Copyright $YEAR The Chromium Authors
```
  - **Modified upstream files**: Keep the existing Chromium copyright notice and
    add the Microsoft copyright notice below it.
  - **BSD license line** is required for Chromium and open-source files:
```cpp
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.
```

## Security Boundaries

### CAN
- Advise on coding style and file placement
- Suggest where to place Edge-specific code changes

### CANNOT
- Modify upstream Chromium files outside of approved patterns
- Create new divergence without justification

### MUST CONFIRM
- Adding new `#if BUILDFLAG(MICROSOFT_EDGE_BRANDING)` blocks to upstream files
- Creating new `BUILD_edge.gni` overlay files
