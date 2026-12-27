#!/usr/bin/env bash
# Build a self-contained AppImage of Steam Game Farmer.
set -euo pipefail

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="${WORK:-/tmp/opencode/appimage}"
APPDIR="$WORK/AppDir"
APPIMAGETOOL="$WORK/squashfs-root/AppRun"
PYVER="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
SYSTEM_STDLIB="/usr/lib/python$PYVER"
OUT="$WORK/Steam_Game_Farmer-x86_64.AppImage"

echo "==> project: $PROJECT (python $PYVER)"

rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/lib" "$APPDIR/usr/share"

echo "==> python interpreter and standard library"
cp /usr/bin/python3.14 "$APPDIR/usr/bin/python3.14"
mkdir -p "$APPDIR/usr/lib/python$PYVER"
rsync -a \
    --exclude 'site-packages' --exclude 'dist-packages' \
    --exclude 'test' --exclude '__pycache__' \
    --exclude 'tkinter' --exclude 'idlelib' --exclude 'ensurepip' \
    --exclude 'lib2to3' --exclude 'pydoc_data' --exclude 'turtledemo' \
    "$SYSTEM_STDLIB/" "$APPDIR/usr/lib/python$PYVER/"

echo "==> application and dependencies"
"$PROJECT/.venv/bin/pip" install --quiet --no-compile \
    --target "$APPDIR/usr/lib/python$PYVER/site-packages" "$PROJECT"

echo "==> PyGObject (system package)"
cp -r /usr/lib/python$PYVER/site-packages/gi \
    "$APPDIR/usr/lib/python$PYVER/site-packages/"

echo "==> shared libraries"
collect_libs() {
    ldd "$1" 2>/dev/null | awk '/=> \//{print $3}' || true
}

LIBS=()
for binary in "$APPDIR/usr/bin/python3.14" /usr/lib/libgtk-4.so.1 \
    /usr/lib/libgirepository-2.0.so.0 /usr/lib/libgdk_pixbuf-2.0.so.0 \
    "$APPDIR/usr/lib/python$PYVER/site-packages"/gi/_gi*.so \
    "$APPDIR/usr/lib/python$PYVER/site-packages"/gevent/*.so; do
    [ -e "$binary" ] || continue
    while IFS= read -r lib; do LIBS+=("$lib"); done < <(collect_libs "$binary")
done

# also everything GTK's own modules link against
for module in /usr/lib/gtk-4.0/*/*.so /usr/lib/gdk-pixbuf-2.0/*/loaders/*.so; do
    [ -e "$module" ] || continue
    while IFS= read -r lib; do LIBS+=("$lib"); done < <(collect_libs "$module")
done

# transitive closure
seen=" "
queue=("${LIBS[@]}")
while [ ${#queue[@]} -gt 0 ]; do
    lib="${queue[0]}"
    queue=("${queue[@]:1}")
    case "$seen" in *" $lib "*) continue ;; esac
    seen="$seen$lib "
    while IFS= read -r dep; do queue+=("$dep"); done < <(collect_libs "$lib")
done

EXCLUDE='^(linux-vdso|ld-linux|libc\.|libm\.|libdl\.|libpthread\.|librt\.|libresolv\.|libutil\.|libgcc_s\.)'
for lib in $seen; do
    name="$(basename "$lib")"
    if [[ "$name" =~ $EXCLUDE ]]; then continue; fi
    cp -L "$lib" "$APPDIR/usr/lib/$name"
done

echo "==> GI typelibs, schemas, icon theme"
cp -r /usr/lib/girepository-1.0 "$APPDIR/usr/lib/"
mkdir -p "$APPDIR/usr/share/glib-2.0"
cp -r /usr/share/glib-2.0/schemas "$APPDIR/usr/share/glib-2.0/"
mkdir -p "$APPDIR/usr/share/icons"
cp -r /usr/share/icons/Adwaita "$APPDIR/usr/share/icons/"
cp -r /usr/share/icons/hicolor "$APPDIR/usr/share/icons/"

echo "==> GTK modules and pixbuf loaders"
mkdir -p "$APPDIR/usr/lib/gtk-4.0" "$APPDIR/usr/lib/gdk-pixbuf-2.0"
cp -r /usr/lib/gtk-4.0/* "$APPDIR/usr/lib/gtk-4.0/" 2>/dev/null || true
cp -r /usr/lib/gdk-pixbuf-2.0/* "$APPDIR/usr/lib/gdk-pixbuf-2.0/" 2>/dev/null || true

echo "==> application icon, desktop file and AppRun"
install -D -m 755 "$PROJECT/steam_game_farmer/data/icons/hicolor/512x512/apps/steam-game-farmer.png" \
    "$APPDIR/steam-game-farmer.png"
cat > "$APPDIR/steam-game-farmer.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Steam Game Farmer
GenericName=Steam Card Farmer
Comment=Farm Steam trading card drops
Exec=steam-game-farmer
Icon=steam-game-farmer
Terminal=false
Categories=Game;Utility;
DESKTOP

cat > "$APPDIR/AppRun" <<'APPRUN'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
export PYTHONHOME="$HERE/usr"
export PYTHONPATH="$HERE/usr/lib/python3.14:$HERE/usr/lib/python3.14/site-packages"
export LD_LIBRARY_PATH="$HERE/usr/lib:${LD_LIBRARY_PATH:-}"
export XDG_DATA_DIRS="$HERE/usr/share:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
export GI_TYPELIB_PATH="$HERE/usr/lib/girepository-1.0:${GI_TYPELIB_PATH:-}"
export GSETTINGS_SCHEMA_DIR="$HERE/usr/share/glib-2.0/schemas"
if [ "$1" = "--cli" ]; then
    shift
    exec "$HERE/usr/bin/python3.14" -m steam_game_farmer.cli "$@"
fi
exec "$HERE/usr/bin/python3.14" -m steam_game_farmer.gui "$@"
APPRUN
chmod +x "$APPDIR/AppRun"

echo "==> AppImage"
ARCH=x86_64 "$APPIMAGETOOL" --no-appstream "$APPDIR" "$OUT"
echo "==> built: $OUT"
