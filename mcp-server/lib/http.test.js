const { describe, it } = require("node:test");
const assert = require("node:assert/strict");

const {
  HttpStatusError,
  isRetriableHttpError,
  retryDelayMs,
} = require("./http");

describe("http retry helpers", () => {
  it("marks network errors as retriable", () => {
    assert.equal(isRetriableHttpError(new Error("ECONNRESET")), true);
  });

  it("retries transient HTTP status codes", () => {
    for (const status of [408, 409, 425, 429, 500, 502, 503, 504]) {
      assert.equal(
        isRetriableHttpError(new HttpStatusError(status, "temporary")),
        true,
        `status ${status}`
      );
    }
  });

  it("does not retry non-transient client errors", () => {
    for (const status of [400, 401, 403, 404, 422]) {
      assert.equal(
        isRetriableHttpError(new HttpStatusError(status, "client error")),
        false,
        `status ${status}`
      );
    }
  });

  it("caps exponential retry delay at the configured maximum", () => {
    const config = { initialDelaySeconds: 2, maxDelaySeconds: 10 };

    assert.equal(retryDelayMs(0, config), 2000);
    assert.equal(retryDelayMs(1, config), 4000);
    assert.equal(retryDelayMs(2, config), 8000);
    assert.equal(retryDelayMs(3, config), 10000);
  });
});
