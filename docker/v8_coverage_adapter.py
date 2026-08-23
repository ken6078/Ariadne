#!/usr/bin/env python3
"""
V8 Inspector Coverage HTTP Adapter
==================================

Bridges a live Node/V8 inspector endpoint to the Istanbul-shaped coverage
contract used by AgentOccam:

  GET /coverage/object  -> {filename: {"s": {...}, "b": {...}}}
  GET /coverage/reset   -> restart V8 precise coverage counters
  GET /health           -> adapter + inspector status

This is an experimental bootstrap adapter for new JS AUTs. It collects live V8
function/range coverage, then maps each V8 range to a statement-like counter so
the existing IstanbulHttpCoverageCollector can be reused without app-specific
instrumentation.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import socket
import struct
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any


logging.basicConfig(
    level=logging.INFO,
    format="[v8_coverage_adapter] %(asctime)s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

INSPECTOR_HOST = os.environ.get("INSPECTOR_HOST", "app")
INSPECTOR_PORT = int(os.environ.get("INSPECTOR_PORT", "9229"))
INSPECTOR_HOST_HEADER = os.environ.get("INSPECTOR_HOST_HEADER", "localhost")
ADAPTER_PORT = int(os.environ.get("ADAPTER_PORT", "8081"))
CONNECT_TIMEOUT = float(os.environ.get("INSPECTOR_CONNECT_TIMEOUT", "3"))
SCRIPT_INCLUDE = [
    item.strip()
    for item in os.environ.get("SCRIPT_INCLUDE", "").split(",")
    if item.strip()
]
SCRIPT_EXCLUDE = [
    item.strip()
    for item in os.environ.get(
        "SCRIPT_EXCLUDE",
        "node:,node_modules,/node_modules/,webpack/bootstrap,node_v8_coverage_register.js",
    ).split(",")
    if item.strip()
]


class InspectorError(RuntimeError):
    pass


class MinimalWebSocket:
    """Small RFC6455 client enough for local Chrome DevTools JSON RPC."""

    def __init__(self, ws_url: str, timeout: float = CONNECT_TIMEOUT) -> None:
        parsed = urllib.parse.urlparse(ws_url)
        if parsed.scheme != "ws":
            raise InspectorError(f"unsupported websocket scheme: {parsed.scheme}")
        self.host = parsed.hostname or INSPECTOR_HOST
        self.port = parsed.port or INSPECTOR_PORT
        self.connect_host = INSPECTOR_HOST
        self.host_header = INSPECTOR_HOST_HEADER
        self.path = parsed.path or "/"
        if parsed.query:
            self.path += f"?{parsed.query}"
        self.timeout = timeout
        self.sock: socket.socket | None = None

    def __enter__(self) -> "MinimalWebSocket":
        self.connect()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def connect(self) -> None:
        sock = socket.create_connection((self.connect_host, self.port), timeout=self.timeout)
        sock.settimeout(self.timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {self.host_header}:{self.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n"
        )
        sock.sendall(request.encode("ascii"))
        response = self._recv_until(sock, b"\r\n\r\n")
        if b" 101 " not in response.split(b"\r\n", 1)[0]:
            raise InspectorError(f"websocket handshake failed: {response[:120]!r}")
        accept = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")
        if accept.encode("ascii") not in response:
            raise InspectorError("websocket handshake accept mismatch")
        self.sock = sock

    def close(self) -> None:
        if self.sock is not None:
            try:
                self.sock.close()
            finally:
                self.sock = None

    def send_json(self, payload: dict[str, Any]) -> None:
        self._send_text(json.dumps(payload, separators=(",", ":")))

    def recv_json(self) -> dict[str, Any]:
        text = self._recv_text()
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise InspectorError(f"invalid websocket JSON: {text[:120]!r}") from exc

    def _send_text(self, text: str) -> None:
        if self.sock is None:
            raise InspectorError("websocket is not connected")
        payload = text.encode("utf-8")
        header = bytearray([0x81])
        size = len(payload)
        if size < 126:
            header.append(0x80 | size)
        elif size <= 0xFFFF:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", size))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", size))
        mask = os.urandom(4)
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        self.sock.sendall(bytes(header) + mask + masked)

    def _recv_text(self) -> str:
        if self.sock is None:
            raise InspectorError("websocket is not connected")
        chunks: list[bytes] = []
        while True:
            b1, b2 = self._recv_exact(2)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            size = b2 & 0x7F
            if size == 126:
                size = struct.unpack("!H", self._recv_exact(2))[0]
            elif size == 127:
                size = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else b""
            payload = self._recv_exact(size) if size else b""
            if masked:
                payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
            if opcode == 0x8:
                raise InspectorError("websocket closed")
            if opcode == 0x9:
                continue
            if opcode in (0x1, 0x0):
                chunks.append(payload)
                if b1 & 0x80:
                    return b"".join(chunks).decode("utf-8")

    def _recv_exact(self, size: int) -> bytes:
        if self.sock is None:
            raise InspectorError("websocket is not connected")
        data = bytearray()
        while len(data) < size:
            chunk = self.sock.recv(size - len(data))
            if not chunk:
                raise InspectorError("unexpected websocket EOF")
            data.extend(chunk)
        return bytes(data)

    @staticmethod
    def _recv_until(sock: socket.socket, marker: bytes) -> bytes:
        data = bytearray()
        while marker not in data:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data.extend(chunk)
        return bytes(data)


class InspectorClient:
    def __init__(self, host: str = INSPECTOR_HOST, port: int = INSPECTOR_PORT) -> None:
        self.host = host
        self.port = port
        self._next_id = 1
        self._coverage_started = False

    def health(self) -> dict[str, Any]:
        targets = self._targets()
        return {"status": "ok", "targets": len(targets), "coverage_started": self._coverage_started}

    def reset(self) -> None:
        with self._connect() as ws:
            self._call(ws, "Profiler.enable")
            if self._coverage_started:
                try:
                    self._call(ws, "Profiler.stopPreciseCoverage")
                except Exception:
                    pass
            self._call(
                ws,
                "Profiler.startPreciseCoverage",
                {"callCount": True, "detailed": True, "allowTriggeredUpdates": True},
            )
            self._coverage_started = True

    def take_coverage(self) -> list[dict[str, Any]]:
        with self._connect() as ws:
            self._call(ws, "Profiler.enable")
            if not self._coverage_started:
                self._call(
                    ws,
                    "Profiler.startPreciseCoverage",
                    {"callCount": True, "detailed": True, "allowTriggeredUpdates": True},
                )
                self._coverage_started = True
            try:
                response = self._call(ws, "Profiler.takePreciseCoverage")
            except InspectorError as exc:
                if "Precise coverage has not been started" not in str(exc):
                    raise
                self._call(
                    ws,
                    "Profiler.startPreciseCoverage",
                    {"callCount": True, "detailed": True, "allowTriggeredUpdates": True},
                )
                self._coverage_started = True
                response = self._call(ws, "Profiler.takePreciseCoverage")
        result = response.get("result", {}).get("result", [])
        return result if isinstance(result, list) else []

    def _connect(self) -> MinimalWebSocket:
        targets = self._targets()
        if not targets:
            raise InspectorError("no inspector targets")
        ws_url = targets[0].get("webSocketDebuggerUrl")
        if not ws_url:
            raise InspectorError("inspector target has no websocket URL")
        return MinimalWebSocket(str(ws_url))

    def _targets(self) -> list[dict[str, Any]]:
        url = f"http://{self.host}:{self.port}/json/list"
        request = urllib.request.Request(
            url,
            headers={"Host": f"{INSPECTOR_HOST_HEADER}:{self.port}"},
        )
        with urllib.request.urlopen(request, timeout=CONNECT_TIMEOUT) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return payload if isinstance(payload, list) else []

    def _call(
        self,
        ws: MinimalWebSocket,
        method: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        request_id = self._next_id
        self._next_id += 1
        payload: dict[str, Any] = {"id": request_id, "method": method}
        if params is not None:
            payload["params"] = params
        ws.send_json(payload)
        deadline = time.time() + CONNECT_TIMEOUT
        while time.time() < deadline:
            message = ws.recv_json()
            if message.get("id") != request_id:
                continue
            if "error" in message:
                raise InspectorError(f"{method} failed: {message['error']}")
            return message
        raise InspectorError(f"{method} timed out")


def normalize_script_url(url: str) -> str:
    if url.startswith("file://"):
        parsed = urllib.parse.urlparse(url)
        url = urllib.request.url2pathname(parsed.path)
    return url.lstrip("/")


def should_include_script(url: str) -> bool:
    if not url:
        return False
    if any(token in url for token in SCRIPT_EXCLUDE):
        return False
    if SCRIPT_INCLUDE:
        return any(token in url for token in SCRIPT_INCLUDE)
    return True


def v8_to_istanbul(scripts: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    """Convert V8 precise coverage result to Istanbul-shaped counters."""
    output: dict[str, dict[str, dict[str, Any]]] = {}
    for script in scripts:
        url = str(script.get("url") or "")
        if not should_include_script(url):
            continue
        filename = normalize_script_url(url)
        statements: dict[str, int] = {}
        branches: dict[str, list[int]] = {}
        statement_index = 0
        branch_index = 0
        for func in script.get("functions", []) or []:
            ranges = func.get("ranges", []) or []
            for coverage_range in ranges:
                try:
                    count = max(0, int(coverage_range.get("count", 0)))
                except Exception:
                    count = 0
                statements[str(statement_index)] = count
                statement_index += 1
            if len(ranges) > 1:
                branch_counts: list[int] = []
                for coverage_range in ranges[1:]:
                    try:
                        branch_counts.append(max(0, int(coverage_range.get("count", 0))))
                    except Exception:
                        branch_counts.append(0)
                if branch_counts:
                    branches[str(branch_index)] = branch_counts
                    branch_index += 1
        if statements:
            output[filename] = {"s": statements, "b": branches}
    return output


INSPECTOR = InspectorClient()


class CoverageHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/coverage/object":
            self._handle_coverage_object()
        elif self.path == "/coverage/reset":
            self._handle_coverage_reset()
        elif self.path == "/health":
            self._handle_health()
        else:
            self._send_json(404, {"error": "not found"})

    def _handle_health(self) -> None:
        try:
            self._send_json(200, INSPECTOR.health())
        except Exception as exc:
            self._send_json(503, {"status": "unavailable", "error": str(exc)})

    def _handle_coverage_reset(self) -> None:
        try:
            INSPECTOR.reset()
            self._send_json(200, {"status": "reset"})
        except Exception as exc:
            log.exception("coverage reset failed")
            self._send_json(503, {"error": str(exc)})

    def _handle_coverage_object(self) -> None:
        try:
            scripts = INSPECTOR.take_coverage()
            self._send_json(200, v8_to_istanbul(scripts))
        except Exception as exc:
            log.exception("coverage collection failed")
            self._send_json(503, {"error": str(exc)})

    def _send_json(self, status: int, data: dict[str, Any]) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: Any) -> None:
        log.info("%s - %s", self.address_string(), fmt % args)


def main() -> None:
    log.info("V8 coverage adapter listening on port %d", ADAPTER_PORT)
    log.info("Inspector target: %s:%d", INSPECTOR_HOST, INSPECTOR_PORT)
    log.info("Script include filters: %s", SCRIPT_INCLUDE or "(file URLs only)")
    server = HTTPServer(("0.0.0.0", ADAPTER_PORT), CoverageHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("Shutting down")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
