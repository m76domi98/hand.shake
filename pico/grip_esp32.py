"""hand.shake glove firmware -- ESP32 variant (MicroPython).

Same behavior as grip.py (Pico W), ported for ESP32 in case the pico dies:
  - FSRs move to GPIO34/35: they MUST be on ADC1 pins (32-39) because ESP32's
    ADC2 stops working while WiFi is on. Also needs 11dB attenuation or the
    ADC tops out at ~1V and every squeeze reads as max force.
  - Servos on GPIO18/19.
  - No named "LED" pin; most devkits wire a blue LED to GPIO2.

Wiring: FSR dividers to 34/35, servo signal wires to 18/19, servos powered
from 5V NOT the 3V3 pin (wifi brownouts), common ground with the ESP32.

Flash MicroPython for ESP32 (esptool), then upload this as main.py together
with control.py. Same WiFi/Pi settings as grip.py.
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
PI_HOST = "172.20.10.14"
PI_PORT = 8091
DASH_HOST = "172.20.10.14"
DASH_PORT = 8090
# ------------------------------------------------------------------------

GRIP_PATH = "/grip"

# Sensors: ADC1 pins only (32-39) -- ADC2 is dead while WiFi is active
fsr1 = ADC(Pin(34))
fsr1.atten(ADC.ATTN_11DB)   # full 0-3.3V range
fsr2 = ADC(Pin(35))
fsr2.atten(ADC.ATTN_11DB)

# Servos (avoid strapping pins 0/2/12/15)
servo1 = PWM(Pin(18), freq=50)
servo2 = PWM(Pin(19), freq=50)

try:
    led = Pin(2, Pin.OUT)   # onboard LED on most esp32 devkits
except ValueError:
    led = None
led_state = False

CENTER = 4915
RANGE = 450

DT = 0.1
POLL_EVERY = 10
NET_TIMEOUT = 1.0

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


def telemetry(pos, speed, name_f, name_m, max_wind=control.MAX_WIND):
    force_n = round(pos / max_wind * control.MAX_FORCE_N, 2)
    pwm = int(abs(speed) / control.MAX_SPEED * 255)
    current_ma = int(120 + abs(speed) * 2)  # estimate: no current sensor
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
    if led:
        led_state = not led_state
        led.value(led_state)

    if ip and tick % POLL_EVERY == 0:
        value = poll_force()
        if value is not None:
            target_n = value
            last_rx = time.ticks_ms()
    if time.ticks_diff(time.ticks_ms(), last_rx) > STALE_MS:
        target_n = DEFAULT_FORCE_N  # link went quiet, fail safe to gentle

    raw1 = fsr1.read_u16()
    raw2 = fsr2.read_u16()

    speed1, pos1 = control.next_command(pos1, raw1, target_n, DT)
    speed2, pos2 = control.next_command(pos2, raw2, target_n, DT,
                                        max_wind=control.THUMB_MAX_WIND)

    duty1 = set_speed(servo1, speed1)
    duty2 = set_speed(servo2, speed2)

    if ip and tick % POLL_EVERY == POLL_EVERY // 2:
        finger1, motor1 = telemetry(pos1, speed1, "index", "tendon A")
        finger2, motor2 = telemetry(pos2, speed2, "thumb", "tendon B",
                                    max_wind=control.THUMB_MAX_WIND)
        post_telemetry([finger1, finger2], [motor1, motor2])

    print("target:%.1fN  F1:%d S1:%d P1:%.0f D1:%d  |  F2:%d S2:%d P2:%.0f D2:%d"
          % (target_n, raw1, speed1, pos1, duty1, raw2, speed2, pos2, duty2))
    tick += 1
    time.sleep(DT)
