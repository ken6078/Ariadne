/*
 * In-process V8 coverage endpoint for Node-based AUT candidates.
 *
 * Mount this file into a container and start Node with:
 *   NODE_OPTIONS="--require /app/coverage/node_v8_coverage_register.js"
 *
 * Endpoints:
 *   GET /coverage/object
 *   GET /coverage/reset
 *   GET /health
 *
 * The output is Istanbul-shaped so AgentOccam's existing HTTP collector can
 * reuse it. This is experimental V8 range/function coverage, not final
 * source-instrumented Istanbul line coverage.
 */
"use strict";

const http = require("http");
const inspector = require("inspector");

const PORT = Number.parseInt(process.env.V8_COVERAGE_PORT || "9228", 10);
const EXCLUDE = (process.env.V8_COVERAGE_EXCLUDE || "node:,node_modules,/node_modules/,webpack/bootstrap,node_v8_coverage_register.js")
  .split(",")
  .map((item) => item.trim())
  .filter(Boolean);
const INCLUDE = (process.env.V8_COVERAGE_INCLUDE || "")
  .split(",")
  .map((item) => item.trim())
  .filter(Boolean);

const session = new inspector.Session();
let coverageStarted = false;

function call(method, params = {}) {
  return new Promise((resolve, reject) => {
    session.post(method, params, (err, result) => {
      if (err) {
        reject(err);
      } else {
        resolve(result || {});
      }
    });
  });
}

async function startCoverage() {
  if (coverageStarted) {
    return;
  }
  await call("Profiler.enable");
  await call("Profiler.startPreciseCoverage", {
    callCount: true,
    detailed: true,
    allowTriggeredUpdates: true,
  });
  coverageStarted = true;
}

async function resetCoverage() {
  await call("Profiler.enable");
  if (coverageStarted) {
    try {
      await call("Profiler.stopPreciseCoverage");
    } catch (_err) {
      // If the current inspector session lost state, starting again below is enough.
    }
  }
  coverageStarted = false;
  await startCoverage();
}

async function takeCoverage() {
  await startCoverage();
  try {
    return await call("Profiler.takePreciseCoverage");
  } catch (err) {
    if (!String(err && err.message).includes("Precise coverage has not been started")) {
      throw err;
    }
    coverageStarted = false;
    await startCoverage();
    return await call("Profiler.takePreciseCoverage");
  }
}

function shouldInclude(url) {
  if (!url) {
    return false;
  }
  if (EXCLUDE.some((token) => url.includes(token))) {
    return false;
  }
  if (INCLUDE.length) {
    return INCLUDE.some((token) => url.includes(token));
  }
  return true;
}

function normalizeUrl(url) {
  if (url.startsWith("file://")) {
    return decodeURIComponent(url.slice("file://".length)).replace(/^\/+/, "");
  }
  return url.replace(/^\/+/, "");
}

function v8ToIstanbul(scripts) {
  const output = {};
  for (const script of scripts || []) {
    const url = String(script.url || "");
    if (!shouldInclude(url)) {
      continue;
    }
    const file = normalizeUrl(url);
    const statements = {};
    const branches = {};
    let s = 0;
    let b = 0;
    for (const fn of script.functions || []) {
      const ranges = fn.ranges || [];
      for (const range of ranges) {
        statements[String(s)] = Math.max(0, Number.parseInt(range.count || 0, 10));
        s += 1;
      }
      if (ranges.length > 1) {
        const counts = ranges.slice(1).map((range) => Math.max(0, Number.parseInt(range.count || 0, 10)));
        if (counts.length) {
          branches[String(b)] = counts;
          b += 1;
        }
      }
    }
    if (Object.keys(statements).length) {
      output[file] = { s: statements, b: branches };
    }
  }
  return output;
}

function sendJson(res, status, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(status, {
    "Content-Type": "application/json",
    "Content-Length": Buffer.byteLength(body),
  });
  res.end(body);
}

async function handle(req, res) {
  try {
    if (req.url === "/health") {
      sendJson(res, 200, { status: "ok", pid: process.pid, coverageStarted });
      return;
    }
    if (req.url === "/coverage/reset") {
      await resetCoverage();
      sendJson(res, 200, { status: "reset" });
      return;
    }
    if (req.url === "/coverage/object") {
      const result = await takeCoverage();
      sendJson(res, 200, v8ToIstanbul(result.result || []));
      return;
    }
    sendJson(res, 404, { error: "not found" });
  } catch (err) {
    sendJson(res, 503, { error: String(err && err.stack ? err.stack : err) });
  }
}

try {
  session.connect();
  startCoverage().catch((err) => {
    console.error("[node_v8_coverage] start failed:", err && err.stack ? err.stack : err);
  });
  http.createServer((req, res) => {
    handle(req, res);
  }).listen(PORT, "0.0.0.0", () => {
    console.log(`[node_v8_coverage] listening on ${PORT}`);
  });
} catch (err) {
  console.error("[node_v8_coverage] failed:", err && err.stack ? err.stack : err);
}
