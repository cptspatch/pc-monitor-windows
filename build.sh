#!/usr/bin/env bash
# Builds dist/PC-Monitor-Setup.exe on Linux: a self-contained Windows installer
# (embedded Python + libraries, LibreHardwareMonitorLib, PresentMon, PawnIO setup),
# compiled with Inno Setup running under Wine (installed into .build-cache/wine).
# Downloads are cached in .build-cache/. Bump the versions below to update a component.
#
# The dashboard page, alerts, limits and phone code are shared with the Linux edition and
# come from its tagged release LINUX_VER (github.com/cptspatch/pc-monitor-linux); this
# repo keeps no copies. To test unreleased Linux changes: LINUX_SRC=../pc-dashboard ./build.sh
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

APP_VER=2.2.0         # bump for each release you send out
LINUX_VER=1.2.0       # Linux release whose dashboard page this build ships
SHARED=(static/index.html static/companion.png alerts.py phone.py limits.py)
SHARED_DIRS=(static/themes static/fonts)   # theme art (.webp) and fonts (.woff2, OFL.txt)
PY_VER=3.14.11
LHM_VER=0.9.6
PM_VER=2.6.1
PAWNIO_VER=2.2.0
INNO_VER=6.7.4
# Windows wheels (pinned; pure Python except psutil and cffi)
WHEELS=(psutil==7.2.2 pywebview==6.2.1 pythonnet==3.2.1 clr_loader==0.3.1 cffi==2.1.1
        pycparser==3.12 bottle==0.13.5 typing_extensions==4.16.0
        segno==1.6.6)   # segno: QR code for the phone view (2.0)
SDISTS=(proxy_tools==0.1.0)   # no wheel on PyPI: built here (pure Python)

CACHE=.build-cache
OUT=dist/PC-Monitor
PYTAG=${PY_VER%.*}; PYTAG=${PYTAG/./}          # 314
mkdir -p "$CACHE"

fetch() {   # url file
    if [ ! -s "$CACHE/$2" ]; then
        echo "  downloading $2"
        curl -fsSL -o "$CACHE/$2.part" "$1"
        mv "$CACHE/$2.part" "$CACHE/$2"
    fi
}

echo "== downloads"
fetch "https://www.python.org/ftp/python/$PY_VER/python-$PY_VER-embed-amd64.zip" "python-$PY_VER-embed-amd64.zip"
fetch "https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases/download/v$LHM_VER/LibreHardwareMonitor.zip" "LibreHardwareMonitor-$LHM_VER.zip"
fetch "https://github.com/GameTechDev/PresentMon/releases/download/v$PM_VER/PresentMon-$PM_VER-x64.exe" "PresentMon-$PM_VER-x64.exe"
fetch "https://github.com/namazso/PawnIO.Setup/releases/download/$PAWNIO_VER/PawnIO_setup.exe" "PawnIO_setup-$PAWNIO_VER.exe"
fetch "https://raw.githubusercontent.com/LibreHardwareMonitor/LibreHardwareMonitor/v$LHM_VER/LICENSE" "LICENSE-LibreHardwareMonitor.txt"
fetch "https://raw.githubusercontent.com/GameTechDev/PresentMon/v$PM_VER/LICENSE.txt" "LICENSE-PresentMon.txt"
fetch "https://raw.githubusercontent.com/namazso/PawnIO/master/COPYING" "LICENSE-PawnIO.txt"
fetch "https://github.com/cptspatch/pc-monitor-linux/archive/refs/tags/v$LINUX_VER.tar.gz" "pc-monitor-linux-$LINUX_VER.tar.gz"
fetch "https://github.com/jrsoftware/issrc/releases/download/is-${INNO_VER//./_}/innosetup-$INNO_VER.exe" "innosetup-$INNO_VER.exe"

command -v wine >/dev/null || { echo "wine is needed to run the Inno Setup compiler"; exit 1; }
export WINEPREFIX="$PWD/$CACHE/wine" WINEDEBUG=-all
ISCC="$WINEPREFIX/drive_c/iscc-$INNO_VER/ISCC.exe"
if [ ! -f "$ISCC" ]; then
    echo "  installing Inno Setup $INNO_VER into $WINEPREFIX"
    wine "$CACHE/innosetup-$INNO_VER.exe" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER \
        "/DIR=C:\\iscc-$INNO_VER" >/dev/null 2>&1
    [ -f "$ISCC" ] || { echo "Inno Setup install failed"; exit 1; }
fi

if [ ! -x "$CACHE/venv/bin/pip" ]; then python3 -m venv "$CACHE/venv"; fi
PIP="$CACHE/venv/bin/pip"
WHL="$CACHE/wheels-$PYTAG"
mkdir -p "$WHL"
"$PIP" download -q --no-deps --only-binary=:all: --platform win_amd64 \
    --python-version "$PYTAG" --implementation cp -d "$WHL" "${WHEELS[@]}"
"$PIP" wheel -q --no-deps -w "$WHL" "${SDISTS[@]}"

echo "== assembling $OUT"
rm -rf "$OUT" dist/PC-Monitor-Windows.zip dist/PC-Monitor-Setup.exe
mkdir -p "$OUT"/{app/static,runtime/python,runtime/lhm,runtime/presentmon,runtime/pawnio,licenses}

# app: this edition's own files, then the shared ones from the Linux edition
cp server.py sensors.py presentmon.py app.py launch.pyw "$OUT/app/"
if [ -n "${LINUX_SRC:-}" ]; then
    SHARED_FROM=$LINUX_SRC
    echo "  shared files from $LINUX_SRC (testing only: release builds use Linux $LINUX_VER)"
