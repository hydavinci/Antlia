/**
 * antlia-tools.js — MCP server for Antlia pump automation
 *
 * Provides 6 tools:
 *   antlia_init_and_poll   — Fetch tokens, resolve PR branch, and poll PumpUI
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
const { getAccessToken, getUserAlias } = require("./lib/token-cache");
const { buildUrl, buildRelativePath } = require("./lib/url");
const pollClassifier = require("./lib/poll-classifier");
const {
  collectBuildIds,
  makeAssignmentMap,
  getAssignment,
  buildSortedPatterns,
  extractTargetHint,
  buildUnassignedQueue,
  summarizeClassifiedItems,
  validatePullResultContract,
} = pollClassifier;
const {
  normalizeAdoDefCache,
  serializeAdoDefCache,
  createAdoDefCache,
} = require("./lib/ado-cache");
const { loadIdentity: loadIdentityBase } = require("./lib/identity");
const { createToolRunner } = require("./lib/tool-runner");

const server = new McpServer({ name: "antlia-tools", version: "1.0.0" });
const PrIdSchema = z.string().regex(/^\d+$/, "PR ID must be numeric");

function classifyPumpItem(item, options) {
  return pollClassifier.classifyPumpItem(item, { classifyPlatform, ...options });
}

function classifyPumpItems(items, options) {
  return (items || []).map((item) => classifyPumpItem(item, options));
}

async function loadIdentity(config, repoRoot, forceRefresh = false) {
  return loadIdentityBase(config, repoRoot, {
    execAsync,
    getAccessToken,
    getUserAlias,
    forceRefresh,
  });
}

function parseOkResponse(response) {
  return JSON.parse(response?.content?.[0]?.text || "{}");
}

async function resolvePullRequest(prId, adoToken, config, deps = {}) {
  const getHttps = deps.httpsGet || httpsGet;
  const adoBase = config.api.endpoints.ado.baseUrl;
  const adoApiVer = config.api.endpoints.ado.apiVersion;
  const repoName = config.api.git.repoName;

  const prData = await getHttps(
    buildUrl(
      adoBase,
      `/_apis/git/repositories/${encodeURIComponent(repoName)}/pullRequests/${prId}`,
      { "api-version": adoApiVer }
    ),
    { Authorization: `Bearer ${adoToken}` }
  );
  const sourceRefName = prData.sourceRefName || "";
  const branch = sourceRefName.replace(/^refs\/heads\//, "");
  if (!branch) {
    throw new Error("sourceRefName is missing.");
  }
  return {
    branch,
    pr_title: prData.title || "",
    pr_author: (prData.createdBy && prData.createdBy.displayName) || "",
  };
}

const runTool = createToolRunner(resolveRepoRoot, err);

// ---------------------------------------------------------------------------
// In-memory ADO definition cache (persisted to disk, loaded once at startup)
// Avoids 300-800ms disk I/O per antlia_poll call on cache-hot sessions.
// ---------------------------------------------------------------------------
const adoDefCache = createAdoDefCache(resolveRepoRoot);

async function runAntliaPoll(
  { pr_id, ado_token, pump_token, user_alias },
  deps = {}
) {
  const metrics = {
    build_breaks_count: 0,
    test_failures_count: 0,
    build_ids_total: 0,
    ado_cache_hits: 0,
    ado_cache_misses: 0,
    assignment_lookup_status: pump_token ? "pending" : "skipped",
    assignment_items: 0,
  };
  const fail = (message) => err(message, { antlia_metrics: metrics });

  const repoRoot = Object.prototype.hasOwnProperty.call(deps, "repoRoot")
    ? deps.repoRoot
    : resolveRepoRoot();
  const config = deps.config || (deps.loadConfig || loadConfig)();
  const pumpBase = config.api.endpoints.pumpui.baseUrl;
  const adoBase = config.api.endpoints.ado.baseUrl;
  const adoApiVer = config.api.endpoints.ado.apiVersion;
  const getHttps = deps.httpsGet || httpsGet;
  const getPump = deps.pumpGet || pumpGet;
  const cache = deps.adoDefCache || adoDefCache;
  const detectCurrentPlatform = deps.detectPlatform || detectPlatform;
  const now = deps.now || (() => new Date());
  const fsApi = deps.fs || fs;
  const pathApi = deps.path || path;
  const pluginRoot = deps.pluginRoot || PLUGIN_ROOT;

  if (!repoRoot) {
    return fail(
      "Could not resolve the downstream repository root. Set REPO_ROOT to your downstream checkout " +
        "when the MCP server starts from the Antlia plugin directory."
    );
  }

  const antliaDir = pathApi.join(repoRoot, ".antlia");
  fsApi.mkdirSync(antliaDir, { recursive: true });

  // Fetch BB + TF lists in parallel
  const bbPath = pathApi.join(antliaDir, "bb_items.json");
  const tfPath = pathApi.join(antliaDir, "tf_items.json");

  const headers = {
    Authorization: `Bearer ${pump_token || ado_token}`,
    "x-sheriffui-enable-related-active-issues": "Disabled",
    "x-sheriffui-enable-min-confidence-inspect": "Enabled",
  };

  const [bbResult, tfResult] = await Promise.allSettled([
    getHttps(
      buildUrl(pumpBase, "/api/issues/active-build-break-items", { pullRequestId: pr_id }),
      headers
    ),
    getHttps(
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
    return fail(
      "PumpUI poll failed: " +
        `build breaks: ${fetchErrors.build_breaks || "unknown"}; ` +
        `test failures: ${fetchErrors.test_failures || "unknown"}`
    );
  }

  // Write raw items to disk for vpython3 classify_pull_result.py compatibility
  if (bbData) fsApi.writeFileSync(bbPath, JSON.stringify(bbData, null, 2));
  if (tfData) fsApi.writeFileSync(tfPath, JSON.stringify(tfData, null, 2));

  const bbItems = bbData?.items && Array.isArray(bbData.items) ? bbData.items : [];
  const tfItems = tfData?.items && Array.isArray(tfData.items) ? tfData.items : [];
  metrics.build_breaks_count = bbItems.length;
  metrics.test_failures_count = tfItems.length;

  // Pipeline definition mapping
  let defMap = deps.defMap;
  if (!defMap) {
    const defMapPath = pathApi.join(pluginRoot, "tools", "pipeline-definition-map.json");
    try {
      const defMapRaw = JSON.parse(fsApi.readFileSync(defMapPath, "utf8"));
      defMap = defMapRaw.definitionIdToFilterGroup || {};
    } catch (e) {
      return fail(`Cannot read pipeline-definition-map.json: ${e.message}`);
    }
  }

  // Collect unique build IDs for ADO definition lookup
  const uniqueBuildIds = collectBuildIds(bbItems, tfItems);
  const cachedIds = uniqueBuildIds.filter((bid) => cache.has(bid));
  const uncachedIds = uniqueBuildIds.filter((bid) => !cache.has(bid));
  metrics.build_ids_total = uniqueBuildIds.length;
  metrics.ado_cache_hits = cachedIds.length;
  metrics.ado_cache_misses = uncachedIds.length;

  // Use in-memory ADO definition cache (loaded at startup, avoids per-poll disk I/O)
  const buildIdToDef = Object.fromEntries(cachedIds.map((bid) => [bid, cache.get(bid)]));

  if (uncachedIds.length > 0) {
    const idsParam = uncachedIds.join(",");
    try {
      const batchData = await getHttps(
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
          cache.set(bid, defId);
        }
      }
      // Persist to disk only when new entries were added
      cache.persist();
    } catch (e) {
      return fail(`ADO builds batch API failed: ${e.message}`);
    }
  }

  const currentPlatform = detectCurrentPlatform();

  // Assignment lookup (parallel)
  let assignmentMap = {};
  if (pump_token) {
    try {
      const allAssignments = await getPump(
        buildRelativePath("api/editable/assignment", {
          issueTypes: "build_break,test_failure",
          pullRequestId: pr_id,
        }),
        pump_token
      ).catch(() => []);
      metrics.assignment_lookup_status = "ok";
      metrics.assignment_items = Array.isArray(allAssignments) ? allAssignments.length : 0;
      assignmentMap = makeAssignmentMap(allAssignments);
    } catch {
      metrics.assignment_lookup_status = "error";
      // Assignment lookup is best-effort
    }
  }

  const classifyOptions = {
    buildIdToDef,
    defMap,
    assignmentMap,
    userAlias: user_alias,
    currentPlatform,
    errorCategories: config.errorClassification?.categories || {},
    sortedPatterns: buildSortedPatterns(config.errorClassification?.categories || {}),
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
    fetched_at: now().toISOString(),
    fetch_errors: fetchErrors,
    summary,
    build_breaks: fullBuildBreaks,
    test_failures: fullTestFailures,
  };
  const validationError = validatePullResultContract(fullResult);
  if (validationError) {
    return fail(`MCP pull_result contract validation failed: ${validationError}`);
  }
  fsApi.writeFileSync(
    pathApi.join(antliaDir, "pull_result.json"),
    JSON.stringify(fullResult, null, 2)
  );

  // Return slim result to LLM
  return ok({
    platform: currentPlatform,
    build_breaks: buildBreaks,
    test_failures: testFailures,
    unassigned_queue: unassignedQueue,
    summary,
    fetched_at: fullResult.fetched_at,
    fetch_errors: fetchErrors,
  }, { antlia_metrics: metrics });
}

async function runAntliaInitSession({ pr_id }, deps = {}) {
  const repoRoot = Object.prototype.hasOwnProperty.call(deps, "repoRoot")
    ? deps.repoRoot
    : resolveRepoRoot();
  const config = deps.config || (deps.loadConfig || loadConfig)();
  const now = deps.now || (() => new Date());
  const identityLoader = deps.loadIdentity || loadIdentity;

  let identity;
  try {
    identity = await identityLoader(config, repoRoot, false);
  } catch (e) {
    return err(`${e.message}. Please run \`az login\` and try again.`);
  }

  let prInfo;
  try {
    prInfo = await resolvePullRequest(pr_id, identity.ado_token, config, deps);
  } catch (e) {
    return err(
      `Could not resolve branch for PR #${pr_id}: ${e.message}. ` +
        "Check that the PR ID is correct and you have access."
    );
  }

  return ok({
    ado_token: identity.ado_token,
    pump_token: identity.pump_token,
    user_alias: identity.user_alias,
    ...prInfo,
    token_fetched_at: now().toISOString(),
    token_sources: identity.token_sources,
  });
}

async function runAntliaInitAndPoll({ pr_id }, deps = {}) {
  const repoRoot = Object.prototype.hasOwnProperty.call(deps, "repoRoot")
    ? deps.repoRoot
    : resolveRepoRoot();
  const config = deps.config || (deps.loadConfig || loadConfig)();
  const now = deps.now || (() => new Date());
  const identityLoader = deps.loadIdentity || loadIdentity;

  let identity;
  try {
    identity = await identityLoader(config, repoRoot, false);
  } catch (e) {
    return err(`${e.message}. Please run \`az login\` and try again.`);
  }

  let prInfo;
  let pollResponse;
  try {
    [prInfo, pollResponse] = await Promise.all([
      resolvePullRequest(pr_id, identity.ado_token, config, deps),
      runAntliaPoll(
        {
          pr_id,
          ado_token: identity.ado_token,
          pump_token: identity.pump_token,
          user_alias: identity.user_alias,
        },
        { ...deps, repoRoot, config }
      ),
    ]);
  } catch (e) {
    return err(
      `Antlia init+poll failed for PR #${pr_id}: ${e.message}. ` +
        "Check network, tokens, and PR access."
    );
  }

  if (pollResponse?.isError) {
    return pollResponse;
  }

  let pollData;
  try {
    pollData = parseOkResponse(pollResponse);
  } catch (e) {
    return err(`Antlia init+poll failed to parse poll result: ${e.message}`);
  }

  return ok({
    ado_token: identity.ado_token,
    pump_token: identity.pump_token,
    user_alias: identity.user_alias,
    ...prInfo,
    token_fetched_at: now().toISOString(),
    token_sources: identity.token_sources,
    ...pollData,
  }, pollResponse?._meta || {});
}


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
  async (args) => runTool("antlia_poll", async (repoRoot) => runAntliaPoll(args, { repoRoot }))
);

// ---------------------------------------------------------------------------
// Tool: antlia_init_and_poll
// ---------------------------------------------------------------------------

server.tool(
  "antlia_init_and_poll",
  "Fetch AAD tokens, resolve the PR branch, poll PumpUI, and write .antlia/pull_result.json. " +
    "This is the fastest startup path when the caller does not already have tokens.",
  {
    pr_id: PrIdSchema.describe("PR ID"),
  },
  async (args) => runTool("antlia_init_and_poll", async (repoRoot) => (
    runAntliaInitAndPoll(args, { repoRoot })
  ))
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
  async (args) => runTool("antlia_init_session", async (repoRoot) => (
    runAntliaInitSession(args, { repoRoot })
  ))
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
    buildSortedPatterns,
    extractTargetHint,
    classifyPumpItem,
    classifyPumpItems,
    buildUnassignedQueue,
    summarizeClassifiedItems,
    validatePullResultContract,
    normalizeAdoDefCache,
    serializeAdoDefCache,
    loadIdentity,
    runAntliaInitAndPoll,
    runAntliaInitSession,
    runAntliaPoll,
  };
}
