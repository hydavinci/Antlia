# Working with BUILD.gn the Downstream Way

## Overview

In the downstream fork, we overlay upstream `BUILD.gn` files by introducing a sibling `BUILD_edge.gni`. This reduces pump conflicts, separates upstream from downstream code, and enables build/test performance improvements.

**Rule: Never modify `BUILD.gn` directly for downstream-specific changes. All downstream changes go in `BUILD_edge.gni`.**

## What is BUILD.gn?

`BUILD.gn` defines build configuration using GN (a meta-build system that generates Ninja build files). Each directory may have a `BUILD.gn` describing how to build the code in that directory.

## How Overlays Work

Overlays use GN templates. Upstream `BUILD.gn` calls an overlay template; the template runs upstream logic then applies downstream additions.

**Upstream `//chrome/browser/BUILD.gn`:**
```gn
test("unit_tests") {
  sources = ["//chrome/browser/frame_unittest.cc"]
}
```

**Downstream `BUILD_edge.gni` (sibling file):**
```gn
template("edge_overlay_group_all") {
  group(target_name) {
    forward_variables_from(invoker, "*", [])
  }
  # Downstream global targets for this BUILD.gn:
}

set_defaults("edge_overlay_test_unit_tests") {
  configs = []
}
template("edge_overlay_test_unit_tests") {
  test(target_name) {
    forward_variables_from(invoker, "*", [ "configs" ])
    configs += invoker.configs

    # Downstream overlays:
    sources += [ "//chrome/browser/edge/copilot_frame_unittest.cc" ]
  }
}
```

**Transformed downstream `BUILD.gn`:**
```gn
if (is_msedge_branded) {
  import("//chrome/browser/BUILD_edge.gni")
  edge_overlay_group_all("all") {
  }
}

edge_overlay_test_unit_tests("unit_tests") {
  sources = ["//chrome/browser/frame_unittest.cc"]
}
```

## Making Changes in BUILD_edge.gni

**Add items:**
```gn
deps += [ "//chrome/copilot" ]
sources += [ "//chrome/browser/edge/my_file.cc" ]
```

**Remove items:**
```gn
deps -= [ "//chrome/sidepane" ]
```

**Replace items:**
```gn
sources -= [ "//chrome/browser/frame_unittest.cc" ]
sources += [ "//chrome/browser/edge_frame_unittest.cc" ]
```

**Configs** are a special case — they must also appear in `set_defaults`:
```gn
set_defaults("edge_overlay_test_unit_tests") {
  configs = []
}
template("edge_overlay_test_unit_tests") {
  test(target_name) {
    forward_variables_from(invoker, "*", [ "configs" ])
    configs += invoker.configs
    # ...
  }
}
```

**Removing `import` or `assert`** — only in rare cases, prefix the line in `BUILD.gn` with the disabler comment:
```gn
# buildgn-check-disable: assert(!is_android)
```

## Pump Conflicts

- **Always accept upstream changes.** Conflicts in `BUILD.gn` are rare.
- If an overlay function is conflicted (params changed or function removed), the PRESUBMIT.py will explain it. Remove or rename the function in `BUILD_edge.gni`. This is rare and requires SME involvement.

## Investigating Presubmit Errors

Error pattern:
```
chrome\browser\extensions\BUILD.gn cannot remove line. Instead update BUILD_edge.gni,
D:\a\_work\e\src\chrome\browser\extensions\BUILD.gn:24
```

**Fix process:**
1. Diff upstream `BUILD.gn` vs downstream `BUILD.gn`
2. Move all downstream-specific changes to `BUILD_edge.gni` using `+=` / `-=` patterns
3. Or mark/fix lines in `BUILD.gn` itself using `# buildgn-check-disable:` for `import`/`assert` only

## PRESUBMIT Error: "can only be modified in overlay function"

Error pattern:
```
base\BUILD.gn:4760  can only be modified in overlay function
  +  ":callback_java",
  💡 Must be inside an overlay — add  template("edge_overlay_<target>_<param>") { }
     to BUILD_edge.gni, then call  edge_overlay_<target>("<param>") { }  in BUILD.gn.
```

**Fix:**
1. Identify the target being modified (e.g., a `group`, `source_set`, or `executable` at line 4760)
2. Create (or update) `BUILD_edge.gni` in the same directory with an overlay template for that target
3. Move the `+= [":callback_java"]` into the template body
4. Update `BUILD.gn` to call the overlay template instead of modifying inline
