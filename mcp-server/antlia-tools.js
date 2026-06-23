/**
 * antlia-tools.js — MCP server for Antlia pump automation
 *
 * Provides 5 tools:
 *   antlia_poll            — Fetch build breaks + test failures from PumpUI
 *   antlia_init_session    — Fetch AAD tokens + resolve PR branch
 *   antlia_refresh_tokens  — Re-fetch expired tokens
 *   antlia_check_assignment — Check/self-assign a PumpUI issue
 *   antlia_check_test_disabled — Check if test already disabled
 *
 * All config is read from tools/antlia-config.json (no hardcoded URLs).
 * Output is written to ${REPO_ROOT}/.antlia/ (not ~/.pump/).
 */

const { McpServer } = require("@modelcontextprotocol/sdk/server/mcp.js");
const { StdioServerTransport } = require("@modelcontextprotocol/sdk/server/stdio.js");
const { z } = require("zod");
const { exec } = require("child_process");
const { promisify } = require("util");
const fs = require("fs");
const path = require("path");

const execAsync = promisify(exec);

const {
  PLUGIN_ROOT,
  loadConfig,
  getConfigValue,
  resolveRepoRoot,
  resetRepoRootForTests,
  detectPlatform,
  classifyPlatform,
} = require("./lib/config");
const { httpsGet, pumpGet, pumpPost } = require("./lib/http");
const { safeReadItems, ok, err } = require("./lib/helpers");
const { recordEvent } = require("./lib/events");
const { getAccessToken, getUserAlias } = require("./lib/token-cache");

const server = new McpServer({ name: "antlia-tools", version: "1.0.0" });
const PrIdSchema = z.string().regex(/^\d+$/, "PR ID must be numeric");

function buildUrl(baseUrl, pathname, params = {}) {
  const url = new URL(baseUrl);
  const basePath = url.pathname.replace(/\/$/, "");
  const nextPath = String(pathname).replace(/^\/+/, "");
  url.pathname = `${basePath}/${nextPath}`;
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null) {
      url.searchParams.set(key, String(value));
    }
  }
  return url.toString();
}

function buildRelativePath(pathname, params = {}) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null) {
      search.set(key, String(value));
    }
  }
  const query = search.toString();
  return query ? `${pathname}?${query}` : pathname;
}

function collectBuildIds(...itemGroups) {
  const buildIdSet = new Set();
  for (const items of itemGroups) {
    for (const item of items || []) {
      if (item.buildId && /^\d+$/.test(String(item.buildId))) {
        buildIdSet.add(String(item.buildId));
      }
    }
  }
  return [...buildIdSet];
}

function makeAssignmentMap(assignments) {
  const assignmentMap = {};
  if (!Array.isArray(assignments)) return assignmentMap;
  for (const entry of assignments) {
    const key = (entry.key || "").toLowerCase();
    if (key) {
      assignmentMap[key] = {
        assigned_to: entry.value || "",
        assigned_to_full_name: entry.fullName || "",
      };
    }
  }
  return assignmentMap;
}

function getAssignment(uniqueLookup, assignmentMap, userAlias) {
  const entry = assignmentMap[(uniqueLookup || "").toLowerCase()];
  if (!entry || !entry.assigned_to) {
    return { assigned_to: "", assigned_to_full_name: "", assignment_status: "unassigned" };
  }
  if (userAlias && entry.assigned_to === userAlias) {
    return { ...entry, assignment_status: "assigned-self" };
  }
  return { ...entry, assignment_status: "assigned-other" };
}

function classifyPumpItem(item, options) {
  const {
    buildIdToDef,
    defMap,
    assignmentMap,
    userAlias,
    currentPlatform,
    includeRaw = false,
  } = options;
  const bid = String(item.buildId || "");
  const defId = buildIdToDef[bid] || "";
  const classified = {
    uniqueLookup: item.uniqueLookup || "",
    description: item.description || "",
    buildId: bid,
    pipeline_group: defMap[defId] || "Unknown",
    platform_match: classifyPlatform(item, currentPlatform),
    ...getAssignment(item.uniqueLookup, assignmentMap, userAlias),
  };
  return includeRaw ? { ...classified, raw: item } : classified;
}

