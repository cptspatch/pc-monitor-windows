# Changelog

## 3.0.0 (ideas, not started)

Nothing yet.

## 2.2.0 (2026-12-20)

**Dashboard from Linux 1.2.0: 24 themes.** Pick one in the Theme list or step through them
with ‹ ›. Some have their own art at the bottom right; click it to change her look. The
app's version now shows in the header ("v2.2.0").

Data service (`server.py`): serves `/themes/<file>` and `/fonts/<file>` (one plain file
name, 404 otherwise), and `/api/static` has `version`. build.sh copies Linux
`static/themes/` and `static/fonts/` into the package and writes `app/VERSION` from
`APP_VER`. The fonts' license (SIL OFL) goes into `licenses/`. Passes the Linux
`tools/check_api.py`. README: screenshots of the themes with simulated AMD data
(`docs/screenshots/`).

## 2.1.0 (2026-12-20)

**Dashboard from Linux 1.1.0.** The page, alerts, limits and phone code now come from the
Linux edition's release (`LINUX_VER` in build.sh) instead of a copy kept here.

What changes for Windows users (the page looks the same on a Radeon PC):
- Alert temperatures fit the PC's parts (`limits.py`): the same as 2.0 for a Radeon card
  and a 7800X3D; other Ryzen and Intel CPUs get limits from their own TjMax, and an
  NVIDIA card gets 78/83 °C. The hot spot chart line, tile and alert appear only when the
  card reports a hot spot.
- "Page file" use always shows a number, even when Windows' performance counters are off.

Data service (`server.py`, `sensors.py`): `/api/static` has `cpu_temp_label`,
`has_cpu_power`, `swap_label`, `elevated_hint`, `limits`, and in `gpu`: lower-case
`vendor`, `integrated`, `has_hotspot`, `has_throttle`. Samples send `gpu.throttle` and
`gpu.pstate` as null; rows have `gpu_throttle` (null). Passes the Linux
`tools/check_api.py`. README: screenshots of the themes with simulated AMD data
(`docs/screenshots/`).

## 2.0.0 (2026-12-20)

Theme: **view the dashboard on your phone over Wi-Fi.** Nothing else goes into 2.0;
new ideas wait for 3.0.

- Installer: new checkbox "Let me view PC Monitor on my phone (same Wi-Fi)", ticked by
  default. It sets `HKLM\SOFTWARE\PC Monitor\PhoneAccess` and adds the Windows Firewall
  rule "PC Monitor (phone access)": PC Monitor's pythonw.exe only, TCP, devices on the
  local subnet only, any network profile (home PCs are often set to "Public").
  Unticking it on a reinstall turns phone viewing off and removes the rule.
- App: serves the dashboard on the home network when that setting is on (`phone.py`);
  the window itself is unchanged. One copy runs, with full data (CPU temps and FPS
  included), unlike the old "run server.py by hand" instructions.
- Dashboard: new **Phone** button with a QR code (segno) and the address to type.
  It explains what to do if phone viewing is off or the PC has no network.
- Phone-width layout: the header wraps instead of running off the screen.
- Start menu: "PC Monitor - Read me" shortcut. README has a new phone section.
- Upgrades from 1.0.0 in place: keeps settings and the sign-in choice; the new phone
  checkbox starts ticked.

## 1.0.0 (2026-12-20)

First release as a single installer (`PC-Monitor-Setup.exe`, Inno Setup), replacing
the zip + Setup.cmd package that antivirus flagged.