else
    SHARED_FROM="$CACHE/pc-monitor-linux-$LINUX_VER"
    rm -rf "$SHARED_FROM"
    tar -xzf "$CACHE/pc-monitor-linux-$LINUX_VER.tar.gz" -C "$CACHE"
fi
for f in "${SHARED[@]}"; do
    [ -f "$SHARED_FROM/$f" ] || { echo "missing shared file $f in $SHARED_FROM"; exit 1; }
    cp "$SHARED_FROM/$f" "$OUT/app/$f"
done
for d in "${SHARED_DIRS[@]}"; do
    [ -d "$SHARED_FROM/$d" ] || { echo "missing shared folder $d in $SHARED_FROM"; exit 1; }
    cp -r "$SHARED_FROM/$d" "$OUT/app/$d"
done
printf '%s\n' "$APP_VER" > "$OUT/app/VERSION"   # shown in the page header (server.py)

# python: embeddable distribution + wheels unpacked into Lib\site-packages
PYDIR="$OUT/runtime/python"
unzip -q "$CACHE/python-$PY_VER-embed-amd64.zip" -d "$PYDIR"
SITE="$PYDIR/Lib/site-packages"
mkdir -p "$SITE"
for w in "$WHL"/*.whl; do unzip -q -o "$w" -d "$SITE"; done
# drop pywebview's non-Windows libraries. Keep ALL runtimes/win-*: edgechromium.py adds
# win-arm64, win-x64 and win-x86 to Path at import and fails if any one is missing.
rm -f "$SITE"/webview/lib/{pywebview-android.jar,WebBrowserInterop.x86.dll}
rm -rf "$SITE"/webview/lib/{runtimes/linux*,runtimes/osx*} 2>/dev/null || true
find "$SITE" -name __pycache__ -prune -exec rm -rf {} +
# ._pth decides sys.path for embedded Python (the script's own folder is NOT added)
printf 'python%s.zip\r\n.\r\nLib\\site-packages\r\n..\\..\\app\r\nimport site\r\n' "$PYTAG" > "$PYDIR/python$PYTAG._pth"

# LibreHardwareMonitor: the library and its dependencies, not the GUI
unzip -q -o "$CACHE/LibreHardwareMonitor-$LHM_VER.zip" '*.dll' -d "$OUT/runtime/lhm"
find "$OUT/runtime/lhm" -mindepth 1 -type d -exec rm -rf {} +   # GUI translations
rm -f "$OUT"/runtime/lhm/{Aga.Controls,OxyPlot,OxyPlot.WindowsForms,Microsoft.Win32.TaskScheduler}.dll

cp "$CACHE/PresentMon-$PM_VER-x64.exe" "$OUT/runtime/presentmon/PresentMon.exe"
cp "$CACHE/PawnIO_setup-$PAWNIO_VER.exe" "$OUT/runtime/pawnio/PawnIO_setup.exe"
printf '%s\r\n' "$PAWNIO_VER" > "$OUT/runtime/pawnio/version.txt"

# icon and readme (Windows line endings); the installer does the setup
cp windows/pcmonitor.ico "$OUT/runtime/"
sed 's/\r*$/\r/' windows/README.txt > "$OUT/README.txt"

# licenses
cp "$CACHE"/LICENSE-*.txt "$OUT/licenses/"
cp "$PYDIR/LICENSE.txt" "$OUT/licenses/LICENSE-Python.txt"
cp "$OUT/app/static/fonts/OFL.txt" "$OUT/licenses/LICENSE-theme-fonts-OFL.txt"
for d in "$SITE"/*.dist-info; do
    name=$(basename "$d" .dist-info)
    for l in "$d"/LICENSE* "$d"/licenses/*; do
        [ -f "$l" ] && cp "$l" "$OUT/licenses/LICENSE-${name%%-*}-$(basename "$l")" || true
    done
done

# sanity checks
for f in python.exe pythonw.exe "python$PYTAG.zip"; do [ -f "$PYDIR/$f" ] || { echo "missing $f"; exit 1; }; done
for f in "$SITE/_cffi_backend.cp$PYTAG-win_amd64.pyd" "$SITE/pythonnet/runtime/Python.Runtime.dll" \
         "$SITE/psutil" "$SITE/webview" "$SITE/segno" "$OUT/app/phone.py" "$OUT/app/VERSION" \
         "$OUT/app/static/themes/lcars.webp" "$OUT/app/static/fonts/rajdhani-600.woff2" "$OUT/runtime/lhm/LibreHardwareMonitorLib.dll" \
         "$SITE"/webview/lib/runtimes/{win-arm64,win-x64,win-x86}/native/WebView2Loader.dll; do
    [ -e "$f" ] || { echo "missing $f"; exit 1; }
done

echo "== compiling installer"
wine "$ISCC" /Q "/DAppVer=$APP_VER" "/DPawnVer=$PAWNIO_VER" "/DSrc=$(winepath -w "$OUT")" \
    "/O$(winepath -w dist)" "$(winepath -w windows/pcmonitor.iss)"
[ -s dist/PC-Monitor-Setup.exe ] || { echo "installer was not created"; exit 1; }
echo "== done: dist/PC-Monitor-Setup.exe ($(du -h dist/PC-Monitor-Setup.exe | cut -f1)), installed size $(du -sh "$OUT" | cut -f1)"
