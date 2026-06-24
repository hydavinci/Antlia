"use strict";

const { recordEvent } = require("./events");

function recordToolDuration(repoRoot, tool, startMs, status, extra = {}) {
  recordEvent(repoRoot, {
    kind: "tool",
    tool,
    status,
    duration_ms: Date.now() - startMs,
    ...extra,
  });
}

function createToolRunner(resolveRepoRoot, err) {
  return async function runTool(toolName, handler) {
    const startMs = Date.now();
    const repoRoot = resolveRepoRoot();
    try {
      const result = await handler(repoRoot);
      const metrics = result?._meta?.antlia_metrics || {};
      recordToolDuration(repoRoot, toolName, startMs, result?.isError ? "error" : "ok", metrics);
      return result;
    } catch (e) {
      recordToolDuration(repoRoot, toolName, startMs, "error", { error: e.message });
      return err(e.message);
    }
  };
}

module.exports = { recordToolDuration, createToolRunner };
