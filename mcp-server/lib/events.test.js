const { describe, it, beforeEach, afterEach } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs");
const os = require("os");
const path = require("path");

const { recordEvent } = require("./events");
const { createToolRunner } = require("./tool-runner");

function makeRepoRoot() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "antlia-events-"));
}

describe("events", () => {
  let repoRoot;
  let oldHooks;

  beforeEach(() => {
    repoRoot = makeRepoRoot();
    oldHooks = process.env.ANTLIA_HOOKS;
  });

  afterEach(() => {
    if (oldHooks === undefined) delete process.env.ANTLIA_HOOKS;
    else process.env.ANTLIA_HOOKS = oldHooks;
    fs.rmSync(repoRoot, { recursive: true, force: true });
  });

  it("does not write events unless ANTLIA_HOOKS is enabled", () => {
    delete process.env.ANTLIA_HOOKS;

    recordEvent(repoRoot, { kind: "tool", tool: "antlia_poll", status: "ok" });

    assert.equal(fs.existsSync(path.join(repoRoot, ".antlia")), false);
  });

  it("writes JSONL events under .antlia when enabled", () => {
    process.env.ANTLIA_HOOKS = "1";

    recordEvent(repoRoot, {
      kind: "tool",
      tool: "antlia_poll",
      status: "ok",
      duration_ms: 12,
    });

    const eventDir = path.join(repoRoot, ".antlia");
    const files = fs.readdirSync(eventDir).filter((name) => /^events-\d{4}-\d{2}-\d{2}\.jsonl$/.test(name));
    assert.equal(files.length, 1);

    const lines = fs.readFileSync(path.join(eventDir, files[0]), "utf8").trim().split("\n");
    assert.equal(lines.length, 1);
    const event = JSON.parse(lines[0]);
    assert.equal(event.source, "mcp");
    assert.equal(event.kind, "tool");
    assert.equal(event.tool, "antlia_poll");
    assert.equal(event.status, "ok");
    assert.equal(event.duration_ms, 12);
    assert.ok(event.ts);
  });

  it("records MCP response metrics from tool metadata", async () => {
    process.env.ANTLIA_HOOKS = "1";
    const runTool = createToolRunner(
      () => repoRoot,
      (message) => ({ content: [{ type: "text", text: JSON.stringify({ error: message }) }], isError: true })
    );

    await runTool("antlia_poll", async () => ({
      content: [{ type: "text", text: "{}" }],
      _meta: { antlia_metrics: { ado_cache_hits: 2, ado_cache_misses: 1 } },
    }));

    const eventDir = path.join(repoRoot, ".antlia");
    const [file] = fs.readdirSync(eventDir).filter((name) => /^events-\d{4}-\d{2}-\d{2}\.jsonl$/.test(name));
    const event = JSON.parse(fs.readFileSync(path.join(eventDir, file), "utf8").trim());
    assert.equal(event.ado_cache_hits, 2);
    assert.equal(event.ado_cache_misses, 1);
  });
});
