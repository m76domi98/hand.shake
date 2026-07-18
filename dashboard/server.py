"""Telemetry dashboard server. Stdlib only so it can run on the qnx pi.

    python3 -m dashboard.server [port] [--demo]

Endpoints:
    GET  /            the hud
    GET  /status      current state as json
    POST /detect      detection result from pi main.py loop
    POST /telemetry   force/motor readings from the glove hardware

--demo simulates force sensors and motors tracking the current target so the
hud can be built/shown before the hardware feed exists.
"""

import json
import math
import random
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DEFAULT_PORT = 8090

state_lock = threading.Lock()
state = {
    "detection": None,   # {"object","grip","force_n","reason","model","latency_s","ts"}
    "fingers": [],       # [{"name","force_n"}]
    "motors": [],        # [{"name","pwm","current_ma"}]
    "sim": False,
    "updated": None,
}


def _now():
    return round(time.time(), 2)


class Handler(BaseHTTPRequestHandler):
    def _reply(self, code, payload, ctype="application/json"):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    STATIC = {
        "/": ("index.html", "text/html; charset=utf-8"),
        "/index.html": ("index.html", "text/html; charset=utf-8"),
        "/three.module.min.js": ("three.module.min.js", "text/javascript"),
        "/GLTFLoader.js": ("GLTFLoader.js", "text/javascript"),
        "/utils/BufferGeometryUtils.js": ("BufferGeometryUtils.js", "text/javascript"),
        "/hand.glb": ("hand.glb", "model/gltf-binary"),
    }

    def do_GET(self):
        if self.path in self.STATIC:
            import os
            name, ctype = self.STATIC[self.path]
            page = os.path.join(os.path.dirname(__file__), name)
            with open(page, "rb") as f:
                self._reply(200, f.read(), ctype)
        elif self.path == "/status":
            with state_lock:
                self._reply(200, dict(state))
        else:
            self._reply(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        try:
            data = json.loads(self.rfile.read(length)) if length else {}
        except json.JSONDecodeError:
            self._reply(400, {"error": "bad json"})
            return
        with state_lock:
            if self.path == "/detect":
                data["ts"] = _now()
                state["detection"] = data
                state["updated"] = _now()
                self._reply(200, {"ok": True})
            elif self.path == "/telemetry":
                if "fingers" in data:
                    state["fingers"] = data["fingers"]
                if "motors" in data:
                    state["motors"] = data["motors"]
                state["sim"] = False
                state["updated"] = _now()
                self._reply(200, {"ok": True})
            else:
                self._reply(404, {"error": "not found"})

    def log_message(self, fmt, *args):
        pass


DEMO_OBJECTS = [
    ("egg", "gentle", 2.0, "fragile shell"),
    ("water bottle", "firm", 12.0, "heavy and slippery"),
    ("phone", "medium", 6.0, "everyday object"),
    ("paper cup", "gentle", 2.0, "easily crushed"),
    ("jar", "firm", 12.0, "heavy glass"),
]


def demo_loop():
    """Fake force sensors and motors chasing the current target force."""
    force = {"index": 0.0, "thumb": 0.0}
    t0 = time.time()
    next_obj = 0
    while True:
        with state_lock:
            det = state["detection"]
            # invent a detection every 8s if the real loop isn't feeding us
            if det is None or (_now() - det["ts"]) > 8:
                obj, grip, force_n, reason = DEMO_OBJECTS[next_obj % len(DEMO_OBJECTS)]
                state["detection"] = {
                    "object": obj, "grip": grip, "force_n": force_n,
                    "reason": reason, "model": "demo", "latency_s": round(random.uniform(1.1, 2.4), 2),
                    "ts": _now(),
                }
                next_obj += 1
            target = state["detection"]["force_n"]
            t = time.time() - t0
            for i, name in enumerate(force):
                # first-order lag toward target + tremor-ish wobble
                force[name] += (target - force[name]) * 0.15
                wobble = 0.25 * math.sin(t * 5.1 + i * 2.0) + random.uniform(-0.1, 0.1)
                force[name] = max(0.0, force[name] + wobble * 0.4)
            state["fingers"] = [
                {"name": n, "force_n": round(v, 2)} for n, v in force.items()
            ]
            state["motors"] = [
                {"name": "tendon A", "pwm": int(min(255, force["index"] / 14 * 255)),
                 "current_ma": int(120 + force["index"] * 28 + random.uniform(-8, 8))},
                {"name": "tendon B", "pwm": int(min(255, force["thumb"] / 14 * 255)),
                 "current_ma": int(120 + force["thumb"] * 28 + random.uniform(-8, 8))},
            ]
            state["sim"] = True
            state["updated"] = _now()
        time.sleep(0.2)


def main():
    args = sys.argv[1:]
    demo = "--demo" in args
    ports = [a for a in args if a.isdigit()]
    port = int(ports[0]) if ports else DEFAULT_PORT
    if demo:
        threading.Thread(target=demo_loop, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"dashboard on http://0.0.0.0:{port}" + (" (demo sim)" if demo else ""))
    server.serve_forever()


if __name__ == "__main__":
    main()
