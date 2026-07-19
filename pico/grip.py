"""hand.shake glove firmware (MicroPython, Raspberry Pi Pico).

Two FSRs read the wearer's grip force and two continuous-rotation servos wind
finger tendons. The *amount* of assist is scaled to a target force the Pi sends
over USB serial ("F <newtons>\n"), which the vision system picks per object.
Squeeze harder -> wind more, up to the object's cap; ease off -> unwind. See
control.py for the control law (kept separate so it's testable off-board).

Upload both grip.py and control.py to the Pico; grip.py is the main loop.
"""

import sys
import time
import uselect

from machine import Pin, ADC, PWM

import control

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

# fall back to the gentlest target if the Pi stops sending updates, so a dead
# link can never leave the glove crushing at a stale firm target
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


# non-blocking reader for the "F <newtons>\n" target the Pi writes to our stdin
_poll = uselect.poll()
_poll.register(sys.stdin, uselect.POLLIN)
_rx = ""


def read_target(current):
    """Drain any pending serial lines, return the newest target force seen
    (or `current` if none arrived)."""
    global _rx
    target = current
    while _poll.poll(0):
        ch = sys.stdin.read(1)
        if ch is None:
            break
        if ch == "\n":
            line = _rx.strip()
            _rx = ""
            if line.startswith("F"):
                try:
                    target = float(line[1:].strip())
                except ValueError:
                    pass  # ignore a garbled line, keep the last good target
        else:
            _rx += ch
            if len(_rx) > 32:  # guard against a runaway partial line
                _rx = ""
    return target


target_n = DEFAULT_FORCE_N
last_rx = time.ticks_ms()

pos1 = 0.0
pos2 = 0.0

while True:
    led_state = not led_state
    led.value(led_state)

    new_target = read_target(target_n)
    if new_target != target_n:
        target_n = new_target
        last_rx = time.ticks_ms()
    elif time.ticks_diff(time.ticks_ms(), last_rx) > STALE_MS:
        target_n = DEFAULT_FORCE_N  # link went quiet, fail safe to gentle

    raw1 = fsr1.read_u16()
    raw2 = fsr2.read_u16()

    speed1, pos1 = control.next_command(pos1, raw1, target_n, DT)
    speed2, pos2 = control.next_command(pos2, raw2, target_n, DT)

    duty1 = set_speed(servo1, speed1)
    duty2 = set_speed(servo2, speed2)

    print("target:%.1fN  F1:%d S1:%d P1:%.0f D1:%d  |  F2:%d S2:%d P2:%.0f D2:%d"
          % (target_n, raw1, speed1, pos1, duty1, raw2, speed2, pos2, duty2))
    time.sleep(DT)
