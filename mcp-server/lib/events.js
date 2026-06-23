/**
 * Lightweight Antlia event logging for MCP tools.
 *
 * Enabled only when ANTLIA_HOOKS=1. Events are JSONL records written under
 * .antlia/ so they can be viewed by the existing dashboard.
 */
const fs = require("fs");
const path = require("path");

function eventDate() {
  return new Date().toISOString().slice(0, 10);
}

function recordEvent(repoRoot, event) {
  if (process.env.ANTLIA_HOOKS !== "1" || !repoRoot) return;
  try {
    const antliaDir = path.join(repoRoot, ".antlia");
    fs.mkdirSync(antliaDir, { recursive: true });
    const eventPath = path.join(antliaDir, `events-${eventDate()}.jsonl`);
    const record = {
      ts: new Date().toISOString(),
      source: "mcp",
      ...event,
    };
    fs.appendFileSync(eventPath, JSON.stringify(record) + "\n");
  } catch (e) {
    console.error(`[antlia] event write failed: ${e.message}`);
  }
}

module.exports = { recordEvent };
