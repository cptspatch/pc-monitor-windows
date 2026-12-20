"""Game FPS and frametimes on Windows through PresentMon (bundled, MIT, by Intel; works
with any GPU).

PresentMon traces every app's Present() calls with ETW and writes one CSV row per frame
to stdout. A reader thread tallies frametimes per process; once a second poll() picks
the game and returns this second's FPS / average / slowest frame, plus whole-session
average and 1% / 0.1% lows from a frametime histogram (same output as the Linux
MangoHud reader, so the dashboard page is unchanged).

Which process is "the game": the foreground app, once it has drawn at least
MIN_FPS frames a second for STREAK_S seconds in a row. It stays the game while it keeps
drawing (even alt-tabbed); the session ends END_AFTER_S seconds after it stops.

Needs admin rights (or the 'Performance Log Users' group). PresentMon is put in a job
object, so Windows kills it if this process dies, however it dies.
"""
import ctypes
import subprocess
import threading
import time
from collections import deque
from ctypes import wintypes
from pathlib import Path

BIN_MS = 0.05            # histogram resolution
MAX_MS = 250.0           # anything slower lands in the last bin
NBINS = int(MAX_MS / BIN_MS) + 1
MIN_FPS = 10
STREAK_S = 3
END_AFTER_S = 3
SESSION = "PCMonitor"

# Apps that draw frames but are not games. Excluded from capture (less work for
# PresentMon) and never picked as the game.
NOT_GAMES = {
    "dwm.exe", "explorer.exe", "msedgewebview2.exe", "python.exe", "pythonw.exe",
    "searchhost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe",
    "textinputhost.exe", "applicationframehost.exe", "lockapp.exe", "widgets.exe",
    "chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "opera_gx.exe", "brave.exe",
    "vivaldi.exe", "discord.exe", "steam.exe", "steamwebhelper.exe", "epicgameslauncher.exe",
    "epicwebhelper.exe", "eadesktop.exe", "battle.net.exe", "galaxyclient.exe", "upc.exe",
    "radeonsoftware.exe", "amdrsserv.exe", "amdrssrcext.exe", "obs64.exe", "spotify.exe",
    "code.exe", "windowsterminal.exe", "nvidia overlay.exe", "gamebar.exe",
    "xboxgamebarwidgets.exe", "teams.exe", "ms-teams.exe", "slack.exe", "vlc.exe",
}
FT_COLUMNS = ("msbetweenpresents", "msbetweenappstart", "frametime")

# Tried in order until one produces CSV: the trimmed-down capture first, then plainer
# ones in case a future PresentMon drops or renames a flag.
ARG_VARIANTS = [
    ["--v1_metrics", "--no_track_input", "--no_track_gpu", "--no_track_display"],
    ["--v1_metrics"],
    [],
]

user32 = ctypes.WinDLL("user32") if hasattr(ctypes, "WinDLL") else None


def foreground_pid():
    if not user32:
        return None
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value or None


# ---------------------------------------------------------------- kill-on-close job
class _BasicLimits(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD)]


class _IoCounters(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint64) for n in ("Read", "Write", "Other", "ReadB", "WriteB", "OtherB")]


class _ExtLimits(ctypes.Structure):
    _fields_ = [("Basic", _BasicLimits), ("Io", _IoCounters), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]


def kill_on_close_job():
    """A job object that kills its processes when our last handle to it closes."""
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = k32.CreateJobObjectW(None, None)
        info = _ExtLimits()
        info.Basic.LimitFlags = 0x2000   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            return None
        return lambda proc: k32.AssignProcessToJobObject(job, int(proc._handle))
    except (AttributeError, OSError):
        return None


