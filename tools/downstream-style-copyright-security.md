# Downstream Style — Copyright & Security Reference

This is supplementary reference material for the downstream coding style. Load only when needed (e.g., creating new files, adding copyright headers, or reviewing security boundaries).

## Copyright Headers

- **Downstream-only files**:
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
- Suggest where to place downstream-specific code changes

### CANNOT
- Modify upstream Chromium files outside of approved patterns
- Create new divergence without justification

### MUST CONFIRM
- Adding new `#if BUILDFLAG(IS_DOWNSTREAM_BRANDED)` blocks to upstream files
- Creating new `BUILD_downstream.gni` overlay files
