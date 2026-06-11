/**
 * Shared helpers: file I/O and MCP response formatting.
 */
const fs = require("fs");

function safeReadItems(filePath) {
  try {
    const content = fs.readFileSync(filePath, "utf8").trim();
    if (!content) return [];
    const parsed = JSON.parse(content);
    if (!parsed || !parsed.items) return [];
    return Array.isArray(parsed.items) ? parsed.items : [];
  } catch {
    return [];
  }
}

function ok(data) {
  return { content: [{ type: "text", text: JSON.stringify(data) }] };
}

function err(message) {
  return {
    content: [{ type: "text", text: JSON.stringify({ error: message }) }],
    isError: true,
  };
}

module.exports = { safeReadItems, ok, err };
