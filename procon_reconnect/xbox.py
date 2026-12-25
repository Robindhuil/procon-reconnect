"""A virtual Xbox 360 controller (ViGEmBus, through vgamepad)."""
import time


class Trigger:
    """ZL and ZR only report on or off. A press starts at part strength and ramps up,
    so tapping can hold a value in between."""
    START, RISE, FALL = 0.35, 0.45, 0.12        # first strength, seconds up, seconds down

    def __init__(self):
        self.level, self.time = 0.0, None

    def __call__(self, held, now):
        dt = 0.0 if self.time is None else min(now - self.time, 0.1)
        self.time = now
        if held:
            self.level = min(1.0, max(self.START, self.level + dt * (1 - self.START) / self.RISE))
        else:
            self.level = max(0.0, self.level - dt / self.FALL)
        return round(self.level * 255)


class Xbox:
    def __init__(self, by_label=False):
        import vgamepad
        self.pad = vgamepad.VX360Gamepad()
        self.motors = (0, 0)
        self.triggers = Trigger(), Trigger()
        # Xbox A is the bottom button, where a Switch controller has B.
        a, b, x, y = "ABXY" if by_label else "BAYX"
        self.buttons = {name: vgamepad.XUSB_BUTTON["XUSB_GAMEPAD_" + target] for name, target in {
            a: "A", b: "B", x: "X", y: "Y", "L": "LEFT_SHOULDER", "R": "RIGHT_SHOULDER",
            "-": "BACK", "+": "START", "LS": "LEFT_THUMB", "RS": "RIGHT_THUMB", "HOME": "GUIDE",
            "UP": "DPAD_UP", "DOWN": "DPAD_DOWN", "LEFT": "DPAD_LEFT", "RIGHT": "DPAD_RIGHT"}.items()}

        def from_game(client, target, large_motor, small_motor, led_number, user_data):
            self.motors = int(large_motor), int(small_motor)

        self.pad.register_notification(callback_function=from_game)

    def update(self, state):
        buttons, (lx, ly, rx, ry) = state
        now = time.monotonic()
        self.pad.reset()
        for name in buttons & self.buttons.keys():
            self.pad.press_button(button=self.buttons[name])
        self.pad.left_trigger(value=self.triggers[0]("ZL" in buttons, now))
        self.pad.right_trigger(value=self.triggers[1]("ZR" in buttons, now))
        self.pad.left_joystick_float(x_value_float=lx, y_value_float=ly)
        self.pad.right_joystick_float(x_value_float=rx, y_value_float=ry)
        self.pad.update()

    def close(self):
        """Dropping the last reference unplugs the virtual controller."""
        self.pad = None
