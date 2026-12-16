#!/usr/bin/env python3
"""Serial Terminal: GUI serial monitor for board bring-up.

1. Lists serial ports, USB ones first, with USB VID:PID and serial number. While
   disconnected the list refreshes every 2 s, so a newly plugged cable shows up.
2. Opens a port with any baud rate, 5 to 8 data bits, parity, 1 / 1.5 / 2 stop bits,
   and RTS/CTS or XON/XOFF flow control. Changes made while connected apply at once.
3. Drives RTS, DTR and BREAK by hand and shows CTS, DSR, RI and CD live.
4. Shows received text in a read-only view. Select with the mouse, Cmd-C (Ctrl-C on
   Windows / Linux) copies, Cmd-F finds. The view does not jump while you are scrolled up.
5. Sends a line as text or hex, with a choice of line ending, history on Up / Down.
6. "Save log..." writes the view to a file of your choice. "Log to file" writes every
   received line to a file as it arrives and is not limited by the view size.
7. Auto-reconnect: when the port disappears (cable or board unplugged) it is reopened
   as soon as it comes back, and the view marks both events.

Install as an app (macOS, Windows, Linux): see README.md, built by build_app.py.
Run from source:  ./run.sh (macOS)  or  python3 serial_terminal.py  (Python 3.8+, Tk 8.6+, pyserial 3.5)
"""
from __future__ import annotations

import codecs
import datetime as dt
import errno
import json
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    sys.exit("pyserial is not installed. Run:  python3 -m pip install pyserial")

APP_TITLE = "Serial Terminal"
IS_MAC = sys.platform == "darwin"
IS_WIN = os.name == "nt"
MOD = "Command" if IS_MAC else "Control"  # modifier key for copy, find, zoom, save

SETTINGS_FILE = Path.home() / ".serial_terminal.json"
DEFAULT_LOG_DIR = Path.home() / "serial-logs"

# Standard UART rates. The box is editable, so any other whole-number rate can be typed.
BAUD_RATES = [300, 1200, 2400, 4800, 9600, 14400, 19200, 38400, 57600, 115200,
              230400, 460800, 921600, 1000000, 1500000, 2000000, 3000000]
DEFAULT_BAUD = 115200  # the usual SoC debug console rate

DATA_BITS = {"5": serial.FIVEBITS, "6": serial.SIXBITS, "7": serial.SEVENBITS, "8": serial.EIGHTBITS}
PARITIES = {"None": serial.PARITY_NONE, "Even": serial.PARITY_EVEN, "Odd": serial.PARITY_ODD,
            "Mark": serial.PARITY_MARK, "Space": serial.PARITY_SPACE}
STOP_BITS = {"1": serial.STOPBITS_ONE, "1.5": serial.STOPBITS_ONE_POINT_FIVE, "2": serial.STOPBITS_TWO}
LINE_ENDINGS = {"CR  \\r": b"\r", "LF  \\n": b"\n", "CR+LF  \\r\\n": b"\r\n", "None": b""}
DEFAULT_EOL = "CR  \\r"  # what Enter sends in screen and tio, so a Linux console behaves the same

GUI_POLL_MS = 30       # received data moves to the view every 30 ms, fast enough to look instant
LINE_POLL_MS = 200     # CTS / DSR / RI / CD are read every 200 ms
PORT_SCAN_MS = 2000    # port list refresh interval while disconnected
RECONNECT_MS = 1000    # retry interval while waiting for a lost port to come back
READ_TIMEOUT_S = 0.05  # reader-thread read timeout, bounds how long Disconnect waits for the thread
WRITE_TIMEOUT_S = 1.0  # a write blocked longer than this (CTS held low) is reported, not left hanging
BREAK_S = 0.25         # BREAK length: the pyserial default, long enough for any UART to see it

# The view keeps the newest MAX_VIEW_LINES lines so the Tk text widget stays responsive.
# This is my working limit, not a measured one. "Log to file" is not limited by it.
MAX_VIEW_LINES = 200_000
TRIM_LINES = 10_000          # lines dropped in one go once the limit is hit, so trimming is rare
MAX_FIND_HIGHLIGHTS = 5_000  # cap on highlighted matches, so a one-letter search does not freeze the GUI
HEX_BYTES_PER_LINE = 16      # hex view row length, same as a classic hex dump

# Terminal escape sequences (colour, cursor movement, title, charset) are removed from the view.
ANSI_RE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]"          # CSI: colour, cursor, erase
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # OSC: window title
    r"|\x1b[()*+][0-9A-Za-z]"           # charset select, e.g. ESC ( B
    r"|\x1b[@-Z\\-_]"                   # other two-byte escapes
)
PARTIAL_ESC_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*|[()*+])?$")  # escape cut at the end of a chunk
CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")  # control chars except TAB and LF (CR goes too)

VIEW_BG, VIEW_FG = "#1e1e1e", "#d4d4d4"
COLOR_INFO, COLOR_TX = "#8a8a8a", "#4fc1ff"
COLOR_SEL = "#264f78"
LED_ON, LED_OFF = "#2ecc40", "#8a8a8a"


# ----------------------------------------------------------------------------- helpers

def stamp(now: dt.datetime) -> str:
    """Host-time prefix for a line, millisecond resolution."""
    return now.strftime("[%H:%M:%S.") + f"{now.microsecond // 1000:03d}] "


