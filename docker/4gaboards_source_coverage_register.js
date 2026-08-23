"use strict";

const fs = require("fs");
const http = require("http");
const path = require("path");
const Module = require("module");

const { createInstrumenter } = require("/app/client/node_modules/istanbul-lib-instrument");

const APP_ROOT = path.resolve(process.env.SOURCE_COVERAGE_ROOT || "/app/server");
const PORT = parseInt(process.env.SOURCE_COVERAGE_PORT || "6969", 10);
const SERVER_INCLUDE = String(
  process.env.SOURCE_COVERAGE_INCLUDE || "app.js,api/,config/,db/,utils/,get-config.js"
)
  .split(",")
  .map((entry) => entry.trim().replace(/\\/g, "/"))
  .filter(Boolean);

const originalJs = Module._extensions[".js"];
const baseline = {};
let browserCoverage = {};

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function relativeServerName(filename) {
  return path.relative(APP_ROOT, filename).replace(/\\/g, "/");
}

function shouldInstrumentServer(filename) {
  const rel = relativeServerName(filename);
  if (!rel || rel.startsWith("../") || path.extname(rel) !== ".js") {
    return false;
  }
  return SERVER_INCLUDE.some((rule) => (rule.endsWith("/") ? rel.startsWith(rule) : rel === rule));
}

function instrumentServerSource(filename, source) {
  const instrumenter = createInstrumenter({ coverageVariable: "__coverage__", compact: false });
  const rel = relativeServerName(filename);
  const generated = instrumenter.instrumentSync(source, rel);
  if (!baseline[rel]) {
    baseline[rel] = clone(instrumenter.lastFileCoverage());
  }
  return generated;
}

function walkServer(target) {
  if (!fs.existsSync(target)) {
    return;
  }
  const stat = fs.statSync(target);
  if (stat.isDirectory()) {
    for (const name of fs.readdirSync(target).sort()) {
      walkServer(path.join(target, name));
    }
    return;
  }
  if (!shouldInstrumentServer(target)) {
    return;
  }
  instrumentServerSource(target, fs.readFileSync(target, "utf8"));
}

function seedServerBaseline() {
  for (const rule of SERVER_INCLUDE) {
    walkServer(path.join(APP_ROOT, rule));
  }
}

function ensureServerCoverageObject() {
  if (!global.__coverage__ || typeof global.__coverage__ !== "object") {
    global.__coverage__ = {};
  }
  for (const filename of Object.keys(baseline)) {
    if (!global.__coverage__[filename]) {
      global.__coverage__[filename] = clone(baseline[filename]);
    }
  }
}

function zeroCounts(fileCoverage) {
  for (const key of Object.keys(fileCoverage.s || {})) {
    fileCoverage.s[key] = 0;
  }
  for (const key of Object.keys(fileCoverage.f || {})) {
    fileCoverage.f[key] = 0;
  }
  for (const key of Object.keys(fileCoverage.b || {})) {
    fileCoverage.b[key] = (fileCoverage.b[key] || []).map(() => 0);
  }
}

function mergeCounterValue(oldValue, newValue) {
  const oldNum = Number(oldValue) || 0;
  const newNum = Number(newValue) || 0;
  return Math.max(oldNum, newNum);
}

function mergeArrayCoverage(oldValue, newValue) {
  const oldList = Array.isArray(oldValue) ? oldValue : [];
  const newList = Array.isArray(newValue) ? newValue : [];
  const size = Math.max(oldList.length, newList.length);
  const merged = [];
  for (let index = 0; index < size; index += 1) {
    merged.push(mergeCounterValue(oldList[index], newList[index]));
  }
  return merged;
}

function mergeCounterDict(oldDict, newDict, merger) {
  const merged = {};
  const oldCov = oldDict && typeof oldDict === "object" ? oldDict : {};
  const newCov = newDict && typeof newDict === "object" ? newDict : {};
  for (const key of Object.keys({ ...oldCov, ...newCov }).sort()) {
    if (Object.prototype.hasOwnProperty.call(oldCov, key) && Object.prototype.hasOwnProperty.call(newCov, key)) {
      merged[key] = merger(oldCov[key], newCov[key]);
    } else if (Object.prototype.hasOwnProperty.call(newCov, key)) {
      merged[key] = clone(newCov[key]);
    } else {
      merged[key] = clone(oldCov[key]);
    }
  }
  return merged;
}

