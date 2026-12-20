"""PC Monitor for Windows: the dashboard in its own window (pywebview on Edge WebView2,
which is built into Windows 10/11), with the data service running in the same process.

Started by the "PC Monitor" scheduled task that the installer creates (runs elevated, no
UAC prompt), through launch.pyw. Closing the window stops everything, PresentMon too.
Errors go to %LOCALAPPDATA%\\PCMonitor\\pcmonitor.log.
"""
import argparse
import ctypes
import os
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(HERE))) / "PCMonitor"
TITLE = "PC Monitor"
APP_ID = "local.PCMonitor"
MUTEX = "Local\\PCMonitor.SingleInstance"


def setup_logging():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    log = DATA_DIR / "pcmonitor.log"
    try:
        if log.stat().st_size > 1 << 20:
            log.replace(log.with_suffix(".old.log"))
    except OSError:
        pass
    f = open(log, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = f   # pythonw has no console
    print(f"\n==== {time.ctime()} start (python {sys.version.split()[0]})")


def find_window():
    return ctypes.windll.user32.FindWindowW(None, TITLE)


def bring_to_front(hwnd):
    u = ctypes.windll.user32
    u.ShowWindow(hwnd, 9)   # SW_RESTORE
    u.SetForegroundWindow(hwnd)


def already_running():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    already_running.handle = k32.CreateMutexW(None, False, MUTEX)   # held until exit
    return ctypes.get_last_error() == 183   # ERROR_ALREADY_EXISTS


def set_window_icon(win):
    ico = ROOT / "runtime" / "pcmonitor.ico"
    try:   # the WinForms form behind the pywebview window
        hwnd = win.native.Handle.ToInt64()
    except Exception:
        hwnd = find_window()
    if not hwnd or not ico.is_file():
        return
    u = ctypes.windll.user32
    u.LoadImageW.restype = ctypes.c_void_p
    for size, which in ((16, 0), (32, 1)):   # ICON_SMALL, ICON_BIG
        h = u.LoadImageW(None, str(ico), 1, size, size, 0x10)   # IMAGE_ICON, LR_LOADFROMFILE
        if h:
            u.SendMessageW(hwnd, 0x80, which, ctypes.c_void_p(h))   # WM_SETICON


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minimized", action="store_true", help="start minimized to the taskbar")
    ap.add_argument("--host", default=None,
                    help="default: 0.0.0.0 if the installer's phone option is on, else 127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()

    if already_running():
        hwnd = find_window()
        if hwnd:
            bring_to_front(hwnd)
        return
    setup_logging()
    try:   # own taskbar button and icon instead of being grouped with Python
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (AttributeError, OSError):
        pass

    import phone
    import server
    server.lower_priority()
    host = args.host or ("0.0.0.0" if phone.enabled() else "127.0.0.1")
    sampler, srv, port = server.start(host, args.port)
    print(f"elevated={sampler.static['elevated']} sensor_error={sampler.static['sensor_error']} "
          f"cpu={sampler.static['cpu_model']} gpu={sampler.static['gpu']}")
    print(f"serving on {host}:{port}" + (f" (phone: {phone.lan_addresses()})" if host != "127.0.0.1" else ""))

    import webview
    # alert beeps must play without a click first
    os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
                          "--autoplay-policy=no-user-gesture-required")
    w, h = 1600, 1000
    try:
        scr = webview.screens[0]
        w, h = min(w, int(scr.width * 0.92)), min(h, int(scr.height * 0.88))
    except Exception:
        pass
    win = webview.create_window(TITLE, f"http://localhost:{port}/", width=w, height=h,
                                min_size=(900, 600), background_color="#07111b",
                                minimized=args.minimized, text_select=True)
    win.events.shown += lambda: set_window_icon(win)
    try:
        webview.start(gui="edgechromium", private_mode=False,
                      storage_path=str(DATA_DIR / "webview"))   # keeps theme/sound choices
    finally:
        print(f"{time.ctime()} window closed, stopping")
        sampler.stop()
        srv.shutdown()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        try:
            ctypes.windll.user32.MessageBoxW(
                None, "PC Monitor could not start.\n\n" + traceback.format_exc()[-1500:]
                + f"\n\nLog: {DATA_DIR / 'pcmonitor.log'}", TITLE, 0x10)
        except Exception:
            pass
    os._exit(0)   # don't wait on .NET / helper threads
