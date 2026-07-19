"""hand.shake glove firmware (MicroPython, Raspberry Pi Pico W).

Two FSRs read the wearer's grip force and two continuous-rotation servos wind
finger tendons. The *amount* of assist is scaled to a target force the Pi picks
per object and serves over WiFi. This board joins the same WiFi as the Pi and
polls "GET /grip" (see pi/griplink.py) for the latest target. Squeeze harder ->
wind more, up to the object's cap; ease off -> unwind. See control.py for the
control law (kept separate so it's testable off-board).

Upload both grip.py and control.py to the Pico; grip.py is the main loop.
Fill in the WiFi + Pi settings below before running.
"""

import json
import socket
import time

import network
from machine import Pin, ADC, PWM

import control

# ---- fill these in for your setup --------------------------------------
WIFI_SSID = "jasmehar"
WIFI_PASS = "everywhere"
# the Pi running pi/main.py. use its IP, not a .local name -- MicroPython has
# no mDNS resolver. must match GRIP_HTTP_PORT on the Pi (default 8091).
PI_HOST = "172.20.10.14"
PI_PORT = 8091
# the telemetry dashboard (dashboard/server.py). usually the same Pi; set to
# whichever host runs the HUD. leave DASH_HOST = None to skip telemetry.
DASH_HOST = "172.20.10.14"
DASH_PORT = 8090
# ------------------------------------------------------------------------

GRIP_PATH = "/grip"

# Sensors
fsr1 = ADC(Pin(26))
fsr2 = ADC(Pin(27))

# Servos
servo1 = PWM(Pin(14))
servo1.freq(50)
servo2 = PWM(Pin(15))
servo2.freq(50)

led = Pin("LED", Pin.OUT)
led_state = False

CENTER = 4915
RANGE = 450

# how often the loop ticks; also the dt handed to the control law
DT = 0.1
# poll the Pi for a new target every this many ticks (~1s); the vision loop
# only updates every couple seconds so there's nothing faster to chase
POLL_EVERY = 10
NET_TIMEOUT = 1.0

# fall back to the gentlest target if we can't reach the Pi for this long, so a
# dropped WiFi link can never leave the glove crushing at a stale firm target
STALE_MS = 3000
DEFAULT_FORCE_N = 2.0


def set_speed(servo, value):
    if value == 0:
        servo.duty_u16(0)
        return 0
    duty = int(CENTER + (value / 100) * RANGE)
    duty = max(4400, min(5400, duty))
    servo.duty_u16(duty)
    return duty


def wifi_connect(timeout=15):
    """Join WiFi, returning our IP or None. Non-fatal: if it fails the glove
    still runs on the default gentle target."""
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        wlan.connect(WIFI_SSID, WIFI_PASS)
        t0 = time.ticks_ms()
        while not wlan.isconnected():
            if time.ticks_diff(time.ticks_ms(), t0) > timeout * 1000:
                return None
            time.sleep(0.2)
    return wlan.ifconfig()[0]


def poll_force():
    """Fetch the current target force from the Pi. Returns a float, or None if
    the request failed (short timeout so a bad poll only briefly stalls the
    loop; the servo just holds its last command for that tick)."""
    s = None
    try:
        addr = socket.getaddrinfo(PI_HOST, PI_PORT)[0][-1]
        s = socket.socket()
        s.settimeout(NET_TIMEOUT)
        s.connect(addr)
        req = ("GET %s HTTP/1.0\r\nHost: %s\r\nConnection: close\r\n\r\n"
               % (GRIP_PATH, PI_HOST))
        s.send(req.encode())
        buf = b""
        while True:
            chunk = s.recv(256)
            if not chunk:
                break
            buf += chunk
        body = buf.split(b"\r\n\r\n", 1)[1]
        return float(body.strip())
    except (OSError, ValueError, IndexError):
        return None
    finally:
        if s is not None:
            s.close()


def post_telemetry(fingers, motors):
    """Push live glove state to the dashboard's /telemetry so the HUD shows the
    real feed instead of the sim. Best-effort: a down dashboard is ignored, the
    grip loop must never stall on it."""
    if not DASH_HOST:
        return
    s = None
    try:
        body = json.dumps({"fingers": fingers, "motors": motors}).encode()
        addr = socket.getaddrinfo(DASH_HOST, DASH_PORT)[0][-1]
        s = socket.socket()
        s.settimeout(NET_TIMEOUT)
        s.connect(addr)
        req = ("POST /telemetry HTTP/1.0\r\nHost: %s\r\n"
               "Content-Type: application/json\r\nContent-Length: %d\r\n"
               "Connection: close\r\n\r\n" % (DASH_HOST, len(body)))
        s.send(req.encode() + body)
        while s.recv(128):  # drain the reply so the server doesn't log a reset
            pass
    except OSError:
        pass
    finally:
        if s is not None:
            s.close()


def telemetry(pos, speed, name_f, name_m, max_wind=control.MAX_WIND):
    """Map one channel's control state to the dashboard's schema. We have no
    fingertip force or current sensor, so force_n is the delivered assist
    (wind position scaled to newtons) and current_ma is estimated from the
    commanded servo effort."""
    force_n = round(pos / max_wind * control.MAX_FORCE_N, 2)
    pwm = int(abs(speed) / control.MAX_SPEED * 255)
    current_ma = int(120 + abs(speed) * 2)  # estimate: no current sensor on the rig
    return ({"name": name_f, "force_n": force_n},
            {"name": name_m, "pwm": pwm, "current_ma": current_ma})


ip = wifi_connect()
print("wifi:", ip if ip else "FAILED - running on default target")

target_n = DEFAULT_FORCE_N
last_rx = time.ticks_ms()
tick = 0

pos1 = 0.0
pos2 = 0.0

while True:
    led_state = not led_state
    led.value(led_state)

    if ip and tick % POLL_EVERY == 0:
        value = poll_force()
        if value is not None:
            target_n = value
            last_rx = time.ticks_ms()  # refresh even if unchanged, so a healthy
            #                            link never trips the stale fail-safe
    if time.ticks_diff(time.ticks_ms(), last_rx) > STALE_MS:
        target_n = DEFAULT_FORCE_N  # link went quiet, fail safe to gentle

    raw1 = fsr1.read_u16()
    raw2 = fsr2.read_u16()

    speed1, pos1 = control.next_command(pos1, raw1, target_n, DT)
    speed2, pos2 = control.next_command(pos2, raw2, target_n, DT,
                                        max_wind=control.THUMB_MAX_WIND)

    duty1 = set_speed(servo1, speed1)
    duty2 = set_speed(servo2, speed2)

    # push telemetry to the HUD, phase-shifted half a poll cycle off the target
    # poll so at most one blocking network call lands on any given tick
    if ip and tick % POLL_EVERY == POLL_EVERY // 2:
        finger1, motor1 = telemetry(pos1, speed1, "index", "tendon A")
        finger2, motor2 = telemetry(pos2, speed2, "thumb", "tendon B",
                                    max_wind=control.THUMB_MAX_WIND)
        post_telemetry([finger1, finger2], [motor1, motor2])

    print("target:%.1fN  F1:%d S1:%d P1:%.0f D1:%d  |  F2:%d S2:%d P2:%.0f D2:%d"
          % (target_n, raw1, speed1, pos1, duty1, raw2, speed2, pos2, duty2))
    tick += 1
    time.sleep(DT)
