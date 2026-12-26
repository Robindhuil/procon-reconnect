import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import fakes
from procon_reconnect import controller, hidhide, state, xbox

FAKE_CLI = r'''#!{python}
import json, os, sys
state = json.load(open({file!r})) if os.path.exists({file!r}) else {{"hidden": [], "apps": [], "on": False}}
args = iter(sys.argv[1:])
for arg in args:
    if arg == "--dev-list": print(*(f'--dev-hide "{{d}}"' for d in state["hidden"]), sep="\n")
    elif arg == "--dev-hide": state["hidden"].append(next(args))
    elif arg == "--dev-unhide": state["hidden"].remove(next(args))
    elif arg == "--app-reg": state["apps"].append(next(args))
    elif arg == "--cloak-on": state["on"] = True
    elif arg != "--cancel": sys.exit(2)
json.dump(state, open({file!r}, "w"))
'''


class ProtocolTest(unittest.TestCase):
    def test_buttons_and_sticks(self):
        buttons, axes = controller.parse(
            fakes.input_report((0x08, 0x10, 0x02), (3548, 2048), (2048, 548)), controller.Sticks())
        self.assertEqual(buttons, {"A", "HOME", "UP"})
        self.assertEqual(axes, [1, 0, 0, -1])

    def test_stick_centre_is_learned(self):
        sticks = controller.Sticks()
        for _ in range(20):
            resting = sticks([2100, 2000, 2048, 2048])
        self.assertEqual(resting, [0, 0, 0, 0])
        self.assertAlmostEqual(sticks([2900, 2000, 2048, 2048])[0], 0.57, delta=0.05)

    def test_unknown_reports_are_ignored(self):
        self.assertIsNone(controller.parse([0x3F, 1, 2], controller.Sticks()))

    def test_rumble(self):
        self.assertEqual(controller.encode_rumble(0, 0), controller.NEUTRAL_RUMBLE)
        strong = controller.encode_rumble(255, 0)
        self.assertGreater(strong[1], 0x80)
        self.assertEqual(strong[4:], controller.NEUTRAL_RUMBLE[4:])

    def test_usb_controller_is_not_ours(self):
        library = mock.Mock(enumerate=lambda *_: [{"path": b"\\\\?\\HID#VID_057E&PID_2009#7&1&0&0000#{guid}"}])
        self.assertEqual(controller.find_paths(library), {})

    def test_trigger_ramp(self):
        trigger = xbox.Trigger()
        self.assertEqual(trigger(False, 0.0), 0)
        levels = [trigger(True, 0.05 * i) for i in range(1, 13)]
        self.assertEqual((levels[0], levels[-1]), (89, 255))
        self.assertEqual(levels, sorted(levels))


@unittest.skipIf(sys.platform == "win32", "the fake command line tool is a script")
class HidHideTest(unittest.TestCase):
    def test_hides_ahead_and_touches_only_our_entries(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(state, "FOLDER", folder), \
                mock.patch.object(state, "LOG", os.path.join(folder, "log.txt")), \
                mock.patch("time.sleep"):
            file, cli = os.path.join(folder, "state.json"), os.path.join(folder, "cli")
            with open(cli, "w") as f:
                f.write(FAKE_CLI.format(python=sys.executable, file=file))
            os.chmod(cli, 0o755)

            def read():
                with open(file) as f:
                    return json.load(f)

            path, other = fakes.Pad(1).path, fakes.Pad(2).path
            stale = hidhide.instance_path(path).replace("&9&", "&0&")
            with open(file, "w") as f:
                json.dump({"hidden": [r"HID\SOMEONE\ELSE", stale], "apps": [], "on": False}, f)
            hh = hidhide.HidHide(cli)
            hh.hide(path)
            hidden = read()["hidden"]
            self.assertTrue(read()["on"])
            self.assertEqual(len(hidden), 1 + 1 + hidhide.AHEAD)
            self.assertNotIn(stale, hidden)
            self.assertTrue(any(p.endswith(r"\A&1B2C3D1&A&0000") for p in hidden))     # hexadecimal
            hh.hide(other)
            self.assertLess(set(hidden), set(read()["hidden"]))         # the first one stays hidden
            hh.unhide()
            self.assertEqual(read()["hidden"], [r"HID\SOMEONE\ELSE"])


if __name__ == "__main__":
    unittest.main()
