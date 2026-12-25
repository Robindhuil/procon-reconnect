import os
import tempfile
import time
import unittest
from unittest import mock

import fakes
from procon_reconnect import diagnose, guard, state


REAL_NO_CHANNEL = guard.NO_CHANNEL


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for target, name, value in (
                (state, "FOLDER", folder.name), (state, "LOG", os.path.join(folder.name, "log.txt")),
                (state, "CONFIG", os.path.join(folder.name, "config.json")),
                (guard, "NO_CHANNEL", 0.2), (guard, "IDLE_PAUSE", 0),
                (guard, "beep", lambda ok: None)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def guard(self, world, **options):
        return guard.Guard(world, lambda: fakes.Radio(world), fakes.Pairer(world), **options)


def steps(g, count):
    for _ in range(count):
        time.sleep(min(g.step(), 0.05))


class GuardTest(Case):
    def test_plays_again_and_again(self):
        world = fakes.World(paired=False)
        g = self.guard(world)
        for round_ in range(1, 4):
            steps(g, 2)
            world.hold_home()
            steps(g, 4)
            self.assertEqual(world.pairings, round_)
            self.assertFalse(world.input)           # the session is over, the pad is off

    def test_working_windows_pairing_is_left_alone(self):
        world = fakes.World(forgets=False)
        g = self.guard(world)
        for _ in range(3):
            steps(g, 2)
            world.press_home()
            steps(g, 3)
        self.assertEqual((world.removals, world.pairings), (0, 0))
        self.assertTrue(world.paired)
        self.assertIn(0x03, world.commands)

    def test_stale_windows_pairing_goes_after_one_short_press(self):
        world = fakes.World(forgets=True)
        g = self.guard(world)
        steps(g, 3)
        self.assertEqual(world.removals, 0)
        world.press_home()
        steps(g, 3)
        self.assertEqual(state.known("forgetful"), {"02:00:00:00:00:01"})
        self.assertEqual(world.removals, 0)         # never while it is connected
        world.switch_off()
        steps(g, 1)
        self.assertEqual(world.removals, 1)
        world.hold_home()
        steps(g, 3)
        self.assertEqual(world.pairings, 1)

    def test_a_ten_second_connection_cannot_slip_by(self):
        g = self.guard(fakes.World(forgets=True))
        self.assertLessEqual(g.step(), 1)
        scan = 2 * 1.28
        self.assertLess(1 + scan + REAL_NO_CHANNEL + 1.2, 10)

    def test_strangers_are_not_paired(self):
        state.remember("trusted", "02:00:00:00:00:99")
        world = fakes.World(paired=False)
        world.hold_home()
        steps(self.guard(world), 3)
        self.assertEqual(world.pairings, 0)
        steps(self.guard(world, accept_new=True), 2)
        self.assertEqual(world.pairings, 1)

    def test_fresh_time_right_after_play_is_not_presence(self):
        world = fakes.World(paired=False)
        g = self.guard(world)
        world.seen, g.last_seen = world.now(), world.now()
        g.just_played_until = time.time() + 30
        steps(g, 3)
        self.assertEqual(world.pairings, 0)
        world.hold_home()
        steps(g, 2)
        self.assertEqual(world.pairings, 1)

    def test_xbox_gets_input_and_sends_rumble(self):
        world, made, hidden = fakes.World(forgets=False, session=0.7), [], []
        world.press_home()
        hidhide = mock.Mock(hide=hidden.append)
        steps(self.guard(world, open_xbox=lambda: made.append(fakes.Xbox()) or made[0], hidhide=hidhide), 1)
        self.assertEqual(made[0].states[0][0], {"A"})
        self.assertTrue(made[0].closed)
        self.assertEqual(hidden, [fakes.PATH])
        self.assertGreater(len(world.rumbles), 5)       # repeated while the motors are on

    def test_without_vigembus_the_original_stays_visible(self):
        world, hidhide = fakes.World(forgets=False), mock.Mock()
        world.press_home()
        steps(self.guard(world, open_xbox=mock.Mock(side_effect=RuntimeError("no bus")), hidhide=hidhide), 1)
        hidhide.hide.assert_not_called()

    def test_radio_off(self):
        world = fakes.World()
        world.radio_off = True
        self.assertEqual(self.guard(world).step(), 10)

    def test_log_hides_addresses(self):
        state.log("device aa:bb:cc:dd:ee:ff here")
        with open(state.LOG, encoding="utf-8") as f:
            self.assertIn("device <address> here", f.read())


class DiagnoseTest(Case):
    def verdict(self, world, logged=False):
        def say(_, pressed=[]):
            if not pressed:
                pressed.append(1)
                world.press_home()
        with mock.patch.object(diagnose, "authentication_failed", return_value=logged):
            return diagnose.diagnose(world, lambda: fakes.Radio(world), say, wait=1, settle=0.3)

    def test_verdicts(self):
        self.assertEqual(self.verdict(fakes.World(forgets=True), logged=True), diagnose.LOST_KEY)
        self.assertEqual(self.verdict(fakes.World(forgets=True)), diagnose.PROBABLY)
        self.assertEqual(self.verdict(fakes.World(forgets=False)), diagnose.OK)
        self.assertEqual(self.verdict(fakes.World(paired=False)), diagnose.NOT_PAIRED)


if __name__ == "__main__":
    unittest.main()
