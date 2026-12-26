"""Simulated controllers, a Bluetooth radio and a HID library. No hardware or Windows needed."""
import datetime
import time

from procon_reconnect.bluetooth import DeviceInfo, RadioOff


def input_report(buttons=(0, 0, 0), left=(2048, 2048), right=(2048, 2048), kind=0x30):
    def pack(x, y):
        return [x & 0xFF, x >> 8 | (y & 0x0F) << 4, y >> 4]
    return [kind, 0, 0x8E, *buttons, *pack(*left), *pack(*right)] + [0] * 37


class Pad:
    """One controller. forgets=True behaves like the clone described in docs/FINDINGS.md."""

    def __init__(self, number=1, forgets=True, paired=False, session=0.3):
        self.number, self.address = number, f"02:00:00:00:00:{number:02x}"
        self.path = (b"\\\\?\\HID#{00001124-0000-1000-8000-00805f9b34fb}_VID&0002057e_PID&2009"
                     b"#a&1b2c3d%d&9&0000#{guid}" % number)
        self.forgets, self.paired, self.session = forgets, paired, session
        self.connected = self.input = self.pairing_mode = False
        self.until, self.seen = 0.0, self.now() - datetime.timedelta(hours=1)
        self.pairings = self.removals = 0
        self.commands, self.rumbles, self.lights = [], [], None
        self.quiet = False                          # a lost link shows up as silence, not as an error

    @staticmethod
    def now():
        return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None, microsecond=0)

    # what the player does
    def press_home(self):
        self.connected, self.input = self.paired, self.paired and not self.forgets
        self.until = time.time() + (self.session if self.input else 60)

    def hold_home(self):
        self.pairing_mode = True

    def switch_off(self):
        self.connected = self.input = self.pairing_mode = False

    # what the computer sees
    def has_input(self):
        if self.input and time.time() > self.until:
            self.switch_off()
        return self.input

    def info(self, inquiry):
        # Seen live: while Windows holds a pairing, a scan doesn't reveal that the pad is discoverable.
        if inquiry and self.pairing_mode and not self.paired:
            self.seen = max(self.now(), self.seen + datetime.timedelta(seconds=1))
        info, name, t = DeviceInfo(), "Pro Controller", self.seen
        info.Address, info.fConnected, info.fAuthenticated = 0x020000000000 + self.number, self.connected, self.paired
        info.szName[:len(name)] = [ord(c) for c in name]
        info.stLastSeen.field[:] = [t.year, t.month, 0, t.day, t.hour, t.minute, t.second, 0]
        return info


class Room:
    """All controllers around the computer. Plays the part of the hid module."""

    def __init__(self, *pads, serials=True):
        self.pads, self.serials, self.radio_off = pads, serials, False

    def enumerate(self, vid, pid):
        return [{"path": p.path, "serial_number": p.address.replace(":", "") if self.serials else ""}
                for p in self.pads if p.has_input()]

    def device(self):
        return Device(self)


class Device:
    def __init__(self, room):
        self.room, self.replies = room, []

    def open_path(self, path):
        self.pad = next(p for p in self.room.pads if p.path == path)

    def close(self):
        pass

    def write(self, data):
        assert len(data) == 49
        if data[0] == 0x10:
            self.pad.rumbles.append(data[2:10])
        else:
            self.pad.commands.append(data[10])
            if data[10] == 0x30:
                self.pad.lights = data[11]
            reply = input_report(kind=0x21)
            reply[13:15] = [0x80, data[10]]
            self.replies.append(reply)
        return 49

    def read(self, size, timeout_ms):
        if self.replies:
            return self.replies.pop(0)
        time.sleep(0.005)
        if not self.pad.has_input():
            if self.pad.quiet:
                return []
            raise OSError("read error")
        return input_report((0x08, 0, 0))


class Radio:
    def __init__(self, room):
        self.room, self.scans = room, 0

    def __enter__(self):
        if self.room.radio_off:
            raise RadioOff
        return self

    def __exit__(self, *_):
        pass

    def find(self, inquiry=0):
        self.scans += inquiry > 0
        found = [p.info(inquiry) for p in self.room.pads if p.paired or p.connected or inquiry]
        return sorted(found, key=lambda d: not d.fConnected)

    def forget(self, info):
        pad = next(p for p in self.room.pads if p.address == info.address)
        assert not pad.connected
        pad.paired = False
        pad.removals += 1
        return True


class Pairer:
    def __init__(self, room):
        self.room = room

    def wait_for(self, address, timeout):
        return next((p for p in self.room.pads
                     if p.address == address and p.pairing_mode and not p.paired), None)

    def pair(self, pad):
        pad.paired = pad.connected = pad.input = True
        pad.pairing_mode, pad.pairings, pad.until = False, pad.pairings + 1, time.time() + pad.session
        return True


class Xbox:
    def __init__(self):
        self.motors, self.states, self.closed = (0, 0), [], False

    def update(self, state):
        self.states.append(state)
        self.motors = (255, 0)

    def close(self):
        self.closed = True
