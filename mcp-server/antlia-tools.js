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
const { execSync } = require("child_process");
const fs = require("fs");
const path = require("path");
const https = require("https");

const PLUGIN_ROOT = path.resolve(__dirname, "..");
const server = new McpServer({ name: "antlia-tools", version: "1.0.0" });

// ---------------------------------------------------------------------------
// Config loading (cached)
// ---------------------------------------------------------------------------

let _config = null;

function loadConfig() {
  if (_config) return _config;
  const configPath = path.join(PLUGIN_ROOT, "tools", "antlia-config.json");
  _config = JSON.parse(fs.readFileSync(configPath, "utf8"));
  return _config;
}

function getConfigValue(dotPath) {
  const config = loadConfig();
  return dotPath.split(".").reduce((obj, key) => obj && obj[key], config);
}

// ---------------------------------------------------------------------------
// Repo root resolution (cached)
// ---------------------------------------------------------------------------

let _repoRoot = null;

function resolveRepoRoot() {
  if (_repoRoot) return _repoRoot;
  try {
    _repoRoot = execSync("git rev-parse --show-toplevel", {
      encoding: "utf8",
      timeout: 5000,
    }).trim();
  } catch {
    _repoRoot = null;
  }
  return _repoRoot;
}

// ---------------------------------------------------------------------------
// Platform detection (source of truth: tools/platform-map.json)
// ---------------------------------------------------------------------------

const PLATFORM_PREFIX_MAP = JSON.parse(
  fs.readFileSync(path.join(PLUGIN_ROOT, "tools", "platform-map.json"), "utf8")
).platformPrefixMap;

let _cachedPlatform = null;
function detectPlatform() {
  if (_cachedPlatform) return _cachedPlatform;
  const p = process.platform;
  if (p === "win32") _cachedPlatform = "windows";
  else if (p === "darwin") _cachedPlatform = "mac";
  else _cachedPlatform = "linux";
  return _cachedPlatform;
}

/**
 * Check if an item's platform values include the current build platform.
 * Mirrors classify_platform() in classify_pull_result.py — keep both in sync.
 * Canonical mapping comes from tools/platform-map.json (loaded above).
 */
function classifyPlatform(item, currentPlatform) {
  const values = item.platform?.value || [];
  if (!values.length) return true;
  const canonical = new Set();
  for (const v of values) {
    const lower = v.toLowerCase();
    for (const [prefix, name] of Object.entries(PLATFORM_PREFIX_MAP)) {
      if (lower.startsWith(prefix)) {
        canonical.add(name);
        break;
      }
    }
  }
  return canonical.has(currentPlatform);
}

// ---------------------------------------------------------------------------
// HTTP utilities
// ---------------------------------------------------------------------------

function httpsRequest(url, method, headers) {
  return new Promise((resolve, reject) => {
    const parsedUrl = new URL(url);
    const opts = {
      hostname: parsedUrl.hostname,
      path: parsedUrl.pathname + parsedUrl.search,
      method,
      headers,
    };
    const req = https.request(opts, (res) => {
      let data = "";
      res.on("data", (chunk) => (data += chunk));
      res.on("end", () => {
        if (res.statusCode >= 200 && res.statusCode < 300) {
          try {
            resolve(JSON.parse(data));
          } catch {
            resolve(data);
          }
        } else {
          reject(new Error(`HTTP ${res.statusCode}: ${data.slice(0, 200)}`));
        }
      });
    });
    req.on("error", reject);
    req.end();
  });
}

function httpsGet(url, headers) {
  return httpsRequest(url, "GET", headers);
}

async function pumpRequest(urlPath, method, pumpToken) {
  const config = loadConfig();
  const baseUrl = config.api.endpoints.pumpui.baseUrl;
  const retryConfig = config.retry?.assignmentCheck || {};
  const maxRetries = retryConfig.maxAttempts || 10;
  const initialDelay = (retryConfig.initialDelaySeconds || 1) * 1000;
  const maxDelay = (retryConfig.maxDelaySeconds || 16) * 1000;
  let lastErr;
  for (let i = 0; i < maxRetries; i++) {
    try {
      return await httpsRequest(`${baseUrl}/${urlPath}`, method, {
        Authorization: `Bearer ${pumpToken}`,
        "Content-Type": "application/json",
      });
    } catch (e) {
      lastErr = e;
      const delay = Math.min(initialDelay * Math.pow(2, i), maxDelay);
      await new Promise((r) => setTimeout(r, delay + Math.random() * 200));
    }
  }
  throw lastErr;
}

