"""The log file and the two short lists of controller addresses the guard keeps."""
import json
import os
import re
import threading
import time

FOLDER = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "procon-reconnect")
LOG = os.path.join(FOLDER, "log.txt")
CONFIG = os.path.join(FOLDER, "config.json")
MAX_LOG = 1_000_000
_lock = threading.Lock()


def log(text):
    # Bluetooth addresses identify a device, so they never reach a log people may share.
    text = re.sub(r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b", "<address>", str(text))
    now = time.time()
    line = f"{time.strftime('%H:%M:%S', time.localtime(now))}.{int(now * 1000) % 1000:03d}  {text}"
    with _lock:
        print(line, flush=True)
        try:
            os.makedirs(FOLDER, exist_ok=True)
            if os.path.exists(LOG) and os.path.getsize(LOG) > MAX_LOG:
                os.replace(LOG, LOG + ".old")
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


def _read():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(**changes):
    os.makedirs(FOLDER, exist_ok=True)
    with open(CONFIG + ".new", "w", encoding="utf-8") as f:
        json.dump(_read() | changes, f, indent=2)
    os.replace(CONFIG + ".new", CONFIG)


def known(kind):
    """Addresses saved under "trusted" (may pair by itself) or "forgetful" (caught losing its key)."""
    return {str(a) for a in _read().get(kind) or []}


def remember(kind, address):
    if address not in known(kind):
        _write(**{kind: sorted(known(kind) | {address})})


def adding():
    """Is the player adding a new controller right now?"""
    return time.time() < (_read().get("add_until") or 0)


def allow_adding(seconds):
    _write(add_until=time.time() + seconds)
