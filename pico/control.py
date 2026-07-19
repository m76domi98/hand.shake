"""Proportional grip-assist control law, shared by the Pico firmware and the
off-board test harness.

Kept free of the MicroPython `machine` module so it imports and runs on plain
CPython too (that's how pico/test_control.py exercises it without hardware).

The model: an FSR reads the wearer's *own* grip force (their intent). A vision
system upstream picks a target force for whatever object is being grasped
(gentle 2N / medium 6N / firm 12N). We translate the two into how far to wind
a tendon servo, so a harder squeeze pulls more but never past the object's cap,
and easing off unwinds the assist proportionally.

The servos are continuous-rotation (no position feedback), so `pos` is an
*estimated* wound amount we integrate ourselves from the speed we command.
"""

# raw FSR reading (0..65535) at/above which we consider the wearer to be
# gripping, and the reading we treat as a full-effort squeeze. intent ramps
# linearly between them.
THRESHOLD = 1000
FULL_SCALE = 40000

# full wind = the original firmware's fixed pull (PULL_SPEED 60 for 5s), so a
# firm grip reproduces today's behaviour; gentler targets wind proportionally
# less. units are "speed * seconds".
MAX_WIND = 300.0
# the thumb tendon needs more travel to oppose the fingers, so its channel
# gets a higher wind cap (passed as max_wind by the firmware)
THUMB_MAX_WIND = 450.0
MAX_FORCE_N = 12.0

# servo speed cap and the proportional gain that maps wind error to commanded
# speed. Kp=2 saturates once error exceeds 45.
MAX_SPEED = 90
KP = 2.0

# below this wind error we stop driving and let the servo relax, so it holds
# position instead of buzzing around the setpoint.
DEADBAND = 8.0


def _clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def intent_fraction(raw):
    """Wearer's grip effort as 0..1, zero until they cross THRESHOLD."""
    if raw <= THRESHOLD:
        return 0.0
    return _clamp((raw - THRESHOLD) / (FULL_SCALE - THRESHOLD), 0.0, 1.0)


def max_wind_for(target_n, max_wind=MAX_WIND):
    """How far we're allowed to wind for a given target force."""
    return _clamp(target_n / MAX_FORCE_N, 0.0, 1.0) * max_wind


def next_command(pos, raw, target_n, dt, max_wind=MAX_WIND, max_speed=MAX_SPEED):
    """One control step.

    pos      -- current estimated wound position (speed*seconds)
    raw      -- current FSR reading (0..65535)
    target_n -- target grip force in newtons from detection
    dt       -- seconds since the last step
    max_wind -- per-channel wind cap (thumb gets THUMB_MAX_WIND)
    max_speed-- per-channel speed cap

    Returns (speed, new_pos): speed to feed the servo (+wind / -unwind /
    0 relax) and the updated position estimate to carry into the next call.
    """
    intent = intent_fraction(raw)
    desired = intent * max_wind_for(target_n, max_wind)
    error = desired - pos

    if -DEADBAND < error < DEADBAND:
        speed = 0
    else:
        speed = int(_clamp(KP * error, -max_speed, max_speed))

    new_pos = _clamp(pos + speed * dt, 0.0, max_wind)

    # re-zero the integrator once the wearer has fully let go and we've unwound
    # to within the deadband, so the feedback-free estimate can't drift across
    # grips and the tendon goes fully slack (as it physically does on release).
    if intent == 0.0 and new_pos <= DEADBAND:
        new_pos = 0.0

    return speed, new_pos
