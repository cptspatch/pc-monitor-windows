#!/usr/bin/env python3
"""Lightweight gaming PC monitor (Windows edition): samples CPU/GPU/RAM once a second
and serves a live dashboard page. Standard library HTTP server + psutil, with
CPU/GPU sensors from the bundled LibreHardwareMonitorLib (sensors.py) and game
FPS/frametimes from the bundled PresentMon (presentmon.py).

Normally started by app.py (the window), which also serves it to phones on the home
network when the installer's phone option is on (see phone.py). Standalone, for testing:
    runtime\\python\\python.exe app\\server.py [--host 0.0.0.0]
"""
import argparse
import ctypes
import json
import os
import queue
import re
import subprocess
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psutil

import limits
import phone
from alerts import Alerts
from presentmon import PresentMonTail
from sensors import Lhm

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                     # the extracted PC Monitor folder
RUNTIME = ROOT / "runtime"
ELEVATED_HINT = ("not running as admin: reinstall PC Monitor (run PC-Monitor-Setup.exe) "
                 "for CPU temps and FPS")
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(HERE))) / "PCMonitor"
INTERVAL = 1.0            # seconds between samples
FINE_LEN = 3600           # 1 h of 1 s samples
COARSE_EVERY = 10         # aggregate every 10 fine samples
COARSE_LEN = 8640         # 24 h of 10 s samples
# The app's version: build.sh writes APP_VER into app/VERSION
try:
    APP_VERSION = (HERE / "VERSION").read_text().strip() or None
except OSError:
    APP_VERSION = None
# Files the page loads by name: theme art (static/themes/) and theme fonts (static/fonts/)
ASSET_TYPES = {".png": "image/png", ".webp": "image/webp", ".jpg": "image/jpeg", ".svg": "image/svg+xml",
               ".woff2": "font/woff2"}


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def registry_cpu_name():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
    except (OSError, ImportError):
        return "CPU"


class _MemStatus(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [
        (n, ctypes.c_ulonglong) for n in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile",
                                          "ullAvailPageFile", "ullTotalVirtual", "ullAvailVirtual",
                                          "ullAvailExtendedVirtual")]


def pagefile_used_gb():
    """Page file in use, estimated as committed memory beyond physical RAM in use: used when
    psutil can't read the performance counter (disabled counters, Wine). 0 if unknown."""
    try:
        m = _MemStatus(dwLength=ctypes.sizeof(_MemStatus))
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            commit = m.ullTotalPageFile - m.ullAvailPageFile
            phys = m.ullTotalPhys - m.ullAvailPhys
            return round(max(0, commit - phys) / 2**30, 2)
    except (AttributeError, OSError):
        pass
    return 0.0


