"""A simulated controller, Bluetooth radio and HID library. No hardware or Windows needed."""
import datetime
import time

from procon_reconnect.bluetooth import DeviceInfo, RadioOff

ADDRESS = 0x0200_0000_0001
PATH = b"\\\\?\\HID#{00001124-0000-1000-8000-00805f9b34fb}_VID&0002057e_PID&2009#a&1b2c3d&9&0000#{guid}"


def input_report(buttons=(0, 0, 0), left=(2048, 2048), right=(2048, 2048), kind=0x30):
    def pack(x, y):
        return [x & 0xFF, x >> 8 | (y & 0x0F) << 4, y >> 4]
    return [kind, 0, 0x8E, *buttons, *pack(*left), *pack(*right)] + [0] * 37


class World:
    """One controller. forgets=True behaves like the clone described in docs/FINDINGS.md."""

    def __init__(self, forgets=True, paired=True, session=0.3):
        self.forgets, self.paired, self.session = forgets, paired, session
        self.connected = self.input = self.pairing_mode = self.radio_off = False
        self.until, self.seen, self.name = 0.0, self.now() - datetime.timedelta(hours=1), "Pro Controller"
        self.pairings = self.removals = 0
        self.commands, self.rumbles = [], []

    @staticmethod
    def now():
        return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None, microsecond=0)

    # what the player does
    def press_home(self):
        self.connected, self.input = self.paired, self.paired and not self.forgets
        self.until = time.time() + (self.session if self.input else 60)

    def hold_home(self):
        self.pairing_mode = True

    # HID library
    def enumerate(self, vid, pid):
        if self.input and time.time() > self.until:
            self.switch_off()
        return [{"path": PATH}] if self.input else []

    def switch_off(self):
        self.connected = self.input = self.pairing_mode = False

    def device(self):
        return Device(self)


class Device:
    def __init__(self, world):
        self.world, self.replies = world, []

    def open_path(self, path):
        assert path == PATH

    def close(self):
        pass

    def write(self, data):
        assert len(data) == 49
        if data[0] == 0x10:
            self.world.rumbles.append(data[2:10])
        else:
            self.world.commands.append(data[10])
            reply = input_report(kind=0x21)
            reply[13:15] = [0x80, data[10]]
            self.replies.append(reply)
        return 49

    def read(self, size, timeout_ms):
        if self.replies:
            return self.replies.pop(0)
        time.sleep(0.005)
        if not self.world.enumerate(0, 0):
            raise OSError("read error")
        return input_report((0x08, 0, 0))


class Radio:
    def __init__(self, world):
        self.world = world

    def __enter__(self):
        if self.world.radio_off:
            raise RadioOff
        return self

    def __exit__(self, *_):
        pass

    def find(self, inquiry=0):
        w = self.world
        # Seen live: while Windows holds a pairing, a scan doesn't reveal that the pad is discoverable.
        if inquiry and w.pairing_mode and not w.paired:
            w.seen = max(w.now(), w.seen + datetime.timedelta(seconds=1))
        if not (w.paired or w.connected or inquiry):
            return []
        info = DeviceInfo()
        info.Address, info.fConnected, info.fAuthenticated = ADDRESS, w.connected, w.paired
        info.szName[:len(w.name)] = [ord(c) for c in w.name]
        t = w.seen
        info.stLastSeen.field[:] = [t.year, t.month, 0, t.day, t.hour, t.minute, t.second, 0]
        return [info]

    def forget(self, info):
        assert not self.world.connected
        self.world.paired = False
        self.world.removals += 1
        return True


class Pairer:
    def __init__(self, world):
        self.world = world

    def wait_for(self, address, timeout):
        assert address == "02:00:00:00:00:01"
        return object() if self.world.pairing_mode and not self.world.paired else None

    def pair(self, device):
        w = self.world
        w.paired = w.connected = w.input = True
        w.pairing_mode, w.pairings, w.until = False, w.pairings + 1, time.time() + w.session
        return True


class Xbox:
    def __init__(self):
        self.motors, self.states, self.closed = (0, 0), [], False

    def update(self, state):
        self.states.append(state)
        self.motors = (255, 0)

    def close(self):
        self.closed = True