async function pumpGet(urlPath, pumpToken) {
  return pumpRequest(urlPath, "GET", pumpToken);
}

async function pumpPost(urlPath, pumpToken) {
  return pumpRequest(urlPath, "POST", pumpToken);
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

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
    pr_id: z.string().describe("PR ID"),
    ado_token: z.string().describe("ADO Bearer token"),
    pump_token: z.string().optional().describe("PumpUI Bearer token (omit to skip assignment check)"),
    user_alias: z.string().optional().describe("Current user alias (for self-assigned classification)"),
  },
  async ({ pr_id, ado_token, pump_token, user_alias }) => {
    try {
      const config = loadConfig();
      const pumpBase = config.api.endpoints.pumpui.baseUrl;
      const adoBase = config.api.endpoints.ado.baseUrl;
      const adoApiVer = config.api.endpoints.ado.apiVersion;

      const repoRoot = resolveRepoRoot();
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

      const [bbData, tfData] = await Promise.all([
        httpsGet(
          `${pumpBase}/api/issues/active-build-break-items?pullRequestId=${pr_id}`,
          headers
        ).catch(() => null),
        httpsGet(
          `${pumpBase}/api/issues/active-test-failure-items?pullRequestId=${pr_id}`,
          headers
        ).catch(() => null),
      ]);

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
      const buildIdSet = new Set();
      for (const item of bbItems) { if (item.buildId && /^\d+$/.test(String(item.buildId))) buildIdSet.add(String(item.buildId)); }
      for (const item of tfItems) { if (item.buildId && /^\d+$/.test(String(item.buildId))) buildIdSet.add(String(item.buildId)); }
      const uniqueBuildIds = [...buildIdSet];

      const adoDefCachePath = path.join(antliaDir, "cache", "ado_definitions.json");
      let adoDefCache = {};
      try {
        fs.mkdirSync(path.join(antliaDir, "cache"), { recursive: true });
        adoDefCache = JSON.parse(fs.readFileSync(adoDefCachePath, "utf8"));
      } catch { /* no cache yet */ }

      const uncachedIds = uniqueBuildIds.filter(bid => !adoDefCache[bid]);
      const buildIdToDef = Object.fromEntries(
        uniqueBuildIds.filter(bid => adoDefCache[bid]).map(bid => [bid, adoDefCache[bid]])
      );

      if (uncachedIds.length > 0) {
        const idsParam = uncachedIds.join(",");
        try {
          const batchData = await httpsGet(
            `${adoBase}/_apis/build/builds?buildIds=${idsParam}&api-version=${adoApiVer}`,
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
          // Persist cache
          try { fs.writeFileSync(adoDefCachePath, JSON.stringify(adoDefCache)); } catch (e) { console.error(`[antlia] cache write failed: ${e.message}`); }
        } catch (e) {
          return err(`ADO builds batch API failed: ${e.message}`);
        }
      }

      const currentPlatform = detectPlatform();

      // Assignment lookup (parallel)
      const assignmentMap = {};
      if (pump_token) {
        try {
          const allAssignments = await pumpGet(
            `api/editable/assignment?issueTypes=build_break,test_failure&pullRequestId=${pr_id}`, pump_token
          ).catch(() => []);
          if (Array.isArray(allAssignments)) {
            for (const entry of allAssignments) {
              const key = (entry.key || "").toLowerCase();
              if (key) {
                assignmentMap[key] = {
                  assigned_to: entry.value || "",
                  assigned_to_full_name: entry.fullName || "",
                };
              }
            }
          }
        } catch {
          // Assignment lookup is best-effort
        }
      }

      function getAssignment(uniqueLookup) {
        const entry = assignmentMap[(uniqueLookup || "").toLowerCase()];
        if (!entry || !entry.assigned_to)
          return { assigned_to: "", assigned_to_full_name: "", assignment_status: "unassigned" };
        if (user_alias && entry.assigned_to === user_alias)
          return { ...entry, assignment_status: "assigned-self" };
        return { ...entry, assignment_status: "assigned-other" };
      }

      function classifyItem(item) {
        const bid = String(item.buildId || "");
        const defId = buildIdToDef[bid] || "";
        const pipelineGroup = defMap[defId] || "Unknown";
        return {
          uniqueLookup: item.uniqueLookup || "",
          description: item.description || "",
          buildId: bid,
          pipeline_group: pipelineGroup,
          platform_match: classifyPlatform(item, currentPlatform),
          ...getAssignment(item.uniqueLookup),
        };
      }

      function classifyItemFull(item) {
        return { ...classifyItem(item), raw: item };
      }

      // Priority sorting
      const PIPELINE_PRIORITY = {
        "Incremental PumpCI": 0,
        Blocking: 1,
        "Official Candidate Try": 2,
        Unknown: 3,
      };
      const TYPE_PRIORITY = { build_break: 0, test_failure: 1 };

      const allClassified = [
        ...bbItems.map((i) => ({ ...classifyItem(i), type: "build_break" })),
        ...tfItems.map((i) => ({ ...classifyItem(i), type: "test_failure" })),
      ];

      const unassignedQueue = allClassified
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

      // Write full result to disk
      const fullResult = {
        platform: currentPlatform,
        build_breaks: bbItems.map(classifyItemFull),
        test_failures: tfItems.map(classifyItemFull),
      };
      fs.writeFileSync(
        path.join(antliaDir, "pull_result.json"),
        JSON.stringify(fullResult, null, 2)
      );

      // Return slim result to LLM
      return ok({
        platform: currentPlatform,
        build_breaks: bbItems.map(classifyItem),
        test_failures: tfItems.map(classifyItem),
        unassigned_queue: unassignedQueue,
      });
    } catch (e) {
      return err(e.message);
    }
  }
);

