/**
 * HTTP utilities and PumpUI request helpers.
 */
const https = require("https");
const { loadConfig } = require("./config");

// Reuse TCP connections across requests (saves 150-300ms TLS handshake per request)
const keepAliveAgent = new https.Agent({
  keepAlive: true,
  maxSockets: 10,
  maxFreeSockets: 5,
});

function httpsRequest(url, method, headers) {
  return new Promise((resolve, reject) => {
    const parsedUrl = new URL(url);
    const opts = {
      hostname: parsedUrl.hostname,
      path: parsedUrl.pathname + parsedUrl.search,
      method,
      headers,
      agent: keepAliveAgent,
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

module.exports = { httpsRequest, httpsGet, pumpRequest, pumpGet, pumpPost };