function classifyPumpItems(items, options) {
  return (items || []).map((item) => classifyPumpItem(item, options));
}

function buildUnassignedQueue(buildBreaks, testFailures) {
  const PIPELINE_PRIORITY = {
    "Incremental PumpCI": 0,
    Blocking: 1,
    "Official Candidate Try": 2,
    Unknown: 3,
  };
  const TYPE_PRIORITY = { build_break: 0, test_failure: 1 };
  return [
    ...(buildBreaks || []).map((i) => ({ ...i, type: "build_break" })),
    ...(testFailures || []).map((i) => ({ ...i, type: "test_failure" })),
  ]
    .filter((i) => i.assignment_status === "unassigned" && i.platform_match)
    .sort((a, b) => {
      const typeDiff = (TYPE_PRIORITY[a.type] ?? 9) - (TYPE_PRIORITY[b.type] ?? 9);
      if (typeDiff !== 0) return typeDiff;
      return (PIPELINE_PRIORITY[a.pipeline_group] ?? 9) - (PIPELINE_PRIORITY[b.pipeline_group] ?? 9);
    })
    .map((i) => ({
      uniqueLookup: i.uniqueLookup,
      type: i.type,
      pipeline_group: i.pipeline_group,
      description: i.description,
    }));
}

function summarizeClassifiedItems(items) {
  const summary = {
    total: 0,
    platform_match: 0,
    platform_mismatch: 0,
    by_assignment_status: {},
    by_pipeline_group: {},
  };
  for (const item of items || []) {
    summary.total += 1;
    if (item.platform_match) summary.platform_match += 1;
    else summary.platform_mismatch += 1;
    const assignment = item.assignment_status || "unknown";
    const pipeline = item.pipeline_group || "Unknown";
    summary.by_assignment_status[assignment] =
      (summary.by_assignment_status[assignment] || 0) + 1;
    summary.by_pipeline_group[pipeline] =
      (summary.by_pipeline_group[pipeline] || 0) + 1;
  }
  return summary;
}

function recordToolDuration(repoRoot, tool, startMs, status, extra = {}) {
  recordEvent(repoRoot, {
    kind: "tool",
    tool,
    status,
    duration_ms: Date.now() - startMs,
    ...extra,
  });
}

async function runTool(toolName, handler) {
  const startMs = Date.now();
  const repoRoot = resolveRepoRoot();
  try {
    const result = await handler(repoRoot);
    recordToolDuration(repoRoot, toolName, startMs, result?.isError ? "error" : "ok");
    return result;
  } catch (e) {
    recordToolDuration(repoRoot, toolName, startMs, "error", { error: e.message });
    return err(e.message);
  }
}

async function loadIdentity(config, repoRoot, forceRefresh = false) {
  const thresholdMinutes = config.authentication.tokenRefreshThresholdMinutes || 45;
  const ttlSeconds = config.authentication.tokenFileCacheTtlSeconds || 600;
  const adoResource = config.authentication.aad.resourceIds.ado;
  const pumpResource = config.authentication.aad.resourceIds.pumpui;

  const [adoResult, pumpResult, aliasResult] = await Promise.allSettled([
    getAccessToken(adoResource, {
      repoRoot,
      execAsync,
      thresholdMinutes,
      forceRefresh,
    }),
    getAccessToken(pumpResource, {
      repoRoot,
      execAsync,
      thresholdMinutes,
      forceRefresh,
    }),
    getUserAlias({ repoRoot, execAsync, ttlSeconds }),
  ]);

  if (adoResult.status === "rejected") {
    throw new Error(`ADO token fetch failed: ${adoResult.reason?.message || "empty token"}`);
  }
  if (pumpResult.status === "rejected") {
    throw new Error(`PumpUI token fetch failed: ${pumpResult.reason?.message || "empty token"}`);
  }

  const alias = aliasResult.status === "fulfilled"
    ? aliasResult.value
    : { userAlias: "", source: "unavailable" };

  return {
    ado_token: adoResult.value.accessToken,
    pump_token: pumpResult.value.accessToken,
    user_alias: alias.userAlias,
    token_sources: {
      ado: adoResult.value.source,
      pump: pumpResult.value.source,
      user_alias: alias.source,
    },
  };
}

