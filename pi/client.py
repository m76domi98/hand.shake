"""Runs on the raspberry pi (qnx). Captures frames and sends them to the
detection server on the laptop, prints the grip decision it gets back.

Stdlib only so it runs on qnx's python3.

usage:
    python3 client.py http://<laptop-ip>:8080 [interval_seconds]

The capture command is whatever produces a jpeg on this system. Set it via
the CAPTURE_CMD env var with {out} as the output path placeholder, e.g.:
    CAPTURE_CMD="some_qnx_camera_tool -o {out}" python3 client.py http://...
Until the qnx camera tool is figured out, point it at a static test jpeg:
    CAPTURE_CMD="cp /data/test.jpg {out}" python3 client.py http://...
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

import griplink

CAPTURE_CMD = os.environ.get("CAPTURE_CMD", "cp test.jpg {out}")
FRAME_PATH = "/tmp/frame.jpg"


def capture():
    cmd = CAPTURE_CMD.format(out=FRAME_PATH)
    subprocess.run(cmd, shell=True, check=True, timeout=10)
    with open(FRAME_PATH, "rb") as f:
        return f.read()


def send(server, frame):
    req = urllib.request.Request(
        server.rstrip("/") + "/detect",
        data=frame,
        headers={"Content-Type": "image/jpeg"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    server = sys.argv[1]
    interval = float(sys.argv[2]) if len(sys.argv) > 2 else 2.0

    # sanity check connectivity before looping
    try:
        with urllib.request.urlopen(server.rstrip("/") + "/health", timeout=5) as r:
            print("server ok:", r.read().decode())
    except (urllib.error.URLError, OSError) as e:
        print("cant reach server at", server, "-", e)
        sys.exit(1)

    while True:
        t0 = time.time()
        try:
            frame = capture()
            result = send(server, frame)
            if "error" in result:
                print("detect error:", result["error"])
            else:
                print(f"{result['object']} -> {result['grip']} "
                      f"({result['force_n']}N) [{time.time() - t0:.1f}s]")
                # forward the target to the glove; skip "none" so the last
                # valid object's target holds when nothing is in view
                if result["object"] != "none":
                    griplink.send_force(result["force_n"])
        except subprocess.CalledProcessError as e:
            print("capture failed:", e)
        except (urllib.error.URLError, OSError) as e:
            print("send failed:", e)
        time.sleep(max(0, interval - (time.time() - t0)))


if __name__ == "__main__":
    main()
