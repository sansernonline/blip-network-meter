"""Blip - Network Meter. Single-file core (see SRS NFR-11)."""
import argparse
import ctypes
import json
import logging
import logging.handlers
import math
import os
import sqlite3
import sys
import threading
import time
import tkinter as tk
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

import psutil
from PIL import Image, ImageDraw, ImageFont

try:
    import pystray
except Exception:
    pystray = None

APP_NAME = "Blip"
APP_VERSION = "1.0.0"
RANGES = [("Today", 1), ("7 days", 7), ("30 days", 30), ("365 days", 365)]
DEFAULT_CONFIG = {
    "unit": "bytes", "skip": ["loopback", "isatap", "teredo", "pseudo"],
    "poll_idle": 5, "poll_busy": 2, "poll_open": 1,
    "idle_bytes": 2048, "process_monitor": False,
}


def app_dir():
    """Folder the running program lives in: the .exe's folder when frozen by
    PyInstaller (onefile extracts to a temp dir, so sys.executable is used
    deliberately, not __file__), otherwise the folder blip.py sits in."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def is_writable(path):
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".blip-write-test"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except Exception:
        return False


def resolve_data_dir():
    """Where usage.db, config.json and blip.log live, and why (FR-401, FR-409).

    Default: the same folder Blip.exe (or blip.py) sits in -- no subfolder --
    so it stays a single self-contained folder instead of scattering files
    into the user profile. Falls back to %LOCALAPPDATA%\\Blip when that
    folder cannot be written to (e.g. installed under Program Files) rather
    than refusing to start.
    """
    override = os.environ.get("BLIP_DATA_DIR")
    if override:
        return Path(override), None
    beside = app_dir()
    if is_writable(beside):
        return beside, None
    note = f"{beside} is not writable; using the user profile instead"
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / APP_NAME, note


def data_dir():
    path = resolve_data_dir()[0]
    path.mkdir(parents=True, exist_ok=True)
    return path


def asset_path(name):
    """A file under assets/, whether running from source or from the frozen
    onefile .exe (PyInstaller extracts --add-data into sys._MEIPASS)."""
    base = Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "frozen", False) else app_dir()
    return base / "assets" / name


# ---------------------------------------------------------------- formatting

def fmt_size(n):
    n = max(0, n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.2f} {unit}"
        n /= 1024


def fmt_rate(n, unit="bytes"):
    n = max(0, n)
    if unit == "bits":
        n *= 8
        for u in ("bps", "Kbps", "Mbps", "Gbps"):
            if n < 1000 or u == "Gbps":
                return f"{n:.0f} {u}" if u == "bps" else f"{n:.1f} {u}"
            n /= 1000
    for u in ("B/s", "KB/s", "MB/s", "GB/s"):
        if n < 1024 or u == "GB/s":
            return f"{n:.0f} {u}" if u == "B/s" else f"{n:.1f} {u}"
        n /= 1024


def fmt_short(n):
    n = max(0, n)
    units = ("", "K", "M", "G")
    i = 0
    while n >= 1024 and i < 3:
        n /= 1024
        i += 1
    if i == 0:
        return f"{n:.0f}"
    return f"{n:.1f}{units[i]}" if n < 10 else f"{n:.0f}{units[i]}"


def nice_max(v):
    if v <= 0:
        return 1
    e = math.floor(math.log10(v))
    f = v / (10 ** e)
    for step in (1, 2, 2.5, 5, 10):
        if f <= step:
            return step * (10 ** e)
    return 10 * (10 ** e)


def hours_back(n, now=None):
    now = now or datetime.now()
    base = now.replace(minute=0, second=0, microsecond=0)
    return [(base - timedelta(hours=i)).strftime("%Y-%m-%d %H") for i in range(n - 1, -1, -1)]


def days_back(n, now=None):
    now = now or datetime.now()
    base = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return [(base - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n - 1, -1, -1)]


# --------------------------------------------------------------------- Config

class Config:
    def __init__(self, path):
        self.path = Path(path)
        self.data = dict(DEFAULT_CONFIG)
        self.load()

    def load(self):
        if not self.path.exists():
            self.save()
            return
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("config.json must contain an object")
            for key in DEFAULT_CONFIG:
                if key in loaded:
                    self.data[key] = loaded[key]
        except Exception as e:
            logging.warning(f"config.json unreadable, using defaults: {e}")

    def save(self): self.path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")

    def __getitem__(self, key): return self.data[key]


# ---------------------------------------------------------------------- Store

class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.lock = threading.Lock()
        self._init_schema()

    def _init_schema(self):
        with self.lock:
            self.conn.execute("CREATE TABLE IF NOT EXISTS usage "
                               "(hour TEXT PRIMARY KEY, rx INTEGER NOT NULL, tx INTEGER NOT NULL)")
            self.conn.execute("CREATE TABLE IF NOT EXISTS proc (day TEXT, name TEXT, "
                               "rx INTEGER NOT NULL, tx INTEGER NOT NULL, PRIMARY KEY (day, name))")
            self.conn.commit()

    def add_usage(self, hour, rx, tx):
        with self.lock:
            self.conn.execute("INSERT INTO usage(hour, rx, tx) VALUES (?,?,?) ON CONFLICT(hour) "
                               "DO UPDATE SET rx=rx+excluded.rx, tx=tx+excluded.tx", (hour, rx, tx))
            self.conn.commit()

    def add_proc(self, day, name, rx, tx):
        with self.lock:
            self.conn.execute("INSERT INTO proc(day, name, rx, tx) VALUES (?,?,?,?) ON CONFLICT(day, name) "
                               "DO UPDATE SET rx=rx+excluded.rx, tx=tx+excluded.tx", (day, name, rx, tx))
            self.conn.commit()

    def hourly(self, start_hour, end_hour):
        with self.lock:
            rows = self.conn.execute("SELECT hour, rx, tx FROM usage WHERE hour>=? AND hour<=?",
                                      (start_hour, end_hour)).fetchall()
        return {h: (rx, tx) for h, rx, tx in rows}

    def daily_totals(self, days):
        with self.lock:
            rows = self.conn.execute("SELECT substr(hour,1,10) d, SUM(rx), SUM(tx) FROM usage GROUP BY d").fetchall()
        totals = {d: (rx, tx) for d, rx, tx in rows}
        return {d: totals.get(d, (0, 0)) for d in days}

    def total_since(self, day_from):
        with self.lock:
            row = self.conn.execute("SELECT COALESCE(SUM(rx),0), COALESCE(SUM(tx),0) FROM usage "
                                     "WHERE substr(hour,1,10)>=?", (day_from,)).fetchone()
        return row[0], row[1]

    def has_any_usage(self):
        with self.lock: return self.conn.execute("SELECT 1 FROM usage LIMIT 1").fetchone() is not None

    def top_processes(self, day_from, limit=10):
        with self.lock:
            return self.conn.execute("SELECT name, SUM(rx), SUM(tx) FROM proc WHERE day>=? GROUP BY name "
                                      "ORDER BY SUM(rx)+SUM(tx) DESC LIMIT ?", (day_from, limit)).fetchall()

    def close(self):
        with self.lock: self.conn.close()


def usage_series(store, hours):
    data = store.hourly(hours[0], hours[-1])
    return [data.get(h, (0, 0)) for h in hours]


def daily_series(store, days):
    data = store.daily_totals(days)
    return [data[d] for d in days]


# ----------------------------------------------------------------- tray icon

def tray_labels(rate_rx, rate_tx, unit):
    if unit == "bits":
        return fmt_short(rate_rx * 8), fmt_short(rate_tx * 8)
    return fmt_short(rate_rx), fmt_short(rate_tx)


def _tray_font(size):
    try:
        return ImageFont.truetype("segoeuib.ttf", size)
    except Exception:
        return ImageFont.load_default()


def make_tray_image(down_text, up_text):
    img = Image.new("RGBA", (64, 64), (24, 26, 32, 255))
    draw = ImageDraw.Draw(img)
    if down_text == "0" and up_text == "0":
        draw.rounded_rectangle([16, 10, 29, 54], radius=6, fill=(74, 222, 128, 255))
        draw.rounded_rectangle([34, 28, 47, 54], radius=6, fill=(96, 165, 250, 255))
        return img
    length = max(len(down_text), len(up_text), 2)
    size = 21 if length >= 4 else 26 if length == 3 else 30
    font = _tray_font(size)
    draw.text((32, 17), down_text, font=font, fill=(74, 222, 128, 255), anchor="mm")
    draw.text((32, 47), up_text, font=font, fill=(96, 165, 250, 255), anchor="mm")
    return img


class IconCache:
    def __init__(self): self.last_key = None

    def image_for(self, down, up):
        key = (down, up)
        if key == self.last_key:
            return None
        self.last_key = key
        return make_tray_image(down, up)


# --------------------------------------------------------------------- Meter

class Meter:
    def __init__(self, config, store, counters_fn=None, now=time.monotonic, wall=time.time):
        self.config = config
        self.store = store
        self.now = now
        self.wall = wall
        self._counters_fn = counters_fn or (lambda: psutil.net_io_counters(pernic=True))
        self.lock = threading.Lock()
        self.rate_rx = self.rate_tx = self.peak_rx = self.peak_tx = 0.0
        self.session_rx = self.session_tx = 0
        self.session_start = wall()
        self.interfaces = []
        self.window_open = False
        self._quiet_since = self._prev = None
        self._pending_rx = self._pending_tx = 0
        self._last_flush = now()
        self._last_hour = self._hour_key()
        self._stop = threading.Event()
        self._listeners = []
        self._thread = None

    def add_listener(self, fn): self._listeners.append(fn)

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread: self._thread.join(timeout=2)
        self.flush_now()

    def set_window_open(self, is_open): self.window_open = is_open

    def session_seconds(self): return max(0, self.wall() - self.session_start)

    def reset_session(self):
        with self.lock:
            self.session_rx = self.session_tx = 0
            self.peak_rx = self.peak_tx = 0.0
            self.session_start = self.wall()

    def _hour_key(self): return time.strftime("%Y-%m-%d %H", time.localtime(self.wall()))

    def _read(self):
        raw = self._counters_fn()
        skip = [s.lower() for s in self.config["skip"]]
        total_rx = total_tx = 0
        names = []
        for name, c in raw.items():
            if any(s in name.lower() for s in skip):
                continue
            names.append(name)
            total_rx += c.bytes_recv
            total_tx += c.bytes_sent
        return total_rx, total_tx, sorted(names)

    def sample(self):
        t = self.now()
        rx, tx, names = self._read()
        self.interfaces = names
        if self._prev is not None:
            pt, prx, ptx = self._prev
            dt = t - pt
            if dt > 60:
                logging.info("sample skipped: gap > 60s, machine likely slept")
            elif rx < prx or tx < ptx:
                logging.info("sample skipped: counter reset detected")
            else:
                interval = max(dt, 0.001)
                drx, dtx = rx - prx, tx - ptx
                with self.lock:
                    self.rate_rx, self.rate_tx = drx / interval, dtx / interval
                    self.peak_rx = max(self.peak_rx, self.rate_rx)
                    self.peak_tx = max(self.peak_tx, self.rate_tx)
                    self.session_rx, self.session_tx = self.session_rx + drx, self.session_tx + dtx
                self._pending_rx, self._pending_tx = self._pending_rx + drx, self._pending_tx + dtx
                self._update_quiet(drx + dtx, t)
        self._prev = (t, rx, tx)
        self._maybe_flush(t)
        for cb in list(self._listeners):
            cb(self.rate_rx, self.rate_tx)
        return self.interval()

    def _update_quiet(self, bytes_delta, t):
        if bytes_delta < self.config["idle_bytes"]:
            if self._quiet_since is None:
                self._quiet_since = t
        else:
            self._quiet_since = None

    def is_quiet(self, t=None):
        if self._quiet_since is None:
            return False
        t = self.now() if t is None else t
        return (t - self._quiet_since) >= 30

    def mode(self):
        if self.window_open:
            return "open", self.config["poll_open"]
        if self.is_quiet():
            return "idle", self.config["poll_idle"]
        return "busy", self.config["poll_busy"]

    def interval(self): return self.mode()[1]

    def _maybe_flush(self, t):
        hour = self._hour_key()
        if hour != self._last_hour:
            self._flush(self._last_hour)
            self._last_hour = hour
        elif t - self._last_flush >= 60:
            self._flush(hour)

    def _flush(self, hour):
        if self._pending_rx or self._pending_tx:
            self.store.add_usage(hour, self._pending_rx, self._pending_tx)
            self._pending_rx = self._pending_tx = 0
        self._last_flush = self.now()

    def flush_now(self): self._flush(self._hour_key())

    def _run(self):
        while not self._stop.is_set():
            try:
                interval = self.sample()
            except Exception as e:
                logging.warning(f"sample failed: {e}")
                interval = self.config["poll_busy"]
            self._stop.wait(interval)


# --------------------------------------------------------------- ProcMonitor

class ProcMonitor:
    # Per-process breakdown (FR-501..507). Off by default: it needs an ETW
    # session, which needs administrator rights, and the Kernel-Network
    # provider emits one event per packet -- so the power budget in NFR-01
    # does not hold while this is on. The ETW machinery lives in etw.py and is
    # imported only when the feature is enabled (FR-507).

    FLUSH_SECONDS = 60
    NAME_CACHE_MAX = 512

    def __init__(self, store, session=None, now=time.monotonic, wall=time.time):
        self.store, self.now, self.wall = store, now, wall
        self.session = session
        self.enabled = False
        self.reason = "not started"
        self._names = {}
        self._pending = {}
        self._last_flush = now()

    def start(self):
        try:
            if self.session is None:
                import etw
                if not etw.is_admin():
                    raise PermissionError("needs administrator rights")
                self.session = etw.Session()
            self.session.start()
        except Exception as e:
            self.reason = str(e)
            logging.warning(f"process_monitor disabled: {e}")
            return False
        self.enabled = True
        self.reason = "on"
        return True

    def name_for(self, pid):
        name = self._names.get(pid)
        if name is None:
            try:
                name = psutil.Process(pid).name()
            except Exception:
                name = f"pid {pid}"
            if len(self._names) >= self.NAME_CACHE_MAX:
                self._names.clear()
            self._names[pid] = name
        return name

    def poll(self, *_):
        # Runs on the sampler thread. Drains ETW totals into memory; the
        # SQLite write happens once a minute, like Meter's own flush.
        if not self.enabled:
            return
        for pid, (rx, tx) in self.session.drain().items():
            slot = self._pending.setdefault(self.name_for(pid), [0, 0])
            slot[0] += rx
            slot[1] += tx
        if self.now() - self._last_flush >= self.FLUSH_SECONDS:
            self.flush()

    def flush(self):
        day = time.strftime("%Y-%m-%d", time.localtime(self.wall()))
        for name, (rx, tx) in self._pending.items():
            if rx or tx:
                self.store.add_proc(day, name, rx, tx)
        self._pending.clear()
        self._last_flush = self.now()

    def stop(self):
        if not self.enabled:
            return
        self.enabled = False
        try:
            self.session.stop()
        finally:
            self.flush()


# ----------------------------------------------------------------- autostart

AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def autostart_command():
    """The exact command Windows should launch at login (FR-210, FR-211).

    Frozen: Blip.exe is a standalone entry point, nothing else to pass.
    From source: prefer pythonw.exe beside the interpreter so no console
    window flashes at login, matching how the app is meant to be run.
    """
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    interpreter = pyw if pyw.exists() else exe
    return f'"{interpreter}" "{Path(__file__).resolve()}"'


def is_autostart_enabled():
    """Reads the registry directly rather than trusting a remembered flag, so
    the tray checkbox can never drift from what Windows will actually do."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY) as key:
            value, _ = winreg.QueryValueEx(key, APP_NAME)
        return value == autostart_command()
    except Exception:
        return False


