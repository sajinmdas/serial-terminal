#!/usr/bin/env python3
"""Builds Serial Terminal as a native app for the OS this runs on, into dist/:

  macOS    dist/Serial Terminal.app   (drag to Applications)
  Windows  dist/Serial Terminal.exe   (single file, no Python needed)
  Linux    dist/serial-terminal       (then: sh install-linux.sh)

Usage:  python3 build_app.py        (py build_app.py on Windows)

Not named build.py: that name hides PyPA's `build` module, so `python -m build` (the PyPI
package build) would run this script instead.

The app bundles its own Python, Tk and pyserial, so the target machine needs nothing installed.
PyInstaller cannot cross-compile: run this once on each OS, or let .github/workflows/build.yml
build all three on GitHub. The Python running this needs Tk 8.6+: the python.org installers have
it, Apple's /usr/bin/python3 does not, on Linux install python3-tk.
"""
import os
import subprocess
import sys
import sysconfig
import tkinter
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENV = HERE / ".venv-build"
DEPS = ["pyserial==3.5", "pyinstaller==6.22.3"]

if tkinter.TkVersion < 8.6:
    sys.exit(f"{sys.executable} has Tk {tkinter.TkVersion}, need 8.6+. On macOS use the python.org installer.")

# Own venv: Homebrew and Debian Pythons refuse a global pip install.
py = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
if not py.exists():
    subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
subprocess.run([str(py), "-m", "pip", "install", "--quiet", *DEPS], check=True)

args = ["--noconfirm", "--clean", "--windowed"]
if sys.platform == "darwin":
    args += ["--name", "Serial Terminal", "--icon", "icons/AppIcon.icns",
             "--osx-bundle-identifier", "local.serial-terminal"]
    if sysconfig.get_platform().endswith("universal2"):
        args += ["--target-arch", "universal2"]  # one .app for Intel and Apple Silicon
elif os.name == "nt":
    args += ["--onefile", "--name", "Serial Terminal", "--icon", "icons/icon.ico"]
else:
    args += ["--onefile", "--name", "serial-terminal"]  # Linux ignores --icon; install-linux.sh sets it
subprocess.run([str(py), "-m", "PyInstaller", *args, "serial_terminal.py"], check=True, cwd=HERE)
print(f"\nBuilt into {HERE / 'dist'}")
