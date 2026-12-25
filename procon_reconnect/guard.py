"""The background loop: notice the controller, re-pair it if needed, pass its input on."""
import datetime
import threading
import time

from .bluetooth import RadioOff
from .controller import Controller, find_path, wait_for_path
from .state import known, log, remember

IDLE_PAUSE = 7          # s between scans; scanning can disturb Bluetooth audio
ALERT = 45              # s of continuous scanning after a sign of life
FRESH = 20              # s for which "last seen" counts as proof of presence
BLIND_RETRY = 90        # s between attempts when Windows gives no "last seen" time
NO_CHANNEL = 4          # s connected without an input channel = the key was lost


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


class Guard:
    def __init__(self, hid, open_radio, pairer, open_xbox=None, hidhide=None, accept_new=False):
        self.hid, self.open_radio, self.pairer = hid, open_radio, pairer
        self.open_xbox, self.hidhide, self.accept_new = open_xbox, hidhide, accept_new
        self.alert_until = self.just_played_until = self.blind_at = self.scanned_at = 0.0
        self.last_seen = self.connected_since = self.told = None

    def say_once(self, text):
        if text != self.told:
            self.told = text
            log(text)

    def may_pair(self, address):
        """Pairing is automatic, so a stranger's device with the right name must not get in."""
        trusted = known("trusted")
        return address in trusted or self.accept_new or not trusted

    def step(self):
        """One round. Returns how many seconds to wait before the next one."""
        path = find_path(self.hid)
        if path:
            self.play(path)
            return 1.5
        try:
            with self.open_radio() as radio:
                return self.look_around(radio)
        except RadioOff:
            self.say_once("Bluetooth is off, waiting.")
            return 10

    def look_around(self, radio):
        devices = [d for d in radio.find() if self.may_pair(d.address)]
        if devices and devices[0].fConnected:
            return self.connected_without_input(devices[0])
        self.connected_since = None

        # A leftover pairing blocks the next one: while it exists, Windows doesn't tell us that the
        # controller is in pairing mode. So it has to go now, but only if it is ours or known to be bad.
        paired = [d for d in devices if d.paired]
        for info in paired:
            if info.address in known("trusted") | known("forgetful") and not radio.forget(info):
                return IDLE_PAUSE
        if any(d.address not in known("trusted") | known("forgetful") for d in paired):
            self.say_once("A controller paired in Windows Settings is left alone. If it doesn't reconnect, "
                          "press Home briefly and wait until it switches off.")
        else:
            self.say_once("Waiting. Hold Home until the lights blink fast.")

        # Scan only now and then, but keep an eye on connections all the time. They last ten seconds.
        alert = time.time() < self.alert_until
        if not alert and time.time() - self.scanned_at < IDLE_PAUSE:
            return 1
        pause = 0.5 if alert else 1
        found = [d for d in radio.find(inquiry=3 if alert else 2) if self.may_pair(d.address)]
        self.scanned_at = time.time()
        info = next((d for d in found if not d.paired and not d.fConnected), None)
        if info is None:
            return pause
        here = is_here(info, self.last_seen, time.time() < self.just_played_until)
        self.last_seen = info.last_seen
        if here is None and time.time() - self.blind_at > BLIND_RETRY:
            self.blind_at = time.time()
        elif not here:
            return pause
        return self.pair(info)

    def connected_without_input(self, info):
        """Windows says "Connected". Either input starts within moments, or the key is gone."""
        now = time.time()
        self.connected_since = self.connected_since or now
        self.alert_until = now + ALERT
        if wait_for_path(self.hid, 1):
            return 0
        if now - self.connected_since > NO_CHANNEL and info.address not in known("forgetful"):
            log("Connected, but no input channel: this controller lost its pairing key.")
            remember("forgetful", info.address)
        return 0.2

    def pair(self, info):
        self.told = None
        log("Controller is in pairing mode, connecting it")
        device = self.pairer.wait_for(info.address, 12)
        if device is None:
            log("  Windows did not offer it for pairing")
            return 0.5
        self.alert_until = time.time() + ALERT
        if self.pairer.pair(device):
            remember("trusted", info.address)
            self.accept_new = False
            if wait_for_path(self.hid, 12) is None:
                log("  paired, but the input channel did not open")
        return 0

    def play(self, path):
        try:
            pad = Controller(self.hid, path)
        except OSError as error:
            self.say_once(f"Cannot open the controller, is another program using it? ({error})")
            return
        xbox, started = None, time.time()
        try:
            if not pad.handshake():
                pad.handshake()
            if self.open_xbox:
                try:
                    xbox = self.open_xbox()
                except Exception as error:      # without ViGEmBus it still works as a Switch pad
                    log(f"No virtual Xbox controller: {type(error).__name__}: {error}")
            if xbox and self.hidhide:           # hide the original only if there is a substitute
                threading.Thread(target=self.hidhide.hide, args=(path,), daemon=True).start()
            log("Ready to play" + (" as an Xbox 360 controller." if xbox else "."))
            beep(ok=not self.open_xbox or xbox is not None)
            if xbox:
                pad.rumble(200, 200)            # a short buzz the player can feel
                time.sleep(0.25)
                pad.rumble(0, 0)
                pad.play(xbox.update, lambda: xbox.motors)
            else:
                pad.play()
        except (OSError, ValueError):
            pass                                # how a dropped link shows up
        finally:
            if xbox:
                xbox.close()
            pad.close()
        log(f"Controller disconnected after {time.time() - started:.0f} s")
        self.told = self.last_seen = None
        self.just_played_until = time.time() + FRESH + 10
