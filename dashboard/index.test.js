"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function createElementStub(id) {
  return {
    id,
    value: "",
    checked: false,
    style: {},
    classList: {
      add() {},
      remove() {},
      contains() { return false; },
    },
    addEventListener() {},
  };
}

function loadDashboardContext() {
  const html = fs.readFileSync(path.join(__dirname, "index.html"), "utf8");
  const match = html.match(/<script>([\s\S]*)<\/script>/);
  assert.ok(match, "dashboard script should exist");

  const elements = new Map();
  for (const id of [
    "dropZone",
    "fileInput",
    "filterType",
    "filterSearch",
    "hideSmall",
    "slowThreshold",
    "detailPanel",
    "dashboard",
    "controls",
    "summary",
    "bottleneckBar",
    "waterfallContainer",
  ]) {
    elements.set(id, createElementStub(id));
  }
  elements.get("filterType").value = "all";
  elements.get("slowThreshold").value = "5000";

  const document = {
    getElementById(id) {
      return elements.get(id) || createElementStub(id);
    },
    createElement() {
      return {
        _text: "",
        set textContent(value) {
          this._text = String(value);
          this.innerHTML = this._text
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
        },
        get textContent() {
          return this._text;
        },
        innerHTML: "",
      };
    },
    querySelectorAll() {
      return [];
    },
    querySelector() {
      return null;
    },
  };

  const context = {
    alert() {},
    console,
    document,
    setTimeout,
    ANTLIA_DASHBOARD_DATA: undefined,
  };
  vm.createContext(context);
  vm.runInContext(`${match[1]}\nthis.__dashboardTest = { pairEvents, getFiltered, buildSearchText, computeSessionStats, handleFiles };`, context);
  return { context, elements };
}

test("dashboard script pairs events and marks non-command failures", () => {
  const { context } = loadDashboardContext();
  const sample = [
    { phase: "pre", type: "COMMAND", tool: "shell", command: "npm test", epoch: 1000 },
    { phase: "post", type: "COMMAND", tool: "shell", command: "npm test", epoch: 1200, exitCode: "0" },
    { phase: "pre", type: "MCP", tool: "botmail", inputKeys: "storage_key", epoch: 2000 },
    { phase: "post", type: "MCP", tool: "botmail", status: "error", result: "Error: timeout", epoch: 7800 },
  ];

  vm.runInContext(`rawEvents = ${JSON.stringify(sample)}; pairEvents(); this.__paired = paired;`, context);

  assert.equal(context.__paired.length, 2);
  assert.equal(context.__paired[0].failed, false);
  assert.equal(context.__paired[1].failed, true);
  assert.equal(context.__paired[1].durationMs, 5800);
  assert.match(context.__paired[1]._searchText, /storage_key/);
});

test("dashboard search uses precomputed search text", () => {
  const { context, elements } = loadDashboardContext();
  const sample = [
    { phase: "pre", type: "SUBAGENT", tool: "agent", agent: "reviewer", description: "Inspect UI", epoch: 1000 },
    { phase: "post", type: "SUBAGENT", tool: "agent", agent: "reviewer", status: "ok", result: "done", epoch: 2000 },
    { phase: "pre", type: "COMMAND", tool: "shell", command: "npm test", epoch: 3000 },
    { phase: "post", type: "COMMAND", tool: "shell", command: "npm test", exitCode: "0", epoch: 3300 },
  ];

  elements.get("filterSearch").value = "reviewer";
  vm.runInContext(`rawEvents = ${JSON.stringify(sample)}; pairEvents(); this.__filtered = getFiltered();`, context);

  assert.equal(context.__filtered.length, 1);
  assert.equal(context.__filtered[0].type, "SUBAGENT");
});

test("dashboard computes session-level stats for failures, pending work, and type averages", () => {
  const { context } = loadDashboardContext();
  const sample = [
    { phase: "pre", type: "COMMAND", tool: "shell", command: "npm test", epoch: 1000 },
    { phase: "post", type: "COMMAND", tool: "shell", command: "npm test", epoch: 1300, exitCode: "0" },
    { phase: "pre", type: "SUBAGENT", tool: "agent", agent: "builder", epoch: 1500 },
    { phase: "post", type: "SUBAGENT", tool: "agent", agent: "builder", epoch: 7500, status: "ok" },
    { phase: "pre", type: "MCP", tool: "antlia_poll", epoch: 8000 },
    { phase: "post", type: "MCP", tool: "antlia_poll", epoch: 9000, status: "error" },
    { phase: "pre", type: "MCP", tool: "antlia_refresh_tokens", epoch: 10000 },
  ];

  vm.runInContext(`
    rawEvents = ${JSON.stringify(sample)};
    pairEvents();
    this.__stats = computeSessionStats(paired, 5000);
  `, context);

  assert.equal(context.__stats.totalOps, 4);
  assert.equal(context.__stats.pending, 1);
  assert.equal(context.__stats.failures, 1);
  assert.equal(context.__stats.slow.count, 1);
  assert.equal(context.__stats.byType.SUBAGENT.avgMs, 6000);
  assert.equal(context.__stats.byType.MCP.failures, 1);
});

test("dashboard preserves file sessions and computes per-session stats", async () => {
  const { context } = loadDashboardContext();
  context.__files = [
    {
      name: "session-a.jsonl",
      text: async () => [
        JSON.stringify({ phase: "pre", type: "COMMAND", tool: "shell", command: "npm test", epoch: 1000 }),
        JSON.stringify({ phase: "post", type: "COMMAND", tool: "shell", command: "npm test", epoch: 1300, exitCode: "0" }),
      ].join("\n"),
    },
    {
      name: "session-b.jsonl",
      text: async () => [
        JSON.stringify({ phase: "pre", type: "MCP", tool: "antlia_poll", epoch: 2000 }),
        JSON.stringify({ phase: "post", type: "MCP", tool: "antlia_poll", epoch: 6000, status: "ok" }),
      ].join("\n"),
    },
  ];

  await vm.runInContext("handleFiles(__files)", context);
  vm.runInContext("this.__paired = paired; this.__stats = computeSessionStats(paired, 1000);", context);

  assert.equal(context.__paired[0].session, "session-a.jsonl");
  assert.equal(context.__paired[1].session, "session-b.jsonl");
  assert.equal(context.__stats.sessionCount, 2);
  assert.equal(context.__stats.bySession["session-a.jsonl"].durationMs, 300);
  assert.equal(context.__stats.bySession["session-b.jsonl"].slow, 1);
});