function mergeFileCoverage(oldFile, newFile) {
  const merged = clone(oldFile || {});
  for (const metaKey of ["path", "statementMap", "branchMap", "fnMap"]) {
    if (!merged[metaKey] && newFile[metaKey]) {
      merged[metaKey] = clone(newFile[metaKey]);
    }
  }
  merged.s = mergeCounterDict(oldFile && oldFile.s, newFile && newFile.s, mergeCounterValue);
  merged.f = mergeCounterDict(oldFile && oldFile.f, newFile && newFile.f, mergeCounterValue);
  merged.b = mergeCounterDict(oldFile && oldFile.b, newFile && newFile.b, mergeArrayCoverage);
  return merged;
}

function mergeCoveragePayloads(oldPayload, newPayload) {
  const merged = {};
  const oldCov = oldPayload && typeof oldPayload === "object" ? oldPayload : {};
  const newCov = newPayload && typeof newPayload === "object" ? newPayload : {};
  for (const filename of Object.keys({ ...oldCov, ...newCov }).sort()) {
    if (oldCov[filename] && newCov[filename]) {
      merged[filename] = mergeFileCoverage(oldCov[filename], newCov[filename]);
    } else if (newCov[filename]) {
      merged[filename] = clone(newCov[filename]);
    } else {
      merged[filename] = clone(oldCov[filename]);
    }
  }
  return merged;
}

function currentCoverage() {
  ensureServerCoverageObject();
  const serverPayload = {};
  for (const filename of Object.keys(baseline).sort()) {
    serverPayload[filename] = clone(global.__coverage__[filename]);
  }
  return mergeCoveragePayloads(serverPayload, browserCoverage);
}

function resetCoverage() {
  ensureServerCoverageObject();
  for (const filename of Object.keys(baseline)) {
    zeroCounts(global.__coverage__[filename]);
  }
  browserCoverage = {};
}

function denominatorStats() {
  const payload = currentCoverage();
  let files = 0;
  let statements = 0;
  let branches = 0;
  for (const filename of Object.keys(payload)) {
    files += 1;
    const fileCoverage = payload[filename] || {};
    statements += Object.keys(fileCoverage.s || {}).length;
    for (const key of Object.keys(fileCoverage.b || {})) {
      branches += (fileCoverage.b[key] || []).length;
    }
  }
  return {
    files,
    statements,
    branches,
    scope: "4gaboards-full-app",
    browser_files: Object.keys(browserCoverage || {}).length,
  };
}

function readJsonBody(req, callback) {
  let raw = "";
  req.on("data", (chunk) => {
    raw += chunk;
    if (raw.length > 20 * 1024 * 1024) {
      req.destroy();
    }
  });
  req.on("end", () => {
    try {
      const parsed = raw ? JSON.parse(raw) : {};
      callback(null, parsed);
    } catch (error) {
      callback(error);
    }
  });
}

function sendJson(res, status, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(status, {
    "Content-Type": "application/json",
    "Content-Length": Buffer.byteLength(body),
  });
  res.end(body);
}

function handle(req, res) {
  if (req.method === "POST" && req.url === "/coverage/browser") {
    readJsonBody(req, (error, payload) => {
      if (error) {
        sendJson(res, 400, { error: "invalid json" });
        return;
      }
      const wrapped = payload && payload.coverage && typeof payload.coverage === "object" ? payload.coverage : payload;
      if (!wrapped || typeof wrapped !== "object") {
        sendJson(res, 400, { error: "invalid coverage payload" });
        return;
      }
      browserCoverage = mergeCoveragePayloads(browserCoverage, wrapped);
      sendJson(res, 200, { status: "ok", browser_files: Object.keys(browserCoverage).length });
    });
    return;
  }
  if (req.url === "/coverage/object") {
    sendJson(res, 200, currentCoverage());
    return;
  }
  if (req.url === "/coverage/reset") {
    resetCoverage();
    sendJson(res, 200, Object.assign({ status: "reset" }, denominatorStats()));
    return;
  }
  if (req.url === "/health") {
    sendJson(res, 200, Object.assign({ status: "ok", pid: process.pid }, denominatorStats()));
    return;
  }
  sendJson(res, 404, { error: "not found" });
}

seedServerBaseline();
ensureServerCoverageObject();

Module._extensions[".js"] = function patchedExtension(module, filename) {
  if (!shouldInstrumentServer(filename)) {
    return originalJs(module, filename);
  }
  module._compile(instrumentServerSource(filename, fs.readFileSync(filename, "utf8")), filename);
};

const server = http.createServer(handle);
server.listen(PORT, "0.0.0.0", () => {
  const stats = denominatorStats();
  console.log(
    `[4gaboards_source_coverage] listening on ${PORT} with denominator ${stats.files} files / ${stats.statements} statements / ${stats.branches} branches`
  );
});
