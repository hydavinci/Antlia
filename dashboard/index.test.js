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
  vm.runInContext(`${match[1]}\nthis.__dashboardTest = { pairEvents, getFiltered, buildSearchText };`, context);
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
