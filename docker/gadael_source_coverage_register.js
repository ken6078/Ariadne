/*
 * Fixed-universe Istanbul source coverage endpoint for the Gadael Node server.
 *
 * Gadael's image already ships istanbul@0.4.5 as a development dependency.
 * Loading this module through NODE_OPTIONS installs a require hook before
 * app.js is loaded and initializes zero-count records for every production
 * server source file. The denominator therefore does not depend on which
 * routes an exploration happens to execute.
 *
 * Scope: server-side application JavaScript only. Browser-side Angular source
 * is deliberately excluded until a client collection channel exists.
 */
"use strict";

var fs = require("fs");
var http = require("http");
var Module = require("module");
var path = require("path");
var istanbul = require("istanbul");

var APP_ROOT = path.resolve(process.env.SOURCE_COVERAGE_ROOT || "/app");
var PORT = parseInt(process.env.SOURCE_COVERAGE_PORT || "9228", 10);
var CLIENT_PUBLIC_ROOT = path.resolve(process.env.CLIENT_PUBLIC_ROOT || "/app/public");
var CLIENT_JS_ROOT = path.resolve(process.env.CLIENT_JS_ROOT || "/app/public/js");
var CLIENT_BOOTSTRAP_NAME = process.env.CLIENT_COVERAGE_BOOTSTRAP || "coverage-browser-reporter.js";
var APP_VERSION = "unknown";
try {
  APP_VERSION = JSON.parse(fs.readFileSync(path.join(APP_ROOT, "package.json"), "utf8")).version || APP_VERSION;
} catch (err) {
  console.error("[gadael_source_coverage] unable to read package version: " + err.message);
}
var INCLUDE = String(
  process.env.SOURCE_COVERAGE_INCLUDE ||
    "app.js,config.js,models.js,api/,modules/,rest/,schema/"
)
  .split(",")
  .map(function (entry) { return entry.trim().replace(/\\/g, "/"); })
  .filter(Boolean);
var baseline = {};
var browserBaseline = {};
var browserCoverage = {};
var skipped = [];
var originalJs = Module._extensions[".js"];

function relativeName(filename) {
  return path.relative(APP_ROOT, filename).replace(/\\/g, "/");
}

function shouldInstrument(filename) {
  var rel = relativeName(filename);
  if (!rel || rel.indexOf("../") === 0 || path.extname(rel) !== ".js") {
    return false;
  }
  return INCLUDE.some(function (rule) {
    return rule.slice(-1) === "/" ? rel.indexOf(rule) === 0 : rel === rule;
  });
}

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function instrument(filename, source) {
  var instrumenter = new istanbul.Instrumenter({
    coverageVariable: "__coverage__",
    compact: false,
    preserveComments: true,
  });
  var rel = relativeName(filename);
  var generated = instrumenter.instrumentSync(source, rel);
  if (!baseline[rel]) {
    baseline[rel] = clone(instrumenter.lastFileCoverage());
  }
  return generated;
}

function instrumentWithKey(fileKey, source) {
  var instrumenter = new istanbul.Instrumenter({
    coverageVariable: "__coverage__",
    compact: false,
    preserveComments: true,
  });
  var generated = instrumenter.instrumentSync(source, fileKey);
  return {
    code: generated,
    coverage: clone(instrumenter.lastFileCoverage()),
  };
}

function recordSourceFile(filename) {
  if (!shouldInstrument(filename)) {
    return;
  }
  try {
    instrument(filename, fs.readFileSync(filename, "utf8"));
  } catch (err) {
    skipped.push(relativeName(filename));
    console.error("[gadael_source_coverage] unable to instrument " + relativeName(filename) + ": " + err.message);
  }
}

function walk(target) {
  if (!fs.existsSync(target)) {
    return;
  }
  var stat = fs.statSync(target);
  if (stat.isDirectory()) {
    fs.readdirSync(target).sort().forEach(function (name) {
      walk(path.join(target, name));
    });
    return;
  }
  recordSourceFile(target);
}

function buildBaseline() {
  INCLUDE.forEach(function (rule) {
    walk(path.join(APP_ROOT, rule));
  });
}

function relativeClientName(filename) {
  return path.relative(CLIENT_PUBLIC_ROOT, filename).replace(/\\/g, "/");
}

