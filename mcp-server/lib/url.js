"use strict";

function buildUrl(baseUrl, pathname, params = {}) {
  const url = new URL(baseUrl);
  const basePath = url.pathname.replace(/\/$/, "");
  const nextPath = String(pathname).replace(/^\/+/, "");
  url.pathname = `${basePath}/${nextPath}`;
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null) {
      url.searchParams.set(key, String(value));
    }
  }
  return url.toString();
}

function buildRelativePath(pathname, params = {}) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null) {
      search.set(key, String(value));
    }
  }
  const query = search.toString();
  return query ? `${pathname}?${query}` : pathname;
}

module.exports = { buildUrl, buildRelativePath };
