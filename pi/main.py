"""Runs entirely on the qnx pi: capture frame -> openrouter -> grip decision.
No laptop in the loop.

Put this next to detect.py (copied from detection/detect.py) and a .env file
with OPENROUTER_API_KEY, then:

    CAPTURE_CMD="<qnx camera cmd writing jpeg to {out}>" python3 main.py [interval]

Until the camera tool is known, test with a static image:
    CAPTURE_CMD="cp test.jpg {out}" python3 main.py
"""

import os
import subprocess
import sys
import time

import detect
import imgutil

CAPTURE_CMD = os.environ.get("CAPTURE_CMD", "cp test.jpg {out}")
FRAME_PATH = "/tmp/frame.jpg"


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
    while True:
        t0 = time.time()
        try:
            frame = capture()
            result = detect.detect(frame)
            print(f"{result['object']} -> {result['grip']} "
                  f"({result['force_n']}N) [{time.time() - t0:.1f}s]")
            # TODO: actuator hook - write result['force_n'] to grip controller
        except subprocess.CalledProcessError as e:
            print("capture failed:", e)
        except detect.DetectionError as e:
            print("detect failed:", e)
        except OSError as e:
            print("network/io error:", e)
        time.sleep(max(0, interval - (time.time() - t0)))


if __name__ == "__main__":
    main()