// ---------------------------------------------------------------------------
// Tool: antlia_init_session
// ---------------------------------------------------------------------------

server.tool(
  "antlia_init_session",
  "Fetch AAD tokens (ADO + PumpUI), resolve user alias, and resolve the PR " +
    "branch from Azure DevOps. Returns all values needed to start an Antlia session.",
  {
    pr_id: z.string().describe("PR ID"),
  },
  async ({ pr_id }) => {
    try {
      const config = loadConfig();
      const adoResource = config.authentication.aad.resourceIds.ado;
      const pumpResource = config.authentication.aad.resourceIds.pumpui;
      const adoBase = config.api.endpoints.ado.baseUrl;
      const adoApiVer = config.api.endpoints.ado.apiVersion;
      const repoName = config.api.git.repoName;

      let adoToken, pumpToken, userAlias;

      try {
        adoToken = execSync(
          `az account get-access-token --resource ${adoResource} --query accessToken -o tsv`,
          { encoding: "utf8", timeout: 30000 }
        ).trim();
      } catch (e) {
        return err("ADO token fetch failed. Please run `az login` and try again.");
      }
      if (!adoToken) return err("ADO token fetch returned empty. Please run `az login`.");

      try {
        pumpToken = execSync(
          `az account get-access-token --resource ${pumpResource} --query accessToken -o tsv`,
          { encoding: "utf8", timeout: 30000 }
        ).trim();
      } catch (e) {
        return err("PumpUI token fetch failed. Please run `az login` and try again.");
      }
      if (!pumpToken) return err("PumpUI token fetch returned empty. Please run `az login`.");

      try {
        const fullEmail = execSync(
          'az account show --query "user.name" -o tsv',
          { encoding: "utf8", timeout: 15000 }
        ).trim();
        userAlias = fullEmail.split("@")[0] || "";
      } catch {
        userAlias = "";
      }

      let branch, prTitle, prAuthor;
      try {
        const prData = await httpsGet(
          `${adoBase}/_apis/git/repositories/${repoName}/pullRequests/${pr_id}?api-version=${adoApiVer}`,
          { Authorization: `Bearer ${adoToken}` }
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
        ado_token: adoToken,
        pump_token: pumpToken,
        user_alias: userAlias,
        branch,
        pr_title: prTitle,
        pr_author: prAuthor,
        token_fetched_at: new Date().toISOString(),
      });
    } catch (e) {
      return err(e.message);
    }
  }
);