// ---------------------------------------------------------------------------
// In-memory ADO definition cache (persisted to disk, loaded once at startup)
// Avoids 300-800ms disk I/O per antlia_poll call on cache-hot sessions.
// ---------------------------------------------------------------------------
const ADO_DEF_CACHE_VERSION = 1;
let adoDefCache = {};
let adoDefCachePath = null;

function normalizeAdoDefCache(raw) {
  const source = raw && raw.entries && typeof raw.entries === "object" ? raw.entries : raw;
  const normalized = {};
  if (!source || typeof source !== "object" || Array.isArray(source)) return normalized;
  for (const [buildId, value] of Object.entries(source)) {
    const defId = value && typeof value === "object" ? value.definition_id : value;
    if (/^\d+$/.test(String(buildId)) && defId !== undefined && defId !== null) {
      normalized[String(buildId)] = String(defId);
    }
  }
  return normalized;
}

function serializeAdoDefCache(cache) {
  return {
    version: ADO_DEF_CACHE_VERSION,
    updated_at: new Date().toISOString(),
    entries: Object.fromEntries(
      Object.entries(cache || {}).map(([buildId, defId]) => [
        buildId,
        { definition_id: String(defId) },
      ])
    ),
  };
}

function loadAdoDefCache() {
  try {
    const repoRoot = resolveRepoRoot();
    if (repoRoot) {
      adoDefCachePath = path.join(repoRoot, ".antlia", "cache", "ado_definitions.json");
      fs.mkdirSync(path.dirname(adoDefCachePath), { recursive: true });
      adoDefCache = normalizeAdoDefCache(JSON.parse(fs.readFileSync(adoDefCachePath, "utf8")));
    }
  } catch { /* no cache yet — start empty */ }
}

function persistAdoDefCache() {
  if (!adoDefCachePath) return;
  try {
    fs.writeFileSync(adoDefCachePath, JSON.stringify(serializeAdoDefCache(adoDefCache), null, 2));
  } catch (e) {
    console.error(`[antlia] cache write failed: ${e.message}`);
  }
}

// Load cache once at startup
loadAdoDefCache();

// ---------------------------------------------------------------------------
// Tool: antlia_poll
// ---------------------------------------------------------------------------