function buildClientCoverageBootstrap() {
  if (!fs.existsSync(CLIENT_JS_ROOT)) {
    return;
  }

  fs.readdirSync(CLIENT_JS_ROOT).sort().forEach(function (name) {
    if (!/\.js$/i.test(name) || name === CLIENT_BOOTSTRAP_NAME) {
      return;
    }
    var filename = path.join(CLIENT_JS_ROOT, name);
    var rel = relativeClientName(filename);
    var result = instrumentWithKey(rel, fs.readFileSync(filename, "utf8"));
    browserBaseline[rel] = result.coverage;
    fs.writeFileSync(filename, result.code, "utf8");
  });

  var bootstrapPath = path.join(CLIENT_JS_ROOT, CLIENT_BOOTSTRAP_NAME);
  var bootstrap = [
    "(function () {",
    "  window.__coverage__ = window.__coverage__ || {};",
    "  var baseline = " + JSON.stringify(browserBaseline) + ";",
    "  Object.keys(baseline).forEach(function (key) {",
    "    if (!window.__coverage__[key]) {",
    "      window.__coverage__[key] = baseline[key];",
    "    }",
    "  });",
    "  function sendCoverage() {",
    "    try {",
    "      if (!window.__coverage__ || typeof fetch !== 'function') { return; }",
    "      fetch('/coverage/browser', {",
    "        method: 'POST',",
    "        headers: { 'Content-Type': 'application/json' },",
    "        body: JSON.stringify({ coverage: window.__coverage__ }),",
    "        credentials: 'same-origin',",
    "        keepalive: true",
    "      }).catch(function () {});",
    "    } catch (_err) {}",
    "  }",
    "  window.addEventListener('load', function () {",
    "    sendCoverage();",
    "    window.setInterval(sendCoverage, 3000);",
    "  });",
    "  window.addEventListener('pagehide', sendCoverage);",
    "  window.addEventListener('beforeunload', sendCoverage);",
    "})();",
  ].join("\n");
  fs.writeFileSync(bootstrapPath, bootstrap, "utf8");

  ["index.html", "index-dev.html"].forEach(function (name) {
    var htmlPath = path.join(CLIENT_PUBLIC_ROOT, name);
    if (!fs.existsSync(htmlPath)) {
      return;
    }
    var html = fs.readFileSync(htmlPath, "utf8");
    if (html.indexOf(CLIENT_BOOTSTRAP_NAME) >= 0) {
      return;
    }
    html = html.replace(
      '<script data-main="js/optimized" src="bower_components/requirejs/require.js"></script>',
      '<script src="js/' + CLIENT_BOOTSTRAP_NAME + '"></script>\n  <script data-main="js/optimized" src="bower_components/requirejs/require.js"></script>'
    );
    fs.writeFileSync(htmlPath, html, "utf8");
  });
}

function ensureCoverageObject() {
  if (!global.__coverage__ || typeof global.__coverage__ !== "object") {
    global.__coverage__ = {};
  }
  Object.keys(baseline).forEach(function (filename) {
    if (!global.__coverage__[filename]) {
      global.__coverage__[filename] = clone(baseline[filename]);
    }
  });
}

function zeroCounts(fileCoverage) {
  Object.keys(fileCoverage.s || {}).forEach(function (key) {
    fileCoverage.s[key] = 0;
  });
  Object.keys(fileCoverage.f || {}).forEach(function (key) {
    fileCoverage.f[key] = 0;
  });
  Object.keys(fileCoverage.b || {}).forEach(function (key) {
    fileCoverage.b[key] = (fileCoverage.b[key] || []).map(function () { return 0; });
  });
}

function resetCoverage() {
  ensureCoverageObject();
  Object.keys(baseline).forEach(function (filename) {
    zeroCounts(global.__coverage__[filename]);
  });
  browserCoverage = {};
}

function currentCoverage() {
  ensureCoverageObject();
  var output = clone(browserBaseline);
  Object.keys(baseline).sort().forEach(function (filename) {
    output[filename] = clone(global.__coverage__[filename]);
  });
  output = mergeCoveragePayloads(output, browserCoverage);
  return output;
}

function denominatorStats() {
  var payload = currentCoverage();
  var statements = 0;
  var branches = 0;
  Object.keys(payload).forEach(function (filename) {
    var fileCoverage = payload[filename];
    statements += Object.keys(fileCoverage.s || {}).length;
    Object.keys(fileCoverage.b || {}).forEach(function (key) {
      branches += (fileCoverage.b[key] || []).length;
    });
  });
  return {
    files: Object.keys(payload).length,
    statements: statements,
    branches: branches,
    skipped: skipped.length,
    scope: "gadael-full-app",
    browserFiles: Object.keys(browserBaseline).length,
    application_version: APP_VERSION,
  };
}

function mergeCounterValue(oldValue, newValue) {
  return Math.max(parseInt(oldValue || 0, 10) || 0, parseInt(newValue || 0, 10) || 0);
}

function mergeCounterList(oldList, newList) {
  var merged = [];
  var size = Math.max((oldList || []).length, (newList || []).length);
  for (var idx = 0; idx < size; idx += 1) {
    merged.push(mergeCounterValue((oldList || [])[idx], (newList || [])[idx]));
  }
  return merged;
}