def power_plan():
    """Active Windows power plan name, e.g. 'Balanced' (shown where Linux showed the governor)."""
    try:
        out = subprocess.run(["powercfg", "/getactivescheme"], capture_output=True, text=True,
                             timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        if "(" in out:
            return out[out.rindex("(") + 1:out.rindex(")")].strip()
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


# ---------------------------------------------------------------- sampler
class Sampler(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True, name="sampler")
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.lhm = Lhm(RUNTIME / "lhm")
        self.fps = PresentMonTail(RUNTIME / "presentmon" / "PresentMon.exe",
                                  DATA_DIR / "presentmon.log")
        self.me = psutil.Process()
        self.fine = deque(maxlen=FINE_LEN)
        self.coarse = deque(maxlen=COARSE_LEN)
        self._bucket = []
        self.latest = None
        self.lock = threading.Lock()
        self.subscribers = set()
        self.plan = power_plan()
        self._stop = threading.Event()
        cpu_model = self.lhm.cpu_name or registry_cpu_name()
        gpu = self.lhm.gpu_static
        self.static = {
            "cpu_model": cpu_model,
            "cpu_temp_label": self.lhm.cpu_temp_label,
            "cores_logical": psutil.cpu_count(),
            "cores_physical": psutil.cpu_count(logical=False),
            "ram_total_gb": round(psutil.virtual_memory().total / 2**30, 1),
            "gpu": gpu,
            "started": time.time(),
            "interval": INTERVAL,
            "coarse_every": COARSE_EVERY,
            "platform": "windows",
            "version": APP_VERSION,
            "elevated": is_admin(),
            "elevated_hint": ELEVATED_HINT,
            "has_cpu_power": True,
            "swap_label": "Page file",
            # GPU vendor None (no GPU found): the GeForce limits, as in alerts.py's fallback
            "limits": limits.limits_for(cpu_model, None, gpu.get("vendor"), gpu.get("integrated", False),
                                        gpu.get("has_hotspot", False), None),
            "sensor_error": self.lhm.error,
        }
        self.alerts = Alerts(gpu.get("vram_total_gb"), self.static["limits"])
        psutil.cpu_percent(percpu=True)   # prime the counters
        self.me.cpu_percent()

    def _thread_freqs(self, core_clocks, n):
        """Spread per-core clocks over logical threads (2 threads per core with SMT)."""
        if core_clocks:
            k = len(core_clocks)
            return [core_clocks[min(k - 1, i * k // n)] for i in range(n)]
        f = psutil.cpu_freq()
        return [round(f.current)] * n if f else []

    def sample(self):
        per_core = psutil.cpu_percent(percpu=True)
        vm = psutil.virtual_memory()
        try:
            swap_gb = round(psutil.swap_memory().used / 2**30, 2)
        except (RuntimeError, OSError):   # fails if Windows performance counters are disabled
            swap_gb = pagefile_used_gb()
        cpu = self.lhm.read_cpu()
        with self.me.oneshot():
            own_cpu = self.me.cpu_percent()
            own_rss = self.me.memory_info().rss
        s = {
            "t": round(time.time(), 1),
            "cpu": {
                "util": round(sum(per_core) / len(per_core), 1),
                "max_core": max(per_core),
                "per_core": per_core,
                "freq": self._thread_freqs(cpu.get("core_clocks"), len(per_core)),
                "temp": cpu.get("temp"),
                "temps": cpu.get("temps", {}),
                "power_w": cpu.get("power_w"),
                "governor": self.plan,
                "load1": None,
            },
            "mem": {
                "used_gb": round((vm.total - vm.available) / 2**30, 2),
                "percent": vm.percent,
                "swap_used_gb": swap_gb,
            },
            "gpu": self.lhm.read_gpu(),
            "game": self.fps.poll(),
            "self": {"cpu": round(own_cpu, 2), "rss_mb": round(own_rss / 2**20, 1)},
        }
        s["alerts"] = self.alerts.update(s)
        return s

    @staticmethod
    def slim(s):
        """History rows: drop per-core arrays to keep history small."""
        c = s["cpu"]
        g = s["gpu"]
        return {
            "t": s["t"],
            "cpu_util": c["util"], "cpu_max_core": c["max_core"], "cpu_temp": c["temp"],
            "cpu_freq_max": max(c["freq"]) if c["freq"] else None,
            "cpu_power": c.get("power_w"),
            "gpu_util": g.get("util"), "gpu_temp": g.get("temp"), "gpu_hotspot": g.get("hotspot"),
            "gpu_vram": g.get("vram_used_gb"), "gpu_power": g.get("power_w"),
            "gpu_clock": g.get("clock_core"),
            "gpu_throttle": None,   # LHM reports no throttle reasons
            "ram_used": s["mem"]["used_gb"],
            "fps": s["game"].get("fps"),
            "ft_avg": s["game"].get("ft_avg"),
            "ft_max": s["game"].get("ft_max"),
        }

    def _aggregate(self, rows):
        out = {"t": rows[-1]["t"]}
        for k in rows[0]:
            if k == "t":
                continue
            vals = [r[k] for r in rows if r[k] is not None]
            if not vals:
                out[k] = None
            elif k in ("cpu_temp", "gpu_temp", "gpu_hotspot", "cpu_max_core", "gpu_throttle", "ft_max"):
                out[k] = max(vals)        # keep peaks visible when zoomed out
            else:
                out[k] = round(sum(vals) / len(vals), 2)
        return out

    def run(self):
        next_t = time.monotonic()
        last_plan = time.monotonic()
        while not self._stop.is_set():
            if time.monotonic() - last_plan > 60:
                self.plan = power_plan()
                last_plan = time.monotonic()
            try:
                s = self.sample()
            except Exception as e:   # never let one bad reading kill the service
                print(f"sample failed: {type(e).__name__}: {e}", flush=True)
                next_t += INTERVAL
                self._stop.wait(max(0, next_t - time.monotonic()))
                continue
            row = self.slim(s)
            with self.lock:
                self.latest = s
                self.fine.append(row)
                self._bucket.append(row)
                if len(self._bucket) >= COARSE_EVERY:
                    self.coarse.append(self._aggregate(self._bucket))
                    self._bucket = []
                subs = list(self.subscribers)
            s["row"] = row
            msg = json.dumps(s, separators=(",", ":"))
            for q in subs:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    pass
            next_t += INTERVAL
            if next_t < time.monotonic() - 5:   # woke from sleep: don't burst to catch up
                next_t = time.monotonic()
            self._stop.wait(max(0, next_t - time.monotonic()))

    def stop(self):
        self._stop.set()
        self.fps.stop()
        self.lhm.close()


# ---------------------------------------------------------------- http
class Handler(BaseHTTPRequestHandler):
    sampler: Sampler = None
    bound = ("127.0.0.1", 8765)   # (host, port) the server listens on, set by start()
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # keep quiet
        pass

    def _send(self, code, body, ctype):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path, _, qs = self.path.partition("?")
        s = self.sampler
        if path in ("/", "/index.html"):
            self._send(200, (HERE / "static" / "index.html").read_bytes(),
                       "text/html; charset=utf-8")
        elif path == "/api/static":
            self._send(200, json.dumps(s.static), "application/json")
        elif path == "/api/history":
            coarse = "res=coarse" in qs
            with s.lock:
                rows = list(s.coarse if coarse else s.fine)
            self._send(200, json.dumps(rows, separators=(",", ":")), "application/json")
        elif path == "/api/phone":
            self._send(200, json.dumps(phone.info(*self.bound)), "application/json")
        elif path == "/api/stream":
            self._stream()
        elif path == "/companion":   # optional picture for the status panel
            for ext, ctype in ((".png", "image/png"), (".webp", "image/webp"),
                               (".jpg", "image/jpeg"), (".jpeg", "image/jpeg")):
                f = HERE / "static" / ("companion" + ext)
                if f.is_file():
                    self._send(200, f.read_bytes(), ctype)
                    break
            else:
                self._send(404, "no companion image", "text/plain")
        elif path.startswith(("/themes/", "/fonts/")):
            self._asset(path)
        else:
            self._send(404, "not found", "text/plain")

    def _asset(self, path):
        """A theme's art or font: one plain file name in static/themes or static/fonts."""
        folder, _, name = path[1:].partition("/")
        ctype = ASSET_TYPES.get(Path(name).suffix.lower())
        f = HERE / "static" / folder / name
        if ctype and re.fullmatch(r"[A-Za-z0-9_-]+\.[a-z0-9]+", name) and f.is_file():
            self._send(200, f.read_bytes(), ctype)
        else:
            self._send(404, "not found", "text/plain")

    def _stream(self):
        q = queue.Queue(maxsize=5)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        with self.sampler.lock:
            self.sampler.subscribers.add(q)
            latest = self.sampler.latest
        try:
            if latest:
                self.wfile.write(f"data: {json.dumps(latest)}\n\n".encode())
                self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=15)
                    self.wfile.write(f"data: {msg}\n\n".encode())
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            with self.sampler.lock:
                self.sampler.subscribers.discard(q)
            self.close_connection = True


def lower_priority():
    """The game always wins CPU contention."""
    try:
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    except (AttributeError, psutil.Error):
        pass


def start(host="127.0.0.1", port=8765):
    """Start sampler + HTTP server threads. Returns (sampler, httpd, port)."""
    sampler = Sampler()
    sampler.start()
    Handler.sampler = sampler
    try:
        srv = ThreadingHTTPServer((host, port), Handler)
    except OSError:   # port taken by something else: let Windows pick one
        srv = ThreadingHTTPServer((host, 0), Handler)
    srv.daemon_threads = True
    Handler.bound = (host, srv.server_address[1])
    threading.Thread(target=srv.serve_forever, daemon=True, name="http").start()
    return sampler, srv, srv.server_address[1]


def main():
    ap = argparse.ArgumentParser(description="Gaming PC monitor")
    ap.add_argument("--host", default="127.0.0.1",
                    help="use 0.0.0.0 to view from other devices on your LAN")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    lower_priority()
    sampler, srv, port = start(args.host, args.port)
    print(f"PC dashboard on http://{'localhost' if args.host == '127.0.0.1' else args.host}:{port}")
    if not sampler.static["elevated"]:
        print("Not running as administrator: no CPU temperature/power and no FPS capture.")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        sampler.stop()


if __name__ == "__main__":
    main()