server.tool(
  "antlia_poll",
  "Fetch current build breaks and test failures for a PR from PumpUI. " +
    "Classifies each item by pipeline group, platform, and assignment status. " +
    "Writes full result to .antlia/pull_result.json for subagent use; " +
    "returns a slim result (no raw items) to the LLM.",
  {
    pr_id: PrIdSchema.describe("PR ID"),
    ado_token: z.string().describe("ADO Bearer token"),
    pump_token: z.string().optional().describe("PumpUI Bearer token (omit to skip assignment check)"),
    user_alias: z.string().optional().describe("Current user alias (for self-assigned classification)"),
  },
  async ({ pr_id, ado_token, pump_token, user_alias }) => runTool("antlia_poll", async (repoRoot) => {
      const config = loadConfig();
      const pumpBase = config.api.endpoints.pumpui.baseUrl;
      const adoBase = config.api.endpoints.ado.baseUrl;
      const adoApiVer = config.api.endpoints.ado.apiVersion;

      if (!repoRoot) return err("Not inside a git repository.");

      const antliaDir = path.join(repoRoot, ".antlia");
      fs.mkdirSync(antliaDir, { recursive: true });

      // Fetch BB + TF lists in parallel
      const bbPath = path.join(antliaDir, "bb_items.json");
      const tfPath = path.join(antliaDir, "tf_items.json");

      const headers = {
        Authorization: `Bearer ${pump_token || ado_token}`,
        "x-sheriffui-enable-related-active-issues": "Disabled",
        "x-sheriffui-enable-min-confidence-inspect": "Enabled",
      };

      const [bbResult, tfResult] = await Promise.allSettled([
        httpsGet(
          buildUrl(pumpBase, "/api/issues/active-build-break-items", { pullRequestId: pr_id }),
          headers
        ),
        httpsGet(
          buildUrl(pumpBase, "/api/issues/active-test-failure-items", { pullRequestId: pr_id }),
          headers
        ),
      ]);

      const fetchErrors = {};
      const bbData = bbResult.status === "fulfilled" ? bbResult.value : null;
      const tfData = tfResult.status === "fulfilled" ? tfResult.value : null;
      if (bbResult.status === "rejected") {
        fetchErrors.build_breaks = bbResult.reason?.message || String(bbResult.reason);
      }
      if (tfResult.status === "rejected") {
        fetchErrors.test_failures = tfResult.reason?.message || String(tfResult.reason);
      }
      if (!bbData && !tfData) {
        return err(
          "PumpUI poll failed: " +
            `build breaks: ${fetchErrors.build_breaks || "unknown"}; ` +
            `test failures: ${fetchErrors.test_failures || "unknown"}`
        );
      }

      // Write raw items to disk for vpython3 classify_pull_result.py compatibility
      if (bbData) fs.writeFileSync(bbPath, JSON.stringify(bbData, null, 2));
      if (tfData) fs.writeFileSync(tfPath, JSON.stringify(tfData, null, 2));

      const bbItems = bbData?.items && Array.isArray(bbData.items) ? bbData.items : [];
      const tfItems = tfData?.items && Array.isArray(tfData.items) ? tfData.items : [];

      // Pipeline definition mapping
      const defMapPath = path.join(PLUGIN_ROOT, "tools", "pipeline-definition-map.json");
      let defMap = {};
      try {
        const defMapRaw = JSON.parse(fs.readFileSync(defMapPath, "utf8"));
        defMap = defMapRaw.definitionIdToFilterGroup || {};
      } catch (e) {
        return err(`Cannot read pipeline-definition-map.json: ${e.message}`);
      }

      // Collect unique build IDs for ADO definition lookup
      const uniqueBuildIds = collectBuildIds(bbItems, tfItems);

      // Use in-memory ADO definition cache (loaded at startup, avoids per-poll disk I/O)
      const uncachedIds = uniqueBuildIds.filter(bid => !adoDefCache[bid]);
      const buildIdToDef = Object.fromEntries(
        uniqueBuildIds.filter(bid => adoDefCache[bid]).map(bid => [bid, adoDefCache[bid]])
      );

      if (uncachedIds.length > 0) {
        const idsParam = uncachedIds.join(",");
        try {
          const batchData = await httpsGet(
            buildUrl(adoBase, "/_apis/build/builds", {
              buildIds: idsParam,
              "api-version": adoApiVer,
            }),
            { Authorization: `Bearer ${ado_token}` }
          );
          for (const build of batchData.value || []) {
            const bid = String(build.id || "");
            const defId = String(build.definition?.id || "");
            if (bid) {
              buildIdToDef[bid] = defId;
              adoDefCache[bid] = defId;
            }
          }
          // Persist to disk only when new entries were added
          persistAdoDefCache();
        } catch (e) {
          return err(`ADO builds batch API failed: ${e.message}`);
        }
      }

      const currentPlatform = detectPlatform();

      // Assignment lookup (parallel)
      let assignmentMap = {};
      if (pump_token) {
        try {
          const allAssignments = await pumpGet(
            buildRelativePath("api/editable/assignment", {
              issueTypes: "build_break,test_failure",
              pullRequestId: pr_id,
            }),
            pump_token
          ).catch(() => []);
          assignmentMap = makeAssignmentMap(allAssignments);
        } catch {
          // Assignment lookup is best-effort
        }
      }

      const classifyOptions = {
        buildIdToDef,
        defMap,
        assignmentMap,
        userAlias: user_alias,
        currentPlatform,
      };
      const buildBreaks = classifyPumpItems(bbItems, classifyOptions);
      const testFailures = classifyPumpItems(tfItems, classifyOptions);
      const fullBuildBreaks = buildBreaks.map((item, index) => ({ ...item, raw: bbItems[index] }));
      const fullTestFailures = testFailures.map((item, index) => ({ ...item, raw: tfItems[index] }));
      const unassignedQueue = buildUnassignedQueue(buildBreaks, testFailures);
      const summary = {
        build_breaks: summarizeClassifiedItems(buildBreaks),
        test_failures: summarizeClassifiedItems(testFailures),
      };

      // Write full result to disk
      const fullResult = {
        platform: currentPlatform,
        fetch_errors: fetchErrors,
        summary,
        build_breaks: fullBuildBreaks,
        test_failures: fullTestFailures,
      };
      fs.writeFileSync(
        path.join(antliaDir, "pull_result.json"),
        JSON.stringify(fullResult, null, 2)
      );

      // Return slim result to LLM
      return ok({
        platform: currentPlatform,
        build_breaks: buildBreaks,
        test_failures: testFailures,
        unassigned_queue: unassignedQueue,
        summary,
        fetch_errors: fetchErrors,
      });
  })
);

