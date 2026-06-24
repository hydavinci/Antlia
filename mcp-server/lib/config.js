/**
 * Shared configuration, repo root resolution, and platform detection.
 */
const { execSync } = require("child_process");
const fs = require("fs");
const path = require("path");

const PLUGIN_ROOT = path.resolve(__dirname, "..", "..");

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
let _repoRootCacheKey = null;

function samePath(a, b) {
  return path.resolve(a).toLowerCase() === path.resolve(b).toLowerCase();
}

function resolveRepoRoot() {
  const envRepoRoot = (process.env.REPO_ROOT || "").trim();
  if (envRepoRoot) return path.resolve(envRepoRoot);

  const cacheKey = process.cwd();
  if (_repoRootCacheKey === cacheKey) return _repoRoot;
  try {
    _repoRoot = execSync("git rev-parse --show-toplevel", {
      encoding: "utf8",
      timeout: 5000,
    }).trim();
  } catch {
    _repoRoot = null;
  }
  if (
    _repoRoot &&
    samePath(_repoRoot, PLUGIN_ROOT) &&
    process.env.ANTLIA_ALLOW_PLUGIN_REPO_ROOT !== "1"
  ) {
    _repoRoot = null;
  }
  _repoRootCacheKey = cacheKey;
  return _repoRoot;
}

function resetRepoRootForTests() {
  _repoRoot = null;
  _repoRootCacheKey = null;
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

module.exports = {
  PLUGIN_ROOT,
  PLATFORM_PREFIX_MAP,
  loadConfig,
  getConfigValue,
  resolveRepoRoot,
  resetRepoRootForTests,
  detectPlatform,
  classifyPlatform,
};
