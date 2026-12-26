"""Hide the original controller from games with HidHide, if it is installed."""
import ctypes
import os
import re
import subprocess
import sys
import threading
import time

from .state import log

AHEAD = 24          # how many future instance numbers to hide in advance
BEHIND = 8          # how many old ones to keep, another controller may still use them
OURS = re.compile(r"^HID\\\{00001124-[^\\]*_VID&0002057E_PID&2009", re.I)


def find_cli():
    base = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                        "Nefarius Software Solutions", "HidHide")
    paths = (os.path.join(base, *p) for p in (("HidHideCLI.exe",), ("x64", "HidHideCLI.exe")))
    return next((p for p in paths if os.path.isfile(p)), None)


def own_executable():
    """The real image path. A venv's python.exe only starts the base interpreter."""
    if sys.platform != "win32":
        return sys.executable
    buffer = ctypes.create_unicode_buffer(1024)
    kernel = ctypes.WinDLL("kernel32")
    kernel.GetModuleFileNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32]
    kernel.GetModuleFileNameW(None, buffer, 1024)
    return buffer.value


def instance_path(hid_path):
    r"""\\?\HID#...#a&1b2c3d&9&0000#{guid} -> HID\...\A&1B2C3D&9&0000"""
    if isinstance(hid_path, bytes):
        hid_path = hid_path.decode("utf-8", "ignore")
    return hid_path.removeprefix("\\\\?\\").rsplit("#", 1)[0].replace("#", "\\").upper()


def split(instance):
    """(everything before the counter, the counter, everything after it), or None"""
    match = re.match(r"^(.*\\(?:[0-9A-F]+&)+)([0-9A-F]+)(&[0-9A-F]+)$", instance)
    return match and (match[1], int(match[2], 16), match[3])


def upcoming(instance):
    """Windows raises one hex number in the path with every pairing, so list the next ones too."""
    if not split(instance):
        return [instance]
    before, first, after = split(instance)
    return [f"{before}{n:X}{after}" for n in range(first, first + AHEAD + 1)]


def outdated(path, instance):
    """Is path a long gone instance of the same controller?"""
    old, new = split(path), split(instance)
    return bool(old and new and old[0] == new[0] and old[1] < new[1] - BEHIND)


class HidHide:
    def __init__(self, cli=None):
        self.cli, self.output, self.lock = cli or find_cli(), "", threading.Lock()

    def _run(self, *args):
        for _ in range(4):      # the driver lets in one program at a time
            try:
                done = subprocess.run([self.cli, *args], stdin=subprocess.DEVNULL,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=10,
                                      creationflags=0x08000000 if sys.platform == "win32" else 0)
                self.output = done.stdout.decode("utf-8", "replace").strip()
                if done.returncode == 0:
                    return True
            except (OSError, subprocess.TimeoutExpired) as error:
                self.output = str(error)
            time.sleep(0.6)
        log(f"HidHide failed: {self.output[:200]}")
        return False

    def _hidden(self):
        if not self._run("--dev-list", "--cancel"):
            return None
        time.sleep(0.4)
        return {p.upper() for p in re.findall(r'--dev-hide\s+"([^"]+)"', self.output)}

    def allow_self(self):
        with self.lock:
            self._run("--app-reg", own_executable())
            time.sleep(0.4)

    def hide(self, hid_path):
        with self.lock:
            instance, hidden = instance_path(hid_path), self._hidden()
            if hidden is None or not OURS.match(instance):
                return
            wanted = upcoming(instance)
            args = ["--app-reg", own_executable()]
            for path in sorted(hidden):
                if OURS.match(path) and outdated(path, instance):
                    args += ["--dev-unhide", path]
            for path in wanted:
                if path not in hidden:
                    args += ["--dev-hide", path]
            if self._run(*args, "--cloak-on"):
                log("HidHide: original controller is " + (
                    "hidden from games" if instance in hidden else
                    "visible this time, hidden from the next connection on"))

    def unhide(self):
        with self.lock:
            ours = sorted(p for p in self._hidden() or () if OURS.match(p))
            if ours:
                self._run(*(arg for p in ours for arg in ("--dev-unhide", p)))
            log(f"HidHide: {len(ours)} entries removed")
