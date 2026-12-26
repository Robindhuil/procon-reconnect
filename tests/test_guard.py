import os
import tempfile
import time
import unittest
from unittest import mock

from fakes import Pad, Pairer, Radio, Room, Xbox
from procon_reconnect import diagnose, guard, state

REAL = {name: getattr(guard, name) for name in ("NO_CHANNEL", "SETTLE", "IDLE_PAUSE")}
FIRST, SECOND = "02:00:00:00:00:01", "02:00:00:00:00:02"


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for target, name, value in (
                (state, "FOLDER", folder.name), (state, "LOG", os.path.join(folder.name, "log.txt")),
                (state, "CONFIG", os.path.join(folder.name, "config.json")),
                (guard, "NO_CHANNEL", 0.2), (guard, "IDLE_PAUSE", 0), (guard, "SETTLE", 0),
                (guard, "beep", lambda ok: None)):
            self.set(target, name, value)

    def set(self, target, name, value):
        patch = mock.patch.object(target, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def guard(self, *pads, room=None, **options):
        room = room or Room(*pads)
        self.radio = Radio(room)
        g = guard.Guard(room, lambda: self.radio, Pairer(room), **options)
        self.addCleanup(lambda: [(p.switch_off(), None) for p in room.pads] and
                        [player.join(3) for player in g.players])
        return g


def steps(g, count):
    for _ in range(count):
        time.sleep(min(g.step(), 0.05))


def until(g, condition, seconds=4):
    end = time.time() + seconds
    while not condition():
        if time.time() > end:
            raise AssertionError("timed out")
        steps(g, 1)


class OneControllerTest(Case):
    def test_plays_again_and_again(self):
        pad = Pad()
        g = self.guard(pad)
        for round_ in range(1, 4):
            pad.hold_home()
            until(g, lambda: pad.pairings == round_)
            until(g, lambda: not g.players and not pad.paired)

    def test_working_windows_pairing_is_left_alone(self):
        pad = Pad(forgets=False, paired=True)
        g = self.guard(pad)
        for _ in range(3):
            steps(g, 2)
            pad.press_home()
            until(g, lambda: g.players)
            until(g, lambda: not g.players)
        self.assertEqual((pad.removals, pad.pairings), (0, 0))
        self.assertTrue(pad.paired)
        self.assertIn(0x03, pad.commands)

    def test_stale_windows_pairing_goes_after_one_short_press(self):
        pad = Pad(paired=True)
        g = self.guard(pad)
        steps(g, 3)
        self.assertEqual(pad.removals, 0)
        pad.press_home()
        until(g, lambda: state.known("forgetful") == {FIRST})
        self.assertEqual(pad.removals, 0)           # never while it is connected
        pad.switch_off()
        until(g, lambda: pad.removals == 1)
        pad.hold_home()
        until(g, lambda: pad.pairings == 1)

    def test_a_ten_second_connection_cannot_slip_by(self):
        g = self.guard(Pad(paired=True))
        self.assertLessEqual(g.step(), 1)
        scan = 2 * 1.28
        self.assertLess(1 + scan + REAL["NO_CHANNEL"] + 1.2, 10)

    def test_fresh_time_right_after_play_is_not_presence(self):
        pad = Pad()
        g = self.guard(pad)
        pad.seen = pad.now()
        g.just_played_until[FIRST] = time.time() + 30
        steps(g, 3)
        self.assertEqual(pad.pairings, 0)
        pad.hold_home()
        until(g, lambda: pad.pairings == 1)

    def test_xbox_gets_input_and_sends_rumble(self):
        pad, made, hidden = Pad(session=0.7), [], []
        g = self.guard(pad, open_xbox=lambda: made.append(Xbox()) or made[-1], hidhide=mock.Mock(hide=hidden.append))
        pad.hold_home()
        until(g, lambda: g.players)
        until(g, lambda: not g.players)
        self.assertEqual(made[0].states[0][0], {"A"})
        self.assertTrue(made[0].closed)
        self.assertEqual(hidden, [pad.path])
        self.assertGreater(len(pad.rumbles), 5)     # repeated while the motors are on

    def test_without_vigembus_the_original_stays_visible(self):
        pad, hidhide = Pad(), mock.Mock()
        g = self.guard(pad, open_xbox=mock.Mock(side_effect=RuntimeError("no bus")), hidhide=hidhide)
        pad.hold_home()
        until(g, lambda: 0x03 in pad.commands and not g.players)
        hidhide.hide.assert_not_called()

    def test_no_scanning_while_the_only_controller_plays(self):
        pad = Pad(session=5)
        g = self.guard(pad)
        pad.hold_home()
        until(g, lambda: g.players)
        scans = self.radio.scans
        steps(g, 5)
        self.assertEqual(self.radio.scans, scans)

    def test_radio_off(self):
        room = Room(Pad())
        room.radio_off = True
        self.assertEqual(self.guard(room=room).step(), 10)

    def test_log_hides_addresses(self):
        state.log("device aa:bb:cc:dd:ee:ff here")
        with open(state.LOG, encoding="utf-8") as f:
            self.assertIn("device <address> here", f.read())


class SeveralControllersTest(Case):
    def setUp(self):
        super().setUp()
        state.remember("trusted", FIRST)

    def test_a_new_controller_has_to_be_added(self):
        first, second = Pad(1), Pad(2, session=0.3)
        g = self.guard(first, second)
        second.hold_home()
        steps(g, 4)
        self.assertEqual(second.pairings, 0)
        state.allow_adding(60)
        until(g, lambda: second.pairings == 1)
        self.assertEqual(state.known("trusted"), {FIRST, SECOND})
        self.assertFalse(state.adding())            # one permission, one controller

    def two(self, **options):
        state.remember("trusted", SECOND)
        made = []
        pads = Pad(1, session=30), Pad(2, session=30)
        return *pads, made, self.guard(*pads, open_xbox=lambda: made.append(Xbox()) or made[-1], **options)

    def test_two_play_at_once_and_one_can_leave_and_return(self):
        first, second, made, g = self.two()
        first.hold_home()
        until(g, lambda: len(g.players) == 1)
        second.hold_home()
        until(g, lambda: len(g.players) == 2)
        until(g, lambda: len(made) == 2 and all(x.states for x in made))
        self.assertEqual((first.lights, second.lights), (0b01, 0b11))

        first.switch_off()
        until(g, lambda: len(g.players) == 1 and first.removals == 1)
        self.assertTrue(made[0].closed)
        self.assertFalse(made[1].closed)
        self.assertEqual((second.removals, second.pairings), (0, 1))
        count = len(made[1].states)
        steps(g, 3)
        self.assertGreater(len(made[1].states), count)

        first.hold_home()
        until(g, lambda: len(g.players) == 2 and len(made) == 3)
        self.assertEqual({p.number for p in g.players}, {1, 2})

    def test_a_link_lost_without_an_error(self):
        first, second, made, g = self.two()
        first.quiet = True
        first.hold_home()
        second.hold_home()
        until(g, lambda: len(g.players) == 2)
        first.switch_off()
        until(g, lambda: len(g.players) == 1 and first.removals == 1)

    def test_both_hold_home_together(self):
        first, second, made, g = self.two()
        first.hold_home()
        second.hold_home()
        until(g, lambda: len(g.players) == 2)
        self.assertEqual({p.address for p in g.players}, {FIRST, SECOND})

    def test_a_silent_controller_does_not_stop_the_other_one(self):
        first, second = Pad(1, session=30), Pad(2, paired=True)
        g = self.guard(first, second)
        first.hold_home()
        until(g, lambda: g.players)
        state.allow_adding(60)
        second.press_home()
        until(g, lambda: state.known("forgetful") == {SECOND})
        second.switch_off()
        until(g, lambda: second.removals == 1)
        self.assertEqual((first.removals, len(g.players)), (0, 1))

    def test_players_without_a_serial_number(self):
        first, second = Pad(1, False, True, 30), Pad(2, False, True, 30)
        g = self.guard(room=Room(first, second, serials=False))
        first.press_home()
        second.press_home()
        until(g, lambda: len(g.players) == 2)
        steps(g, 5)
        self.assertEqual(state.known("forgetful"), set())
        self.assertEqual((first.removals, second.removals), (0, 0))

    def test_late_in_a_game_scans_are_rare(self):
        first, second, made, g = self.two()
        first.hold_home()
        until(g, lambda: g.players)
        g.join_until, g.scanned_at, scans = 0, time.time(), self.radio.scans
        steps(g, 5)
        self.assertEqual(self.radio.scans, scans)
        g.scanned_at -= guard.JOIN_PAUSE
        steps(g, 2)
        self.assertEqual(self.radio.scans, scans + 1)


class DiagnoseTest(Case):
    def verdict(self, pad, logged=False):
        def say(_, pressed=[]):
            if not pressed:
                pressed.append(1)
                pad.press_home()
        with mock.patch.object(diagnose, "authentication_failed", return_value=logged):
            return diagnose.diagnose(Room(pad), lambda: Radio(Room(pad)), say, wait=1, settle=0.3)

    def test_verdicts(self):
        self.assertEqual(self.verdict(Pad(paired=True), logged=True), diagnose.LOST_KEY)
        self.assertEqual(self.verdict(Pad(paired=True)), diagnose.PROBABLY)
        self.assertEqual(self.verdict(Pad(forgets=False, paired=True)), diagnose.OK)
        self.assertEqual(self.verdict(Pad()), diagnose.NOT_PAIRED)


if __name__ == "__main__":
    unittest.main()