# ---------------------------------------------------------------- reader
class PresentMonTail:
    def __init__(self, exe: Path, log_path: Path = None):
        self.exe = Path(exe)
        self.log_path = log_path
        self.lock = threading.Lock()
        self.sec = {}             # pid -> [app, [frametimes]] since the last poll
        self.proc = None
        self.error = None
        self.running = False
        self._stop = False
        self._assign = kill_on_close_job()
        self.streak = {}          # pid -> consecutive seconds as a drawing foreground app
        self.last_game = None
        self._reset(None, None)
        if self.exe.is_file():
            threading.Thread(target=self._run, daemon=True, name="presentmon").start()
        else:
            self.error = f"PresentMon not found at {self.exe}"

    def _reset(self, pid, app):
        self.pid = pid
        self.game = app[:-4] if app and app.lower().endswith(".exe") else app
        self.started = time.time() if pid else None
        self.last_frame_t = time.time()
        self.hist = [0] * NBINS
        self.frames = 0
        self.ft_sum = 0.0
        self.worst = 0.0

    # -------------------------------------------------- PresentMon process
    def _cmd(self, extra):
        cmd = [str(self.exe), "--output_stdout", "--no_console_stats",
               "--session_name", SESSION, "--stop_existing_session", *extra]
        for name in sorted(NOT_GAMES):
            cmd += ["--exclude", name]
        return cmd

    def _run(self):
        variant, backoff = 0, 5
        while not self._stop:
            result = self._capture(ARG_VARIANTS[variant])
            self.running = False
            if self._stop:
                return
            if result == "rejected" and variant < len(ARG_VARIANTS) - 1:
                variant += 1          # flags or output not understood: try a plainer command line
                continue
            if result == "ok":
                backoff = 5           # it ran fine for a while: retry quickly
            time.sleep(backoff)       # crashed or no rights: retry, slowly
            backoff = min(backoff * 2, 120)

    def _capture(self, extra):
        stderr_tail = deque(maxlen=20)
        try:
            # NORMAL priority on purpose: this app runs below normal, and an ETW consumer
            # that falls behind loses frames (FPS would read low). Its own CPU use is tiny.
            self.proc = subprocess.Popen(
                self._cmd(extra), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | 0x20)  # NORMAL_PRIORITY_CLASS
        except OSError as e:
            self.error = f"could not start PresentMon: {e}"
            return "failed"
        if self._assign:
            self._assign(self.proc)
        err_reader = threading.Thread(
            target=lambda: [stderr_tail.append(l.decode(errors="replace").strip()) for l in self.proc.stderr],
            daemon=True)
        err_reader.start()
        cols = None
        result = "failed"
        for line in self.proc.stdout:
            if cols is None:
                low = [c.strip().lower() for c in line.decode(errors="replace").split(",")]
                if "application" in low and "processid" in low:
                    ft = next((low.index(n) for n in FT_COLUMNS if n in low), None)
                    if ft is None:
                        self.error = "PresentMon output has no frametime column"
                        result = "rejected"
                        self.proc.kill()
                        break
                    cols = (low.index("application"), low.index("processid"), ft)
                    need = max(cols)
                    result = "ok"
                    self.running = True
                    self.error = None
                continue
            parts = line.split(b",")
            if len(parts) <= need:
                continue
            try:
                pid = int(parts[cols[1]])
                ft = float(parts[cols[2]])
            except ValueError:
                continue
            if ft <= 0:
                continue
            with self.lock:
                e = self.sec.get(pid)
                if e is None:
                    e = self.sec[pid] = [parts[cols[0]].decode(errors="replace"), []]
                e[1].append(ft)
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        err_reader.join(timeout=2)
        if result == "failed" and any("unrecognized option" in l or "invalid" in l.lower()
                                      for l in stderr_tail):
            result = "rejected"
        if not self._stop:
            msg = " | ".join(l for l in stderr_tail if l)[-300:]
            self.error = ("PresentMon stopped" + (f": {msg}" if msg else "")
                          + f" (exit {self.proc.returncode})")
            if self.log_path:
                try:
                    with open(self.log_path, "a", encoding="utf-8") as f:
                        f.write(f"{time.ctime()} {self.error} args={extra}\n")
                except OSError:
                    pass
        return result

    def stop(self):
        self._stop = True
        if self.proc and self.proc.poll() is None:
            self.proc.kill()

    # -------------------------------------------------- once a second
    def _percentile_ms(self, frac):
        if not self.frames:
            return None
        target = self.frames * frac
        acc = 0
        for i in range(NBINS - 1, -1, -1):
            acc += self.hist[i]
            if acc >= target:
                return (i + 0.5) * BIN_MS
        return None

    def _session_summary(self):
        p99, p999 = self._percentile_ms(0.01), self._percentile_ms(0.001)
        return {
            "game": self.game,
            "started": self.started,
            "frames": self.frames,
            "avg_fps": round(self.frames / self.ft_sum * 1000, 1) if self.ft_sum else None,
            "low1_fps": round(1000 / p99, 1) if p99 else None,
            "low01_fps": round(1000 / p999, 1) if p999 else None,
            "worst_ms": round(self.worst, 1) if self.frames else None,
        }

    def _end_session(self, now):
        if self.pid and self.frames:
            self.last_game = {**self._session_summary(), "ended": now}
        self._reset(None, None)

    def poll(self):
        now = time.time()
        with self.lock:
            sec, self.sec = self.sec, {}

        # who is the game?
        fg = foreground_pid()
        for pid in list(self.streak):
            if pid != fg:
                del self.streak[pid]
        if fg in sec and fg != self.pid and sec[fg][0].lower() not in NOT_GAMES:
            fts = sec[fg][1]
            fps = len(fts) / sum(fts) * 1000 if fts else 0
            self.streak[fg] = self.streak.get(fg, 0) + 1 if fps >= MIN_FPS else 0
            if self.streak[fg] >= STREAK_S:
                self._end_session(now)
                self._reset(fg, sec[fg][0])
                self.streak.pop(fg, None)

        out = {"active": False, "last_game": self.last_game,
               "capture": "on" if self.running else "off", "capture_error": self.error}
        if self.pid is None:
            return out
        fts = sec.get(self.pid, [None, []])[1]
        if fts:
            self.last_frame_t = now
        elif now - self.last_frame_t > END_AFTER_S:
            self._end_session(now)
            out["last_game"] = self.last_game
            return out

        n = len(fts)
        s = sum(fts)
        mx = max(fts) if fts else 0.0
        for ft in fts:
            self.hist[min(NBINS - 1, int(ft / BIN_MS))] += 1
        self.frames += n
        self.ft_sum += s
        self.worst = max(self.worst, mx)
        out.update(self._session_summary())
        out.update({
            "active": True,
            "fps": round(n / s * 1000, 1) if s else None,
            "ft_avg": round(s / n, 2) if n else None,
            "ft_max": round(mx, 2) if n else None,
        })
        return out