// ---------------------------------------------------------------------------
// Tool: antlia_init_session
// ---------------------------------------------------------------------------

server.tool(
  "antlia_init_session",
  "Fetch AAD tokens (ADO + PumpUI), resolve user alias, and resolve the PR " +
    "branch from Azure DevOps. Returns all values needed to start an Antlia session.",
  {
    pr_id: PrIdSchema.describe("PR ID"),
  },
  async ({ pr_id }) => runTool("antlia_init_session", async (repoRoot) => {
      const config = loadConfig();
      const adoBase = config.api.endpoints.ado.baseUrl;
      const adoApiVer = config.api.endpoints.ado.apiVersion;
      const repoName = config.api.git.repoName;

      let identity;
      try {
        identity = await loadIdentity(config, repoRoot);
      } catch (e) {
        return err(`${e.message}. Please run \`az login\` and try again.`);
      }

      let branch, prTitle, prAuthor;
      try {
        const prData = await httpsGet(
          buildUrl(
            adoBase,
            `/_apis/git/repositories/${encodeURIComponent(repoName)}/pullRequests/${pr_id}`,
            { "api-version": adoApiVer }
          ),
          { Authorization: `Bearer ${identity.ado_token}` }
        );
        const sourceRefName = prData.sourceRefName || "";
        branch = sourceRefName.replace(/^refs\/heads\//, "");
        prTitle = prData.title || "";
        prAuthor = (prData.createdBy && prData.createdBy.displayName) || "";
      } catch (e) {
        return err(
          `Could not resolve branch for PR #${pr_id}: ${e.message}. ` +
            "Check that the PR ID is correct and you have access."
        );
      }

      if (!branch) {
        return err(`Could not resolve branch for PR #${pr_id}. sourceRefName is missing.`);
      }

      return ok({
        ado_token: identity.ado_token,
        pump_token: identity.pump_token,
        user_alias: identity.user_alias,
        branch,
        pr_title: prTitle,
        pr_author: prAuthor,
        token_fetched_at: new Date().toISOString(),
        token_sources: identity.token_sources,
      });
  })
);

// ---------------------------------------------------------------------------
// Tool: antlia_refresh_tokens
// ---------------------------------------------------------------------------

server.tool(
  "antlia_refresh_tokens",
  "Re-fetch AAD tokens (ADO + PumpUI) when they are about to expire. Returns fresh tokens.",
  {},
  async () => runTool("antlia_refresh_tokens", async (repoRoot) => {
      const config = loadConfig();

      let identity;
      try {
        identity = await loadIdentity(config, repoRoot, true);
      } catch (e) {
        return err(`Token refresh failed: ${e.message}`);
      }

      return ok({
        ado_token: identity.ado_token,
        pump_token: identity.pump_token,
        user_alias: identity.user_alias,
        token_fetched_at: new Date().toISOString(),
        token_sources: identity.token_sources,
      });
  })
);

// ---------------------------------------------------------------------------
// Tool: antlia_check_assignment
// ---------------------------------------------------------------------------

server.tool(
  "antlia_check_assignment",
  "Check if a PumpUI issue is already assigned. If unassigned, self-assign it. " +
    "Returns the assignment status.",
  {
    pr_id: PrIdSchema.describe("PR ID"),
    issue_key: z.string().describe("Issue uniqueLookup key"),
    issue_type: z.enum(["build_break", "test_failure"]).describe("Issue type"),
    user_alias: z.string().describe("Current user alias for self-assignment"),
    pump_token: z.string().describe("PumpUI Bearer token"),
  },
  async ({ pr_id, issue_key, issue_type, user_alias, pump_token }) => runTool("antlia_check_assignment", async () => {
      let data;
      try {
        data = await pumpGet(
          buildRelativePath("api/editable/assignment", {
            issueTypes: issue_type,
            pullRequestId: pr_id,
          }),
          pump_token
        );
      } catch (e) {
        return ok({
          status: "api-error",
          notes: `Failed to reach PumpUI assignment API: ${e.message}`,
        });
      }

      const issueKeyLower = issue_key.toLowerCase();
      let assignmentStatus = "unassigned";
      let assignedTo = "";
      let assignedToFullName = "";

      if (Array.isArray(data)) {
        for (const item of data) {
          if ((item.key || "").toLowerCase() === issueKeyLower) {
            const value = item.value || "";
            if (value && value !== user_alias) {
              assignmentStatus = "assigned-other";
              assignedTo = value;
              assignedToFullName = item.fullName || "";
            } else if (value === user_alias) {
              assignmentStatus = "assigned-self";
            }
            break;
          }
        }
      }

      if (assignmentStatus === "assigned-other") {
        return ok({
          status: "skip-already-assigned",
          assigned_to: assignedTo,
          assigned_to_full_name: assignedToFullName,
        });
      }

      if (assignmentStatus === "assigned-self") {
        return ok({ status: "ok", action: "already-assigned-self" });
      }

      // Self-assign
      try {
        await pumpPost(
          buildRelativePath("api/editable/set", {
            type: "assignment",
            issueType: issue_type,
            pullRequestId: pr_id,
            key: issue_key,
            value: user_alias,
          }),
          pump_token
        );
      } catch (e) {
        return ok({
          status: "api-error",
          notes: `Failed to self-assign: ${e.message}`,
        });
      }

      return ok({ status: "ok", action: "self-assigned" });
  })
);

// ---------------------------------------------------------------------------
// Tool: antlia_check_test_disabled
// ---------------------------------------------------------------------------

server.tool(
  "antlia_check_test_disabled",
  "Check if a test failure issue has already been disabled for a PR in PumpUI.",
  {
    pr_id: PrIdSchema.describe("PR ID"),
    issue_key: z.string().describe("Issue uniqueLookup key"),
    pump_token: z.string().describe("PumpUI Bearer token"),
  },
  async ({ pr_id, issue_key, pump_token }) => runTool("antlia_check_test_disabled", async () => {
      let data;
      try {
        data = await pumpGet(
          buildRelativePath("api/editable/disableTestStatus", { pullRequestId: pr_id }),
          pump_token
        );
      } catch (e) {
        return err(`Failed to check disable status: ${e.message}`);
      }

      const issueKeyLower = issue_key.toLowerCase();
      if (Array.isArray(data)) {
        for (const item of data) {
          if ((item.key || "").toLowerCase() === issueKeyLower) {
            return ok({ status: "disabled" });
          }
        }
      }

      return ok({ status: "not_disabled" });
  })
);

// ---------------------------------------------------------------------------
// Start server
// ---------------------------------------------------------------------------

async function main() {
  const transport = new StdioServerTransport();
  await server.connect(transport);
}

if (require.main === module) {
  main().catch((e) => {
    process.stderr.write(`Antlia MCP server error: ${e.message}\n`);
    process.exit(1);
  });
}

// Export for testing (via lib modules)
if (typeof module !== "undefined") {
  module.exports = {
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
    classifyPumpItems,
    buildUnassignedQueue,
    summarizeClassifiedItems,
    normalizeAdoDefCache,
    serializeAdoDefCache,
    loadIdentity,
  };
}