def parse_hex(s: str) -> bytes:
    """'AA 55 0x01,02' -> b'\\xaa\\x55\\x01\\x02'."""
    cleaned = re.sub(r"0[xX]|[\s,;:]", "", s)
    if len(cleaned) % 2:
        raise ValueError("odd number of hex digits")
    return bytes.fromhex(cleaned)


def list_serial_ports(usb_only: bool) -> list[tuple[str, str]]:
    """(label, device) pairs, USB ports first."""
    out = []
    for p in sorted(list_ports.comports(), key=lambda p: (p.vid is None, p.device)):
        if usb_only and p.vid is None:
            continue
        parts = [p.device]
        if p.description and p.description not in ("n/a", p.name):
            parts.append(p.description)
        if p.vid is not None:
            usb = f"[{p.vid:04X}:{p.pid:04X}"
            if p.serial_number:
                usb += f" SN {p.serial_number}"
            parts.append(usb + "]")
        out.append(("   ".join(parts), p.device))
    return out


def port_holder(device: str) -> str:
    """Name and PID of whatever holds a busy port (macOS / Linux, needs lsof)."""
    try:
        res = subprocess.run(["lsof", "-t", device], capture_output=True, text=True, timeout=3)
        names = []
        for pid in res.stdout.split():
            if pid == str(os.getpid()):
                continue
            comm = subprocess.run(["ps", "-o", "comm=", "-p", pid], capture_output=True,
                                  text=True, timeout=3).stdout.strip()
            names.append(f"{os.path.basename(comm) or '?'} (pid {pid})")
        return ", ".join(names)
    except (OSError, subprocess.SubprocessError):
        return ""


def load_settings() -> dict:
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def pick(value, allowed, default):
    return value if value in allowed else default


# ----------------------------------------------------------------------------- rx formatting

class RxFormatter:
    """Turns received bytes into view text: UTF-8 decode, strip escapes, add timestamps.

    Kept free of Tk so it can be tested on its own."""

    def __init__(self) -> None:
        self.timestamps = True
        self.hex_mode = False
        self.reset()

    def reset(self) -> None:
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._held = ""          # start of an escape sequence cut by the chunk boundary
        self._hex_count = 0
        self.at_line_start = True

    def feed(self, data: bytes, now: dt.datetime | None = None) -> str:
        now = now or dt.datetime.now()
        if self.hex_mode:
            return self._feed_hex(data, now)
        text = self._held + self._decoder.decode(data)
        self._held = ""
        m = PARTIAL_ESC_RE.search(text)
        if m:
            self._held, text = text[m.start():], text[:m.start()]
        text = CTRL_RE.sub("", ANSI_RE.sub("", text))
        return self._add_stamps(text, now)

    def _add_stamps(self, text: str, now: dt.datetime) -> str:
        if not text:
            return ""
        if not self.timestamps:
            self.at_line_start = text.endswith("\n")
            return text
        prefix = stamp(now)
        out = []
        pieces = text.split("\n")
        for i, piece in enumerate(pieces):
            last = i == len(pieces) - 1
            if last and not piece:  # nothing after the final newline
                break
            if self.at_line_start:
                out.append(prefix)
            out.append(piece)
            if last:
                self.at_line_start = False
            else:
                out.append("\n")
                self.at_line_start = True
        return "".join(out)

    def _feed_hex(self, data: bytes, now: dt.datetime) -> str:
        prefix = stamp(now) if self.timestamps else ""
        out = []
        for b in data:
            if self.at_line_start:
                out.append(prefix)
                self.at_line_start = False
                self._hex_count = 0
            out.append(f"{b:02X} ")
            self._hex_count += 1
            if b == 0x0A or self._hex_count >= HEX_BYTES_PER_LINE:
                out.append("\n")
                self.at_line_start = True
        return "".join(out)


# ----------------------------------------------------------------------------- serial link

class SerialLink:
    """Owns the pyserial port and a reader thread.

    The thread puts ("data", bytes) or ("error", message) on self.events and never
    touches Tk. The GUI drains the queue from its own thread."""

    SETTING_KEYS = ("baudrate", "bytesize", "parity", "stopbits", "rtscts", "xonxoff", "dsrdtr")

    def __init__(self) -> None:
        self.ser: serial.Serial | None = None
        self.events: queue.Queue = queue.Queue()
        self.applied: dict = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def is_open(self) -> bool:
        return self.ser is not None and self.ser.is_open

    def open(self, port: str, cfg: dict) -> None:
        ser = serial.Serial()
        ser.port = port
        for k in self.SETTING_KEYS:
            setattr(ser, k, cfg[k])
        ser.timeout = READ_TIMEOUT_S
        ser.write_timeout = WRITE_TIMEOUT_S
        ser.rts = cfg["rts"]  # pyserial applies these levels during open, so the lines do not glitch
        ser.dtr = cfg["dtr"]
        if not IS_WIN:
            ser.exclusive = True  # lock the port so a second program cannot open it under us
        ser.open()
        self.ser = ser
        self.applied = {k: cfg[k] for k in self.SETTING_KEYS}
        self._stop.clear()
        self._thread = threading.Thread(target=self._reader, args=(ser,), daemon=True)
        self._thread.start()

    def reconfigure(self, cfg: dict) -> bool:
        """Apply changed frame / flow settings to the open port. True if anything changed."""
        changed = {k: cfg[k] for k in self.SETTING_KEYS if self.applied.get(k) != cfg[k]}
        if not changed or not self.is_open:
            return False
        for k, v in changed.items():
            setattr(self.ser, k, v)
        self.applied.update(changed)
        return True

    def _reader(self, ser: serial.Serial) -> None:
        while not self._stop.is_set():
            try:
                data = ser.read(ser.in_waiting or 1)
            except (serial.SerialException, OSError, TypeError, AttributeError) as e:
                if not self._stop.is_set():
                    self.events.put(("error", str(e) or e.__class__.__name__))
                return
            if data:
                self.events.put(("data", data))

    def write(self, data: bytes) -> int:
        return self.ser.write(data) or 0

    def modem_lines(self) -> dict | None:
        try:
            s = self.ser
            return {"CTS": s.cts, "DSR": s.dsr, "RI": s.ri, "CD": s.cd}
        except Exception:  # ptys and some drivers do not support the modem-status ioctl
            return None

    def close(self) -> None:
        ser, self.ser = self.ser, None
        self._stop.set()
        if ser is not None:
            try:
                ser.cancel_read()
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass


