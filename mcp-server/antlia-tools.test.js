/**
 * Tests for antlia-tools.js pure utility functions.
 *
 * Run: node --test mcp-server/antlia-tools.test.js
 * (Requires Node.js >= 18 for built-in test runner)
 */
const { describe, it } = require("node:test");
const assert = require("node:assert/strict");

// Require exports from the MCP server module
const {
  classifyPlatform,
  detectPlatform,
  getConfigValue,
  loadConfig,
  safeReadItems,
  buildUrl,
  buildRelativePath,
} = require("./antlia-tools.js");

// ---------------------------------------------------------------------------
// classifyPlatform
// ---------------------------------------------------------------------------

describe("classifyPlatform", () => {
  it("returns true when item has no platform values (conservative include)", () => {
    assert.equal(classifyPlatform({}, "windows"), true);
    assert.equal(classifyPlatform({ platform: {} }, "linux"), true);
    assert.equal(classifyPlatform({ platform: { value: [] } }, "mac"), true);
  });

  it("returns true when platform matches current", () => {
    const item = { platform: { value: ["Windows_x64"] } };
    assert.equal(classifyPlatform(item, "windows"), true);
  });

  it("returns false when platform does not match current", () => {
    const item = { platform: { value: ["Mac_arm64"] } };
    assert.equal(classifyPlatform(item, "windows"), false);
  });

  it("handles multiple platform values", () => {
    const item = { platform: { value: ["Windows_x64", "Mac_x64"] } };
    assert.equal(classifyPlatform(item, "windows"), true);
    assert.equal(classifyPlatform(item, "mac"), true);
    assert.equal(classifyPlatform(item, "linux"), false);
  });

  it("is case-insensitive", () => {
    const item = { platform: { value: ["WINDOWS_X64"] } };
    assert.equal(classifyPlatform(item, "windows"), true);
  });

  it("maps chromeos to linux", () => {
    const item = { platform: { value: ["ChromeOS_x64"] } };
    assert.equal(classifyPlatform(item, "linux"), true);
    assert.equal(classifyPlatform(item, "windows"), false);
  });

  it("maps macos prefix to mac", () => {
    const item = { platform: { value: ["macOS_arm64"] } };
    assert.equal(classifyPlatform(item, "mac"), true);
  });

  it("returns false for unrecognized platform values", () => {
    const item = { platform: { value: ["UnknownOS_xyz"] } };
    assert.equal(classifyPlatform(item, "windows"), false);
    assert.equal(classifyPlatform(item, "linux"), false);
  });
});

// ---------------------------------------------------------------------------
// detectPlatform
// ---------------------------------------------------------------------------

describe("detectPlatform", () => {
  it("returns a valid canonical platform name", () => {
    const platform = detectPlatform();
    assert.ok(
      ["windows", "mac", "linux"].includes(platform),
      `Expected canonical name, got: ${platform}`
    );
  });

  it("returns consistent results (cached)", () => {
    assert.equal(detectPlatform(), detectPlatform());
  });
});

// ---------------------------------------------------------------------------
// loadConfig / getConfigValue
// ---------------------------------------------------------------------------

describe("loadConfig", () => {
  it("loads antlia-config.json successfully", () => {
    const config = loadConfig();
    assert.ok(config, "Config should not be null");
    assert.ok(config.api, "Config should have api section");
    assert.ok(config.authentication, "Config should have authentication section");
  });

  it("returns cached config on subsequent calls", () => {
    const config1 = loadConfig();
    const config2 = loadConfig();
    assert.equal(config1, config2, "Should return same cached object");
  });
});

describe("getConfigValue", () => {
  it("resolves dot-path to nested config values", () => {
    const adoResource = getConfigValue("authentication.aad.resourceIds.ado");
    assert.ok(adoResource, "ADO resource ID should exist");
    assert.match(adoResource, /^[0-9a-f-]+$/, "Should be a GUID");
  });

  it("returns undefined for non-existent paths", () => {
    const result = getConfigValue("nonexistent.path.here");
    assert.equal(result, undefined);
  });

  it("resolves top-level keys", () => {
    const api = getConfigValue("api");
    assert.ok(api, "api section should exist");
    assert.ok(api.endpoints, "api.endpoints should exist");
  });
});

// ---------------------------------------------------------------------------
// URL helpers
// ---------------------------------------------------------------------------

describe("URL helpers", () => {
  it("preserves path components from the base URL", () => {
    const url = buildUrl("https://dev.azure.com/microsoft/Edge", "/_apis/build/builds", {
      buildIds: "1,2",
      "api-version": "7.1",
    });
    assert.equal(
      url,
      "https://dev.azure.com/microsoft/Edge/_apis/build/builds?buildIds=1%2C2&api-version=7.1"
    );
  });

  it("encodes relative query parameters", () => {
    const path = buildRelativePath("api/editable/set", {
      key: "target;foo.obj",
      value: "user alias",
    });
    assert.equal(path, "api/editable/set?key=target%3Bfoo.obj&value=user+alias");
  });
});

// ---------------------------------------------------------------------------
// safeReadItems
// ---------------------------------------------------------------------------

describe("safeReadItems", () => {
  const fs = require("fs");
  const os = require("os");
  const path = require("path");

  it("returns empty array for non-existent file", () => {
    const result = safeReadItems("/nonexistent/path/file.json");
    assert.deepEqual(result, []);
  });

  it("returns empty array for empty file", () => {
    const tmpFile = path.join(os.tmpdir(), `antlia-test-empty-${Date.now()}.json`);
    fs.writeFileSync(tmpFile, "");
    try {
      assert.deepEqual(safeReadItems(tmpFile), []);
    } finally {
      fs.unlinkSync(tmpFile);
    }
  });

  it("returns empty array for JSON without items key", () => {
    const tmpFile = path.join(os.tmpdir(), `antlia-test-noitems-${Date.now()}.json`);
    fs.writeFileSync(tmpFile, '{"data": [1, 2]}');
    try {
      assert.deepEqual(safeReadItems(tmpFile), []);
    } finally {
      fs.unlinkSync(tmpFile);
    }
  });

  it("returns items array from valid JSON", () => {
    const tmpFile = path.join(os.tmpdir(), `antlia-test-valid-${Date.now()}.json`);
    fs.writeFileSync(tmpFile, '{"items": [{"id": 1}, {"id": 2}]}');
    try {
      const result = safeReadItems(tmpFile);
      assert.equal(result.length, 2);
      assert.equal(result[0].id, 1);
    } finally {
      fs.unlinkSync(tmpFile);
    }
  });

  it("returns empty array for invalid JSON", () => {
    const tmpFile = path.join(os.tmpdir(), `antlia-test-invalid-${Date.now()}.json`);
    fs.writeFileSync(tmpFile, "{not valid json");
    try {
      assert.deepEqual(safeReadItems(tmpFile), []);
    } finally {
      fs.unlinkSync(tmpFile);
    }
  });

  it("returns empty array when items is not an array", () => {
    const tmpFile = path.join(os.tmpdir(), `antlia-test-notarray-${Date.now()}.json`);
    fs.writeFileSync(tmpFile, '{"items": "not an array"}');
    try {
      assert.deepEqual(safeReadItems(tmpFile), []);
    } finally {
      fs.unlinkSync(tmpFile);
    }
  });
});
