"""The background loop: notice controllers, re-pair them if needed, and start a player for each one."""
import datetime
import threading
import time

from .bluetooth import RadioOff
from .controller import Controller, find_paths, wait_for_path
from .state import adding, allow_adding, known, log, remember

IDLE_PAUSE = 7          # s between scans; scanning can disturb Bluetooth audio
JOIN_WINDOW = 120       # s after somebody joined or left in which others are looked for just as often
JOIN_PAUSE = 30         # s between scans later in a game, where they could disturb the players
ALERT = 45              # s of continuous scanning after a sign of life
FRESH = 20              # s for which "last seen" counts as proof of presence
BLIND_RETRY = 90        # s between attempts when Windows gives no "last seen" time
NO_CHANNEL = 4          # s connected without an input channel = the key was lost
SETTLE = 1.5            # s Windows gets to clean up after a disconnection
MAX_PLAYERS = 4         # a limit of XInput


def is_here(info, previous, only_newer=False):
    """True: the controller answered just now. False: Windows only remembers it. None: unknown.

    only_newer ignores a merely recent time, which is also what a controller that was
    switched off a moment ago has.
    """
    seen = info.last_seen
    if seen is None:
        return None
    if previous is not None and seen > previous:
        return True
    if only_newer:
        return False
    # The documentation says UTC, but local time costs nothing to accept as well.
    utc = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    return any(abs((now - seen).total_seconds()) < FRESH for now in (utc, datetime.datetime.now()))


def beep(ok=True):
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_OK if ok else winsound.MB_ICONHAND)
    except (ImportError, RuntimeError):
        pass


class Player(threading.Thread):
    """One connected controller, from the handshake until it disconnects."""
    plugging_in = threading.Lock()

    def __init__(self, guard, path, address, number):
        super().__init__(daemon=True)
        self.guard, self.path, self.address, self.number = guard, path, address, number
        self.ended = None

    def run(self):
        started = time.time()
        try:
            pad = Controller(self.guard.hid, self.path)
        except OSError as error:
            log(f"Cannot open the controller, is another program using it? ({error})")
            self.ended = time.time()
            return
        try:
            self.play(pad)
        except (OSError, ValueError):
            pass                                # how a dropped link shows up
        except Exception as error:
            log(f"Player {self.number}: {type(error).__name__}: {error}")
        finally:
            pad.close()
            normal, busy = (round(1000 * pad.longest_gap[b]) for b in (False, True))
            log(f"Player {self.number} disconnected after {time.time() - started:.0f} s "
                f"(longest pause in input {normal} ms, {busy} ms while Bluetooth was busy)")
            self.ended = time.time()

    def play(self, pad):
        guard, xbox = self.guard, None
        if not pad.handshake(self.number):
            pad.handshake(self.number)
        if guard.open_xbox:
            try:
                with self.plugging_in:
                    xbox = guard.open_xbox()
            except Exception as error:          # without ViGEmBus it still works as a Switch pad
                log(f"No virtual Xbox controller: {type(error).__name__}: {error}")
        try:
            if xbox and guard.hidhide:          # hide the original only if there is a substitute
                threading.Thread(target=guard.hidhide.hide, args=(self.path,), daemon=True).start()
            log(f"Player {self.number} is ready" + (" as an Xbox 360 controller" if xbox else ""))
            beep(ok=not guard.open_xbox or xbox is not None)
            if xbox:
                pad.rumble(200, 200)            # a short buzz the player can feel
                time.sleep(0.25)
                pad.rumble(0, 0)
                pad.play(xbox.update, lambda: xbox.motors, busy=lambda: guard.busy)
            else:
                pad.play(busy=lambda: guard.busy)
        finally:
            if xbox:
                xbox.close()


