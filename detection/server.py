"""HTTP server that receives camera frames from the raspberry pi.

The pi POSTs a jpeg to /detect and gets back a grip decision as json.
Stdlib only; run with: python3 -m detection.server [port]

    curl -X POST --data-binary @photo.jpg localhost:8080/detect
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

from detection.detect import detect, DetectionError

DEFAULT_PORT = 8080


class Handler(BaseHTTPRequestHandler):
    def _reply(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._reply(200, {"status": "ok"})
        else:
            self._reply(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/detect":
            self._reply(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            self._reply(400, {"error": "empty body, expected jpeg bytes"})
            return
        frame = self.rfile.read(length)
        try:
            result = detect(frame)
            print(f"[detect] {result['object']} -> {result['grip']} "
                  f"({result['force_n']}N) via {result['model']}")
            self._reply(200, result)
        except DetectionError as e:
            print(f"[detect] failed: {e}")
            self._reply(502, {"error": str(e)})

    def log_message(self, fmt, *args):
        pass  # detection results are logged above; skip per-request noise


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PORT
    server = HTTPServer(("0.0.0.0", port), Handler)
    print(f"listening on 0.0.0.0:{port} (POST jpeg to /detect)")
    server.serve_forever()


if __name__ == "__main__":
    main()
