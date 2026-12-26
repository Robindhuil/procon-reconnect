"""Find out where a reconnection gets stuck. Changes nothing on the computer."""
import subprocess
import time

from .bluetooth import Radio
from .controller import Controller, find_paths

OK = "RECONNECTS: input works after switching the controller off and on. No re-pairing needed."
NO_ADAPTER = "NO BLUETOOTH: it is switched off, or Windows sees no adapter."
NOT_PAIRED = "NOT PAIRED: pair the controller in Windows Settings first, then run this again."
STILL_ON = "STILL ON: switch the controller off first, then run this again."
NOT_SEEN = "NOT SEEN: the controller never reached the computer. Check its battery and distance."
SILENT = "NO INPUT: the input channel opened, but no usable reports came. This is not the lost-key problem."
LOST_KEY = ("LOST KEY: Windows showed the controller as connected, authentication failed (BTHUSB event 16) "
            "and the input channel never opened. procon-reconnect is made for this.")
PROBABLY = ("PROBABLY LOST KEY: Windows showed the controller as connected, but the input channel never "
            "opened. Windows logged no failed authentication, so this is likely, not certain.")


def authentication_failed(seconds):
    """Did Windows log a failed Bluetooth authentication (BTHUSB event 16) lately?"""
    query = ("*[System[Provider[@Name='BTHUSB'] and EventID=16 and "
             f"TimeCreated[timediff(@SystemTime) <= {int(seconds * 1000)}]]]")
    try:
        found = subprocess.run(["wevtutil", "qe", "System", f"/q:{query}", "/c:1"],
                               capture_output=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return found.returncode == 0 and bool(found.stdout.strip())


def gives_input(hid, path):
    try:
        pad = Controller(hid, path)
    except OSError:
        return False
    states = []
    try:
        pad.handshake()
        pad.play(states.append, seconds=2)
    except OSError:
        pass
    finally:
        pad.close()
    return bool(states)


def diagnose(hid, open_radio=Radio, say=print, wait=60, settle=12):
    """Watch one reconnection and return the verdict."""
    with open_radio() as radio:
        if find_paths(hid):
            return STILL_ON
        if not any(d.paired for d in radio.find()):
            return NOT_PAIRED
        say(f"Now press Home briefly, as if you wanted to play. Watching for {wait} s...")
        start, connected = time.time(), None
        while time.time() - start < wait:
            path = next(iter(find_paths(hid)), None)
            if path:
                say("  input channel opened")
                return OK if gives_input(hid, path) else SILENT
            if connected is None and any(d.fConnected for d in radio.find()):
                connected = time.time()
                say("  Windows shows it as connected, waiting for the input channel")
            if connected and time.time() - connected > settle:
                return LOST_KEY if authentication_failed(time.time() - start + 5) else PROBABLY
            time.sleep(0.2)
    return NOT_SEEN
