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

function withMeta(response, meta) {
  if (meta && Object.keys(meta).length) {
    response._meta = meta;
  }
  return response;
}

function ok(data, meta = {}) {
  return withMeta({ content: [{ type: "text", text: JSON.stringify(data) }] }, meta);
}

function err(message, meta = {}) {
  return withMeta({
    content: [{ type: "text", text: JSON.stringify({ error: message }) }],
    isError: true,
  }, meta);
}

module.exports = { safeReadItems, ok, err };
