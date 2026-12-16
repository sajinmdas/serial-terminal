# Serial Terminal

GUI serial monitor for board bring-up: port list with USB VID:PID, any baud / frame format,
RTS/DTR/BREAK control, live CTS/DSR/RI/CD, hex view and send, find, log to file, auto-reconnect.
One file, `serial_terminal.py`; the installers below wrap it with its own Python, Tk and
pyserial, so the target machine needs nothing else installed.

## Get the app

**Option A: build on the machine you are on** (needs Python 3.8+ with Tk 8.6+, from python.org on
macOS and Windows, `sudo apt install python3-tk python3-venv` on Debian/Ubuntu):

```
python3 build.py        # Windows: py build.py
```

Linux build from a Mac or any machine with Docker (builds on Debian 11, so the binary runs on
Ubuntu 20.04+, Debian 11+ and other distros of that age or newer):

```
docker run --rm --platform linux/amd64 -v "$PWD":/src python:3.13-bullseye bash -c 'cp -r /src /work && cd /work && rm -rf .venv-build build dist && python build.py && tar czf /src/dist/serial-terminal-linux-x86_64.tar.gz dist/serial-terminal install-linux.sh icons/icon.png'
```

**Option B: build all three at once on GitHub.** Push this folder to a GitHub repo, open
Actions → build → Run workflow. When it finishes, the run page lists three downloads:
`serial-terminal-macOS`, `serial-terminal-Windows`, `serial-terminal-Linux`.

## Install

| OS | Build output | Install |
|----|--------------|---------|
| macOS | `dist/Serial Terminal.app` (Option B: unzip `Serial-Terminal-macOS.zip`) | Drag it to Applications. |
| Windows | `dist/Serial Terminal.exe` | Copy it anywhere, e.g. `C:\Program Files\Serial Terminal\`, right-click → Pin to Start. |
| Linux | `dist/serial-terminal` (Option B: `tar xzf serial-terminal-linux.tar.gz`) | `sh install-linux.sh`: puts it in `~/.local/bin` and adds a menu entry. |

**First launch of a downloaded copy.** The app is not code-signed, so the OS warns once:

- macOS: "cannot be opened" → right-click the app → Open → Open. Or run
  `xattr -dr com.apple.quarantine "/Applications/Serial Terminal.app"`.
- Windows: SmartScreen "Windows protected your PC" → More info → Run anyway.

**Linux serial permission.** Ports such as `/dev/ttyUSB0` belong to group `dialout` (`uucp` on
Arch). `install-linux.sh` tells you if you are not in it; fix with
`sudo usermod -aG dialout $USER`, then log out and back in.

## Notes

- Port names differ per OS: `/dev/cu.usbserial-*` (macOS), `COM3` (Windows), `/dev/ttyUSB0` or
  `/dev/ttyACM0` (Linux).
- Settings are saved to `~/.serial_terminal.json` (Windows: `C:\Users\<you>\.serial_terminal.json`).
- Run from source without building: `./run.sh` on macOS, or
  `python3 -m pip install pyserial==3.5 && python3 serial_terminal.py`.
- Icons: `icons/make_icon.swift` draws the master image; `AppIcon.icns` (macOS),
  `icon.ico` (Windows) and `icon.png` (Linux) are made from it.
