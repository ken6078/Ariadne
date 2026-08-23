#!/usr/bin/env python3
"""
PHP/Xdebug Coverage HTTP Adapter for Faveo Helpdesk
====================================================
Bridges Xdebug code coverage data → Istanbul-compatible HTTP REST API.

Endpoints:
  GET /coverage/object  -> Istanbul-format JSON coverage data
  GET /coverage/reset   -> Reset coverage counters
  GET /health           -> Health check
"""

import json
import logging
import os
import urllib.request
from http.server import HTTPServer, BaseHTTPRequestHandler

logging.basicConfig(
    level=logging.INFO,
    format="[coverage_adapter] %(asctime)s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

PHP_COVERAGE_URL = os.environ.get(
    "PHP_COVERAGE_URL", "http://localhost:80/_coverage/collector.php"
)
ADAPTER_PORT = int(os.environ.get("ADAPTER_PORT", "8081"))


def fetch_php_coverage(action: str = "object") -> dict:
    """Fetch coverage data from the PHP collector endpoint."""
    url = f"{PHP_COVERAGE_URL}?action={action}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "coverage-adapter"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        log.error("Failed to fetch PHP coverage (%s): %s", action, e)
        return {}


def _sorted_hit_values(values) -> list[int]:
    if isinstance(values, dict):
        items = sorted(
            values.items(),
            key=lambda item: int(item[0]) if str(item[0]).isdigit() else str(item[0]),
        )
        values = [value for _, value in items]
    if not isinstance(values, (list, tuple)):
        return []

    normalized: list[int] = []
    for value in values:
        try:
            normalized.append(max(0, int(value)))
        except Exception:
            normalized.append(0)
    return normalized


def _branch_hits(branch_data) -> list[int]:
    if isinstance(branch_data, dict):
        out_hit = _sorted_hit_values(branch_data.get("out_hit"))
        if out_hit:
            return out_hit
        if "hit" in branch_data:
            try:
                return [max(0, int(branch_data.get("hit", 0)))]
            except Exception:
                return [0]
    return _sorted_hit_values(branch_data)


def _collect_branch_map(data: dict) -> dict[str, list[int]]:
    branch_map: dict[str, list[int]] = {}

    top_level = data.get("branches", {})
    if isinstance(top_level, dict):
        for branch_id, branch_data in top_level.items():
            hits = _branch_hits(branch_data)
            if hits:
                branch_map[str(branch_id)] = hits

    functions = data.get("functions", {})
    if isinstance(functions, dict):
        for function_name, function_data in functions.items():
            if not isinstance(function_data, dict):
                continue
            function_branches = function_data.get("branches", {})
            if not isinstance(function_branches, dict):
                continue
            for branch_id, branch_data in function_branches.items():
                hits = _branch_hits(branch_data)
                if hits:
                    branch_map[f"{function_name}:{branch_id}"] = hits

    return branch_map


def xdebug_to_istanbul(raw_coverage: dict) -> dict:
    """
    Convert Xdebug coverage format to Istanbul-compatible JSON.

    Handles two formats:
    - Old: { "/path/file.php": { "10": 3, "11": 0 } }
    - New: { "/path/file.php": { "lines": { "10": 3 }, "branches": {...} } }

    Istanbul format: { "path/file.php": { "s": { "0": count }, "b": {...} } }
    """
    result = {}
    for filepath, data in raw_coverage.items():
        clean_path = filepath
        for prefix in ["/var/www/html/"]:
            if clean_path.startswith(prefix):
                clean_path = clean_path[len(prefix):]
                break

        # Handle both old and new formats
        if isinstance(data, dict) and 'lines' in data:
            lines = data.get('lines', {})
            branches = _collect_branch_map(data)
        else:
            lines = data if isinstance(data, dict) else {}
            branches = {}

        # Convert lines to statements
        statements = {}
        if isinstance(lines, dict):
            line_items = [(k, v) for k, v in lines.items() if str(k).isdigit()]
            for idx, (line_no, count) in enumerate(sorted(line_items, key=lambda x: int(x[0]))):
                statements[str(idx)] = max(0, int(count) if isinstance(count, (int, float)) else 0)

        # Convert branches (may be empty list [] or dict)
        branch_map = {}
        if isinstance(branches, dict):
            for branch_id, branch_data in branches.items():
                hits = _branch_hits(branch_data)
                if hits:
                    branch_map[str(branch_id)] = hits

        if statements:
            result[clean_path] = {"s": statements, "b": branch_map}

    return result


class CoverageHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/coverage/object":
            self._handle_coverage_object()
        elif self.path == "/coverage/reset":
            self._handle_coverage_reset()
        elif self.path == "/health":
            self._send_json(200, {"status": "ok"})
        else:
            self._send_json(404, {"error": "not found"})

    def _handle_coverage_object(self):
        raw = fetch_php_coverage("object")
        istanbul = xdebug_to_istanbul(raw)
        self._send_json(200, istanbul)

    def _handle_coverage_reset(self):
        result = fetch_php_coverage("reset")
        self._send_json(200, result if result else {"status": "reset"})

    def _send_json(self, status: int, data: dict):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        log.info("%s - %s", self.address_string(), fmt % args)


def main():
    log.info("Starting PHP/Xdebug Coverage Adapter on port %d", ADAPTER_PORT)
    log.info("PHP coverage URL: %s", PHP_COVERAGE_URL)
    server = HTTPServer(("0.0.0.0", ADAPTER_PORT), CoverageHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("Shutting down")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