def set_autostart(enabled):
    # HKEY_CURRENT_USER, not HKLM: no administrator rights needed (NFR-09).
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception as e:
        logging.warning(f"could not change auto-start setting: {e}")
        return False


def toggle_autostart():
    set_autostart(not is_autostart_enabled())


# -------------------------------------------------------------------- Tray

class Tray:
    def __init__(self, on_open, on_reset, on_open_folder, on_quit):
        self._cache = IconCache()
        self.icon = pystray.Icon(
            APP_NAME,
            make_tray_image("0", "0"),
            f"{APP_NAME} v{APP_VERSION}",
            menu=pystray.Menu(
                pystray.MenuItem("Open dashboard", lambda: on_open(), default=True),
                pystray.MenuItem("Reset session", lambda: on_reset()),
                pystray.MenuItem("Open data folder", lambda: on_open_folder()),
                pystray.MenuItem("Start with Windows", lambda: toggle_autostart(),
                                  checked=lambda item: is_autostart_enabled()),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Quit", lambda: on_quit()),
            ),
        )

    def update(self, rate_rx, rate_tx, unit):
        down, up = tray_labels(rate_rx, rate_tx, unit)
        image = self._cache.image_for(down, up)
        if image is not None:
            self.icon.icon = image
        self.icon.title = f"{APP_NAME} · ↓ {fmt_rate(rate_rx, unit)} · ↑ {fmt_rate(rate_tx, unit)}"

    def run(self): self.icon.run()

    def stop(self): self.icon.stop()


