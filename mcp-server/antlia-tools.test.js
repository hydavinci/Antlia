/**
 * Tests for antlia-tools.js pure utility functions.
 *
 * Run: node --test mcp-server/antlia-tools.test.js
 * (Requires Node.js >= 18 for built-in test runner)
 */
const { describe, it } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs");
const os = require("os");
const path = require("path");

// Require exports from the MCP server module
const {
  classifyPlatform,
  detectPlatform,
  getConfigValue,
  loadConfig,
  resolveRepoRoot,
  resetRepoRootForTests,
  safeReadItems,
  buildUrl,
  buildRelativePath,
  collectBuildIds,
  makeAssignmentMap,
  getAssignment,
  classifyPumpItem,
  buildSortedPatterns,
  extractTargetHint,
  validatePullResultContract,
  buildUnassignedQueue,
  summarizeClassifiedItems,
  normalizeAdoDefCache,
  serializeAdoDefCache,
  runAntliaInitAndPoll,
  runAntliaPoll,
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

describe("resolveRepoRoot", () => {
  it("prefers REPO_ROOT over the MCP server working directory", () => {
    const oldRepoRoot = process.env.REPO_ROOT;
    const repoRoot = fs.mkdtempSync(path.join(os.tmpdir(), "antlia-repo-root-"));

    try {
      process.env.REPO_ROOT = repoRoot;
      resetRepoRootForTests();

      assert.equal(resolveRepoRoot(), path.resolve(repoRoot));
    } finally {
      if (oldRepoRoot === undefined) delete process.env.REPO_ROOT;
      else process.env.REPO_ROOT = oldRepoRoot;
      resetRepoRootForTests();
      fs.rmSync(repoRoot, { recursive: true, force: true });
    }
  });

  it("does not treat the plugin checkout as the runtime repo without REPO_ROOT", () => {
    const oldRepoRoot = process.env.REPO_ROOT;
    const oldCwd = process.cwd();

    try {
      delete process.env.REPO_ROOT;
      process.chdir(path.resolve(__dirname, ".."));
      resetRepoRootForTests();

      assert.equal(resolveRepoRoot(), null);
    } finally {
      process.chdir(oldCwd);
      if (oldRepoRoot === undefined) delete process.env.REPO_ROOT;
      else process.env.REPO_ROOT = oldRepoRoot;
      resetRepoRootForTests();
    }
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
    const url = buildUrl("https://dev.azure.com/organization/project", "/_apis/build/builds", {
      buildIds: "1,2",
      "api-version": "7.1",
    });
    assert.equal(
      url,
      "https://dev.azure.com/organization/project/_apis/build/builds?buildIds=1%2C2&api-version=7.1"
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

// ---------------------------------------------------------------------------
// antlia_poll pure helpers
// ---------------------------------------------------------------------------

describe("poll classification helpers", () => {
  it("collectBuildIds returns unique numeric build ids across item groups", () => {
    assert.deepEqual(
      collectBuildIds(
        [{ buildId: 100 }, { buildId: "101" }, { buildId: "abc" }],
        [{ buildId: "100" }, { buildId: "" }, {}]
      ),
      ["100", "101"]
    );
  });

  it("makeAssignmentMap normalizes keys and preserves assignee metadata", () => {
    const map = makeAssignmentMap([
      { key: "Target;Foo", value: "owner", fullName: "Owner Name" },
      { key: "", value: "ignored" },
      { value: "missing-key" },
    ]);

    assert.deepEqual(map, {
      "target;foo": {
        assigned_to: "owner",
        assigned_to_full_name: "Owner Name",
      },
    });
  });

  it("getAssignment distinguishes unassigned, self, and other", () => {
    const map = makeAssignmentMap([
      { key: "self", value: "me", fullName: "Me" },
      { key: "other", value: "you", fullName: "You" },
    ]);

    assert.equal(getAssignment("missing", map, "me").assignment_status, "unassigned");
    assert.equal(getAssignment("self", map, "me").assignment_status, "assigned-self");
    assert.equal(getAssignment("other", map, "me").assignment_status, "assigned-other");
  });

  it("classifyPumpItem merges pipeline, platform, and assignment data", () => {
    const classified = classifyPumpItem(
      {
        uniqueLookup: "Target;Foo",
        description: "compile failure",
        buildId: 42,
        platform: { value: ["Windows_x64"] },
      },
      {
        buildIdToDef: { "42": "900" },
        defMap: { "900": "Blocking" },
        assignmentMap: makeAssignmentMap([{ key: "target;foo", value: "owner" }]),
        userAlias: "me",
        currentPlatform: "windows",
        errorCategories: { missing_include: ["compile failure"] },
      }
    );

    assert.deepEqual(classified, {
      uniqueLookup: "Target;Foo",
      uniqueLookupNormalized: "target;foo",
      description: "compile failure",
      buildId: "42",
      pipeline_group: "Blocking",
      platform_match: true,
      build_target_hint: {
        target: "Foo",
        error: "compile failure",
        error_category: "missing_include",
      },
      assigned_to: "owner",
      assigned_to_full_name: "",
      assignment_status: "assigned-other",
    });
  });

  it("extractTargetHint matches Python fixture behavior", () => {
    const fixture = JSON.parse(
      fs.readFileSync(path.join(__dirname, "..", "tests", "fixtures", "classify_pull_result_fixture.json"), "utf8")
    );
    const sortedPatterns = buildSortedPatterns(fixture.errorCategories);

    const actual = fixture.items.map((item) => ({
      uniqueLookupNormalized: item.uniqueLookup.toLowerCase(),
      build_target_hint: extractTargetHint(item, fixture.errorCategories, sortedPatterns),
    }));

    assert.deepEqual(actual, fixture.expectedHints);
  });

  it("validatePullResultContract rejects missing workflow-critical fields", () => {
    const result = {
      platform: "windows",
      fetched_at: "2026-06-24T10:30:00Z",
      build_breaks: [
        {
          uniqueLookup: "Build;Toolbar_View.obj",
          uniqueLookupNormalized: "build;toolbar_view.obj",
          description: "compile failure",
          buildId: "42",
          pipeline_group: "Blocking",
          platform_match: true,
          build_target_hint: {
            target: "toolbar_view.obj",
            error: "compile failure",
            error_category: "unknown",
          },
        },
      ],
      test_failures: [],
    };

    assert.equal(validatePullResultContract(result), "");
    delete result.build_breaks[0].build_target_hint;
    assert.match(validatePullResultContract(result), /build_breaks\[0\]\.build_target_hint/);
  });

  it("buildUnassignedQueue filters assigned/non-platform matches and sorts by priority", () => {
    const queue = buildUnassignedQueue(
      [
        {
          uniqueLookup: "bb-unknown",
          description: "unknown",
          pipeline_group: "Unknown",
          platform_match: true,
          assignment_status: "unassigned",
        },
        {
          uniqueLookup: "bb-incremental",
          description: "incremental",
          pipeline_group: "Incremental PumpCI",
          platform_match: true,
          assignment_status: "unassigned",
        },
        {
          uniqueLookup: "bb-assigned",
          description: "assigned",
          pipeline_group: "Blocking",
          platform_match: true,
          assignment_status: "assigned-other",
        },
      ],
      [
        {
          uniqueLookup: "tf-blocking",
          description: "test",
          pipeline_group: "Blocking",
          platform_match: true,
          assignment_status: "unassigned",
        },
        {
          uniqueLookup: "tf-other-platform",
          description: "wrong platform",
          pipeline_group: "Incremental PumpCI",
          platform_match: false,
          assignment_status: "unassigned",
        },
      ]
    );

    assert.deepEqual(
      queue.map((item) => item.uniqueLookup),
      ["bb-incremental", "bb-unknown", "tf-blocking"]
    );
    assert.deepEqual(queue.map((item) => item.type), [
      "build_break",
      "build_break",
      "test_failure",
    ]);
  });

  it("summarizeClassifiedItems counts assignment, pipeline, and platform groups", () => {
    assert.deepEqual(
      summarizeClassifiedItems([
        {
          assignment_status: "unassigned",
          pipeline_group: "Blocking",
          platform_match: true,
        },
        {
          assignment_status: "assigned-self",
          pipeline_group: "Blocking",
          platform_match: true,
        },
        {
          assignment_status: "unassigned",
          pipeline_group: "Unknown",
          platform_match: false,
        },
      ]),
      {
        total: 3,
        platform_match: 2,
        platform_mismatch: 1,
        by_assignment_status: {
          unassigned: 2,
          "assigned-self": 1,
        },
        by_pipeline_group: {
          Blocking: 2,
          Unknown: 1,
        },
      }
    );
  });

  it("runAntliaPoll fetches, classifies, records metrics, and writes full pull_result", async () => {
    const repoRoot = fs.mkdtempSync(path.join(os.tmpdir(), "antlia-poll-"));
    const requestedUrls = [];
    const cacheEntries = { "102": "901" };
    const fakeCache = {
      has(buildId) { return Object.prototype.hasOwnProperty.call(cacheEntries, buildId); },
      get(buildId) { return cacheEntries[buildId]; },
      set(buildId, defId) { cacheEntries[String(buildId)] = String(defId); },
      persistCalled: false,
      persist() { this.persistCalled = true; },
    };

    try {
      const result = await runAntliaPoll(
        {
          pr_id: "123",
          ado_token: "ado-token",
          pump_token: "pump-token",
          user_alias: "me",
        },
        {
          repoRoot,
          config: {
            api: {
              endpoints: {
                pumpui: { baseUrl: "https://pump.example" },
                ado: { baseUrl: "https://ado.example/org/project", apiVersion: "7.1" },
              },
            },
            errorClassification: {
              categories: { missing_include: ["cannot open include file"] },
            },
          },
          defMap: { "900": "Blocking", "901": "Incremental PumpCI" },
          adoDefCache: fakeCache,
          detectPlatform: () => "windows",
          now: () => new Date("2026-06-24T10:30:00Z"),
          httpsGet: async (url) => {
            requestedUrls.push(url);
            if (url.includes("active-build-break-items")) {
              return {
                items: [{
                  uniqueLookup: "Build;foo.obj",
                  description: "fatal error C1083: cannot open include file",
                  buildId: 101,
                  platform: { value: ["Windows_x64"] },
                }],
              };
            }
            if (url.includes("active-test-failure-items")) {
              return {
                items: [{
                  uniqueLookup: "Test;browser_tests.exe",
                  description: "assertion failed",
                  buildId: 102,
                  platform: { value: ["Windows_x64"] },
                }],
              };
            }
            if (url.includes("/_apis/build/builds")) {
              assert.match(url, /buildIds=101/);
              assert.doesNotMatch(url, /102/);
              return { value: [{ id: 101, definition: { id: 900 } }] };
            }
            throw new Error(`unexpected URL: ${url}`);
          },
          pumpGet: async (urlPath) => {
            assert.match(urlPath, /api\/editable\/assignment/);
            return [{ key: "Build;foo.obj", value: "owner", fullName: "Owner Name" }];
          },
        }
      );

      assert.equal(result.isError, undefined);
      assert.deepEqual(result._meta.antlia_metrics, {
        build_breaks_count: 1,
        test_failures_count: 1,
        build_ids_total: 2,
        ado_cache_hits: 1,
        ado_cache_misses: 1,
        assignment_lookup_status: "ok",
        assignment_items: 1,
      });
      assert.equal(fakeCache.persistCalled, true);
      assert.ok(requestedUrls.some((url) => url.includes("active-build-break-items")));

      const payload = JSON.parse(result.content[0].text);
      assert.equal(payload.fetched_at, "2026-06-24T10:30:00.000Z");
      assert.equal(payload.summary.build_breaks.total, 1);
      assert.equal(payload.build_breaks[0].assignment_status, "assigned-other");
      assert.equal(payload.test_failures[0].pipeline_group, "Incremental PumpCI");

      const full = JSON.parse(
        fs.readFileSync(path.join(repoRoot, ".antlia", "pull_result.json"), "utf8")
      );
      assert.equal(full.build_breaks[0].uniqueLookupNormalized, "build;foo.obj");
      assert.deepEqual(full.build_breaks[0].raw.uniqueLookup, "Build;foo.obj");
      assert.equal(full.fetch_errors.build_breaks, undefined);
    } finally {
      fs.rmSync(repoRoot, { recursive: true, force: true });
    }
  });

  it("runAntliaInitAndPoll resolves identity, branch, and poll data in one call", async () => {
    const repoRoot = fs.mkdtempSync(path.join(os.tmpdir(), "antlia-init-poll-"));
    const cacheEntries = {};
    const fakeCache = {
      has(buildId) { return Object.prototype.hasOwnProperty.call(cacheEntries, buildId); },
      get(buildId) { return cacheEntries[buildId]; },
      set(buildId, defId) { cacheEntries[String(buildId)] = String(defId); },
      persist() {},
    };

    try {
      const result = await runAntliaInitAndPoll(
        { pr_id: "123" },
        {
          repoRoot,
          config: {
            authentication: {
              tokenRefreshThresholdMinutes: 45,
              tokenFileCacheTtlSeconds: 600,
              aad: { resourceIds: { ado: "ado-resource", pumpui: "pump-resource" } },
            },
            api: {
              git: { repoName: "chromium.src" },
              endpoints: {
                pumpui: { baseUrl: "https://pump.example" },
                ado: { baseUrl: "https://ado.example/org/project", apiVersion: "7.1" },
              },
            },
            errorClassification: { categories: {} },
          },
          defMap: { "900": "Blocking" },
          adoDefCache: fakeCache,
          detectPlatform: () => "windows",
          now: () => new Date("2026-06-24T10:30:00Z"),
          loadIdentity: async () => ({
            ado_token: "ado-token",
            pump_token: "pump-token",
            user_alias: "me",
            token_sources: { ado: "cache", pump: "cache", user_alias: "cache" },
          }),
          httpsGet: async (url) => {
            if (url.includes("/pullRequests/123")) {
              return {
                sourceRefName: "refs/heads/users/me/feature",
                title: "Fix feature",
                createdBy: { displayName: "Author Name" },
              };
            }
            if (url.includes("active-build-break-items")) {
              return {
                items: [{
                  uniqueLookup: "Build;foo.obj",
                  description: "compile failed",
                  buildId: 101,
                  platform: { value: ["Windows_x64"] },
                }],
              };
            }
            if (url.includes("active-test-failure-items")) {
              return { items: [] };
            }
            if (url.includes("/_apis/build/builds")) {
              return { value: [{ id: 101, definition: { id: 900 } }] };
            }
            throw new Error(`unexpected URL: ${url}`);
          },
          pumpGet: async () => [],
        }
      );

      assert.equal(result.isError, undefined);
      assert.equal(result._meta.antlia_metrics.build_breaks_count, 1);
      const payload = JSON.parse(result.content[0].text);
      assert.equal(payload.branch, "users/me/feature");
      assert.equal(payload.pr_title, "Fix feature");
      assert.equal(payload.pr_author, "Author Name");
      assert.equal(payload.token_sources.ado, "cache");
      assert.equal(payload.summary.build_breaks.total, 1);
      assert.equal(payload.build_breaks[0].pipeline_group, "Blocking");
      assert.ok(fs.existsSync(path.join(repoRoot, ".antlia", "pull_result.json")));
    } finally {
      fs.rmSync(repoRoot, { recursive: true, force: true });
    }
  });
});

describe("ADO definition cache helpers", () => {
  it("normalizes legacy flat ADO definition caches", () => {
    assert.deepEqual(
      normalizeAdoDefCache({
        "100": "200",
        "101": 201,
        bad: "ignored",
      }),
      {
        "100": "200",
        "101": "201",
      }
    );
  });

  it("normalizes versioned ADO definition cache envelopes", () => {
    assert.deepEqual(
      normalizeAdoDefCache({
        version: 1,
        entries: {
          "100": { definition_id: 200, cached_at: "old" },
          "101": { definition_id: "201" },
        },
      }),
      {
        "100": "200",
        "101": "201",
      }
    );
  });

  it("serializes ADO definition caches with versioned metadata", () => {
    const serialized = serializeAdoDefCache({ "100": 200 });

    assert.equal(serialized.version, 1);
    assert.ok(serialized.updated_at);
    assert.deepEqual(serialized.entries, {
      "100": { definition_id: "200" },
    });
  });
});
