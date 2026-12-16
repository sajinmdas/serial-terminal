# Serial Terminal

GUI serial monitor for board bring-up: port list with USB VID:PID, any baud / frame format,
RTS/DTR/BREAK control, live CTS/DSR/RI/CD, hex view and send, find, log to file, auto-reconnect.

![Serial Terminal on macOS, connected to a dev board](docs/screenshot.jpg)

## Download

Get the latest version from **[Releases](https://github.com/sajinmdas/serial-terminal/releases/latest)**.
Each download carries its own Python, so nothing else needs to be installed.

| OS | Download | Install |
|----|----------|---------|
| macOS (Intel and Apple Silicon) | `Serial-Terminal-macOS.zip` | Unzip, drag **Serial Terminal** to Applications. |
| Windows 10 / 11 (64-bit) | `Serial-Terminal-Windows.exe` | Nothing to install: double-click it. Right-click → Pin to Start if you like. |
| Linux x86-64 (Ubuntu 20.04+, Debian 11+, similar) | `serial-terminal-linux-x86_64.tar.gz` | `tar xzf serial-terminal-linux-x86_64.tar.gz && sh install-linux.sh` |

Or with Homebrew on macOS:

```
brew trust --tap sajinmdas/tap
brew install --cask sajinmdas/tap/serial-terminal
```

**First launch.** The app is not code-signed, so the OS warns once:

- macOS: "Apple could not verify…" → Done, then System Settings → Privacy & Security → scroll
  down → **Open Anyway**. Or in Terminal:
  `xattr -dr com.apple.quarantine "/Applications/Serial Terminal.app"`
- Windows: SmartScreen "Windows protected your PC" → **More info** → **Run anyway**.
- Linux: serial ports belong to group `dialout` (`uucp` on Arch). `install-linux.sh` tells you
  if you are not in it; fix with `sudo usermod -aG dialout $USER`, then log out and back in.

Port names differ per OS: `/dev/cu.usbserial-*` (macOS), `COM3` (Windows), `/dev/ttyUSB0` or
`/dev/ttyACM0` (Linux). Settings are saved to `.serial_terminal.json` in your home folder.

## Build it yourself

Needs Python 3.8+ with Tk 8.6+ (python.org installer on macOS and Windows;
`sudo apt install python3-tk python3-venv` on Debian/Ubuntu). Builds for the OS it runs on:

```
python3 build_app.py        # Windows: py build_app.py
```

Output in `dist/`: `Serial Terminal.app` (macOS), `Serial Terminal.exe` (Windows),
`serial-terminal` (Linux, install with `sh install-linux.sh`).

Linux build from a Mac or any machine with Docker (builds on Debian 11, so the binary runs on
Ubuntu 20.04+, Debian 11+ and other distros of that age or newer):

```
docker run --rm --platform linux/amd64 -v "$PWD":/src python:3.13-bullseye bash -c 'cp -r /src /work && cd /work && rm -rf .venv-build build dist && python build_app.py && tar czf /src/dist/serial-terminal-linux-x86_64.tar.gz dist/serial-terminal install-linux.sh icons/icon.png'
```

All three at once on GitHub: Actions → **build** → Run workflow. The run page lists the three
builds under Artifacts.

Run from source without building: `./run.sh` on macOS, or
`python3 -m pip install pyserial==3.5 && python3 serial_terminal.py`.

Icons: `icons/make_icon.swift` draws the master image; `AppIcon.icns` (macOS), `icon.ico`
(Windows) and `icon.png` (Linux) are made from it.

## License

MIT, see [LICENSE](LICENSE). The downloads also bundle Python (PSF license), Tcl/Tk (BSD-style)
and pyserial (BSD-3-Clause), each under its own license.