# ---------------------------------------------------------------- Dashboard

LIGHT = dict(bg="#F3F3F3", card="#FFFFFF", text="#1B1B1B", text2="#5D5D5D",
             down="#107C41", up="#1B5FBF", accent="#1B5FBF")
DARK = dict(bg="#202020", card="#2B2B2B", text="#FFFFFF", text2="#C5C5C5",
            down="#4ADE80", up="#60A5FA", accent="#60A5FA")

ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)
DWMWA_USE_IMMERSIVE_DARK_MODE = (20, 19)  # Win10 2004+, older builds
DWMWA_WINDOW_CORNER_PREFERENCE = 33       # Win11 22000+; ignored elsewhere
DWMWCP_ROUND = 2


def set_window_icon(root):
    """Windows falls back to Tk's own feather icon unless a real one is set
    (FR-318). .ico first for a crisp Windows title bar/taskbar icon; the PNGs
    are the cross-platform fallback iconphoto always understands."""
    ico = asset_path("blip.ico")
    try:
        if ico.exists():
            root.iconbitmap(default=str(ico))
    except Exception:
        pass
    try:
        imgs = [tk.PhotoImage(file=str(p)) for p in
                (asset_path(f"blip-{n}.png") for n in ICON_SIZES) if p.exists()]
        if imgs:
            root.iconphoto(True, *imgs)
            root._icon_images = imgs  # keep alive: Tk drops unreferenced PhotoImages
    except Exception:
        pass


