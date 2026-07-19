"""Runs entirely on the qnx pi: capture frame -> openrouter -> grip decision.
No laptop in the loop.

Put this next to detect.py (copied from detection/detect.py) and a .env file
with OPENROUTER_API_KEY, then:

    CAPTURE_CMD="<qnx camera cmd writing jpeg to {out}>" python3 main.py [interval]

Until the camera tool is known, test with a static image:
    CAPTURE_CMD="cp test.jpg {out}" python3 main.py
"""

import os
import signal
import subprocess
import sys
import time

import detect
import griplink
import imgutil

CAPTURE_CMD = os.environ.get("CAPTURE_CMD", "cp test.jpg {out}")
FRAME_PATH = "/tmp/frame.jpg"
# optional telemetry dashboard, e.g. DASH_URL=http://172.20.10.13:8090
DASH_URL = os.environ.get("DASH_URL")


def push_dash(result, latency_s):
    if not DASH_URL:
        return
    import json
    import urllib.request
    body = dict(result)
    body["latency_s"] = round(latency_s, 2)
    req = urllib.request.Request(
        DASH_URL.rstrip("/") + "/detect", data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=2).read()
    except OSError:
        pass  # dashboard being down must never stall the grip loop

# hard wall-clock cap on one capture+detect cycle. socket timeouts don't
# cover everything (dns, tls, dribbling reads), so a sigalrm guarantees a
# stuck cycle gets skipped instead of freezing the glove for minutes
CYCLE_CAP_S = 20


class CycleTimeout(Exception):
    pass


def _alarm(signum, frame):
    raise CycleTimeout()


def capture():
    cmd = CAPTURE_CMD.format(out=FRAME_PATH)
    subprocess.run(cmd, shell=True, check=True, timeout=10)
    with open(FRAME_PATH, "rb") as f:
        frame = f.read()
    if frame[:2] == b"BM":  # qnx screenshot writes bmp; models want png/jpeg
        frame = imgutil.bmp_to_png(frame)
    return frame


def main():
    interval = float(sys.argv[1]) if len(sys.argv) > 1 else 2.0
    print("hand.shake pi loop, capture:", CAPTURE_CMD)
    signal.signal(signal.SIGALRM, _alarm)
    while True:
        t0 = time.time()
        try:
            signal.alarm(CYCLE_CAP_S)
            frame = capture()
            result = detect.detect(frame)
            print(f"{result['object']} -> {result['grip']} "
                  f"({result['force_n']}N) [{time.time() - t0:.1f}s]")
            push_dash(result, time.time() - t0)
            # forward the target to the glove, but only on a real detection so
            # the last valid object's target holds when nothing is in view
            if result["object"] != "none":
                griplink.send_force(result["force_n"])
        except CycleTimeout:
            print(f"cycle exceeded {CYCLE_CAP_S}s, skipping")
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            print("capture failed:", e)
        except detect.DetectionError as e:
            print("detect failed:", e)
        except OSError as e:
            print("network/io error:", e)
        finally:
            signal.alarm(0)
        time.sleep(max(0, interval - (time.time() - t0)))


if __name__ == "__main__":
    main()
