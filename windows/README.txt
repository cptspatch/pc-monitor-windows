PC MONITOR
==========
A lightweight dashboard to keep open on a second screen while you play: CPU and GPU usage,
temperatures (including the Radeon hot spot), power, clocks, VRAM, RAM, per-thread CPU load,
and the game's FPS, frametimes and 1% / 0.1% lows, with history. It beeps and shows a
banner if something gets too hot or memory runs out.

Everything it needs is included. Nothing else to download or install.


INSTALLING (about a minute)
---------------------------
1. Double-click PC-Monitor-Setup.exe.
   - If Windows says "Windows protected your PC", click "More info" > "Run anyway".
   - Click "Yes" when Windows asks for administrator rights. This is the only time.
2. Click Next / Install / Finish. Tick "Start automatically when I sign in" if you want.
3. From now on, open "PC Monitor" from the Desktop or the Start menu. No more prompts.

Why admin rights? Reading the CPU temperature and capturing frame times both need them.
The installer creates a Windows scheduled task that starts PC Monitor with those rights,
so the shortcut doesn't have to ask each time. It also installs PawnIO, a small signed
driver (the same one LibreHardwareMonitor and FanControl use) that reads the CPU sensors.

Updating: just run a newer PC-Monitor-Setup.exe. It replaces the old version.


USING IT
--------
- Start a game; its FPS shows up after a few seconds. The game is whichever app is in the
  foreground and drawing frames. It stays tracked if you alt-tab to the dashboard.
- Theme dropdown in the top right; Sound sets which alerts beep.
- "Data" shows recent readings as a table. Ranges: 5 min / 15 min / 1 h / whole session.
- Closing the window stops everything.

View it on your phone instead (same Wi-Fi): open a Command Prompt and run
    "C:\Program Files\PC Monitor\runtime\python\python.exe" "C:\Program Files\PC Monitor\app\server.py" --host 0.0.0.0
then browse to http://<this PC's IP address>:8765 . Allow it through the firewall if asked.


IF SOMETHING'S WRONG
--------------------
- No CPU temperature or FPS, and the header says "not running as admin":
  run PC-Monitor-Setup.exe again, then open PC Monitor from its shortcut.
- Anything else: send the log files. Press Win+R, paste  %LOCALAPPDATA%\PCMonitor  and
  press Enter; send pcmonitor.log (and pcmonitor.old.log, presentmon.log if there).


REMOVING IT
-----------
Settings > Apps > Installed apps > PC Monitor > Uninstall. It removes the task, shortcuts
and saved settings, and asks whether to remove the PawnIO driver too.


WHAT'S INSIDE (all free and open source; licenses in C:\Program Files\PC Monitor\licenses)
-------------
- Python 3.14 (embedded)               - LibreHardwareMonitorLib (MPL-2.0): CPU/GPU sensors
- PresentMon by Intel (MIT): FPS        - PawnIO (GPL-2.0): driver for the CPU sensors
- pywebview, pythonnet, psutil, cffi, bottle, proxy_tools, typing_extensions (BSD/MIT)