def apply_windows_chrome(root, dark):
    """Native dark title bar + Windows 11 rounded corners via DWM (FR-319).
    A silent no-op on anything older, or off Windows entirely -- there is no
    good way to detect support other than trying and ignoring failure."""
    if os.name != "nt":
        return
    try:
        root.update_idletasks()  # realize the window so it has a real HWND
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        dwmapi = ctypes.windll.dwmapi
        flag = ctypes.c_int(1 if dark else 0)
        for attr in DWMWA_USE_IMMERSIVE_DARK_MODE:
            if dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(flag), ctypes.sizeof(flag)) == 0:
                break
        pref = ctypes.c_int(DWMWCP_ROUND)
        dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(pref), ctypes.sizeof(pref))
    except Exception as e:
        logging.debug(f"Windows chrome styling unavailable: {e}")


BAR_RADIUS = 4  # px, matches the 4px border-radius of bars in mockup.html


def round_bar(cv, x0, y0, x1, y1, fill, rounded=True):
    """Bar with rounded top corners and a flat base. The corners are traced as
    real arcs: Tk's smooth=True spline undershoots the radius by about half."""
    if y1 - y0 < 0.5:
        return None
    r = min(BAR_RADIUS, (x1 - x0) / 2, y1 - y0) if rounded else 0
    if r < 1:
        return cv.create_rectangle(x0, y0, x1, y1, fill=fill, width=0)
    steps = [math.radians(a) for a in range(0, 91, 15)]
    left = [(x0 + r - r * math.cos(a), y0 + r - r * math.sin(a)) for a in steps]
    right = [(x1 - r + r * math.sin(a), y0 + r - r * math.cos(a)) for a in steps]
    return cv.create_polygon([(x0, y1), *left, *right, (x1, y1)], fill=fill, width=0)


