# procon-reconnect

**Does your third-party Switch Pro controller pair with Windows once, and then never reconnect?**
Windows shows "Connected" for about ten seconds, no button works, and the controller switches itself off.

This tool sits in the background and fixes that. Hold Home until the lights blink, and a moment later you can play:

- **Pairs again by itself.** No more removing the device in Windows Settings.
- **Looks like an Xbox 360 controller**, so games that ignore Switch controllers work too.
- **Rumble** is passed on from the game.
- **Hides the original controller**, so games don't see two of them (needs HidHide).
- **Several controllers at once**, for local multiplayer. Each gets its own virtual Xbox controller and player lights.

It is a workaround, not a cure. The controller loses its pairing key when it is switched off, and software on
the PC can't change that. One short press of Home therefore still isn't enough, you have to **hold** it.

> **Status:** works on the one setup we have: two identical Battletron pads for Switch and PC, a Windows 11 laptop with
> MediaTek Bluetooth, and Python 3.14. Both pads were tested at the same time, and one session lasted almost three hours.
> `diagnose`, more than two controllers and the detection of pairings left over from Windows Settings have only been
> tested in simulation. Reports from other hardware are welcome.

## Is this your problem?

| What you see | Lost key? |
|---|---|
| Works right after pairing, but not after the controller was switched off | Yes, typical |
| "Connected" in Windows for a few seconds, but no input | Yes, typical |
| Works over USB, where it may even appear as an Xbox controller | Fits |
| Drops out in the middle of a game | No, look at battery, distance or interference |
| Never pairs at all | No |

To check, install as below, run `uninstall.bat` to stop the background guard, pair the controller in Windows Settings,
switch it off, and run this in the project folder:

```
.venv\Scripts\python -m procon_reconnect diagnose
```

It watches one reconnection, says where it got stuck, and changes nothing.

## Install

1. Install [Python](https://www.python.org/downloads/) 3.11 or newer.
2. Optional: install [HidHide](https://github.com/nefarius/HidHide/releases) and restart. Without it, games may see
   two controllers.
3. Download this repository and double-click **`install.bat`**. If Windows asks to install **ViGEmBus**, allow it.
   It is the driver behind the virtual Xbox controller.
4. If the controller is already paired, remove it once in Windows Settings under *Bluetooth & devices*.
5. Hold Home until the lights blink fast. A short buzz means you can play. It can take about ten seconds.

**More controllers:** double-click **`add-controller.bat`** and hold Home on the new one. Once is enough, from then on
it connects like the first. It shows two lights for player 2, three for player 3, up to four players.

The guard now starts with Windows. In Steam, turn off *Enable Steam Input for Switch Pro controllers*, otherwise
Steam handles the original controller as well.

`uninstall.bat` stops it, removes it from startup and removes its HidHide entries.

## Options

```
.venv\Scripts\python -m procon_reconnect [run | add | diagnose | unhide] [--no-xbox] [--by-label]
```

- `--by-label`: A is A and B is B. By default buttons map by position, so the bottom button is Xbox A.
- `--no-xbox`: only reconnect, and leave the controller as a Switch Pro Controller.
- `add`: what `add-controller.bat` runs. The guard has to be running for this one.

Everything else needs the guard stopped, so run `uninstall.bat` first. To use an option permanently, add it to the
`$link.Arguments` line in `setup.ps1` and run `install.bat` again.

## Good to know

- **Which pairings it deletes.** Those it made itself, after each session, because a leftover one blocks the next. One
  made in Windows Settings goes only after that controller was seen connected without input. Other devices are never
  touched.
- **If your controller reconnects properly**, pair it in Windows Settings and the tool leaves that pairing alone.
- **Which devices it pairs.** The first "Pro Controller" it finds in pairing mode, and after that only those you add.
  Do the first pairing at home, not at a LAN party.
- **Joining a running game.** Hold Home as usual. If the others have been playing for more than two minutes, it can take
  about half a minute.
- **What it stores.** A log and the controllers' Bluetooth addresses, both in `%LOCALAPPDATA%\procon-reconnect`.
  Addresses are masked in the log. Nothing is sent anywhere.
- **Triggers.** ZL and ZR only report on or off over Bluetooth. The tool ramps them up over about half a second,
  so quick taps give partial throttle.
- **ViGEmBus is [no longer developed](https://github.com/nefarius/ViGEmBus).** It still works on Windows 11 today.
- Motion controls are not supported.

## Something else might suit you better

- A **USB cable**, if the controller works over it. No software needed.
- **Another Bluetooth mode**, if your controller has one. In
  [one report](https://community.frame.work/t/responded-fedora-39-switch-pro-controller-only-works-on-first-pair/39500)
  a controller failed in Switch mode but reconnected fine in XInput mode. Look for mode buttons in the manual.
- [**better_bluetooth**](https://github.com/guru420e/better_bluetooth) handles the same lost-key problem for any
  classic Bluetooth device, with a proper tray interface. Its description doesn't mention Xbox emulation, rumble or
  hiding the original controller. Those are the reasons this project exists.
- [**BetterJoy**](https://github.com/Davidobot/BetterJoy), if your controller reconnects fine and you only want it
  to look like an Xbox one.

## More

- [docs/FINDINGS.md](docs/FINDINGS.md): what is going on, how we know, and everything that did not work.
- [AGENTS.md](AGENTS.md): hand this to your AI assistant if you want to debug your own controller together.
  This project came out of exactly such a session.

Tests need no hardware or Windows: `python -m unittest discover tests`

MIT licence. Not affiliated with Nintendo, Microsoft, Valve or Battletron. All names belong to their owners.
