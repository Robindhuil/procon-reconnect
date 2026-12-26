# Findings

What we learned about a third-party Switch Pro controller that would not reconnect to Windows. Everything here comes
from **one controller model and one laptop** on 25 December 2026. The experiments were done with one pad, and a second
one of the same model was used to test two at once. Where something is a guess, it says so.

- Controller: Battletron pad, sold for "Nintendo Switch 1 and 2 and PC"
- Over USB: an Xbox 360 controller (XInput). Over Bluetooth: "Pro Controller", VID `057E`, PID `2009`
- Computer: Windows 11, built-in MediaTek Bluetooth adapter

## The short version

After it is switched off, the controller no longer has a pairing key that Windows accepts. The radio link comes up,
so Windows shows "Connected". The input channel needs an authenticated link, so it never opens. After about ten seconds
the controller gives up.

Pairing again always creates a valid key. The controller only allows that in pairing mode, which means holding Home.

## How we know

1. **The link comes up, the input channel does not.** After a short press of Home, Windows reported the controller
   as connected for ten seconds. During that time no HID device path ever appeared.
2. **Authentication fails.** Forcing Windows to open the channel (HID service off and on) logged this in the System
   event log, repeatedly:
   `BTHUSB`, event **16**: "The mutual authentication between the local Bluetooth adapter and a device … failed."
3. **The controller itself is fine.** Right after a fresh pairing it answers every command and delivers input. The
   longest session lasted almost three hours.
4. **Fresh pairing always restores it.** This is what the tool automates.

We can't tell from the outside whether the controller forgets the key or presents a wrong one.

### Useful events

*Event Viewer → Windows Logs → System*

| Source | ID | Meaning |
|---|---|---|
| BTHUSB | 8 | paired successfully |
| BTHUSB | 10 | pairing removed, key deleted |
| BTHUSB | **16** | **mutual authentication failed: the keys don't match** |
| BTHUSB | 18 | can't store keys on the adapter. Logged when the adapter restarts, concerns keyboards in the BIOS |
| HidBth | 2 | HID device went out of range or stopped responding |

Event 16 is proof, but its absence is not. When we left Windows alone during a failed reconnection, it logged nothing.

## What did not work

Each row still ended in a failed reconnection.

| Tried | Result |
|---|---|
| Charged battery, Steam closed, Steam Input on and off | no change |
| Bluetooth off and on, restart, clean pairing after a restart | no change |
| Removing leftover HID devices, adapter power saving | no change |
| Restarting the HID service while the controller is connected | event 16 |
| Subcommand `0x01`, the protocol's own "save pairing" | acknowledged, but the key field is empty; still fails |
| Full console-like start sequence (12 of 12 commands answered), then a short press | fails, 2 of 2 variants |
| Naming the PC's Bluetooth adapter "Nintendo Switch" | fails, 2 of 2 (see below) |
| Pairing after a short press of Home | times out, 4 of 4. The controller ignores pairing outside pairing mode |
| Win32 pairing API (`BluetoothAuthenticateDeviceEx` with a callback) | the response fails with error 31, then a timeout |

**About the adapter name.** Real Switch controllers
[check whether the host's name starts with "Nintendo"](https://blog.fyralabs.com/your-joy-cons-are-vibrating-themselves-to-death/),
and on Linux, renaming the adapter is a [known fix for disconnects](https://wiki.archlinux.org/title/Gamepad).
It is easy to try: *Device Manager → Bluetooth → your adapter → Advanced → Name*. It did not help this clone. We did not
check the new name over the air, so treat this result as slightly weaker than the others.

## What works

1. Delete the old pairing. Takes about 3.5 s, no administrator rights needed.
2. Wait until the controller is in pairing mode.
3. Pair through WinRT: `DeviceInformation.Pairing.Custom.PairAsync(ConfirmOnly)`, and accept the request.
   Usually 1 to 2 s, up to 8 s. One attempt failed and the next one succeeded.
4. The input channel opens within a second. Send the handshake and read input.

## Notes for implementers

### Windows

- **"Connected" is not "usable".** Look for the HID device path, not the connection state.
- **Presence is tricky.** `BluetoothFindFirstDevice` returns remembered devices even with an inquiry. Compare
  `stLastSeen` with an earlier value. Right after a session, a merely recent time proves nothing.
- **A leftover pairing hides the controller.** While Windows still held the old pairing, our scans did not notice the
  controller in pairing mode for 100 s. With the pairing deleted first, they find it within seconds.
- **The HID path changes.** One hexadecimal field in the instance path grows by one with each pairing. HidHide hides
  by path, so the tool hides the next 24 in advance.
- **Scanning during a game did no visible harm.** With one pad connected and scans running, the longest pause in its
  input was 71 ms. Without scans it was 110 ms. This was one session of 55 s, so treat it as a first impression.
- **HidHide and virtual environments.** `.venv\Scripts\pythonw.exe` only launches the real interpreter. That one has
  to be on HidHide's list, so ask `GetModuleFileNameW`.
- HidHide's control device accepts one program at a time. Its changes apply from the next connection.

### Controller protocol

| Report | Meaning |
|---|---|
| out `0x01` | counter, 8 bytes of rumble, subcommand, arguments |
| out `0x10` | counter, 8 bytes of rumble |
| in `0x21` | input plus a reply: byte 13 is the acknowledgement, byte 14 the subcommand |
| in `0x30` | full input report |

Handshake: `02` device info, `08 00` leave low-power mode, `30 01` player light, `48 01` enable vibration,
`03 30` full input reports. ZL and ZR are single bits, so analogue triggers are impossible this way.

The details come from
[Nintendo_Switch_Reverse_Engineering](https://github.com/dekuNukem/Nintendo_Switch_Reverse_Engineering).

## Still unknown

- Does the controller reconnect to a real Switch with a short press? If it does, a USB adapter that imitates
  a console might allow it on a PC too.
- Does it behave the same with another Bluetooth adapter, or on Linux with `hid-nintendo`?
- How many other clones share the problem?

## Others with the same or a similar problem

- [better_bluetooth](https://github.com/guru420e/better_bluetooth): independently describes the same cause for
  Cosmic Byte clones
- BetterJoy issues [#669](https://github.com/Davidobot/BetterJoy/issues/669) and
  [#1217](https://github.com/Davidobot/BetterJoy/issues/1217): controllers that have to be paired again each time
- [Framework forum](https://community.frame.work/t/responded-fedora-39-switch-pro-controller-only-works-on-first-pair/39500):
  works only right after pairing on Fedora, but reconnects fine in XInput mode
- [batocera.linux #9006](https://github.com/batocera-linux/batocera.linux/issues/9006): the same symptom on Linux;
  `btmgmt ssp off` helped some people there
