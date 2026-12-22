"""Tiny HTTP front: POST /v1/complete {"prompt": "..."} -> JSON. GET /stats."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer


def make_server(gw, host="127.0.0.1", port=0):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, obj):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            self._send(200, gw.stats.__dict__) if self.path == "/stats" else self._send(
                404, {"error": "not found"}
            )

        def do_POST(self):
            if self.path != "/v1/complete":
                return self._send(404, {"error": "not found"})
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                prompt = body["prompt"]
                assert isinstance(prompt, str) and 0 < len(prompt) < 100_000
            except Exception:
                return self._send(400, {"error": "bad request"})
            try:
                self._send(200, gw.complete(prompt))
            except Exception as e:
                self._send(502, {"error": str(e)})

    return HTTPServer((host, port), H)
