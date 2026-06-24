"use strict";

const fs = require("fs");
const path = require("path");

const ADO_DEF_CACHE_VERSION = 1;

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

function createAdoDefCache(resolveRepoRoot) {
  let entries = {};
  let cachePath = null;

  function load() {
    try {
      const repoRoot = resolveRepoRoot();
      if (repoRoot) {
        cachePath = path.join(repoRoot, ".antlia", "cache", "ado_definitions.json");
        fs.mkdirSync(path.dirname(cachePath), { recursive: true });
        entries = normalizeAdoDefCache(JSON.parse(fs.readFileSync(cachePath, "utf8")));
      }
    } catch {
      // No cache yet; start empty.
    }
  }

  function has(buildId) {
    return Boolean(entries[buildId]);
  }

  function get(buildId) {
    return entries[buildId];
  }

  function set(buildId, defId) {
    entries[String(buildId)] = String(defId);
  }

  function persist() {
    if (!cachePath) return;
    try {
      fs.writeFileSync(cachePath, JSON.stringify(serializeAdoDefCache(entries), null, 2));
    } catch (e) {
      console.error(`[antlia] cache write failed: ${e.message}`);
    }
  }

  load();
  return { has, get, set, persist, load };
}

module.exports = {
  ADO_DEF_CACHE_VERSION,
  normalizeAdoDefCache,
  serializeAdoDefCache,
  createAdoDefCache,
};
