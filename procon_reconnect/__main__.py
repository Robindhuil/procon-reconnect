"""Command line: python -m procon_reconnect [run | add | diagnose | unhide]"""
import argparse
import ctypes
import sys
import time

from . import __version__
from .bluetooth import Pairer, Radio, RadioOff
from .hidhide import HidHide
from .state import LOG, allow_adding, known, log

ADD_TIME = 120          # s to add a new controller


def only_instance():
    """Two guards would fight over the controller. The mutex lives as long as this process."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CreateMutexW(None, False, "procon-reconnect")
    return ctypes.get_last_error() != 183       # ERROR_ALREADY_EXISTS


def run(hid, options):
    from .guard import Guard
    from .xbox import Xbox
    log("=" * 50)
    log(f"procon-reconnect {__version__} started")
    hidhide = None
    if options.xbox:
        hidhide = HidHide()
        if hidhide.cli:
            hidhide.allow_self()
        else:
            log("HidHide is not installed, games may see two controllers.")
            hidhide = None
    guard = Guard(hid, Radio, Pairer(), (lambda: Xbox(options.by_label)) if options.xbox else None,
                  hidhide)
    while True:
        try:
            time.sleep(guard.step())
        except Exception as error:              # e.g. the computer went to sleep mid-step
            log(f"{type(error).__name__}: {error}, trying again in 10 s")
            time.sleep(10)


def add():
    """Let the running guard accept one new controller, and wait for it."""
    before = known("trusted")
    allow_adding(ADD_TIME if before else 0)     # the very first controller needs no permission
    print("Hold Home on the NEW controller until its lights blink fast, and wait for the buzz.")
    print("If it is already paired in Windows Settings, remove it there first.")
    end = time.time() + ADD_TIME
    while time.time() < end:
        if known("trusted") - before:
            return "Added. From now on it connects like the others."
        time.sleep(0.5)
    allow_adding(0)
    return f"No new controller showed up in {ADD_TIME} seconds. Run this again to retry."


def main():
    parser = argparse.ArgumentParser(prog="python -m procon_reconnect")
    parser.add_argument("command", nargs="?", default="run", choices=["run", "add", "diagnose", "unhide"],
                        help="run: the guard (default); add: let the running guard accept one more controller; "
                             "diagnose: find out why reconnecting fails; unhide: undo the HidHide entries")
    parser.add_argument("--no-xbox", dest="xbox", action="store_false",
                        help="only reconnect, leave the controller as a Switch Pro Controller")
    parser.add_argument("--by-label", action="store_true",
                        help="map A to A and B to B instead of by position")
    options = parser.parse_args()
    if sys.platform != "win32":
        sys.exit("procon-reconnect works on Windows only.")
    if options.command == "unhide":
        hidhide = HidHide()
        if hidhide.cli:
            hidhide.unhide()
        return
    alone = only_instance()
    if options.command == "add":
        print("The guard is not running. Run install.bat first." if alone else add())
        return
    if not alone:
        sys.exit("procon-reconnect is already running. Run uninstall.bat first to stop it.")
    import hid
    if options.command == "diagnose":
        from .diagnose import NO_ADAPTER, diagnose
        try:
            print("\n" + diagnose(hid))
        except RadioOff:
            print("\n" + NO_ADAPTER)
        return
    try:
        run(hid, options)
    except KeyboardInterrupt:
        pass
    except Exception as error:
        log(f"Stopped: {type(error).__name__}: {error}")
        sys.exit(f"See {LOG}")


if __name__ == "__main__":
    main()
