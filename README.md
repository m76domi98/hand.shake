# hand.shake

**A handshake for those whose hands shake.**

A wearable grip-assist glove that reads what you're trying to hold and adds exactly the force your grip is missing, so your own hands stay in control.

![OS](https://img.shields.io/badge/OS-QNX%208.0.2-1f6feb)
![Raspberry Pi 5](https://img.shields.io/badge/Raspberry%20Pi-5-c51a4a)
![Pico W](https://img.shields.io/badge/Pico%20W-MicroPython-2b2e3a)
![Python](https://img.shields.io/badge/Python-stdlib%20only-3776ab)
![Built at](https://img.shields.io/badge/Built%20at-Hack%20the%206ix-6f42c1)

---

## Why this exists

So much of independence comes down to the hands. Carrying groceries, holding a full mug, keeping a grip on a railing. For someone living with Parkinson's tremor, cerebral palsy, the aftermath of a stroke, an injury, or the loss of strength that comes with age, the intent to grip is there. The hand just can't hold the object the way it needs to, or can't hold it long enough to matter.

Most responses are passive or all-or-nothing: a brace that doesn't adapt, or a rigid gripper that takes the task away entirely. hand.shake does neither. It reads how hard *you're* squeezing and boosts that effort up to a ceiling matched to the object, so a light touch stays light and a heavy load gets a firmer hold. You drive. The glove makes up the difference.

---

## Contents

- [What it does](#what-it-does)
- [How it fits together](#how-it-fits-together)
- [The control law](#the-control-law)
- [Components](#components)
- [Quick start](#quick-start)
- [Testing](#testing)
- [API reference](#api-reference)
- [Hardware](#hardware)
- [Project structure](#project-structure)

---

## What it does

1. **See the object** — the Pi camera grabs a frame every couple of seconds
2. **Decide the force** — a vision model names the object and classifies the grip it needs: `gentle` (egg, paper cup) → 2N, `medium` (mug, phone) → 6N, `firm` (full bottle, jar) → 12N
3. **Read your intent** — force sensors in the glove read how hard *you're* squeezing
4. **Hold the right force** — a proportional control law winds finger tendons: squeeze harder → more assist, but never past the object's cap; ease off → it unwinds
5. **Watch it live** — a telemetry HUD renders a 3D hand showing the current object, target force, and per-finger readings in real time

---

## How it fits together

```
  Pi Camera Module 3 (IMX708)
            │  jpeg frame
            ▼
  ┌───────────────────────┐     vision model      ┌──────────────────────┐
  │  Raspberry Pi 5 / QNX │ ───────────────────►  │  Gemini / Groq /     │
  │   detection loop      │ ◄───────────────────  │  OpenRouter (vision) │
  └───────────┬───────────┘   {object, force_n}   └──────────────────────┘
              │  serves target force over WiFi  (GET /grip)
              ▼
  ┌───────────────────────┐   FSR reads your grip     ╭─ tendon servo ─╮
  │  Pico W  (glove MCU)   │ ─── control law ────────► │  finger winds  │
  └───────────┬───────────┘                            ╰────────────────╯
              │  POST /telemetry
              ▼
  ┌───────────────────────┐
  │  Dashboard HUD (3D)    │   live object • target force • per-finger force
  └───────────────────────┘
```

The glove never blindly amplifies. Vision sets the **ceiling**. Your own squeeze sets how far you go **under** it.

---

## The control law

The heart of the glove lives in [pico/control.py](pico/control.py) and is deliberately simple enough to trust:

```
intent   = how hard you're squeezing        (FSR reading, 0..1)
ceiling  = force the object needs            (2N / 6N / 12N from vision)
target   = intent × ceiling                  (you drive, vision caps)
speed    = Kp × (target − current)           (proportional, deadbanded)
```

Squeeze at half effort on a firm object and you get half of firm. Squeeze full effort on an egg and you still only get gentle. The servos are continuous-rotation with no position feedback, so the wound amount is integrated from commanded speed and re-zeroed every time you fully let go, which means the tendon can't drift tighter across grips.

**Fail-safe by design.** If WiFi drops or the Pi goes quiet for 3 seconds, the glove falls back to the gentlest target (2N). A dropped link can never leave it crushing at a stale firm setpoint.

---

## Components

| Package | Runs on | What it does |
|---|---|---|
| `detection/` | Pi (QNX) or laptop | Sends a frame to a vision model, returns `{object, grip, force_n, reason, model}`. Stdlib-only Python, no pip deps, so it runs on QNX's `python3`. Tries Gemini → Groq → OpenRouter, remembers whichever answered last. |
| `pi/` | Raspberry Pi 5 (QNX) | `main.py` is the on-board loop (capture → detect → drive glove). `client.py` is the split-mode loop (capture → POST to a laptop server). `griplink.py` serves the latest target force to the Pico over WiFi. `imgutil.py` converts QNX's BMP screenshots to PNG with no PIL. |
| `pico/` | Raspberry Pi Pico W | MicroPython glove firmware. `grip.py` is the main loop (read FSRs, poll target, drive servos, push telemetry). `control.py` is the proportional control law, kept `machine`-free so it runs and tests on plain CPython. |
| `dashboard/` | anywhere (stdlib) | Telemetry HUD: a 3D hand (three.js) plus live object, target force, and per-finger readings. Serves the page and collects `/detect` + `/telemetry` posts. `--demo` mode simulates the hardware so the HUD works before the glove is wired. |

---

## Quick start

You need three things running: **a vision provider**, **the detection loop**, and **the glove**. The dashboard is optional but worth it. Everything below is stdlib-only Python 3 except the Pico firmware (MicroPython). No `pip install` anywhere.

### 1. Get a vision API key

Detection needs at least one of these. It tries them in order and skips any that aren't configured, fastest first:

| Provider | Env var | Notes |
|---|---|---|
| Google Gemini | `GEMINI_API_KEY` | `gemini-flash-lite-latest`, tried first |
| Groq | `GROQ_API_KEY` | fast; override model with `GROQ_MODEL` |
| OpenRouter | `OPENROUTER_API_KEY` | free `gemma-4-31b` + `nemotron` fallback |

Copy the template and fill in whatever key(s) you have:

```bash
cp .env.template .env
# then edit .env:
#   OPENROUTER_API_KEY=sk-or-...
#   GEMINI_API_KEY=...        (optional, tried first if present)
#   GROQ_API_KEY=...          (optional)
```

`.env` is gitignored. The detection package reads it from the repo root automatically.

### 2. Smoke-test detection

Before touching hardware, confirm the vision path works on a still image:

```bash
python3 -m detection.detect photo.jpeg
```

You should get JSON back:

```json
{ "object": "water bottle", "grip": "firm", "force_n": 12.0,
  "reason": "heavy and slippery", "model": "gemini-flash-lite-latest",
  "latency_s": 1.4 }
```

If this works, the hard part is done.

### 3. Run the dashboard (optional, recommended)

In its own terminal. You can see everything working even before the glove is built:

```bash
python3 -m dashboard.server 8090 --demo   # --demo simulates the glove
```

Open **http://localhost:8090**. Drop `--demo` once real hardware is feeding it.

### 4. Run the detection loop

Pick the mode that matches your setup:

**On-board (everything on the QNX Pi, no laptop):**

```bash
# copy detect.py next to pi/main.py and put a .env beside it, then:
CAPTURE_CMD="<camera cmd writing a jpeg to {out}>" \
DASH_URL="http://<dashboard-host>:8090" \
python3 main.py 2            # 2 = seconds between frames
```

Until the QNX camera tool is wired up, test the loop with a static image:

```bash
CAPTURE_CMD="cp test.jpg {out}" python3 main.py
```

**Split mode (Pi captures, laptop runs the model):**

```bash
# on the laptop:
python3 -m detection.server 8080

# on the Pi:
CAPTURE_CMD="<camera cmd writing to {out}>" \
python3 client.py http://<laptop-ip>:8080 2
```

Either way, each detection publishes the target force over WiFi via `griplink` on **port 8091** for the glove to poll.

### 5. Flash the glove

Upload both `grip.py` and `control.py` to the Pico W (Thonny, `mpremote`, whatever you use). Before flashing, edit the settings block at the top of [pico/grip.py](pico/grip.py):

```python
WIFI_SSID = "your-network"
WIFI_PASS = "your-password"
PI_HOST   = "172.20.10.14"   # the Pi running griplink — use its IP, not .local
PI_PORT   = 8091             # must match GRIP_HTTP_PORT on the Pi
DASH_HOST = "172.20.10.14"   # HUD host; set to None to skip telemetry
DASH_PORT = 8090
```

> **Use the Pi's IP address, not a `.local` name.** MicroPython has no mDNS resolver. On a phone hotspot, check the connected-devices list for the Pi's address.

On boot the Pico joins WiFi, polls the Pi for the current target, and starts assisting. If WiFi drops or the Pi goes quiet for 3 seconds, it **fails safe to the gentlest target (2N)**, so a dropped link can never leave the glove crushing at a stale firm setpoint.

That's the whole system: camera → model → force target → glove → HUD.

---

## Testing

The control law runs on plain CPython (no `machine` module), so you can test the glove's brain with no hardware:

```bash
python3 -m pico.test_control
```

Detection and the dashboard are exercisable from the command line too:

```bash
python3 -m detection.detect photo2.jpeg          # one still image
python3 -m dashboard.server 8090 --demo          # HUD with simulated glove
curl -X POST --data-binary @photo.jpeg localhost:8080/detect   # against a live server
```

---

## API reference

Every service is plain HTTP, stdlib `http.server`, no framework.

**Detection server** (`detection/server.py`, default `:8080`)

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/detect` | Raw jpeg body → `{object, grip, force_n, reason, model}` |
| `GET` | `/health` | Liveness check |

**Grip link** (`pi/griplink.py`, default `:8091`)

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/grip` | Current target force in newtons, plain text |
| `GET` | `/health` | Liveness check |

**Dashboard** (`dashboard/server.py`, default `:8090`)

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/` | The 3D telemetry HUD |
| `GET` | `/status` | Full current state as JSON |
| `POST` | `/detect` | Detection result from the Pi loop |
| `POST` | `/telemetry` | Force/motor readings from the glove |

---

## Hardware

| Part | Notes |
|---|---|
| Raspberry Pi 5 | Runs **QNX 8.0.2** (aarch64) off the challenge SD card. Code targeting the board builds and runs on QNX, not Linux |
| Pi Camera Module 3 Wide | IMX708 sensor, ~120° FOV, autofocus; supported on QNX out of the box |
| Raspberry Pi Pico W | Glove microcontroller, MicroPython, WiFi |
| 2× force-sensitive resistors | Read the wearer's own grip intent (index + thumb) |
| 2× continuous-rotation servos | Wind the finger tendons |

---

## Project structure

```
detection/     Vision detection — stdlib only, QNX-safe (detect.py, server.py)
pi/            Runs on the QNX Pi (main loop, split-mode client, griplink, imgutil)
pico/          Pico W glove firmware — MicroPython (grip.py, control.py, tests)
dashboard/     3D telemetry HUD (server.py, index.html, three.js + hand.glb)
frames/        Saved camera frames + detection sidecars (gitignored)
```

---

Built at **Hack the 6ix**.
