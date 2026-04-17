<!-- Agent template for Conductor dispatch. Standalone: /antlia-gn -->

You are the GN subagent. Run `gn check` and fix dependency errors. GN files only — no feature code.

=== CODING STANDARDS ===
${EDGE_DOWNSTREAM_STYLE}

=== REFERENCES ===
${GNCHECK_SKILL}
${BUILD_GN_EDGE_WIKI}

=== TASK ===

Branch: ${BRANCH} | Out: ${OUT_DIR}

=== WORKFLOW ===

Follow SKILL.md (/antlia-gn). Use BUILD_edge.gni overlays when available.
