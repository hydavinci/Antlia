const { describe, it, beforeEach, afterEach } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs");
const os = require("os");
const path = require("path");

const {
  getAccessToken,
  getUserAlias,
  isTokenFresh,
  parseExpiresAtMs,
  resetCacheForTests,
} = require("./token-cache");

function makeRepoRoot() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "antlia-token-cache-"));
}

describe("token-cache", () => {
  let repoRoot;

  beforeEach(() => {
    repoRoot = makeRepoRoot();
    resetCacheForTests();
  });

  afterEach(() => {
    resetCacheForTests();
    fs.rmSync(repoRoot, { recursive: true, force: true });
  });

  it("parses epoch and string token expirations", () => {
    assert.equal(parseExpiresAtMs({ expires_on: "2000" }), 2000 * 1000);
    assert.equal(parseExpiresAtMs({ expiresOnTimestamp: 3000 }), 3000 * 1000);
    assert.equal(
      parseExpiresAtMs({ expiresOn: "2026-06-23 10:00:00Z" }),
      Date.parse("2026-06-23T10:00:00Z")
    );
  });

  it("falls back to a conservative expiration when az omits expiry fields", () => {
    const nowMs = Date.parse("2026-06-23T00:00:00Z");
    assert.equal(parseExpiresAtMs({}, nowMs), nowMs + 55 * 60 * 1000);
  });

  it("checks freshness using the configured refresh threshold", () => {
    const nowMs = Date.parse("2026-06-23T00:00:00Z");
    assert.equal(
      isTokenFresh(
        { access_token: "abc", expires_at_ms: nowMs + 46 * 60 * 1000 },
        45,
        nowMs
      ),
      true
    );
    assert.equal(
      isTokenFresh(
        { access_token: "abc", expires_at_ms: nowMs + 44 * 60 * 1000 },
        45,
        nowMs
      ),
      false
    );
  });

  it("uses cached access tokens until forced to refresh", async () => {
    let calls = 0;
    const execAsync = async () => {
      calls += 1;
      return {
        stdout: JSON.stringify({
          accessToken: `token-${calls}`,
          expiresOnTimestamp: Math.floor(Date.now() / 1000) + 3600,
        }),
      };
    };

    const first = await getAccessToken("499b84ac-1321-427f-aa17-267ca6975798", {
      repoRoot,
      execAsync,
      thresholdMinutes: 45,
    });
    const second = await getAccessToken("499b84ac-1321-427f-aa17-267ca6975798", {
      repoRoot,
      execAsync,
      thresholdMinutes: 45,
    });
    const third = await getAccessToken("499b84ac-1321-427f-aa17-267ca6975798", {
      repoRoot,
      execAsync,
      thresholdMinutes: 45,
      forceRefresh: true,
    });

    assert.equal(first.accessToken, "token-1");
    assert.equal(first.source, "az");
    assert.equal(second.accessToken, "token-1");
    assert.equal(second.source, "cache");
    assert.equal(third.accessToken, "token-2");
    assert.equal(third.source, "az");
    assert.equal(calls, 2);

    const cachePath = path.join(repoRoot, ".antlia", "cache", "aad_tokens.json");
    assert.ok(fs.existsSync(cachePath));
  });

  it("keeps in-memory token caches isolated by repo root", async () => {
    const otherRepoRoot = makeRepoRoot();
    let calls = 0;
    const execAsync = async () => {
      calls += 1;
      return {
        stdout: JSON.stringify({
          accessToken: `token-${calls}`,
          expiresOnTimestamp: Math.floor(Date.now() / 1000) + 3600,
        }),
      };
    };

    try {
      const first = await getAccessToken("499b84ac-1321-427f-aa17-267ca6975798", {
        repoRoot,
        execAsync,
        thresholdMinutes: 45,
      });
      const second = await getAccessToken("499b84ac-1321-427f-aa17-267ca6975798", {
        repoRoot: otherRepoRoot,
        execAsync,
        thresholdMinutes: 45,
      });
      const firstAgain = await getAccessToken("499b84ac-1321-427f-aa17-267ca6975798", {
        repoRoot,
        execAsync,
        thresholdMinutes: 45,
      });

      assert.equal(first.accessToken, "token-1");
      assert.equal(second.accessToken, "token-2");
      assert.equal(firstAgain.accessToken, "token-1");
      assert.equal(firstAgain.source, "cache");
      assert.equal(calls, 2);
    } finally {
      fs.rmSync(otherRepoRoot, { recursive: true, force: true });
    }
  });

  it("rejects unsafe AAD resource ids before shell execution", async () => {
    let calls = 0;
    await assert.rejects(
      () =>
        getAccessToken("good; bad", {
          repoRoot,
          execAsync: async () => {
            calls += 1;
            return { stdout: "{}" };
          },
        }),
      /Unsafe AAD resource id/
    );
    assert.equal(calls, 0);
  });

  it("caches user alias lookups", async () => {
    let calls = 0;
    const execAsync = async () => {
      calls += 1;
      return { stdout: "owner@microsoft.com\n" };
    };

    const first = await getUserAlias({ repoRoot, execAsync, ttlSeconds: 600 });
    const second = await getUserAlias({ repoRoot, execAsync, ttlSeconds: 600 });

    assert.deepEqual(first, { userAlias: "owner", source: "az" });
    assert.deepEqual(second, { userAlias: "owner", source: "cache" });
    assert.equal(calls, 1);
  });
});
