/**
 * AAD token cache for Antlia MCP tools.
 *
 * Caches tokens in memory and in .antlia/cache/aad_tokens.json. The cache is
 * keyed by AAD resource id and invalidated before expiry.
 */
const fs = require("fs");
const path = require("path");

let memoryCaches = new Map();

function cacheKey(repoRoot) {
  return repoRoot ? path.resolve(repoRoot) : "__memory__";
}

function cachePath(repoRoot) {
  return repoRoot ? path.join(repoRoot, ".antlia", "cache", "aad_tokens.json") : "";
}

function emptyCache() {
  return { tokens: {}, user_alias: null };
}

function readCache(repoRoot) {
  const key = cacheKey(repoRoot);
  if (memoryCaches.has(key)) return memoryCaches.get(key);
  const filePath = cachePath(repoRoot);
  if (!filePath) {
    const cache = emptyCache();
    memoryCaches.set(key, cache);
    return cache;
  }
  try {
    const cache = JSON.parse(fs.readFileSync(filePath, "utf8"));
    if (!cache.tokens) cache.tokens = {};
    memoryCaches.set(key, cache);
  } catch {
    memoryCaches.set(key, emptyCache());
  }
  return memoryCaches.get(key);
}

function writeCache(repoRoot, cache) {
  memoryCaches.set(cacheKey(repoRoot), cache);
  const filePath = cachePath(repoRoot);
  if (!filePath) return;
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const tmpPath = `${filePath}.tmp`;
  fs.writeFileSync(tmpPath, JSON.stringify(cache, null, 2), { mode: 0o600 });
  fs.renameSync(tmpPath, filePath);
}

function resetCacheForTests() {
  memoryCaches = new Map();
}

function parseExpiresAtMs(tokenJson, nowMs = Date.now()) {
  const epoch = tokenJson.expires_on || tokenJson.expiresOnTimestamp;
  if (epoch && /^\d+$/.test(String(epoch))) {
    return Number(epoch) * 1000;
  }

  const raw = tokenJson.expiresOn || tokenJson.expires_at || tokenJson.expiresAt;
  if (raw) {
    const normalized = String(raw).replace(" ", "T");
    const parsed = Date.parse(normalized);
    if (!Number.isNaN(parsed)) return parsed;
  }

  return nowMs + 55 * 60 * 1000;
}

function isTokenFresh(entry, thresholdMinutes = 45, nowMs = Date.now()) {
  if (!entry || !entry.access_token || !entry.expires_at_ms) return false;
  return entry.expires_at_ms - nowMs > thresholdMinutes * 60 * 1000;
}

function validateResource(resource) {
  if (!/^[A-Za-z0-9:/.?=_-]+$/.test(resource)) {
    throw new Error(`Unsafe AAD resource id: ${resource}`);
  }
}

async function fetchAccessToken(resource, execAsync) {
  validateResource(resource);
  const { stdout } = await execAsync(
    `az account get-access-token --resource ${resource} -o json`,
    { encoding: "utf8", timeout: 30000 }
  );
  const parsed = JSON.parse(stdout);
  const accessToken = parsed.accessToken || parsed.access_token;
  if (!accessToken) throw new Error("empty token");
  return {
    accessToken,
    expiresAtMs: parseExpiresAtMs(parsed),
  };
}

async function getAccessToken(resource, options) {
  const {
    repoRoot,
    execAsync,
    thresholdMinutes = 45,
    forceRefresh = false,
  } = options;
  const cache = readCache(repoRoot);
  const cached = cache.tokens[resource];
  if (!forceRefresh && isTokenFresh(cached, thresholdMinutes)) {
    return {
      accessToken: cached.access_token,
      expiresAtMs: cached.expires_at_ms,
      source: "cache",
    };
  }

  const fetched = await fetchAccessToken(resource, execAsync);
  cache.tokens[resource] = {
    access_token: fetched.accessToken,
    expires_at_ms: fetched.expiresAtMs,
    fetched_at_ms: Date.now(),
  };
  writeCache(repoRoot, cache);
  return { ...fetched, source: "az" };
}

async function getUserAlias(options) {
  const { repoRoot, execAsync, ttlSeconds = 600 } = options;
  const cache = readCache(repoRoot);
  const cached = cache.user_alias;
  const nowMs = Date.now();
  if (cached && cached.value && nowMs - cached.fetched_at_ms < ttlSeconds * 1000) {
    return { userAlias: cached.value, source: "cache" };
  }

  const { stdout } = await execAsync(
    'az account show --query "user.name" -o tsv',
    { encoding: "utf8", timeout: 15000 }
  );
  const userAlias = stdout.trim().split("@")[0] || "";
  cache.user_alias = { value: userAlias, fetched_at_ms: nowMs };
  writeCache(repoRoot, cache);
  return { userAlias, source: "az" };
}

module.exports = {
  getAccessToken,
  getUserAlias,
  parseExpiresAtMs,
  isTokenFresh,
  resetCacheForTests,
};
