# Windows

Steam Game Farmer is developed and tested on Linux. The Windows port is
structured so the core (Steam connection, idling engine, CLI) is portable,
while the GUI depends on GTK4 being available.

## CLI (recommended, straightforward)

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install .
steam-game-farmer --username your_account
```

All dependencies (`steam`, `gevent`, `requests`, `beautifulsoup4`, `wsproto`,
`protobuf`, `pycryptodomex`) ship Windows wheels, so no compiler is needed.

To build a standalone executable without a Python install:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
```

This runs the tests and creates `dist\steam-game-farmer\steam-game-farmer.exe`
(PyInstaller, one directory).

## GUI (Qt - recommended on Windows)

The Qt frontend needs nothing but a pip wheel:

```powershell
pip install ".[qt]"
steam-game-farmer-qt
```

It provides login (password/cookies/saved session), the game list, game time
boost, blacklist, options, statistics, the manual and a system tray icon with
notifications.

## GUI (GTK4)

GTK4 itself runs on Windows, but Python bindings (PyGObject) are only
maintained through MSYS2. The usual setup:

1. Install [MSYS2](https://www.msys2.org/) and open a "UCRT64" shell.
2. `pacman -S mingw-w64-ucrt-x86_64-python mingw-w64-ucrt-x86_64-python-gobject mingw-w64-ucrt-x86_64-gtk4`
3. `cd /path/to/steam-game-farmer && python -m pip install .`
4. `steam-game-farmer-gui`

Known limitations versus Linux:

- **No tray icon**: the tray is a Linux D-Bus (StatusNotifierItem) feature,
  so on Windows it is skipped and "Close to tray" simply quits.
- **No desktop notifications**: GNotification is not implemented on Windows;
  session results still appear in the log.
- The terminal ANSI colours are enabled via the Windows console API.

## Testing the Windows build from Linux (Wine)

Wine can run a real Windows Python, which is enough to smoke-test the CLI and
the test suite without a Windows machine:

```sh
# 1. A Windows Python (embeddable package) into a Wine prefix
mkdir -p /tmp/winpy && cd /tmp/winpy
curl -LO https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip
unzip python-3.12.10-embed-amd64.zip
sed -i 's/#import site/import site/' python312._pth

# 2. pip inside Wine
export WINEPREFIX=/tmp/wineprefix WINEDEBUG=-all
curl -LO https://bootstrap.pypa.io/get-pip.py
wine python.exe get-pip.py
wine python.exe -m pip install setuptools wheel

# 3. The project (build the wheel on Linux first) and the test tools
wine python.exe -m pip install --no-build-isolation \
    "Z:\\tmp\\steam_game_farmer-0.9-py3-none-any.whl" pytest

# 4. Run the suite against the source tree
wine python.exe -m pytest "Z:\\path\\to\\steam-game-farmer\\tests"
```

The GTK-dependent tests skip automatically because PyGObject is not
installed. Caveats: Wine is not Windows (filesystem, console and process
behaviour differ), and the GUI, tray and notifications cannot be tested this
way - they need a real Windows machine (or MSYS2).

## Notes

- Configuration lives in `%APPDATA%\steam-game-farmer\`.
- The WebSocket Steam connection, login (password, cookies, saved session)
  and the idling logic are platform independent.
