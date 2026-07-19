"""Forwards the detection loop's target force to the Pico over USB serial.

The Pico (pico/grip.py) reads lines of "F <newtons>\n" and scales its tendon
assist to that force. This is the Pi-side writer.

Stdlib only (termios) so it runs on the qnx pi's python3 with no pip deps, same
constraint as the detection package. Set the device with the GRIP_SERIAL env
var, e.g. GRIP_SERIAL=/dev/ttyACM0 (linux) or /dev/serial0. If it's unset or
can't be opened, every call is a harmless no-op so laptop-only detection and a
missing/dead Pico never stall the grip loop -- the same discipline as main.py's
push_dash.
"""

import os
import sys

SERIAL_PATH = os.environ.get("GRIP_SERIAL")
BAUD = int(os.environ.get("GRIP_BAUD", "115200"))

_fd = None
_open_failed = False
_warned = False


def _baud_const(baud):
    import termios
    return getattr(termios, "B%d" % baud, termios.B115200)


def _open():
    """Open and raw-configure the serial device once. Returns an fd or None."""
    global _fd, _open_failed, _warned
    if _fd is not None or _open_failed:
        return _fd
    if not SERIAL_PATH:
        if not _warned:
            print("griplink: GRIP_SERIAL unset, not forwarding to pico")
            _warned = True
        _open_failed = True
        return None
    try:
        import termios
        fd = os.open(SERIAL_PATH, os.O_WRONLY | os.O_NOCTTY)
        # raw 8N1: drop canonical/echo processing so bytes pass through as sent
        attrs = termios.tcgetattr(fd)
        iflag, oflag, cflag, lflag, ispeed, ospeed, cc = attrs
        b = _baud_const(BAUD)
        iflag = 0
        oflag = 0
        lflag = 0
        cflag = (cflag & ~termios.CSIZE) | termios.CS8 | termios.CREAD | termios.CLOCAL
        cflag &= ~(termios.PARENB | termios.CSTOPB)
        termios.tcsetattr(fd, termios.TCSANOW, [iflag, oflag, cflag, lflag, b, b, cc])
        _fd = fd
        print("griplink: forwarding target force to", SERIAL_PATH)
    except OSError as e:
        print("griplink: cant open %s (%s), not forwarding" % (SERIAL_PATH, e))
        _open_failed = True
    return _fd


def send_force(force_n):
    """Write the target force to the Pico. Never raises -- a missing or dead
    link must not interrupt the detection loop."""
    fd = _open()
    if fd is None:
        return
    try:
        os.write(fd, b"F %.1f\n" % force_n)
    except OSError as e:
        # the pico dropped off; keep going, next call will just fail again
        print("griplink: write failed (%s)" % e, file=sys.stderr)


if __name__ == "__main__":
    # smoke test: GRIP_SERIAL=/path python3 -m pi.griplink 6
    force = float(sys.argv[1]) if len(sys.argv) > 1 else 6.0
    send_force(force)
