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

function classifyPumpItem(item, options) {
  const {
    buildIdToDef,
    defMap,
    assignmentMap,
    userAlias,
    currentPlatform,
    classifyPlatform,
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

module.exports = {
  collectBuildIds,
  makeAssignmentMap,
  getAssignment,
  classifyPumpItem,
  classifyPumpItems,
  buildUnassignedQueue,
  summarizeClassifiedItems,
};