# ----------------------------------------------------------------------------- GUI

class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1180x780")
        self.minsize(1060, 480)  # below about 1060 pt the toolbar starts to clip its buttons

        self.settings = load_settings()
        self.link = SerialLink()
        self.fmt = RxFormatter()
        self.port_map: dict[str, str] = {}
        self.current_port = ""       # device of the open, or lost, connection
        self.want_reconnect = False  # set after an unexpected loss while Auto-reconnect is on
        self.log_file = None
        self.log_path = ""
        self.rx_count = 0
        self.tx_count = 0
        self.history: list[str] = []
        self.hist_pos = 0
        self._find_last = ""

        self._make_vars()
        self._build_ui()
        self._bind_keys()
        self.refresh_ports()
        self._set_connected_ui(False)

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        if IS_MAC:
            self.createcommand("tk::mac::Quit", self.on_close)  # Cmd-Q goes through on_close too
        self.after(GUI_POLL_MS, self._poll_serial)
        self.after(LINE_POLL_MS, self._poll_lines)
        self.after(PORT_SCAN_MS, self._auto_refresh_ports)

    # ---------------------------------------------------------------- state

    def _make_vars(self) -> None:
        s = self.settings
        self.port_var = tk.StringVar()
        self.usb_only_var = tk.BooleanVar(value=bool(s.get("usb_only", True)))
        self.baud_var = tk.StringVar(value=str(s.get("baud", DEFAULT_BAUD)))
        self.data_var = tk.StringVar(value=pick(s.get("data"), DATA_BITS, "8"))
        self.parity_var = tk.StringVar(value=pick(s.get("parity"), PARITIES, "None"))
        self.stop_var = tk.StringVar(value=pick(s.get("stop"), STOP_BITS, "1"))
        self.rtscts_var = tk.BooleanVar(value=bool(s.get("rtscts", False)))
        self.xonxoff_var = tk.BooleanVar(value=bool(s.get("xonxoff", False)))
        self.dsrdtr_var = tk.BooleanVar(value=bool(s.get("dsrdtr", False)) and IS_WIN)
        self.rts_var = tk.BooleanVar(value=bool(s.get("rts", True)))
        self.dtr_var = tk.BooleanVar(value=bool(s.get("dtr", True)))
        self.reconnect_var = tk.BooleanVar(value=bool(s.get("auto_reconnect", True)))
        self.ts_var = tk.BooleanVar(value=bool(s.get("timestamps", True)))
        self.hex_var = tk.BooleanVar(value=False)
        self.wrap_var = tk.BooleanVar(value=bool(s.get("wrap", True)))
        self.autoscroll_var = tk.BooleanVar(value=True)
        self.logfile_var = tk.BooleanVar(value=False)
        self.eol_var = tk.StringVar(value=pick(s.get("eol"), LINE_ENDINGS, DEFAULT_EOL))
        self.send_hex_var = tk.BooleanVar(value=False)
        self.echo_var = tk.BooleanVar(value=bool(s.get("echo", False)))
        self.send_var = tk.StringVar()
        self.find_var = tk.StringVar()
        self.find_info_var = tk.StringVar()
        self.status_var = tk.StringVar()
        self.counts_var = tk.StringVar(value="RX 0 B   TX 0 B")
        self.log_info_var = tk.StringVar()
        self.fmt.timestamps = self.ts_var.get()
        self.find_var.trace_add("write", lambda *_: setattr(self, "_find_last", ""))

    # ---------------------------------------------------------------- layout

    def _build_ui(self) -> None:
        p = {"padx": 4, "pady": 3}
        size = self.settings.get("font_size")
        if not (isinstance(size, int) and 8 <= size <= 32):
            size = 13  # 13 pt Menlo reads like the macOS Terminal default
        self.mono = tkfont.Font(family=self._mono_family(), size=size)

        # Port and frame format
        port_box = ttk.LabelFrame(self, text="Port")
        port_box.pack(fill="x", padx=8, pady=(8, 3))
        r1 = ttk.Frame(port_box)
        r1.pack(fill="x")
        ttk.Label(r1, text="Port").pack(side="left", **p)
        self.port_cb = ttk.Combobox(r1, textvariable=self.port_var, width=70)
        self.port_cb.pack(side="left", fill="x", expand=True, **p)
        self.port_cb.bind("<<ComboboxSelected>>", lambda e: self.port_cb.selection_clear())
        ttk.Button(r1, text="Refresh", command=self.refresh_ports).pack(side="left", **p)
        ttk.Checkbutton(r1, text="USB only", variable=self.usb_only_var,
                        command=self.refresh_ports).pack(side="left", **p)
        self.connect_btn = ttk.Button(r1, text="Connect", width=12, command=self.toggle_connect)
        self.connect_btn.pack(side="left", padx=(10, 4), pady=3)

        r2 = ttk.Frame(port_box)
        r2.pack(fill="x")
        ttk.Label(r2, text="Baud").pack(side="left", **p)
        self.baud_cb = ttk.Combobox(r2, textvariable=self.baud_var, width=10,
                                    values=[str(b) for b in BAUD_RATES])
        self.baud_cb.pack(side="left", **p)
        for ev in ("<<ComboboxSelected>>", "<Return>", "<FocusOut>"):
            self.baud_cb.bind(ev, self.apply_live)
        self.frame_widgets = [self.baud_cb]
        for label, var, values, width in (("Data bits", self.data_var, DATA_BITS, 3),
                                          ("Parity", self.parity_var, PARITIES, 6),
                                          ("Stop bits", self.stop_var, STOP_BITS, 4)):
            ttk.Label(r2, text=label).pack(side="left", padx=(12, 4), pady=3)
            cb = ttk.Combobox(r2, textvariable=var, values=list(values), width=width, state="readonly")
            cb.pack(side="left", **p)
            cb.bind("<<ComboboxSelected>>", self.apply_live)
        ttk.Checkbutton(r2, text="Auto-reconnect", variable=self.reconnect_var).pack(side="right", **p)

        # Flow control and modem lines
        lines_box = ttk.LabelFrame(self, text="Flow control and lines")
        lines_box.pack(fill="x", padx=8, pady=3)
        ttk.Label(lines_box, text="Flow:").pack(side="left", **p)
        ttk.Checkbutton(lines_box, text="RTS/CTS", variable=self.rtscts_var,
                        command=self.apply_live).pack(side="left", **p)
        ttk.Checkbutton(lines_box, text="XON/XOFF", variable=self.xonxoff_var,
                        command=self.apply_live).pack(side="left", **p)
        dsr = ttk.Checkbutton(lines_box, text="DSR/DTR" if IS_WIN else "DSR/DTR (Windows only)",
                              variable=self.dsrdtr_var, command=self.apply_live)
        dsr.pack(side="left", **p)
        if not IS_WIN:
            dsr.state(["disabled"])  # pyserial has no DSR/DTR hardware flow control on macOS / Linux
        ttk.Separator(lines_box, orient="vertical").pack(side="left", fill="y", padx=10, pady=4)
        ttk.Label(lines_box, text="Drive:").pack(side="left", **p)
        self.rts_cb = ttk.Checkbutton(lines_box, text="RTS", variable=self.rts_var, command=self.set_rts)
        self.rts_cb.pack(side="left", **p)
        self.dtr_cb = ttk.Checkbutton(lines_box, text="DTR", variable=self.dtr_var, command=self.set_dtr)
        self.dtr_cb.pack(side="left", **p)
        ttk.Button(lines_box, text="Send BREAK", command=self.send_break).pack(side="left", **p)
        ttk.Separator(lines_box, orient="vertical").pack(side="left", fill="y", padx=10, pady=4)
        ttk.Label(lines_box, text="Inputs:").pack(side="left", **p)
        self.led = {}
        for name in ("CTS", "DSR", "RI", "CD"):
            lbl = ttk.Label(lines_box, text=f"● {name}", foreground=LED_OFF)
            lbl.pack(side="left", padx=6, pady=3)
            self.led[name] = lbl

        # View toolbar. The find group is packed first so it keeps its space on a narrow window.
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=8, pady=(6, 2))
        ttk.Label(bar, textvariable=self.find_info_var, width=9).pack(side="right", padx=(2, 4))
        ttk.Button(bar, text="▲", style="Toolbutton",
                   command=lambda: self.find(backwards=True)).pack(side="right")
        ttk.Button(bar, text="▼", style="Toolbutton", command=self.find).pack(side="right")
        self.find_entry = ttk.Entry(bar, textvariable=self.find_var, width=16)
        self.find_entry.pack(side="right", **p)
        self.find_entry.bind("<Return>", lambda e: self.find())
        self.find_entry.bind("<Shift-Return>", lambda e: self.find(backwards=True))
        self.find_entry.bind("<Escape>", lambda e: self.clear_find())
        ttk.Label(bar, text="Find").pack(side="right", **p)
        ttk.Checkbutton(bar, text="Timestamps", variable=self.ts_var,
                        command=lambda: setattr(self.fmt, "timestamps", self.ts_var.get())).pack(side="left", **p)
        ttk.Checkbutton(bar, text="Hex view", variable=self.hex_var, command=self.toggle_hex).pack(side="left", **p)
        ttk.Checkbutton(bar, text="Wrap", variable=self.wrap_var, command=self.toggle_wrap).pack(side="left", **p)
        ttk.Checkbutton(bar, text="Autoscroll", variable=self.autoscroll_var).pack(side="left", **p)
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Button(bar, text="Clear", command=self.clear_view).pack(side="left", **p)
        ttk.Button(bar, text="Copy all", command=self.copy_all).pack(side="left", **p)
        ttk.Button(bar, text="Save log...", command=self.save_view).pack(side="left", **p)
        ttk.Checkbutton(bar, text="Log to file", variable=self.logfile_var,
                        command=self.toggle_log_file).pack(side="left", **p)

        # Receive view
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=8, pady=2)
        # height=1: the view grows to fill the window instead of asking for 24 lines, which with
        # Linux / Windows fonts pushed the status bar off the bottom of a 780 px window.
        self.text = tk.Text(body, height=1, wrap="char" if self.wrap_var.get() else "none", font=self.mono,
                            undo=False, background=VIEW_BG, foreground=VIEW_FG,
                            insertbackground=VIEW_FG, selectbackground=COLOR_SEL,
                            selectforeground="#ffffff", inactiveselectbackground=COLOR_SEL,
                            borderwidth=0, highlightthickness=0, padx=6, pady=4)
        ys = ttk.Scrollbar(body, orient="vertical", command=self.text.yview)
        self.xs = ttk.Scrollbar(body, orient="horizontal", command=self.text.xview)
        self.text.configure(yscrollcommand=ys.set, xscrollcommand=self.xs.set, state="disabled")
        self.text.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        self.xs.grid(row=1, column=0, sticky="ew")
        if self.wrap_var.get():
            self.xs.grid_remove()  # horizontal bar only matters with Wrap off
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        self.text.tag_configure("info", foreground=COLOR_INFO)
        self.text.tag_configure("tx", foreground=COLOR_TX)
        self.text.tag_configure("match", background="#ffd700", foreground="#000000")
        self.text.tag_configure("match_cur", background="#ff8c00", foreground="#000000")
        self.text.tag_raise("sel")

        self.menu = tk.Menu(self, tearoff=False)
        self.menu.add_command(label="Copy", command=self.copy_selection)
        self.menu.add_command(label="Select all", command=self.select_all)
        self.menu.add_separator()
        self.menu.add_command(label="Save selection...", command=lambda: self.save_view(selection_only=True))
        self.menu.add_command(label="Save log...", command=self.save_view)
        self.menu.add_separator()
        self.menu.add_command(label="Clear", command=self.clear_view)

        # Send line
        send = ttk.Frame(self)
        send.pack(fill="x", padx=8, pady=(4, 2))
        self.send_entry = ttk.Entry(send, textvariable=self.send_var, font=self.mono)
        self.send_entry.pack(side="left", fill="x", expand=True, **p)
        self.send_entry.bind("<Return>", self.send)
        self.send_entry.bind("<Up>", lambda e: self._history(-1))
        self.send_entry.bind("<Down>", lambda e: self._history(+1))
        ttk.Button(send, text="Send", command=self.send).pack(side="left", **p)
        ttk.Label(send, text="Line end").pack(side="left", padx=(10, 2))
        ttk.Combobox(send, textvariable=self.eol_var, values=list(LINE_ENDINGS), width=11,
                     state="readonly").pack(side="left", **p)
        ttk.Checkbutton(send, text="Hex", variable=self.send_hex_var).pack(side="left", **p)
        ttk.Checkbutton(send, text="Echo", variable=self.echo_var).pack(side="left", **p)
        ttk.Button(send, text="Ctrl-C", width=7, command=lambda: self._write(b"\x03", "^C")).pack(side="left", **p)

        # Status bar. Right-hand labels are packed first so a long status message cannot hide them.
        status = ttk.Frame(self)
        status.pack(fill="x", padx=8, pady=(2, 6))
        ttk.Label(status, textvariable=self.counts_var).pack(side="right", padx=4)
        ttk.Label(status, textvariable=self.log_info_var, foreground=COLOR_TX).pack(side="right", padx=12)
        ttk.Label(status, textvariable=self.status_var).pack(side="left", padx=4)

    def _bind_keys(self) -> None:
        t = self.text
        t.bind("<Button-1>", lambda e: t.focus_set())  # a disabled Text does not take focus by itself
        t.bind(f"<{MOD}-c>", self.copy_selection)
        t.bind(f"<{MOD}-a>", self.select_all)
        for seq in (("<Button-2>", "<Button-3>", "<Control-Button-1>") if IS_MAC else ("<Button-3>",)):
            t.bind(seq, self._popup)
        self.bind_all(f"<{MOD}-f>", lambda e: (self.find_entry.focus_set(), self.find_entry.select_range(0, "end")))
        self.bind_all(f"<{MOD}-k>", lambda e: self.clear_view())
        self.bind_all(f"<{MOD}-s>", lambda e: self.save_view())
        self.bind_all(f"<{MOD}-plus>", lambda e: self._zoom(+1))
        self.bind_all(f"<{MOD}-equal>", lambda e: self._zoom(+1))
        self.bind_all(f"<{MOD}-minus>", lambda e: self._zoom(-1))

    @staticmethod
    def _mono_family() -> str:
        families = set(tkfont.families())
        for f in ("Menlo", "SF Mono", "Consolas", "DejaVu Sans Mono", "Liberation Mono", "Courier New"):
            if f in families:
                return f
        return tkfont.nametofont("TkFixedFont").actual("family")

    # ---------------------------------------------------------------- ports

    def refresh_ports(self, *_) -> None:
        ports = list_serial_ports(self.usb_only_var.get())
        self.port_map = dict(ports)
        labels = [label for label, _ in ports]
        self.port_cb.configure(values=labels)
        want = self._selected_device() or str(self.settings.get("port", ""))
        match = next((label for label, dev in ports if dev == want), None)
        if match:
            self.port_var.set(match)
        elif not self.port_var.get() and labels:
            self.port_var.set(labels[0])
        self._port_labels = labels

    def _auto_refresh_ports(self) -> None:
        try:
            if not self.link.is_open and not self.want_reconnect:
                labels = [label for label, _ in list_serial_ports(self.usb_only_var.get())]
                if labels != getattr(self, "_port_labels", None):
                    self.refresh_ports()
        finally:
            self.after(PORT_SCAN_MS, self._auto_refresh_ports)

    def _selected_device(self) -> str:
        label = self.port_var.get().strip()
        if not label:
            return ""
        return self.port_map.get(label) or label.split()[0]  # a typed path like /dev/ttys004 works too

    # ---------------------------------------------------------------- connect

    def _config(self, show_errors: bool = True) -> dict | None:
        try:
            baud = int(self.baud_var.get().strip())
            if baud <= 0:
                raise ValueError
        except ValueError:
            if show_errors:
                messagebox.showerror(APP_TITLE, f"Baud rate must be a positive whole number, "
                                                f"not '{self.baud_var.get()}'.")
            return None
        return {"baudrate": baud,
                "bytesize": DATA_BITS[self.data_var.get()],
                "parity": PARITIES[self.parity_var.get()],
                "stopbits": STOP_BITS[self.stop_var.get()],
                "rtscts": self.rtscts_var.get(),
                "xonxoff": self.xonxoff_var.get(),
                "dsrdtr": self.dsrdtr_var.get(),
                "rts": self.rts_var.get(),
                "dtr": self.dtr_var.get()}

    def _frame_desc(self) -> str:
        flow = [n for n, v in (("RTS/CTS", self.rtscts_var), ("XON/XOFF", self.xonxoff_var),
                                ("DSR/DTR", self.dsrdtr_var)) if v.get()]
        return (f"{self.baud_var.get().strip()} {self.data_var.get()}{self.parity_var.get()[0]}"
                f"{self.stop_var.get()}" + (f", flow {'+'.join(flow)}" if flow else ""))

    def toggle_connect(self) -> None:
        if self.link.is_open or self.want_reconnect:
            self.disconnect()
        else:
            self.connect()

    def connect(self) -> bool:
        device = self._selected_device()
        if not device:
            messagebox.showwarning(APP_TITLE, "Select a port first.")
            return False
        cfg = self._config()
        if cfg is None:
            return False
        try:
            self.link.open(device, cfg)
        except (serial.SerialException, OSError, ValueError) as e:
            msg = str(e)
            busy = getattr(e, "errno", None) == errno.EBUSY or "busy" in msg.lower() or "lock" in msg.lower()
            if busy and not IS_WIN:
                holder = port_holder(device)
                msg = (f"{device} is in use by {holder or 'another program'}.\n\n"
                       "Only one program can hold a serial port. Close the other one "
                       "(for screen: Ctrl-A then K, for tio: Ctrl-T then Q) and connect again.")
            messagebox.showerror(APP_TITLE, f"Could not open {device}.\n\n{msg}")
            return False
        self.current_port = device
        self.want_reconnect = False
        self.fmt.reset()
        self._info(f"connected {device} {self._frame_desc()}")
        self._set_connected_ui(True)
        return True

    def disconnect(self) -> None:
        was_open = self.link.is_open
        self.link.close()
        self.want_reconnect = False
        if was_open:
            self._info(f"disconnected {self.current_port}")
        self._set_connected_ui(False)

    def _on_link_error(self, msg: str) -> None:
        self.link.close()
        self._info(f"lost {self.current_port}: {msg}")
        if self.reconnect_var.get():
            self.want_reconnect = True
            self._set_connected_ui(False)
            self.after(RECONNECT_MS, self._try_reconnect)
        else:
            self._set_connected_ui(False)

    def _try_reconnect(self) -> None:
        if not self.want_reconnect:
            return
        cfg = self._config(show_errors=False)
        try:
            if cfg is None:
                raise ValueError("bad settings")
            self.link.open(self.current_port, cfg)
        except Exception:
            self.after(RECONNECT_MS, self._try_reconnect)
            return
        self.want_reconnect = False
        self.fmt.reset()
        self._info(f"reconnected {self.current_port} {self._frame_desc()}")
        self._set_connected_ui(True)

    def _set_connected_ui(self, connected: bool) -> None:
        waiting = self.want_reconnect and not connected
        self.connect_btn.configure(text="Disconnect" if connected or waiting else "Connect")
        self.port_cb.configure(state="disabled" if connected or waiting else "normal")
        self.rts_cb.state(["disabled"] if self.rtscts_var.get() else ["!disabled"])
        if connected:
            self.status_var.set(f"Connected  {self.current_port}  {self._frame_desc()}")
        elif waiting:
            self.status_var.set(f"Waiting for {self.current_port} to come back...")
        else:
            self.status_var.set("Disconnected")

    def apply_live(self, *_) -> None:
        """Push frame and flow settings to the open port as soon as they change."""
        self.rts_cb.state(["disabled"] if self.rtscts_var.get() else ["!disabled"])
        if not self.link.is_open:
            return
        cfg = self._config()
        if cfg is None:
            return
        try:
            changed = self.link.reconfigure(cfg)
            if not self.rtscts_var.get():
                self.link.ser.rts = self.rts_var.get()  # hand RTS back to the checkbox
        except (serial.SerialException, OSError, ValueError) as e:
            messagebox.showerror(APP_TITLE, f"Could not apply the setting:\n{e}")
            return
        if changed:
            self._info(f"settings {self._frame_desc()}")
            self._set_connected_ui(True)

    # ---------------------------------------------------------------- lines

    def set_rts(self) -> None:
        if self.link.is_open and not self.rtscts_var.get():
            try:
                self.link.ser.rts = self.rts_var.get()
            except (serial.SerialException, OSError) as e:
                self.status_var.set(f"RTS: {e}")

    def set_dtr(self) -> None:
        if self.link.is_open and not self.dsrdtr_var.get():
            try:
                self.link.ser.dtr = self.dtr_var.get()
            except (serial.SerialException, OSError) as e:
                self.status_var.set(f"DTR: {e}")

    def send_break(self) -> None:
        if not self.link.is_open:
            self.bell()
            return
        try:
            self.link.ser.send_break(BREAK_S)
            self._info(f"BREAK sent ({int(BREAK_S * 1000)} ms)")
        except (serial.SerialException, OSError) as e:
            messagebox.showerror(APP_TITLE, f"BREAK failed:\n{e}")

    def _poll_lines(self) -> None:
        try:
            lines = self.link.modem_lines() if self.link.is_open else None
            for name, lbl in self.led.items():
                lbl.configure(foreground=LED_ON if lines and lines.get(name) else LED_OFF)
        finally:
            self.after(LINE_POLL_MS, self._poll_lines)

    # ---------------------------------------------------------------- receive

    def _poll_serial(self) -> None:
        try:
            chunks: list[bytes] = []
            while True:
                try:
                    kind, payload = self.link.events.get_nowait()
                except queue.Empty:
                    break
                if kind == "data":
                    chunks.append(payload)
                else:
                    self._show_rx(chunks)
                    chunks = []
                    self._on_link_error(payload)
            self._show_rx(chunks)
        finally:
            self.after(GUI_POLL_MS, self._poll_serial)

    def _show_rx(self, chunks: list[bytes]) -> None:
        if not chunks:
            return
        data = b"".join(chunks)
        self.rx_count += len(data)
        text = self.fmt.feed(data)
        self._append(text)
        self._log(text)
        self._update_counts()

    def _append(self, text: str, tag: str = "") -> None:
        if not text:
            return
        t = self.text
        follow = self.autoscroll_var.get() and t.dlineinfo("end-1c") is not None  # last line on screen
        t.configure(state="normal")
        t.insert("end", text, (tag,) if tag else ())
        lines = int(t.index("end-1c").split(".")[0])
        if lines > MAX_VIEW_LINES:
            t.delete("1.0", f"{lines - MAX_VIEW_LINES + TRIM_LINES}.0")
        t.configure(state="disabled")
        if follow:
            t.see("end")

    def _info(self, msg: str) -> None:
        """A grey marker line in the view and the log: connect, disconnect, settings."""
        lead = "" if self.fmt.at_line_start else "\n"
        line = f"{lead}--- {dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg} ---\n"
        self._append(line, "info")
        self._log(line)
        self.fmt.at_line_start = True

    def _update_counts(self) -> None:
        self.counts_var.set(f"RX {self.rx_count:,} B   TX {self.tx_count:,} B")

    # ---------------------------------------------------------------- send

    def send(self, *_) -> str:
        raw = self.send_var.get()
        if self.send_hex_var.get():
            try:
                data = parse_hex(raw)
            except ValueError as e:
                messagebox.showerror(APP_TITLE, f"Hex send: {e}.\nExample: AA 55 0x01 02")
                return "break"
        else:
            data = raw.encode("utf-8") + LINE_ENDINGS[self.eol_var.get()]
        if self._write(data, raw):
            if raw and (not self.history or self.history[-1] != raw):
                self.history.append(raw)
            self.hist_pos = len(self.history)
            self.send_var.set("")
        return "break"

    def _write(self, data: bytes, echo_text: str) -> bool:
        if not self.link.is_open:
            self.bell()
            self.status_var.set("Not connected, nothing sent")
            return False
        try:
            n = self.link.write(data)
        except serial.SerialTimeoutException:
            messagebox.showerror(APP_TITLE, "Write timed out. With RTS/CTS on, the other side "
                                            "may be holding CTS low.")
            return False
        except (serial.SerialException, OSError) as e:
            self._on_link_error(str(e))
            return False
        self.tx_count += n or len(data)
        self._update_counts()
        if self.echo_var.get():
            lead = "" if self.fmt.at_line_start else "\n"
            prefix = stamp(dt.datetime.now()) if self.ts_var.get() else ""
            line = f"{lead}{prefix}>> {echo_text}\n"
            self._append(line, "tx")
            self._log(line)
            self.fmt.at_line_start = True
        return True

    def _history(self, step: int) -> str:
        if self.history:
            self.hist_pos = max(0, min(len(self.history), self.hist_pos + step))
            self.send_var.set(self.history[self.hist_pos] if self.hist_pos < len(self.history) else "")
            self.send_entry.icursor("end")
        return "break"

    # ---------------------------------------------------------------- view actions

    def toggle_hex(self) -> None:
        if not self.fmt.at_line_start:
            self._append("\n")
            self._log("\n")
        self.fmt.reset()
        self.fmt.hex_mode = self.hex_var.get()

    def toggle_wrap(self) -> None:
        wrap = self.wrap_var.get()
        self.text.configure(wrap="char" if wrap else "none")
        if wrap:
            self.xs.grid_remove()
        else:
            self.xs.grid()

    def clear_view(self) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")
        self.fmt.at_line_start = True
        self.find_info_var.set("")

    def copy_selection(self, *_) -> str:
        try:
            s = self.text.get("sel.first", "sel.last")
        except tk.TclError:
            return "break"
        self.clipboard_clear()
        self.clipboard_append(s)
        return "break"

    def copy_all(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.text.get("1.0", "end-1c"))
        self.status_var.set("Whole view copied to the clipboard")

    def select_all(self, *_) -> str:
        self.text.tag_add("sel", "1.0", "end-1c")
        return "break"

    def _popup(self, event) -> str:
        self.text.focus_set()
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()
        return "break"

    def _zoom(self, step: int) -> None:
        size = max(8, min(32, int(self.mono.cget("size")) + step))  # 8 to 32 pt keeps the layout usable
        self.mono.configure(size=size)

    # ---------------------------------------------------------------- find

    def clear_find(self) -> None:
        self.text.tag_remove("match", "1.0", "end")
        self.text.tag_remove("match_cur", "1.0", "end")
        self.find_info_var.set("")
        self._find_last = ""

    def find(self, backwards: bool = False) -> None:
        pat = self.find_var.get()
        t = self.text
        t.tag_remove("match", "1.0", "end")
        t.tag_remove("match_cur", "1.0", "end")
        if not pat:
            self.find_info_var.set("")
            return
        count = tk.IntVar()
        n, idx = 0, "1.0"
        while n < MAX_FIND_HIGHLIGHTS:
            idx = t.search(pat, idx, stopindex="end", nocase=True, count=count)
            if not idx or not count.get():
                break
            end = f"{idx}+{count.get()}c"
            t.tag_add("match", idx, end)
            n += 1
            idx = end
        if not n:
            self.find_info_var.set("no match")
            self.bell()
            return
        if backwards:
            start = self._find_last or "end"
        else:
            start = f"{self._find_last}+1c" if self._find_last else "@0,0"  # first search: from the top of the screen
        pos = t.search(pat, start, nocase=True, backwards=backwards, count=count)  # wraps around
        if pos:
            t.tag_add("match_cur", pos, f"{pos}+{count.get()}c")
            t.see(pos)
            self._find_last = pos
        self.find_info_var.set(f"{n}{'+' if n >= MAX_FIND_HIGHLIGHTS else ''} found")

    # ---------------------------------------------------------------- files

    def _ask_path(self, title: str) -> str:
        initial_dir = Path(self.settings.get("last_dir") or DEFAULT_LOG_DIR)
        try:
            initial_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            initial_dir = Path.home()
        name = re.sub(r"[^A-Za-z0-9_.-]", "_", os.path.basename(self.current_port or "serial"))
        path = filedialog.asksaveasfilename(
            parent=self, title=title, initialdir=str(initial_dir),
            initialfile=f"{name}_{dt.datetime.now():%Y-%m-%d_%H%M%S}.log",
            defaultextension=".log",
            filetypes=[("Log file", "*.log"), ("Text file", "*.txt"), ("All files", "*")])
        if path:
            self.settings["last_dir"] = str(Path(path).parent)
        return path or ""

    def save_view(self, selection_only: bool = False) -> None:
        if selection_only:
            try:
                content = self.text.get("sel.first", "sel.last")
            except tk.TclError:
                messagebox.showinfo(APP_TITLE, "Nothing is selected.")
                return
        else:
            content = self.text.get("1.0", "end-1c")
        path = self._ask_path("Save selection as" if selection_only else "Save log as")
        if not path:
            return
        try:
            Path(path).write_text(content, encoding="utf-8")
        except OSError as e:
            messagebox.showerror(APP_TITLE, f"Could not save:\n{e}")
            return
        self.status_var.set(f"Saved {len(content.splitlines()):,} lines to {Path(path).name}")

    def toggle_log_file(self) -> None:
        if not self.logfile_var.get():
            self._close_log()
            return
        path = self._ask_path("Log received data to")
        if not path:
            self.logfile_var.set(False)
            return
        try:
            self.log_file = open(path, "a", encoding="utf-8")
        except OSError as e:
            messagebox.showerror(APP_TITLE, f"Could not open the log file:\n{e}")
            self.logfile_var.set(False)
            return
        self.log_path = path
        self.log_info_var.set(f"Logging to {Path(path).name}")

    def _log(self, text: str) -> None:
        if self.log_file and text:
            try:
                self.log_file.write(text)
                self.log_file.flush()
            except OSError as e:
                self._close_log()
                messagebox.showerror(APP_TITLE, f"Log file write failed, logging stopped:\n{e}")

    def _close_log(self) -> None:
        if self.log_file:
            try:
                self.log_file.close()
            except OSError:
                pass
        self.log_file = None
        self.logfile_var.set(False)
        self.log_info_var.set("")

    # ---------------------------------------------------------------- exit

    def _save_settings(self) -> None:
        s = {"port": self._selected_device(), "usb_only": self.usb_only_var.get(),
             "baud": self.baud_var.get().strip(), "data": self.data_var.get(),
             "parity": self.parity_var.get(), "stop": self.stop_var.get(),
             "rtscts": self.rtscts_var.get(), "xonxoff": self.xonxoff_var.get(),
             "dsrdtr": self.dsrdtr_var.get(), "rts": self.rts_var.get(), "dtr": self.dtr_var.get(),
             "auto_reconnect": self.reconnect_var.get(), "timestamps": self.ts_var.get(),
             "wrap": self.wrap_var.get(), "eol": self.eol_var.get(), "echo": self.echo_var.get(),
             "font_size": int(self.mono.cget("size")), "last_dir": self.settings.get("last_dir", "")}
        try:
            SETTINGS_FILE.write_text(json.dumps(s, indent=2), encoding="utf-8")
        except OSError:
            pass

    def on_close(self) -> None:
        self._save_settings()
        self.want_reconnect = False
        self.link.close()
        self._close_log()
        self.destroy()


def main() -> None:
    App().mainloop()


if __name__ == "__main__":
    main()
