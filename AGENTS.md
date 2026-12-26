# For AI assistants

You are probably here because someone has a Switch Pro style controller that won't reconnect to Windows, or wants to
change this tool. Read [docs/FINDINGS.md](docs/FINDINGS.md) first. It lists what is proven and what already failed, and
will save you both hours.

## Debugging a controller with a person

1. **Establish the pattern.** Does it work right after pairing? What happens after switching it off and on? Does USB work?
2. **Run `diagnose`** (see the README). The guard must be stopped, because it deletes stale pairings while it runs.
3. **Follow the verdict:**
   - `LOST KEY` or `PROBABLY LOST KEY`: this tool fits. Don't repeat the experiments in FINDINGS on the same model.
   - `RECONNECTS`: the key is fine. If a game ignores the controller, that is a mapping problem.
   - `NO INPUT`: the channel opens, so look at the handshake and at programs holding the device, Steam above all.
   - `NOT SEEN`: battery, distance, or the controller is paired with another device.
4. **New hardware is new evidence.** The findings come from one controller and one adapter. On anything else, cheap
   experiments such as renaming the adapter are worth one try.

What helped when we did this:

- **You can't press the buttons.** Ask for one physical action at a time, and say exactly how long to hold.
- **"Hold Home until the lights blink fast" and "press Home briefly" are different tests.** Most confusion came from there.
- **Measure, don't ask.** Write timestamps to a log and read it yourself. "It connected" may only mean Windows said so.
- **Change one thing at a time**, and repeat each result at least twice.
- **Say what is a guess.** Our first theory, a missing handshake, sounded convincing and was wrong.
- Don't promise a one-press reconnection. We didn't get it working and found no report of it with a lost key.

Ask before anything that is hard to undo: removing other devices' pairings, installing drivers, editing the registry.
Logs mask Bluetooth addresses. `config.json` and Windows events don't, so remove addresses before anything goes public.

## The code

| File in `procon_reconnect/` | Role |
|---|---|
| `__main__.py` | command line, single-instance lock |
| `guard.py` | `Guard` decides when to forget, scan and pair. `Player` is a thread for one connected controller |
| `bluetooth.py` | Win32 lookup and removal, WinRT pairing |
| `controller.py` | HID protocol: handshake, input, rumble |
| `xbox.py` | virtual Xbox 360 controller, trigger ramp |
| `hidhide.py` | hides the original controller |
| `diagnose.py` | read-only check of one reconnection |
| `state.py` | log and remembered addresses |

`setup.ps1` does the work for `install.bat` and `uninstall.bat`. `add-controller.bat` runs `add`.

### Keep these true

- **Delete our own pairings after every session, others only with evidence**, which is a connection without an input
  channel. Never remove a pairing while the device is connected.
- **Don't wait for a paired controller to show up in a scan.** An earlier version did, passed its simulated tests, and
  failed live in the second round. The simulation now behaves like the real thing.
- **Check for connections about every second.** A failed reconnection lasts only ten seconds.
- **Never auto-pair strangers.** Pairing needs no confirmation, and a paired device could act as a keyboard. After the
  first controller, only trusted addresses may pair, and `add` lets in exactly one more.
- **Bluetooth work stays in the guard's thread.** Players only read and write their own controller.
- **One controller must not disturb another.** Forgetting, HidHide clean-up and a lost link concern only their own pad.
- **Hide the original only when the virtual controller exists.** Otherwise the player has none.
- **Touch only our own HidHide entries**, those matching Bluetooth HID `057E:2009`.
- **Judge presence by a newer `stLastSeen`**, not by the device being listed.
- **Pair through WinRT.** The Win32 callback route failed here.
- No Bluetooth addresses in logs, tests or documentation.

### Tests

```
python -m unittest discover tests
```

They simulate the controller, the radio and HidHide on any system. They don't prove anything about real hardware, so
after touching `guard.py` or `bluetooth.py`, ask the person for a short live check: hold Home and play, switch off, hold
Home and play again. The second round matters most. Then read `%LOCALAPPDATA%\procon-reconnect\log.txt`.
