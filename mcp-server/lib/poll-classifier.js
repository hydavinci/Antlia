"use strict";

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

function buildSortedPatterns(errorCategories = {}) {
  const sortedPatterns = [];
  for (const [category, patterns] of Object.entries(errorCategories || {})) {
    for (const pattern of patterns || []) {
      sortedPatterns.push({
        category,
        pattern: String(pattern).toLowerCase(),
        length: String(pattern).length,
      });
    }
  }
  sortedPatterns.sort((a, b) => b.length - a.length);
  return sortedPatterns;
}

function extractTargetHint(item, errorCategories = {}, sortedPatterns = null) {
  const desc = item.description || item.errorMessage || "";
  let target = item.target || "";

  if (!target) {
    const lookup = item.uniqueLookup || "";
    const parts = lookup.split(/;(.+)/);
    if (parts.length > 1) target = parts[1];
  }

  let error = "";
  let errorCategory = "unknown";
  const errorSource = String(desc || "").toLowerCase();
  const patterns = sortedPatterns || buildSortedPatterns(errorCategories);

  if (patterns.length && errorSource) {
    for (const entry of patterns) {
      if (errorSource.includes(entry.pattern)) {
        errorCategory = entry.category;
        error = entry.pattern;
        break;
      }
    }
  }

  if (!error) error = String(desc || "").slice(0, 60).trim();

  return {
    target,
    error,
    error_category: errorCategory,
  };
}

function classifyPumpItem(item, options) {
  const {
    buildIdToDef,
    defMap,
    assignmentMap,
    userAlias,
    currentPlatform,
    classifyPlatform,
    errorCategories = {},
    sortedPatterns,
    includeRaw = false,
  } = options;
  const bid = String(item.buildId || "");
  const defId = buildIdToDef[bid] || "";
  const classified = {
    uniqueLookup: item.uniqueLookup || "",
    uniqueLookupNormalized: (item.uniqueLookup || "").toLowerCase(),
    description: item.description || "",
    buildId: bid,
    pipeline_group: defMap[defId] || "Unknown",
    platform_match: classifyPlatform(item, currentPlatform),
    build_target_hint: extractTargetHint(item, errorCategories, sortedPatterns),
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

function validatePullResultContract(result) {
  if (!result || typeof result !== "object" || Array.isArray(result)) {
    return "pull_result must be an object";
  }
  for (const field of ["platform", "fetched_at", "build_breaks", "test_failures"]) {
    if (!(field in result)) return `pull_result.${field} is required`;
  }
  for (const listName of ["build_breaks", "test_failures"]) {
    const items = result[listName];
    if (!Array.isArray(items)) return `pull_result.${listName} must be an array`;
    for (const [index, item] of items.entries()) {
      for (const field of [
        "uniqueLookup",
        "uniqueLookupNormalized",
        "description",
        "pipeline_group",
        "platform_match",
        "build_target_hint",
      ]) {
        if (!(field in item)) return `${listName}[${index}].${field} is required`;
      }
      if (typeof item.platform_match !== "boolean") {
        return `${listName}[${index}].platform_match must be boolean`;
      }
      for (const field of ["target", "error", "error_category"]) {
        if (!(field in item.build_target_hint)) {
          return `${listName}[${index}].build_target_hint.${field} is required`;
        }
      }
    }
  }
  return "";
}

module.exports = {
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
};
