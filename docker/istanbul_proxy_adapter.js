#!/usr/bin/env node
"use strict";

const http = require("http");
const https = require("https");
const { URL } = require("url");

const adapterPort = Number(process.env.ADAPTER_PORT || "6969");
const upstreamCoverageUrl = process.env.UPSTREAM_COVERAGE_URL || "http://127.0.0.1:3001/__coverage__";
const upstreamResetUrl = process.env.UPSTREAM_RESET_URL || "";
const upstreamResetMethod = String(process.env.UPSTREAM_RESET_METHOD || "GET").toUpperCase();

function sendJson(res, status, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(status, {
    "Content-Type": "application/json",
    "Content-Length": Buffer.byteLength(body),
  });
  res.end(body);
}

function requestJson(rawUrl, method = "GET") {
  return new Promise((resolve, reject) => {
    const url = new URL(rawUrl);
    const client = url.protocol === "https:" ? https : http;
    const req = client.request(
      {
        protocol: url.protocol,
        hostname: url.hostname,
        port: url.port,
        path: `${url.pathname}${url.search}`,
        method,
        timeout: 10000,
      },
      (res) => {
        let body = "";
        res.setEncoding("utf8");
        res.on("data", (chunk) => {
          body += chunk;
        });
        res.on("end", () => {
          if ((res.statusCode || 500) >= 400) {
            reject(new Error(`upstream ${rawUrl} returned ${res.statusCode || 500}`));
            return;
          }
          try {
            resolve(JSON.parse(body || "{}"));
          } catch (error) {
            reject(error);
          }
        });
      }
    );
    req.on("timeout", () => req.destroy(new Error(`timeout fetching ${rawUrl}`)));
    req.on("error", reject);
    req.end();
  });
}

function normalizeCoveragePayload(payload) {
  if (!payload || typeof payload !== "object") {
    return {};
  }
  if (payload.coverage && typeof payload.coverage === "object") {
    return payload.coverage;
  }
  return payload;
}

async function handleCoverageObject(res) {
  try {
    const payload = await requestJson(upstreamCoverageUrl);
    sendJson(res, 200, normalizeCoveragePayload(payload));
  } catch (error) {
    sendJson(res, 503, { error: String(error && error.message ? error.message : error) });
  }
}

async function handleCoverageReset(res) {
  if (!upstreamResetUrl) {
    sendJson(res, 200, { status: "noop" });
    return;
  }
  try {
    const payload = await requestJson(upstreamResetUrl, upstreamResetMethod);
    sendJson(res, 200, payload && typeof payload === "object" ? payload : { status: "reset" });
  } catch (error) {
    sendJson(res, 503, { error: String(error && error.message ? error.message : error) });
  }
}

const server = http.createServer(async (req, res) => {
  if (req.url === "/coverage/object") {
    await handleCoverageObject(res);
    return;
  }
  if (req.url === "/coverage/reset") {
    await handleCoverageReset(res);
    return;
  }
  if (req.url === "/health") {
    sendJson(res, 200, { status: "ok" });
    return;
  }
  sendJson(res, 404, { error: "not found" });
});

server.listen(adapterPort, "0.0.0.0", () => {
  console.log(`[istanbul_proxy_adapter] listening on ${adapterPort}`);
  console.log(`[istanbul_proxy_adapter] upstream coverage: ${upstreamCoverageUrl}`);
  console.log(
    `[istanbul_proxy_adapter] upstream reset: ${upstreamResetUrl ? `${upstreamResetMethod} ${upstreamResetUrl}` : "noop"}`
  );
});
