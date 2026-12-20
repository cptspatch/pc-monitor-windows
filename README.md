# PC monitor: Windows edition

> Using Linux? Get **[PC Monitor for Linux](https://github.com/cptspatch/pc-monitor-linux)**.

Windows port of `../pc-dashboard` (the Linux version), built for a PC with an AMD CPU and an
AMD Radeon GPU. Same dashboard page and alerts. Sensors and FPS come from bundled tools,
and it ships as one self-contained installer: nothing else for the user to install.

**Download:** [PC-Monitor-Setup.exe](https://github.com/cptspatch/pc-monitor-windows/releases/latest/download/PC-Monitor-Setup.exe)
(newest release). Run it once; it upgrades an existing install in place.

![PC Monitor in the LCARS theme, AMD Ryzen + Radeon](docs/screenshots/lcars.png)

## Themes
24 looks, picked from **Theme** at the top right and remembered. Every theme is a pure
reskin: the panels never move. The version you're running shows after the title.

![All 24 themes](docs/screenshots/all-themes.png)

| Midnight | Daylight | GTA 6 Vice City |
|---|---|---|
| ![Midnight](docs/screenshots/midnight.png) | ![Daylight](docs/screenshots/daylight.png) | ![Vice City](docs/screenshots/vicecity.png) |

- **Originals:** Neon HUD, Hyperspace
- **Standard:** Midnight, Daylight, Slate Mono, OLED Black, High Contrast
- **Popular palettes:** Catppuccin Mocha, Tokyo Night, Nord, Gruvbox Dark
- **Franchise:** LCARS, Mass Effect, WoW Quest Log, FFXIV Aether
- **Games:** Counter-Strike, V Rising, Cyberpunk 2077, GTA 6 Vice City
- **Crew:** Crimson, Teal, Gold, Violet, Ice Blue

Fan themes, not affiliated with or endorsed by the games' makers. Screenshots show
made-up data from an AMD Ryzen 7 7800X3D + Radeon RX 7800 XT. Themes are made in the Linux
repo (see below).

## Shared with the Linux edition

Linux is the main edition. The dashboard page (`static/index.html`, `static/companion.png`,
the theme art in `static/themes/` and fonts in `static/fonts/`), `alerts.py`, `limits.py` and `phone.py` are written once, in
[pc-monitor-linux](https://github.com/cptspatch/pc-monitor-linux), and **this repo keeps no
copies**: `build.sh` downloads the Linux release named by `LINUX_VER` and copies them into
the package. Change them there, release Linux, then raise `LINUX_VER` here.

- The page reads everything that differs between PCs from this edition's `server.py`
  (`/api/static`, samples, history rows), as described in the Linux repo's `API.md`.
- Check a running data service against it with the Linux repo's
  `tools/check_api.py http://localhost:8765`.
- To try unreleased Linux changes: `LINUX_SRC=../pc-dashboard ./build.sh` (never for a
  release).
- Each edition has its own version number; the changelog says which Linux release each
  Windows release matches.

## Build the installer (on Linux)

    ./build.sh        # -> dist/PC-Monitor-Setup.exe (~18 MB); needs wine

Downloads are cached in `.build-cache/`. Component versions are pinned at the top of
`build.sh`; bump them there, and bump `APP_VER` for each release (and note it in
CHANGELOG.md). The installer is
compiled by Inno Setup (`windows/pcmonitor.iss`), which build.sh installs into its own
Wine prefix, `.build-cache/wine`. The user's instructions are in `windows/README.txt`
(installed as README.txt). The old zip + `Setup.cmd` approach is kept for reference in
`windows/old-zip-setup/` (unused).

## What's different from the Linux version

| | Linux | Windows |
|---|---|---|
| CPU/GPU sensors | hwmon + NVML | LibreHardwareMonitorLib.dll loaded with pythonnet (`sensors.py`) |
| FPS / frametimes | MangoHud CSV logs | PresentMon, started by the app, CSV over stdout (`presentmon.py`) |
| Window | GTK + WebKit | pywebview on Edge WebView2 (`app.py`) |
| Low priority | `nice 10` | below-normal priority class |
| GPU tile set | throttle reasons, power limit | AMD hot spot (junction) temp; CPU package power tile instead of "GPU clock limiters" |

- **Game detection:** the foreground app that has drawn at least 10 FPS for 3 seconds
  becomes the game. It stays the game while it keeps drawing, and the session ends 3 s
  after it stops. Browsers, launchers, Discord etc. are excluded (`NOT_GAMES`).
- **Admin rights:** CPU temperature and power (LibreHardwareMonitor through the PawnIO
  driver) and FPS (PresentMon's ETW trace) need admin. The installer (elevated once):
  - installs to `C:\Program Files\PC Monitor` (admin-only, so the elevated task can't
    be hijacked by editing its files);
  - installs or updates PawnIO silently;
  - registers the "PC Monitor" scheduled task (HighestAvailable, interactive token) for the
    signed-in user, through the Task Scheduler COM API, with `schtasks.exe` as fallback;
    optionally "PC Monitor (at sign-in)";
  - adds the Desktop and Start menu shortcuts. They run `launch.pyw`, which starts the
    task, so there's no UAC prompt.

  Uninstall (Apps & features) removes the tasks, shortcuts and settings, and asks about
  PawnIO. Without the task, launch.pyw falls back to a normal UAC prompt.
- **Phone viewing (2.0):** an installer checkbox sets
  `HKLM\SOFTWARE\PC Monitor\PhoneAccess` and adds a firewall rule (pythonw.exe, local
  subnet only). `app.py` then binds `0.0.0.0` instead of `127.0.0.1`, and `/api/phone`
  (`phone.py`) returns the PC's LAN addresses plus a QR code (segno, SVG) for the
  dashboard's Phone button. The page is read-only (GET only), so nothing can be changed
  from the phone. See CHANGELOG.md.
- **Thresholds** come from the shared `limits.py` (`limits_for`), sent to the page as
  `/api/static` "limits" and passed to `Alerts`. For a Radeon card and a 7800X3D:
  - GPU edge temperature: warn 80, critical 88 °C.
  - GPU hot spot: warn 100, critical 107 °C (Radeon throttles at 110).
  - CPU Tctl: warn 80, critical 87 °C (9 and 2 below the CPU's TjMax).
- **Logs** are on the Windows PC in `%LOCALAPPDATA%\PCMonitor\`:
  - `pcmonitor.log`: startup info and errors;
  - `presentmon.log`: PresentMon failures.

## Package layout

    C:\Program Files\PC Monitor\   (staged in dist/PC-Monitor/)
      README.txt, unins000.exe
      app/        server.py sensors.py presentmon.py app.py launch.pyw VERSION (from APP_VER)
                  + from Linux: alerts.py limits.py phone.py
                    static/ (index.html companion.png themes/ fonts/)
      runtime/    python/ (embeddable 3.14 + site-packages; python314._pth adds ..\..\app)
                  lhm/ (LibreHardwareMonitorLib + deps)  presentmon/PresentMon.exe
                  pawnio/PawnIO_setup.exe  pcmonitor.ico
      licenses/

## Testing without Windows

- Wine (with wine-mono) runs the bundled Python and `server.py`, and loads
  LibreHardwareMonitorLib. It has no real sensors, GPU or ETW, so readings are empty and
  PresentMon reports "access denied".

      WINEPREFIX=/tmp/pcmon-wine wine dist/PC-Monitor/runtime/python/python.exe dist/PC-Monitor/app/server.py

- The installer can be test-installed and uninstalled in a scratch prefix:

      WINEPREFIX=/tmp/pcmon-wine wine dist/PC-Monitor-Setup.exe /VERYSILENT "/LOG=C:\\inst.log"

  Wine has no Task Scheduler scripting and its schtasks lacks these options, so both
  task steps fail there (logged); everything else runs.
- The page can be checked on Linux with simulated sensors: run the built
  `dist/PC-Monitor/app/server.py` with `sensors.Lhm` / `presentmon.PresentMonTail`
  swapped for fakes (and `phone.enabled` stubbed: on Linux it reads the Linux setting),
  then open it in a browser.
- Not testable here: pywebview/WebView2, the scheduled task, the PawnIO
  install, real AMD sensor names and PresentMon capture. The first run on the real PC is
  the test; ask for `pcmonitor.log`.
