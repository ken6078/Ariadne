#!/usr/bin/env python3
"""
JaCoCo Coverage HTTP Adapter
=============================
Bridges JaCoCo TCP server -> Istanbul-compatible HTTP REST API.

Endpoints:
  GET /coverage/object  -> Istanbul-format JSON coverage data
  GET /coverage/reset   -> Reset JaCoCo coverage counters
  GET /health           -> Health check

The Istanbul format allows direct reuse of the existing
IstanbulImplementation telemetry collector in the aiguide framework.
"""

import json
import os
import subprocess
import tempfile
import logging
import xml.etree.ElementTree as ET
from http.server import HTTPServer, BaseHTTPRequestHandler

logging.basicConfig(
    level=logging.INFO,
    format="[coverage_adapter] %(asctime)s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

JACOCO_CLI = os.environ.get("JACOCO_CLI", "/app/jacococli.jar")
JACOCO_HOST = os.environ.get("JACOCO_HOST", "localhost")
JACOCO_PORT = int(os.environ.get("JACOCO_PORT", "6300"))
CLASS_FILES = os.environ.get("CLASS_FILES", "/app/classes")
ADAPTER_PORT = int(os.environ.get("ADAPTER_PORT", "8081"))


def dump_exec(dest_file: str, reset: bool = False) -> bool:
    """Dump coverage data from JaCoCo TCP server to .exec file."""
    cmd = [
        "java", "-jar", JACOCO_CLI,
        "dump",
        "--address", JACOCO_HOST,
        "--port", str(JACOCO_PORT),
        "--destfile", dest_file,
    ]
    if reset:
        cmd.append("--reset")
    try:
        subprocess.run(cmd, check=True, timeout=10, capture_output=True)
        return True
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        log.error("JaCoCo dump failed: %s", e)
        return False


def generate_xml_report(exec_file: str, xml_file: str) -> bool:
    """Generate XML report from .exec file using jacococli."""
    cmd = [
        "java", "-jar", JACOCO_CLI,
        "report", exec_file,
        "--classfiles", CLASS_FILES,
        "--xml", xml_file,
    ]
    try:
        subprocess.run(cmd, check=True, timeout=30, capture_output=True)
        return True
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        log.error("JaCoCo report generation failed: %s", e)
        return False


def parse_xml_to_istanbul(xml_file: str) -> dict:
    """
    Parse JaCoCo XML report and convert to Istanbul-compatible JSON.

    Istanbul format expected by IstanbulHttpCoverageCollector:
    {
      "pkg/File.java": {
        "s": {"0": count, "1": count, ...},
        "b": {"0": [true_count, false_count], ...}
      }
    }

    JaCoCo XML <line> attributes:
      nr  = line number
      mi  = missed instructions
      ci  = covered instructions
      mb  = missed branches
      cb  = covered branches
    """
    result = {}
    try:
        tree = ET.parse(xml_file)
        root = tree.getroot()
    except ET.ParseError as e:
        log.error("XML parse error: %s", e)
        return result

    for package in root.findall(".//package"):
        pkg_name = package.get("name", "")
        for sourcefile in package.findall("sourcefile"):
            sf_name = sourcefile.get("name", "")
            file_key = f"{pkg_name}/{sf_name}" if pkg_name else sf_name

            statements = {}
            branches = {}
            stmt_idx = 0
            branch_idx = 0

            for line in sourcefile.findall("line"):
                ci = int(line.get("ci", "0"))
                mi = int(line.get("mi", "0"))
                cb = int(line.get("cb", "0"))
                mb = int(line.get("mb", "0"))

                # Statement: any line with instructions is a statement
                if ci + mi > 0:
                    statements[str(stmt_idx)] = ci
                    stmt_idx += 1

                # Branch: each branch decision point
                if cb + mb > 0:
                    branches[str(branch_idx)] = [cb, mb]
                    branch_idx += 1

            if statements or branches:
                result[file_key] = {"s": statements, "b": branches}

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
        with tempfile.TemporaryDirectory() as tmpdir:
            exec_file = os.path.join(tmpdir, "jacoco.exec")
            xml_file = os.path.join(tmpdir, "report.xml")

            if not dump_exec(exec_file, reset=False):
                self._send_json(503, {"error": "JaCoCo dump failed"})
                return

            if not generate_xml_report(exec_file, xml_file):
                self._send_json(503, {"error": "Report generation failed"})
                return

            istanbul_data = parse_xml_to_istanbul(xml_file)
            self._send_json(200, istanbul_data)

    def _handle_coverage_reset(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            exec_file = os.path.join(tmpdir, "jacoco-reset.exec")
            if dump_exec(exec_file, reset=True):
                self._send_json(200, {"status": "reset"})
            else:
                self._send_json(503, {"error": "JaCoCo reset failed"})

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
    server = HTTPServer(("0.0.0.0", ADAPTER_PORT), CoverageHandler)
    log.info("Coverage adapter listening on port %d", ADAPTER_PORT)
    log.info("JaCoCo TCP target: %s:%d", JACOCO_HOST, JACOCO_PORT)
    log.info("Class files: %s", CLASS_FILES)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("Shutting down")
        server.shutdown()


if __name__ == "__main__":
    main()
