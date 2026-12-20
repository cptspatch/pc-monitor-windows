"""What the PC Monitor shortcuts run (with pythonw, so no console window flashes).

- Already open: bring the window to the front.
- Setup has been run: start the "PC Monitor" scheduled task, which runs app.py with
  admin rights and no UAC prompt.
- Otherwise: start app.py with a normal UAC prompt.
"""
import ctypes
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASK = "PC Monitor"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

u = ctypes.windll.user32
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.OpenMutexW.restype = ctypes.c_void_p
# app.py holds this mutex while it runs. Opening another (elevated) process's mutex can be
# refused (access denied, 5), which still means it exists.
if k32.OpenMutexW(0x00100000, False, "Local\\PCMonitor.SingleInstance") or ctypes.get_last_error() == 5:
    hwnd = u.FindWindowW(None, "PC Monitor")
    if hwnd:
        u.ShowWindow(hwnd, 9)   # SW_RESTORE
        u.SetForegroundWindow(hwnd)
    sys.exit()

extra = sys.argv[1:]
if not extra and subprocess.run(["schtasks", "/run", "/tn", TASK], capture_output=True,
                                creationflags=NO_WINDOW).returncode == 0:
    sys.exit()

# No task (Setup not run) or extra arguments: elevate directly.
args = " ".join(f'"{a}"' for a in [str(HERE / "app.py"), *extra])
pythonw = Path(sys.executable).with_name("pythonw.exe")
r = ctypes.windll.shell32.ShellExecuteW(None, "runas", str(pythonw), args, str(HERE), 1)
if r <= 32:   # user said No to the prompt: run without admin (no CPU temps / FPS)
    subprocess.Popen([str(pythonw), str(HERE / "app.py"), *extra], cwd=HERE, creationflags=NO_WINDOW)
