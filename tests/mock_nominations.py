#!/usr/bin/env python3
"""Local stand-in for POST /api/nominations. Tests only. Never calls production.

    python3 tests/mock_nominations.py 8765

The page posts here when opened with ?api=http://127.0.0.1:8765/api/nominations
(add &status=422, 413, or 429 on that api URL). Default status is 201.

Bodies:
    201  {"ok":true}
    422  {"error":"invalid_input"}
    413  {"error":"too_long"}
    429  {"error":"rate_limited"}

Any other status returns {"error":"server_error"} with that status.
?body=text returns the bytes "not-json" so the page falls back to the HTTP status.
?delay=SECONDS waits before responding (capped at 30).

Prints each raw JSON body it receives. GET /last returns the most recent one.
"""

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

EXACT = {
    201: {"ok": True},
    422: {"error": "invalid_input"},
    413: {"error": "too_long"},
    429: {"error": "rate_limited"},
}

LAST = {"raw": ""}
LOCK = threading.Lock()


def dumps(obj) -> bytes:
    return json.dumps(obj, separators=(",", ":")).encode()


class Handler(BaseHTTPRequestHandler):
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Accept")

    def _send(self, status, body, content_type):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(status)
        self._cors()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path != "/last":
            self._send(404, b"", "text/plain")
            return
        with LOCK:
            raw = LAST["raw"]
        self._send(200, raw, "text/plain; charset=utf-8")

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/nominations":
            self._send(404, dumps({"error": "not_found"}), "application/json")
            return
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n).decode("utf-8")
        with LOCK:
            LAST["raw"] = raw
        print("BODY " + raw, flush=True)
        qs = parse_qs(parsed.query)
        try:
            status = int(qs.get("status", ["201"])[0])
        except ValueError:
            status = 500
        delay = 0.0
        try:
            delay = float(qs.get("delay", ["0"])[0] or 0)
        except ValueError:
            delay = 0.0
        if delay > 0:
            time.sleep(min(delay, 30))
        if qs.get("body", [""])[0] == "text":
            self._send(status, b"not-json", "text/plain")
            return
        payload = EXACT.get(status, {"error": "server_error"})
        self._send(status, dumps(payload), "application/json")

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"mock nominations on http://127.0.0.1:{port}/api/nominations", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
