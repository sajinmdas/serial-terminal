#!/bin/sh
# Installs the Linux build for the current user: the program in ~/.local/bin and a
# "Serial Terminal" entry with icon in the applications menu. No root needed.
# Usage: sh install-linux.sh      (after python3 build_app.py, or from the unpacked release tarball)
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
BIN="$HOME/.local/bin/serial-terminal"
ICON="$HOME/.local/share/icons/serial-terminal.png"

install -Dm755 "$HERE/dist/serial-terminal" "$BIN"
install -Dm644 "$HERE/icons/icon.png" "$ICON"
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/serial-terminal.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Serial Terminal
Comment=Serial port monitor for board bring-up
Exec=$BIN
Icon=$ICON
Terminal=false
Categories=Development;Electronics;
EOF
echo "Installed $BIN and the menu entry."

# Serial ports belong to group dialout (Debian, Ubuntu, Fedora) or uucp (Arch).
if ! id -nG | grep -qwE 'dialout|uucp'; then
  echo "To open serial ports, add yourself to the serial group, then log out and back in:"
  echo "  sudo usermod -aG dialout \$USER     (Arch: uucp instead of dialout)"
fi
