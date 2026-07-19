# demo runbook — start everything from cold

Architecture at demo time (everything runs ON the QNX Pi):

```
camera -> viewfinder on screen -> main.py (screenshot + detect via cloud model)
   main.py -> griplink :8091  <- polled by pico/esp32 glove (wifi)
   main.py -> dashboard :8090 <- also receives glove telemetry; open in browser
```

## 0. network (before anything)

- iPhone hotspot ON (`jasmehar` / `everywhere` — the glove firmware hardcodes it)
- Mac joined (expected `172.20.10.13`), Pi will join automatically at boot
- **Check the Pi's IP after boot:** `ping midija.local` from the Mac.
  The pico/esp32 firmware hardcodes the Pi at `172.20.10.14` — if the Pi came up
  on a different IP, the glove will fail safe to gentle 2N forever. Fix = edit
  PI_HOST/DASH_HOST in the firmware or re-join devices until IPs match.

## 1. boot the pi

1. Plug in the Pi 5 (QNX SD card in). Boots in ~30s, joins hotspot.
2. From the Mac: `ssh qnxuser@midija.local` (password `qnxuser`). Open TWO ssh
   sessions — one for the dashboard, one for the vision loop.
3. Open VNC (RealVNC → `midija`) and confirm the camera viewfinder window is
   visible on the QNX desktop. The vision loop reads the screen, so the
   viewfinder must be up and unobstructed. The VNC window can be minimized
   afterwards — the screen keeps rendering without it.

## 2. update files on the pi (only needed when code changed)

On the Mac, from the repo root: `python3 -m http.server 8000`
On the Pi (`cd /data/home/qnxuser`), fetch whatever changed:

```
python3 -c "import urllib.request; urllib.request.urlretrieve('http://172.20.10.13:8000/pi/main.py','main.py')"
python3 -c "import urllib.request; urllib.request.urlretrieve('http://172.20.10.13:8000/pi/griplink.py','griplink.py')"
python3 -c "import urllib.request; urllib.request.urlretrieve('http://172.20.10.13:8000/detection/detect.py','detect.py')"
python3 -c "import urllib.request; urllib.request.urlretrieve('http://172.20.10.13:8000/pi/imgutil.py','imgutil.py')"
```

First time only — the dashboard files (into a subdir):

```
mkdir -p dashboard
python3 -c "import urllib.request; urllib.request.urlretrieve('http://172.20.10.13:8000/dashboard/server.py','dashboard/server.py')"
python3 -c "import urllib.request; urllib.request.urlretrieve('http://172.20.10.13:8000/dashboard/index.html','dashboard/index.html')"
python3 -c "import urllib.request; urllib.request.urlretrieve('http://172.20.10.13:8000/dashboard/three.module.min.js','dashboard/three.module.min.js')"
python3 -c "import urllib.request; urllib.request.urlretrieve('http://172.20.10.13:8000/dashboard/GLTFLoader.js','dashboard/GLTFLoader.js')"
python3 -c "import urllib.request; urllib.request.urlretrieve('http://172.20.10.13:8000/dashboard/BufferGeometryUtils.js','dashboard/BufferGeometryUtils.js')"
python3 -c "import urllib.request; urllib.request.urlretrieve('http://172.20.10.13:8000/dashboard/hand.glb','dashboard/hand.glb')"
```

`.env` (all three API keys) should already exist at `/data/home/qnxuser/.env`.
Kill the Mac http.server when done (it serves the keys to the LAN).

## 3. start the dashboard (ssh session 1)

```
cd /data/home/qnxuser
python3 dashboard/server.py 8090
```

No `--demo` — real feeds only. From the Mac browser: `http://midija.local:8090`

## 4. start the vision loop (ssh session 2)

```
cd /data/home/qnxuser
su root                      # password: root — screenshot needs screen access
cd /data/home/qnxuser
DASH_URL=http://127.0.0.1:8090 CAPTURE_CMD="screenshot -file={out}" python3 main.py 4
```

Healthy output: `water bottle -> firm (12.0N) [2.3s]` every ~4s. griplink prints
`serving target force on :8091/grip` after the first detection.

## 5. power the glove

Battery/USB power to the pico (or esp32 running grip_esp32.py). It joins the
hotspot, polls the Pi for the target force, and starts posting telemetry — the
SIM badge on the dashboard disappears when its real data arrives.

## 6. sanity checks (any machine on the hotspot)

```
curl http://midija.local:8091/grip      # current target force, e.g. 12.0
curl http://midija.local:8090/status    # dashboard state json
```

## failure modes

- `none -> medium` constantly: object not in camera view / viewfinder covered.
- glove stuck at 2N: it can't reach the Pi — IP mismatch (see step 0) or hotspot.
- `cycle exceeded 20s, skipping`: network blip to the model APIs; loop recovers.
- `screen_context_create: Permission denied`: you forgot `su root`.
- dashboard shows SIM DATA: the glove isn't posting; vision data is still real.