class Guard:
    def __init__(self, hid, open_radio, pairer, open_xbox=None, hidhide=None):
        self.hid, self.open_radio, self.pairer = hid, open_radio, pairer
        self.open_xbox, self.hidhide = open_xbox, hidhide
        self.players = []
        self.busy = False                       # doing something that may disturb connected players
        self.alert_until = self.join_until = self.blind_at = self.scanned_at = 0.0
        self.last_seen, self.just_played_until, self.connected_since = {}, {}, {}
        self.told = None

    def say_once(self, text):
        if text != self.told:
            self.told = text
            log(text)

    def may_pair(self, address):
        """Pairing is automatic, so a stranger's device with the right name must not get in."""
        trusted = known("trusted")
        return address in trusted or not trusted or adding()

    def step(self):
        """One round. Returns how many seconds to wait before the next one."""
        self.say_goodbye()
        try:
            with self.open_radio() as radio:
                return self.look_around(radio)
        except RadioOff:
            self.say_once("Bluetooth is off, waiting.")
            return 10
        finally:
            self.busy = False

    def say_goodbye(self):
        now = time.time()
        for player in [p for p in self.players if p.ended and now - p.ended > SETTLE]:
            self.players.remove(player)
            self.last_seen.pop(player.address, None)
            self.just_played_until[player.address] = now + FRESH + 10
            self.join_until, self.told = now + JOIN_WINDOW, None

    def look_around(self, radio):
        devices = radio.find()
        playing = {p.address for p in self.players}

        # Connected controllers that nobody plays with yet
        waiting = [d for d in devices if d.fConnected and d.address not in playing]
        if len(waiting) <= sum(p.address is None for p in self.players):
            waiting = []                        # those are the players whose address we don't know
        self.connected_since = {a: t for a, t in self.connected_since.items()
                                if a in {d.address for d in waiting}}
        if (waiting or not self.players) and self.start_new(waiting):
            return 0.2
        silent = next((d for d in waiting if self.may_pair(d.address)), None)
        if silent:
            return self.connected_without_input(silent)

        # A leftover pairing blocks the next one: while it exists, Windows doesn't tell us that the
        # controller is in pairing mode. So it has to go now, but only if it is ours or known to be bad.
        ours = known("trusted") | known("forgetful")
        left_alone = False
        for info in devices:
            if not info.paired or info.fConnected or info.address in playing or None in playing:
                continue
            if info.address in ours:
                self.busy = True
                if not radio.forget(info):
                    return IDLE_PAUSE
            elif self.may_pair(info.address):
                left_alone = True
        self.tell_status(left_alone)
        return self.scan(radio, playing)

    def tell_status(self, left_alone):
        if self.players:
            if known("trusted") - {p.address for p in self.players}:
                self.say_once("Another controller can join, hold Home until its lights blink fast.")
        elif left_alone:
            self.say_once("A controller paired in Windows Settings is left alone. If it doesn't reconnect, "
                          "press Home briefly and wait until it switches off.")
        else:
            self.say_once("Waiting. Hold Home until the lights blink fast.")

    def scan(self, radio, playing):
        """Look for controllers in pairing mode, now and then. Connections are checked all the time,
        because a failed one lasts only ten seconds."""
        now = time.time()
        alert = adding() or (not self.players and now < self.alert_until)
        if self.players:
            nobody_missing = not known("trusted") - playing and not adding()
            if nobody_missing or len(self.players) >= MAX_PLAYERS:
                return 1
        slow = self.players and now > self.join_until
        if not alert and now - self.scanned_at < (JOIN_PAUSE if slow else IDLE_PAUSE):
            return 1
        self.busy = True
        found = radio.find(inquiry=3 if alert else 2)
        self.busy = False
        self.scanned_at = now = time.time()
        paired = 0
        for info in found:
            if info.paired or info.fConnected or info.address in playing:
                continue
            just_played = max(self.just_played_until.get(a, 0) for a in (info.address, None))
            here = is_here(info, self.last_seen.get(info.address), now < just_played)
            self.last_seen[info.address] = info.last_seen
            if here is None and now - self.blind_at > BLIND_RETRY:
                self.blind_at = now
            elif not here:
                continue
            if self.may_pair(info.address):
                self.pair(info)
                paired += 1
            else:
                self.say_once("An unknown controller is in pairing mode. To use it, run add-controller.bat.")
        return 0 if paired else 0.5 if alert else 1

    def connected_without_input(self, info):
        """Windows says "Connected". Either input starts within moments, or the key is gone."""
        now = time.time()
        since = self.connected_since.setdefault(info.address, now)
        self.alert_until = now + ALERT
        if wait_for_path(self.hid, 1, {p.path for p in self.players}):
            return 0
        if now - since > NO_CHANNEL and info.address not in known("forgetful"):
            log("Connected, but no input channel: this controller lost its pairing key.")
            remember("forgetful", info.address)
        return 0.2

    def pair(self, info):
        self.told = None
        log("Controller is in pairing mode, connecting it")
        self.busy = True
        device = self.pairer.wait_for(info.address, 12)
        if device is None:
            log("  Windows did not offer it for pairing")
            return
        self.alert_until = time.time() + ALERT
        if self.pairer.pair(device):
            if known("trusted") - {info.address}:
                allow_adding(0)                 # one at a time
            remember("trusted", info.address)
            path = wait_for_path(self.hid, 12, {p.path for p in self.players})
            if path:
                self.start(path, info.address)
            else:
                log("  paired, but the input channel did not open")
        self.busy = False

    def start_new(self, waiting):
        """Start a player for every new HID path. Returns how many."""
        taken = {p.path for p in self.players}
        paths = {path: address for path, address in find_paths(self.hid).items() if path not in taken}
        for path, address in paths.items():
            if address is None and len(paths) == len(waiting) == 1:
                address = waiting[0].address
            self.start(path, address)
        return len(paths)

    def start(self, path, address):
        numbers = {p.number for p in self.players}
        number = next(n for n in range(1, len(numbers) + 2) if n not in numbers)
        player = Player(self, path, address, number)
        self.players.append(player)
        self.join_until = time.time() + JOIN_WINDOW
        player.start()
