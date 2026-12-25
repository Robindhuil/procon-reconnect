"""The Switch Pro Controller's HID protocol: handshake, input reports and rumble."""
import math
import time

from .state import log

VID, PID = 0x057E, 0x2009
BLUETOOTH_HID = b"{00001124-"       # in the HID path of every classic Bluetooth device
NEUTRAL_RUMBLE = [0x00, 0x01, 0x40, 0x40, 0x00, 0x01, 0x40, 0x40]

# What a console sends after connecting: (name, subcommand, arguments)
HANDSHAKE = [
    ("device info", 0x02, []),
    ("leave low-power mode", 0x08, [0x00]),
    ("player light 1", 0x30, [0x01]),
    ("enable vibration", 0x48, [0x01]),
    ("full input reports", 0x03, [0x30]),
]

RIGHT = ((0x01, "Y"), (0x02, "X"), (0x04, "B"), (0x08, "A"), (0x40, "R"), (0x80, "ZR"))
SHARED = ((0x01, "-"), (0x02, "+"), (0x04, "RS"), (0x08, "LS"), (0x10, "HOME"), (0x20, "CAPTURE"))
LEFT = ((0x01, "DOWN"), (0x02, "UP"), (0x04, "RIGHT"), (0x08, "LEFT"), (0x40, "L"), (0x80, "ZL"))


class Sticks:
    """Finds each axis' centre right after connecting and learns its range during play."""
    DEADZONE = 0.08

    def __init__(self):
        self.centre, self.range, self.samples = [2048] * 4, [1350] * 4, []

    def __call__(self, raw):
        if len(self.samples) < 15 and all(abs(v - 2048) < 450 for v in raw):
            self.samples.append(raw)
            self.centre = [sorted(axis)[len(axis) // 2] for axis in zip(*self.samples)]
        out = []
        for i, value in enumerate(raw):
            offset = value - self.centre[i]
            self.range[i] = max(self.range[i], min(abs(offset), 2000))
            x = max(-1.0, min(1.0, offset / (self.range[i] * 0.97)))
            size = max(0.0, (abs(x) - self.DEADZONE) / (1 - self.DEADZONE))
            out.append(math.copysign(size, x) if size else 0.0)
        return out


def parse(report, sticks):
    """Input report -> (set of buttons, [lx, ly, rx, ry]); up and right are +1. None if unknown."""
    if len(report) < 12 or report[0] not in (0x30, 0x21):
        return None
    buttons = {name for byte, names in zip(report[3:6], (RIGHT, SHARED, LEFT))
               for mask, name in names if byte & mask}
    raw = []
    for a, b, c in (report[6:9], report[9:12]):         # two 12-bit values in three bytes
        raw += [a | (b & 0x0F) << 8, b >> 4 | c << 4]
    return buttons, sticks(raw)


def _amplitude(level):
    """0.0-1.0 -> the protocol's logarithmic amplitude code"""
    if level <= 0:
        return 0
    code = math.log2(max(level, 0.01) * 1000) * 32 - 0x60
    if level < 0.117:
        code = code / (5 - level * level) - 1
    elif level < 0.23:
        code -= 0x5C
    else:
        code = code * 2 - 0xF6
    return max(0, min(0xC8, round(code)))               # 0xC8 is the safe maximum


def encode_rumble(large, small):
    """Xbox motors (0-255) -> 8 bytes; the left side plays the large motor, the right the small."""
    out = []
    for motor in (large, small):
        code = _amplitude(motor / 255 * 0.9)
        low, odd = code // 4 + 0x40, code // 2 % 2
        out += [0x00, 0x01 + code - code % 2, 0x40 + (0x80 if odd else 0), low]
    return out


def find_path(hid):
    """HID path of a controller connected over Bluetooth, or None.

    "Connected" in Windows Settings isn't enough: the path exists only once the input channel opened.
    """
    return next((d["path"] for d in hid.enumerate(VID, PID)
                 if BLUETOOTH_HID in d["path"].lower()), None)


def wait_for_path(hid, timeout):
    end = time.time() + timeout
    while time.time() < end:
        path = find_path(hid)
        if path:
            return path
        time.sleep(0.1)
    return None


class Controller:
    """One connection, from the first handshake until the link drops."""

    def __init__(self, hid, path):
        self.hid, self.counter, self.reply = hid, 0, None
        self.sticks = Sticks()
        self.device = hid.device()
        self.device.open_path(path)

    def _send(self, kind, body):
        packet = [kind, self.counter] + body
        self.counter = (self.counter + 1) & 0x0F
        return self.device.write(packet + [0] * (49 - len(packet))) > 0

    def command(self, subcommand, arguments=(), timeout=0.25, tries=3, on_input=None):
        """Send a subcommand and return the reply report, or None."""
        for _ in range(tries):
            if not self._send(0x01, NEUTRAL_RUMBLE + [subcommand, *arguments]):
                return None
            end = time.time() + timeout
            while time.time() < end:
                report = self.device.read(64, 50)
                if report and on_input:
                    on_input(report)
                if len(report) > 14 and report[0] == 0x21 and report[14] == subcommand:
                    return report
        return None

    def handshake(self):
        missing = [name for name, sub, args in HANDSHAKE if self.command(sub, args) is None]
        log("  handshake: " + (f"no reply to {', '.join(missing)}" if missing else "ok"))
        return not missing

    def rumble(self, large, small):
        self._send(0x10, encode_rumble(large, small))

    def play(self, on_state=None, motors=None, seconds=float("inf")):
        """Pass input on until the link drops. motors() returns the wanted (large, small)."""
        current, sent, end = (0, 0), 0.0, time.time() + seconds
        while time.time() < end:
            report = self.device.read(64, 40)
            if motors:
                wanted, now = motors(), time.monotonic()
                # A game sets the motors once; the controller needs that repeated.
                if wanted != current or (any(wanted) and now - sent > 0.05):
                    self.rumble(*wanted)
                    current, sent = wanted, now
            if report:
                state = parse(report, self.sticks)
                if state and on_state:
                    on_state(state)
            elif find_path(self.hid) is None:
                return

    def close(self):
        self.device.close()
