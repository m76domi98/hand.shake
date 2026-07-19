"""Serves the detection loop's target force to the Pico over WiFi.

The Pi runs the vision loop (pi/main.py); each detection calls send_force(),
which updates the latest target. A tiny background HTTP server hands that target
to the Pico W, which polls "GET /grip" and scales its tendon assist to it.

Stdlib only so it runs on the qnx pi's python3 with no pip deps, same constraint
as the detection package. The server runs in a daemon thread and send_force()
only touches an in-memory value, so a slow or absent Pico can never stall the
detection loop. Port via GRIP_HTTP_PORT (default 8091); the Pico points its
PI_HOST/PI_PORT at this Pi.
"""

import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("GRIP_HTTP_PORT", "8091"))
DEFAULT_FORCE_N = 2.0

_lock = threading.Lock()
_latest = DEFAULT_FORCE_N
_server = None  # None = not started, False = bind failed (stay a no-op)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.rstrip("/")
        if path in ("/grip", ""):
            with _lock:
                body = ("%.1f\n" % _latest).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/health":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):
        pass  # keep the grip loop's stdout clean


def _ensure_server():
    """Start the background server on first use. Bind failure degrades to a
    no-op instead of crashing the detection loop."""
    global _server
    if _server is not None:
        return
    try:
        _server = ThreadingHTTPServer(("0.0.0.0", PORT), _Handler)
    except OSError as e:
        print("griplink: cant bind port %d (%s), not serving" % (PORT, e))
        _server = False
        return
    threading.Thread(target=_server.serve_forever, daemon=True).start()
    print("griplink: serving target force on :%d/grip" % PORT)


def send_force(force_n):
    """Publish the target force for the Pico to poll. Never raises."""
    global _latest
    _ensure_server()
    with _lock:
        _latest = force_n


if __name__ == "__main__":
    # smoke test: GRIP_HTTP_PORT=8091 python3 -m pi.griplink 6
    import sys
    import time

    send_force(float(sys.argv[1]) if len(sys.argv) > 1 else 6.0)
    print("serving on", PORT, "- GET /grip; ctrl-c to stop")
    while True:
        time.sleep(1)
