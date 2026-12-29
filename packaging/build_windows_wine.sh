#!/usr/bin/env bash
# Build the Windows Qt executable from Linux, using Wine.
#
#   packaging/build_windows_wine.sh
#
# Work files live in $WORK (default .build/wine, gitignored) so they survive
# /tmp cleanups. Needs wine and network access; the first run downloads a
# Windows Python and all dependencies (several minutes).
set -euo pipefail

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="${WORK:-$PROJECT/.build/wine}"
WINPY="$WORK/winpy"
PREFIX="$WORK/wineprefix"
PYURL="https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
VERSION="$("$PROJECT/.venv/bin/python" -c 'import steam_game_farmer; print(steam_game_farmer.__version__)')"
WHEEL_DIR="$WORK/wheels"

export WINEPREFIX="$PREFIX"
export WINEDEBUG="${WINEDEBUG:--all}"

mkdir -p "$WORK" "$WINPY" "$WHEEL_DIR"

if [ ! -x "$WINPY/python.exe" ]; then
    echo "==> windows python"
    cd "$WINPY"
    curl -sL --max-time 300 -o python.zip "$PYURL"
    unzip -q -o python.zip
    sed -i 's/#import site/import site/' python312._pth

    echo "==> pip"
    curl -sL --max-time 60 -o get-pip.py https://bootstrap.pypa.io/get-pip.py
    wineboot -u > /dev/null 2>&1 || true
    wine python.exe get-pip.py --no-warn-script-location
    wine python.exe -m pip install --no-warn-script-location setuptools wheel
fi

echo "==> project wheel"
cd "$PROJECT"
"$PROJECT/.venv/bin/pip" wheel --quiet --no-deps -w "$WHEEL_DIR" .

echo "==> dependencies"
WIN_WHEEL_DIR="Z:\\$(echo "$WHEEL_DIR" | sed 's|^/||; s|/|\\\\|g')"
wine "$WINPY/python.exe" -m pip install --no-warn-script-location \
    --no-build-isolation --force-reinstall --no-deps \
    "$WIN_WHEEL_DIR\\steam_game_farmer-$VERSION-py3-none-any.whl" \
    pyinstaller PySide6-Essentials shiboken6 pywin32-ctypes pefile altgraph

echo "==> pyinstaller"
WIN_PROJECT="Z:\\$(echo "$PROJECT" | sed 's|^/||; s|/|\\\\|g')"
WIN_WORK="Z:\\$(echo "$WORK" | sed 's|^/||; s|/|\\\\|g')"
rm -rf "$PROJECT/dist/Steam Game Farmer"
wine "$WINPY/python.exe" -m PyInstaller --noconfirm --clean --onedir --windowed \
    --name "Steam Game Farmer" \
    --distpath "$WIN_PROJECT\\dist" \
    --workpath "$WIN_WORK\\pyi\\build" \
    --specpath "$WIN_WORK\\pyi" \
    --collect-all steam --collect-submodules steam.protobufs \
    --collect-all gevent --collect-all Cryptodome --collect-all vdf \
    --collect-data steam_game_farmer \
    "$WIN_PROJECT\\packaging\\launcher_qt.py"

echo "==> zip"
cd "$PROJECT/dist"
rm -f "SteamGameFarmer-$VERSION-win64.zip"
zip -qr "SteamGameFarmer-$VERSION-win64.zip" "Steam Game Farmer"
ls -lh "SteamGameFarmer-$VERSION-win64.zip"
