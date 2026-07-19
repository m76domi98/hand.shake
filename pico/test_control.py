"""Off-board checks for the grip control law. Runs on plain CPython (no Pico):

    python3 pico/test_control.py

Simulates the wearer squeezing (FSR ramps to full) then releasing (ramps to
zero) at each grip target, and asserts the assist scales with the object and
follows the wearer's force back down.
"""

import control

DT = 0.1


def settle(target_n, raw, start=0.0, steps=200):
    """Run the loop holding `raw` fixed until pos stops moving; return pos."""
    pos = start
    for _ in range(steps):
        _, pos = control.next_command(pos, raw, target_n, DT)
    return pos


def test_scales_with_target():
    """A full squeeze winds proportionally more for firmer targets."""
    gentle = settle(2.0, control.FULL_SCALE)
    medium = settle(6.0, control.FULL_SCALE)
    firm = settle(12.0, control.FULL_SCALE)

    assert abs(gentle - control.max_wind_for(2.0)) <= control.DEADBAND, gentle
    assert abs(medium - control.max_wind_for(6.0)) <= control.DEADBAND, medium
    assert abs(firm - control.max_wind_for(12.0)) <= control.DEADBAND, firm

    assert gentle < medium < firm
    # firm target should wind ~6x the gentle one (12N vs 2N)
    assert 5.0 < firm / gentle < 7.0, firm / gentle
    print("scales_with_target: gentle=%.0f medium=%.0f firm=%.0f  (firm/gentle=%.1f)"
          % (gentle, medium, firm, firm / gentle))


def test_follows_release():
    """Easing off the FSR unwinds the assist back toward zero."""
    target_n = 12.0
    pos = settle(target_n, control.FULL_SCALE)
    wound = pos
    assert wound > 100, wound  # firm grip really wound the tendon

    # wearer relaxes completely
    pos = settle(target_n, 0, start=pos)
    assert pos == 0.0, pos
    print("follows_release: wound=%.0f -> released=%.0f" % (wound, pos))


def test_partial_follow():
    """A half-effort squeeze settles roughly half way to the cap, and dropping
    to a lighter squeeze lowers the setpoint (assist follows force down)."""
    target_n = 12.0
    mid_raw = control.THRESHOLD + (control.FULL_SCALE - control.THRESHOLD) // 2
    half = settle(target_n, mid_raw)
    cap = control.max_wind_for(target_n)
    assert abs(half - 0.5 * cap) <= control.DEADBAND + 1, (half, cap)

    light_raw = control.THRESHOLD + (control.FULL_SCALE - control.THRESHOLD) // 5
    lighter = settle(target_n, light_raw, start=half)
    assert lighter < half, (lighter, half)
    print("partial_follow: half=%.0f (cap=%.0f) -> lighter squeeze=%.0f"
          % (half, cap, lighter))


def test_below_threshold_idle():
    """A touch under the grip threshold produces no assist."""
    pos = settle(12.0, control.THRESHOLD - 1)
    assert pos == 0.0, pos
    print("below_threshold_idle: pos=%.0f" % pos)


if __name__ == "__main__":
    test_scales_with_target()
    test_follows_release()
    test_partial_follow()
    test_below_threshold_idle()
    print("all control checks passed")