// ---------------------------------------------------------------------------
// Tool: antlia_refresh_tokens
// ---------------------------------------------------------------------------

server.tool(
  "antlia_refresh_tokens",
  "Re-fetch AAD tokens (ADO + PumpUI) when they are about to expire. Returns fresh tokens.",
  {},
  async () => {
    try {
      const config = loadConfig();
      const adoResource = config.authentication.aad.resourceIds.ado;
      const pumpResource = config.authentication.aad.resourceIds.pumpui;

      let adoToken, pumpToken;

      try {
        adoToken = execSync(
          `az account get-access-token --resource ${adoResource} --query accessToken -o tsv`,
          { encoding: "utf8", timeout: 30000 }
        ).trim();
      } catch (e) {
        return err("ADO token refresh failed: " + e.message);
      }

      try {
        pumpToken = execSync(
          `az account get-access-token --resource ${pumpResource} --query accessToken -o tsv`,
          { encoding: "utf8", timeout: 30000 }
        ).trim();
      } catch (e) {
        return err("PumpUI token refresh failed: " + e.message);
      }

      return ok({
        ado_token: adoToken,
        pump_token: pumpToken,
        token_fetched_at: new Date().toISOString(),
      });
    } catch (e) {
      return err(e.message);
    }
  }
);

// ---------------------------------------------------------------------------
// Tool: antlia_check_assignment
// ---------------------------------------------------------------------------

server.tool(
  "antlia_check_assignment",
  "Check if a PumpUI issue is already assigned. If unassigned, self-assign it. " +
    "Returns the assignment status.",
  {
    pr_id: z.string().describe("PR ID"),
    issue_key: z.string().describe("Issue uniqueLookup key"),
    issue_type: z.enum(["build_break", "test_failure"]).describe("Issue type"),
    user_alias: z.string().describe("Current user alias for self-assignment"),
    pump_token: z.string().describe("PumpUI Bearer token"),
  },
  async ({ pr_id, issue_key, issue_type, user_alias, pump_token }) => {
    try {
      let data;
      try {
        data = await pumpGet(
          `api/editable/assignment?issueTypes=${issue_type}&pullRequestId=${pr_id}`,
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
          `api/editable/set?type=assignment&issueType=${issue_type}&pullRequestId=${pr_id}` +
            `&key=${encodeURIComponent(issue_key)}&value=${encodeURIComponent(user_alias)}`,
          pump_token
        );
      } catch (e) {
        return ok({
          status: "api-error",
          notes: `Failed to self-assign: ${e.message}`,
        });
      }

      return ok({ status: "ok", action: "self-assigned" });
    } catch (e) {
      return err(e.message);
    }
  }
);

// ---------------------------------------------------------------------------
// Tool: antlia_check_test_disabled
// ---------------------------------------------------------------------------

server.tool(
  "antlia_check_test_disabled",
  "Check if a test failure issue has already been disabled for a PR in PumpUI.",
  {
    pr_id: z.string().describe("PR ID"),
    issue_key: z.string().describe("Issue uniqueLookup key"),
    pump_token: z.string().describe("PumpUI Bearer token"),
  },
  async ({ pr_id, issue_key, pump_token }) => {
    try {
      let data;
      try {
        data = await pumpGet(
          `api/editable/disableTestStatus?pullRequestId=${pr_id}`,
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
    } catch (e) {
      return err(e.message);
    }
  }
);

// ---------------------------------------------------------------------------
// Start server
// ---------------------------------------------------------------------------

async function main() {
  const transport = new StdioServerTransport();
  await server.connect(transport);
}

main().catch((e) => {
  process.stderr.write(`Antlia MCP server error: ${e.message}\n`);
  process.exit(1);
});

// Export pure functions for unit testing
if (typeof module !== "undefined") {
  module.exports = {
    classifyPlatform,
    detectPlatform,
    getConfigValue,
    loadConfig,
    safeReadItems,
  };
}
