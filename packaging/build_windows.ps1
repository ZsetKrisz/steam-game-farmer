# Build Windows executables for Steam Game Farmer.
#
# Run this ON Windows, from a PowerShell prompt in the repository root:
#   powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
#
# The CLI executable is the reliable target. The GUI needs GTK4 + PyGObject
# for Windows, which are easiest to get from MSYS2 - see packaging\WINDOWS.md.

param(
    [switch]$SkipTests,
    [switch]$Gui
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not (Test-Path ".venv-win")) {
    py -3 -m venv .venv-win
}
& .\.venv-win\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install ".[dev]" pyinstaller

if (-not $SkipTests) {
    python -m pytest
}

# Shared flags: steam and gevent load modules dynamically, our package ships
# data files (translations, icons, manual).
$collect = @(
    "--collect-all", "steam",
    "--collect-submodules", "steam.protobufs",
    "--collect-all", "gevent",
    "--collect-all", "Cryptodome",
    "--collect-all", "vdf",
    "--collect-data", "steam_game_farmer",
    "--copy-metadata", "steam_game_farmer"
)

Write-Host "==> building the CLI executable"
pyinstaller --noconfirm --clean --onedir --console `
    --name steam-game-farmer @collect packaging\launcher_cli.py

if ($Gui) {
    Write-Host "==> building the Qt GUI executable"
    pyinstaller --noconfirm --clean --onedir --windowed `
        --name "Steam Game Farmer" @collect packaging\launcher_qt.py
}

Write-Host "==> done: dist\steam-game-farmer\steam-game-farmer.exe"
