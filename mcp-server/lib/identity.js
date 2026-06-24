"use strict";

async function loadIdentity(config, repoRoot, options = {}) {
  const {
    execAsync,
    getAccessToken,
    getUserAlias,
    forceRefresh = false,
  } = options;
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

module.exports = { loadIdentity };