function mergeCounterDict(oldDict, newDict, merger) {
  var merged = {};
  oldDict = oldDict || {};
  newDict = newDict || {};
  Object.keys(Object.assign({}, oldDict, newDict)).sort().forEach(function (key) {
    if (Object.prototype.hasOwnProperty.call(oldDict, key) && Object.prototype.hasOwnProperty.call(newDict, key)) {
      merged[key] = merger(oldDict[key], newDict[key]);
    } else if (Object.prototype.hasOwnProperty.call(newDict, key)) {
      merged[key] = clone(newDict[key]);
    } else {
      merged[key] = clone(oldDict[key]);
    }
  });
  return merged;
}

function mergeFileCoverage(oldFile, newFile) {
  var merged = clone(oldFile || {});
  ["path", "statementMap", "branchMap", "fnMap"].forEach(function (metaKey) {
    if (!merged[metaKey] && newFile[metaKey]) {
      merged[metaKey] = clone(newFile[metaKey]);
    }
  });
  merged.s = mergeCounterDict((oldFile || {}).s, (newFile || {}).s, mergeCounterValue);
  merged.f = mergeCounterDict((oldFile || {}).f, (newFile || {}).f, mergeCounterValue);
  merged.b = mergeCounterDict((oldFile || {}).b, (newFile || {}).b, mergeCounterList);
  return merged;
}

function mergeCoveragePayloads(oldPayload, newPayload) {
  var merged = {};
  oldPayload = oldPayload || {};
  newPayload = newPayload || {};
  Object.keys(Object.assign({}, oldPayload, newPayload)).sort().forEach(function (key) {
    if (oldPayload[key] && newPayload[key]) {
      merged[key] = mergeFileCoverage(oldPayload[key], newPayload[key]);
    } else if (newPayload[key]) {
      merged[key] = clone(newPayload[key]);
    } else {
      merged[key] = clone(oldPayload[key]);
    }
  });
  return merged;
}

function sendJson(res, status, payload) {
  var body = JSON.stringify(payload);
  res.writeHead(status, {
    "Content-Type": "application/json",
    "Content-Length": Buffer.byteLength(body),
  });
  res.end(body);
}

function handle(req, res) {
  if (req.method === "POST" && req.url === "/coverage/browser") {
    var rawBody = "";
    req.on("data", function (chunk) {
      rawBody += chunk;
    });
    req.on("end", function () {
      try {
        var parsed = rawBody ? JSON.parse(rawBody) : {};
        var payload = parsed.coverage && typeof parsed.coverage === "object" ? parsed.coverage : parsed;
        browserCoverage = mergeCoveragePayloads(browserCoverage, payload || {});
        sendJson(res, 200, { status: "ok", browserFiles: Object.keys(browserCoverage).length });
      } catch (err) {
        sendJson(res, 400, { error: "invalid json" });
      }
    });
    return;
  }
  if (req.url === "/health") {
    sendJson(res, 200, Object.assign({ status: "ok", pid: process.pid }, denominatorStats()));
    return;
  }
  if (req.url === "/coverage/reset") {
    resetCoverage();
    sendJson(res, 200, Object.assign({ status: "reset" }, denominatorStats()));
    return;
  }
  if (req.url === "/coverage/object") {
    sendJson(res, 200, currentCoverage());
    return;
  }
  sendJson(res, 404, { error: "not found" });
}

try {
  buildBaseline();
  buildClientCoverageBootstrap();
  ensureCoverageObject();
  Module._extensions[".js"] = function (module, filename) {
    if (!shouldInstrument(filename)) {
      return originalJs(module, filename);
    }
    try {
      module._compile(instrument(filename, fs.readFileSync(filename, "utf8")), filename);
    } catch (err) {
      console.error("[gadael_source_coverage] runtime hook fallback for " + relativeName(filename) + ": " + err.message);
      return originalJs(module, filename);
    }
  };
  var server = http.createServer(handle);
  server.on("error", function (err) {
    if (err && err.code === "EADDRINUSE") {
      console.error("[gadael_source_coverage] endpoint already served in another process; instrumentation remains active");
      return;
    }
    console.error("[gadael_source_coverage] endpoint failed: " + (err.stack || err));
  });
  server.listen(PORT, "0.0.0.0", function () {
    var stats = denominatorStats();
    console.log(
      "[gadael_source_coverage] listening on " + PORT +
      " with fixed server-source denominator: " + stats.files + " files, " +
      stats.statements + " statements, " + stats.branches + " branches"
    );
  });
} catch (err) {
  console.error("[gadael_source_coverage] failed: " + (err.stack || err));
}
