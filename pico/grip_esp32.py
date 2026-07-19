"""hand.shake glove firmware -- ESP32, standalone bang-bang version.

Grip present -> reel the tendon in at constant speed; released -> reel back
out. No vision target force; the assist just follows whether the wearer is
gripping. Posts live state to the dashboard (dashboard/server.py) so the HUD
shows the real glove instead of the sim.

Wiring: FSRs on GPIO34/35 (ADC1 -- ADC2 dies with WiFi on, needs 11dB atten),
servo signal on GPIO18/19, servos on 5V with a common ground.

Upload as main.py. No control.py needed -- the control law is inline below.
"""

import json
import socket
import time

import network
from machine import Pin, ADC, PWM

# ---- network (leave DASH_HOST = None to run fully offline) --------------
WIFI_SSID = "jasmehar"
WIFI_PASS = "everywhere"
DASH_HOST = "172.20.10.14"   # the Pi running dashboard/server.py
DASH_PORT = 8090
NET_TIMEOUT = 1.0
# ------------------------------------------------------------------------

fsr1 = ADC(Pin(34))
fsr1.atten(ADC.ATTN_11DB)
fsr2 = ADC(Pin(35))
fsr2.atten(ADC.ATTN_11DB)

servo1 = PWM(Pin(18), freq=50)
servo2 = PWM(Pin(19), freq=50)

CENTER = 4915
RANGE = 600
DUTY_MIN = 4200   # widened from originally-tested 4400 -- watch servo closely
DUTY_MAX = 5600   # widened from originally-tested 5400 -- watch servo closely

THRESHOLD = 1000
MAX_WIND = 1300   # total pull distance -- raise for a longer/firmer pull
SPEED = 100       # constant reel speed, 0-100 scale

# dashboard force bar is scaled to newtons; map a full wind to this
FORCE_FULL_N = 12.0


def set_speed(servo, value):
    if value == 0:
        servo.duty_u16(0)
        return 0
    duty = int(CENTER + (value / 100) * RANGE)
    duty = max(DUTY_MIN, min(DUTY_MAX, duty))
    servo.duty_u16(duty)
    return duty


def update(pos, raw, dt):
    if raw > THRESHOLD:
        speed = SPEED            # force present -> reel in
    elif pos > 0:
        speed = -SPEED           # no force, still wound -> reel out
    else:
        speed = 0                # fully out, nothing to do
    new_pos = max(0.0, min(MAX_WIND, pos + speed * dt))
    if new_pos == pos and speed != 0:
        speed = 0                # hit an end -> stop driving
    return speed, new_pos


def wifi_connect(timeout=15):
    """Join WiFi, returning our IP or None. Non-fatal: the glove runs fine
    offline, it just won't feed the dashboard."""
    wlan = network.WLAN(network.STA_IF)
    # fully reset the interface first -- a leftover state from the previous run
    # makes esp32 raise "Wifi Internal State Error" on connect()
    wlan.active(False)
    time.sleep(0.5)
    wlan.active(True)
    # cut TX power (default ~19.5dBm) to shrink the current spike that browns
    # out an underpowered board. lower range, fine on a demo table.
    try:
        wlan.config(txpower=8.5)
    except (OSError, ValueError):
        pass
    time.sleep(0.5)
    if not wlan.isconnected():
        try:
            wlan.disconnect()
        except OSError:
            pass
        wlan.connect(WIFI_SSID, WIFI_PASS)
        t0 = time.ticks_ms()
        while not wlan.isconnected():
            if time.ticks_diff(time.ticks_ms(), t0) > timeout * 1000:
                return None
            time.sleep(0.2)
    return wlan.ifconfig()[0]


def post_telemetry(fingers, motors):
    """Best-effort push to the HUD's /telemetry; a down dashboard is ignored
    so the grip loop never stalls waiting on it."""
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
        while s.recv(128):
            pass
    except OSError:
        pass
    finally:
        if s is not None:
            s.close()


def telemetry(pos, speed, name_f, name_m):
    force_n = round(pos / MAX_WIND * FORCE_FULL_N, 2)
    pwm = int(abs(speed) / 100 * 255)
    current_ma = int(120 + abs(speed) * 2)  # estimate: no current sensor
    return ({"name": name_f, "force_n": force_n},
            {"name": name_m, "pwm": pwm, "current_ma": current_ma})


ip = wifi_connect(timeout=10)
print("wifi:", ip if ip else "OFFLINE - will keep retrying in background")

DT = 0.1
RETRY_EVERY = 300   # ticks (~30s) between wifi retries while offline
pos1 = 0.0
pos2 = 0.0
tick = 0

while True:
    raw1 = fsr1.read_u16()
    raw2 = fsr2.read_u16()

    speed1, pos1 = update(pos1, raw1, DT)
    speed2, pos2 = update(pos2, raw2, DT)

    duty1 = set_speed(servo1, speed1)
    duty2 = set_speed(servo2, speed2)

    # if wifi never came up, retry every ~30s; the grip loop pauses briefly
    # during the attempt but keeps working offline otherwise
    if not ip and tick % RETRY_EVERY == RETRY_EVERY - 1:
        ip = wifi_connect(timeout=8)
        print("wifi retry:", ip if ip else "still offline")

    # push to the HUD ~once a second so at most one blocking net call per 10 ticks
    if ip and tick % 10 == 0:
        finger1, motor1 = telemetry(pos1, speed1, "index", "tendon A")
        finger2, motor2 = telemetry(pos2, speed2, "thumb", "tendon B")
        post_telemetry([finger1, finger2], [motor1, motor2])

    print(f"F1:{raw1} S1:{speed1} P1:{pos1:.0f} D1:{duty1}   |   F2:{raw2} S2:{speed2} P2:{pos2:.0f} D2:{duty2}")
    tick += 1
    time.sleep(DT)