class Dashboard:
    def __init__(self, root, cfg, store, meter):
        self.root, self.cfg, self.store, self.meter = root, cfg, store, meter
        self.range_days = 1
        self.live = deque(maxlen=300)
        self.visible = False
        self._tick_job = self._refresh_job = None
        self._dark = self._detect_dark()
        self.pal = DARK if self._dark else LIGHT
        self._build()
        meter.add_listener(self._on_sample)

    def _section(self, text):
        p = self.pal
        tk.Label(self.frame, text=text, font=("Segoe UI", 11, "bold"), anchor="w",
                 bg=p["bg"], fg=p["text"]).pack(fill="x")

    def _canvas(self, height, draw_fn):
        cv = tk.Canvas(self.frame, height=height, highlightthickness=0, bg=self.pal["card"])
        cv.pack(fill="x", pady=(2, 12))
        cv.bind("<Configure>", lambda e: draw_fn())
        return cv

    def _build(self):
        p = self.pal
        r = self.root
        r.title(f"{APP_NAME} v{APP_VERSION}")
        r.geometry("620x720")
        r.protocol("WM_DELETE_WINDOW", self.hide)
        r.option_add("*Font", "{Segoe UI} 10")
        r.configure(bg=p["bg"])
        set_window_icon(r)
        apply_windows_chrome(r, self._dark)
        self.frame = tk.Frame(r, bg=p["bg"])
        self.frame.pack(fill="both", expand=True, padx=14, pady=14)

        kpis = tk.Frame(self.frame, bg=p["bg"])
        kpis.pack(fill="x")
        self.card_down = tk.Label(kpis, justify="left", anchor="w", font=("Segoe UI", 11), bg=p["bg"])
        self.card_up = tk.Label(kpis, justify="left", anchor="w", font=("Segoe UI", 11), bg=p["bg"])
        self.card_down.pack(side="left", expand=True, fill="x")
        self.card_up.pack(side="left", expand=True, fill="x")

        self.status_label = tk.Label(self.frame, anchor="w", bg=p["bg"], fg=p["text2"])
        self.status_label.pack(fill="x", pady=(8, 12))

        self._section("Live")
        self.live_canvas = self._canvas(140, self._draw_live)

        self._section("Usage summary")
        sumbar = tk.Frame(self.frame, bg=p["bg"])
        sumbar.pack(fill="x", pady=(2, 12))
        self.summary_labels = []
        for _ in RANGES:
            lbl = tk.Label(sumbar, justify="left", anchor="w", bg=p["bg"], fg=p["text2"])
            lbl.pack(side="left", expand=True, fill="x")
            self.summary_labels.append(lbl)

        head = tk.Frame(self.frame, bg=p["bg"])
        head.pack(fill="x")
        tk.Label(head, text="History", font=("Segoe UI", 11, "bold"), bg=p["bg"], fg=p["text"]).pack(side="left")
        selector = tk.Frame(head, bg=p["bg"])
        selector.pack(side="right")
        self.range_buttons = {}
        for label, days in RANGES:
            btn = tk.Button(selector, text=label, relief="flat", bd=0, padx=10, pady=3,
                            activeforeground="#FFFFFF", command=lambda d=days: self.set_range(d))
            btn.pack(side="left", padx=2)
            self.range_buttons[days] = btn
        self.hist_canvas = self._canvas(150, self._draw_history)

        self._section("Top processes")
        self.proc_label = tk.Label(self.frame, justify="left", anchor="nw", font=("Consolas", 9),
                                    bg=p["bg"], fg=p["text2"])
        self.proc_label.pack(fill="x")

        self._highlight_range()

    def _detect_dark(self):
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                  r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
        except Exception:
            return False

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.visible = True
        self.meter.set_window_open(True)
        self._update_kpis()
        self._refresh()
        if self._tick_job is None:
            self._tick()

    def hide(self):
        self.visible = False
        self.meter.set_window_open(False)
        for job in (self._tick_job, self._refresh_job):
            if job:
                self.root.after_cancel(job)
        self._tick_job = self._refresh_job = None
        self.root.withdraw()

    def _tick(self):
        self._update_kpis()
        self._draw_live()
        self._tick_job = self.root.after(1000, self._tick)

    def _refresh(self):
        self._update_summary()
        self._draw_history()
        self._update_procs()
        self._refresh_job = self.root.after(60000, self._refresh)

    def _on_sample(self, rx, tx): self.live.append((time.time(), rx, tx))

    def set_range(self, days):
        self.range_days = days
        self._highlight_range()
        self._draw_history()
        self._update_procs()

    def _highlight_range(self):
        # Windows 11 segmented-control look: a solid accent block for the
        # selected range instead of Tk's own sunken/raised relief (FR-317).
        p = self.pal
        for days, btn in self.range_buttons.items():
            sel = days == self.range_days
            btn.configure(bg=p["accent"] if sel else p["card"],
                          fg="#FFFFFF" if sel else p["text"],
                          activebackground=p["accent"])

    def _update_card(self, card, title, rate, peak, session, color):
        unit = self.cfg["unit"]
        card.configure(fg=color, text=f"{title}\n{fmt_rate(rate, unit)}\n"
                                       f"peak {fmt_rate(peak, unit)} · session {fmt_size(session)}")

    def _update_kpis(self):
        m = self.meter
        self._update_card(self.card_down, "▼ Download", m.rate_rx, m.peak_rx, m.session_rx, self.pal["down"])
        self._update_card(self.card_up, "▲ Upload", m.rate_tx, m.peak_tx, m.session_tx, self.pal["up"])
        mins = int(m.session_seconds() // 60)
        mode, secs = m.mode()
        ifaces = ", ".join(m.interfaces) or "none"
        self.status_label.configure(
            text=f"session {mins} min   total {fmt_size(m.session_rx + m.session_tx)}   "
                 f"{ifaces}   sampling every {secs}s ({mode})")

    def _update_summary(self):
        for (label, days), widget in zip(RANGES, self.summary_labels):
            rx, tx = self.store.total_since(days_back(days)[0])
            widget.configure(text=f"{label}\n{fmt_size(rx + tx)}")

    def _update_procs(self):
        pm = getattr(self, "proc_monitor", None)
        if not self.cfg["process_monitor"]:
            self.proc_label.configure(text="per-process totals are off - enable process_monitor in "
                                            "config.json (needs administrator rights, costs CPU)")
            return
        if pm is not None and not pm.enabled:
            self.proc_label.configure(text=f"per-process totals unavailable: {pm.reason}")
            return
        rows = self.store.top_processes(days_back(self.range_days)[0])
        if not rows:
            self.proc_label.configure(text="no per-process data yet")
            return
        lines = [f"{name:<22} down {fmt_size(rx):>9}  up {fmt_size(tx):>9}  total {fmt_size(rx + tx):>9}"
                 for name, rx, tx in rows]
        self.proc_label.configure(text="\n".join(lines))

    def _chart_dims(self, cv, ready, empty_msg):
        cv.delete("all")
        w, h = cv.winfo_width(), cv.winfo_height()
        if w < 2 or h < 2:
            return None
        if not ready:
            cv.create_text(w / 2, h / 2, text=empty_msg, fill=self.pal["text2"])
            return None
        return w, h

    def _axis_label(self, cv, w, pad, text):
        cv.create_text(w - pad, pad + 6, text=text, fill=self.pal["text2"], anchor="e")

    def _draw_live(self):
        cv = self.live_canvas
        dims = self._chart_dims(cv, len(self.live) >= 2, "collecting…")
        if not dims:
            return
        w, h = dims
        pad = 6
        top = nice_max(max(max(p[1], p[2]) for p in self.live))
        n = len(self.live)
        for idx, color in ((1, self.pal["down"]), (2, self.pal["up"])):
            pts = [(pad + i / max(n - 1, 1) * (w - 2 * pad),
                    h - pad - min(p[idx] / top, 1) * (h - 2 * pad)) for i, p in enumerate(self.live)]
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                cv.create_line(x1, y1, x2, y2, fill=color, width=2)
        self._axis_label(cv, w, pad, fmt_rate(top, self.cfg["unit"]))

    def _draw_history(self):
        cv = self.hist_canvas
        dims = self._chart_dims(cv, self.store.has_any_usage(), "no data yet")
        if not dims:
            return
        w, h = dims
        keys = hours_back(24) if self.range_days == 1 else days_back(self.range_days)
        data = usage_series(self.store, keys) if self.range_days == 1 else daily_series(self.store, keys)
        pad, foot = 6, 16
        top = nice_max(max((rx + tx for rx, tx in data), default=1))
        plot_h = h - pad - foot
        slot = (w - 2 * pad) / len(data)
        bar_w = max(1, min(slot * 0.7, 24))
        every = max(1, round(len(data) / 12))
        for i, (rx, tx) in enumerate(data):
            x, base = pad + slot * (i + 0.5), pad + plot_h
            dh, th = (rx / top) * plot_h, (tx / top) * plot_h
            x0, x1 = x - bar_w / 2, x + bar_w / 2
            round_bar(cv, x0, base - dh, x1, base, self.pal["down"], rounded=th < 1)
            round_bar(cv, x0, base - dh - th, x1, base - dh, self.pal["up"])
            if i % every == 0:
                cv.create_text(x, h - 6, text=keys[i][-2:], fill=self.pal["text2"], font=("Segoe UI", 7))
        self._axis_label(cv, w, pad, fmt_size(top))


# ------------------------------------------------------------------ logging

def setup_logging(log_path):
    handler = logging.handlers.RotatingFileHandler(log_path, maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)


# ----------------------------------------------------------------------- CLI

def print_report(store):
    for label, days in RANGES:
        day_from = days_back(days)[0]
        rx, tx = store.total_since(day_from)
        print(f"{label}: {fmt_size(rx + tx)} (down {fmt_size(rx)}, up {fmt_size(tx)})")


def run_headless(meter, seconds):
    meter.set_window_open(True)
    end = time.time() + seconds
    while time.time() < end:
        meter.sample()
        print(f"down {fmt_rate(meter.rate_rx, meter.config['unit'])}   "
              f"up {fmt_rate(meter.rate_tx, meter.config['unit'])}")
        time.sleep(1)
    meter.flush_now()


def run_app(cfg, store, meter):
    root = tk.Tk()
    root.withdraw()
    dash = Dashboard(root, cfg, store, meter)
    meter.start()

    proc_monitor = None
    if cfg["process_monitor"]:
        proc_monitor = ProcMonitor(store)
        if proc_monitor.start():
            meter.add_listener(proc_monitor.poll)
        dash.proc_monitor = proc_monitor

    tray_holder = {}

    def quit_app():
        logging.info("Blip stopping")
        meter.stop()
        if proc_monitor: proc_monitor.stop()
        store.close()
        tray = tray_holder.get("tray")
        if tray: tray.stop()
        root.after(0, root.destroy)

    if pystray is not None:
        try:
            tray = Tray(lambda: root.after(0, dash.show), meter.reset_session,
                         lambda: os.startfile(str(data_dir())), quit_app)
            tray_holder["tray"] = tray
            meter.add_listener(lambda rx, tx: tray.update(rx, tx, cfg["unit"]))
            threading.Thread(target=tray.run, daemon=True).start()
        except Exception as e:
            logging.warning(f"system tray unavailable, opening dashboard instead: {e}")
            root.after(0, dash.show)
    else:
        logging.warning("pystray not available, opening dashboard instead")
        root.after(0, dash.show)

    root.mainloop()


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="blip", description="Blip - Network Meter")
    parser.add_argument("--report", action="store_true", help="print usage summary and exit")
    parser.add_argument("--headless", type=int, metavar="SEC", help="print live rate for SEC seconds and exit")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {APP_VERSION}")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    d, note = resolve_data_dir()
    d.mkdir(parents=True, exist_ok=True)
    os.environ["BLIP_DATA_DIR"] = str(d)   # pin it: later data_dir() calls (tray's
                                            # "open data folder") must agree with this run
    setup_logging(d / "blip.log")
    if note:
        logging.warning(note)
    cfg = Config(d / "config.json")
    store = Store(d / "usage.db")

    if args.report:
        print_report(store)
        store.close()
        return

    if args.headless is not None:
        meter = Meter(cfg, store)
        run_headless(meter, args.headless)
        store.close()
        return

    logging.info("Blip starting")
    meter = Meter(cfg, store)
    run_app(cfg, store, meter)


if __name__ == "__main__":
    main()
