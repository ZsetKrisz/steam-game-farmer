#!/usr/bin/env bash
# Build a self-contained AppImage of Steam Game Farmer.
#
# Needs: appimagetool extracted at $WORK/squashfs-root (it bundles mksquashfs),
# rsync, and GTK4/GI installed for the running Python.
set -euo pipefail

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="${WORK:-/tmp/opencode/appimage}"
APPDIR="$WORK/AppDir"
APPIMAGETOOL="$WORK/squashfs-root/AppRun"
OUT="$WORK/Steam_Game_Farmer-x86_64.AppImage"

PYTHON_BIN="$(command -v python3)"
PYVER="$("$PYTHON_BIN" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
PYNAME="python$PYVER"
SYSTEM_STDLIB="$("$PYTHON_BIN" -c 'import sysconfig; print(sysconfig.get_path("stdlib"))')"
SITE_PACKAGES="$APPDIR/usr/lib/python$PYVER/site-packages"

echo "==> project: $PROJECT (python $PYVER from $PYTHON_BIN)"

find_lib() {
    # find_lib <soname> -> first 64-bit path from the linker cache.
    # (awk reads everything: exiting early would SIGPIPE ldconfig.)
    ldconfig -p 2>/dev/null | awk -v name="$1" '$1 == name && /x86-64/ { found = $NF } END { if (found) print found }'
}

GTK_LIB="$(find_lib libgtk-4.so.1)"
GIREPO_LIB="$(find_lib libgirepository-2.0.so.0)"
if [ -z "$GIREPO_LIB" ]; then GIREPO_LIB="$(find_lib libgirepository-1.0.so.1)"; fi
PIXBUF_LIB="$(find_lib libgdk_pixbuf-2.0.so.0)"
[ -n "$GTK_LIB" ] || { echo "GTK4 is not installed" >&2; exit 1; }

TYPELIB_DIR="$(pkg-config --variable=typelibdir gobject-introspection-1.0 2>/dev/null || true)"
[ -n "$TYPELIB_DIR" ] || TYPELIB_DIR="$(dirname "$(find /usr/lib -name 'Gtk-4.0.typelib' 2>/dev/null | head -1)")"
GTK_MODULE_DIR="$(pkg-config --variable=libdir gtk4 2>/dev/null || echo /usr/lib)/gtk-4.0"
PIXBUF_MODULE_DIR="$(pkg-config --variable=gdk_pixbuf_moduledir gdk-pixbuf-2.0 2>/dev/null || echo "")"
PIXBUF_CACHE="$(pkg-config --variable=gdk_pixbuf_cache_file gdk-pixbuf-2.0 2>/dev/null || echo "")"

rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/lib" "$APPDIR/usr/share"

echo "==> python interpreter and standard library"
cp "$PYTHON_BIN" "$APPDIR/usr/bin/$PYNAME"
rsync -a \
    --exclude 'site-packages' --exclude 'dist-packages' \
    --exclude 'test' --exclude '__pycache__' \
    --exclude 'tkinter' --exclude 'idlelib' --exclude 'ensurepip' \
    --exclude 'lib2to3' --exclude 'pydoc_data' --exclude 'turtledemo' \
    "$SYSTEM_STDLIB/" "$APPDIR/usr/lib/python$PYVER/"

echo "==> application and dependencies"
"$PROJECT/.venv/bin/pip" install --quiet --no-compile --target "$SITE_PACKAGES" "$PROJECT"

echo "==> PyGObject (system package)"
if [ -d "$SYSTEM_STDLIB/site-packages/gi" ]; then
    cp -r "$SYSTEM_STDLIB/site-packages/gi" "$SITE_PACKAGES/"
elif [ -d "/usr/lib/python3/dist-packages/gi" ]; then
    cp -r /usr/lib/python3/dist-packages/gi "$SITE_PACKAGES/"
else
    echo "warning: PyGObject (gi) not found - the GUI will not run from this AppImage" >&2
fi

echo "==> shared libraries"
LIBS=()
collect() {
    [ -e "$1" ] || return 0
    while IFS= read -r lib; do LIBS+=("$lib"); done < <(ldd "$1" 2>/dev/null | awk '/=> \//{print $3}')
}
collect "$APPDIR/usr/bin/$PYNAME"
collect "$GTK_LIB"
collect "$GIREPO_LIB"
collect "$PIXBUF_LIB"
for binary in "$SITE_PACKAGES"/gi/_gi*.so "$SITE_PACKAGES"/gevent/*.so; do
    collect "$binary"
done
for module in "$GTK_MODULE_DIR"/*/*.so "$PIXBUF_MODULE_DIR"/*.so; do
    collect "$module"
done

# transitive closure
seen=" "
queue=("${LIBS[@]}")
while [ ${#queue[@]} -gt 0 ]; do
    lib="${queue[0]}"
    queue=("${queue[@]:1}")
    case "$seen" in *" $lib "*) continue ;; esac
    seen="$seen$lib "
    while IFS= read -r dep; do queue+=("$dep"); done < <(ldd "$lib" 2>/dev/null | awk '/=> \//{print $3}')
done

EXCLUDE='^(linux-vdso|ld-linux|libc\\.|libm\\.|libdl\\.|libpthread\\.|librt\\.|libresolv\\.|libutil\\.|libgcc_s\\.)'
for lib in $seen; do
    name="$(basename "$lib")"
    if [[ "$name" =~ $EXCLUDE ]]; then continue; fi
    cp -L "$lib" "$APPDIR/usr/lib/$name"
done

echo "==> GI typelibs, schemas, icon theme"
[ -d "$TYPELIB_DIR" ] && cp -r "$TYPELIB_DIR" "$APPDIR/usr/lib/girepository-1.0"
mkdir -p "$APPDIR/usr/share/glib-2.0"
cp -r /usr/share/glib-2.0/schemas "$APPDIR/usr/share/glib-2.0/" 2>/dev/null || true
mkdir -p "$APPDIR/usr/share/icons"
cp -r /usr/share/icons/Adwaita "$APPDIR/usr/share/icons/" 2>/dev/null || true
cp -r /usr/share/icons/hicolor "$APPDIR/usr/share/icons/" 2>/dev/null || true

echo "==> GTK modules and pixbuf loaders"
mkdir -p "$APPDIR/usr/lib/gtk-4.0" "$APPDIR/usr/lib/gdk-pixbuf-2.0"
cp -r "$GTK_MODULE_DIR"/* "$APPDIR/usr/lib/gtk-4.0/" 2>/dev/null || true
if [ -n "$PIXBUF_MODULE_DIR" ]; then
    mkdir -p "$APPDIR/usr/lib/gdk-pixbuf-2.0/$(basename "$(dirname "$PIXBUF_MODULE_DIR")")/$(basename "$PIXBUF_MODULE_DIR")"
    cp -r "$PIXBUF_MODULE_DIR"/* "$APPDIR/usr/lib/gdk-pixbuf-2.0/$(basename "$(dirname "$PIXBUF_MODULE_DIR")")/$(basename "$PIXBUF_MODULE_DIR")/" 2>/dev/null || true
    [ -n "$PIXBUF_CACHE" ] && cp "$PIXBUF_CACHE" "$APPDIR/usr/lib/gdk-pixbuf-2.0/$(basename "$(dirname "$PIXBUF_MODULE_DIR")")/loaders.cache" 2>/dev/null || true
fi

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

cat > "$APPDIR/AppRun" <<APPRUN
#!/bin/sh
HERE="\$(dirname "\$(readlink -f "\$0")")"
export PYTHONHOME="\$HERE/usr"
export PYTHONPATH="\$HERE/usr/lib/python$PYVER:\$HERE/usr/lib/python$PYVER/site-packages"
export LD_LIBRARY_PATH="\$HERE/usr/lib:\${LD_LIBRARY_PATH:-}"
export XDG_DATA_DIRS="\$HERE/usr/share:\${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
export GI_TYPELIB_PATH="\$HERE/usr/lib/girepository-1.0:\${GI_TYPELIB_PATH:-}"
export GSETTINGS_SCHEMA_DIR="\$HERE/usr/share/glib-2.0/schemas"
if [ "\$1" = "--cli" ]; then
    shift
    exec "\$HERE/usr/bin/$PYNAME" -m steam_game_farmer.cli "\$@"
fi
exec "\$HERE/usr/bin/$PYNAME" -m steam_game_farmer.gui "\$@"
APPRUN
chmod +x "$APPDIR/AppRun"

echo "==> AppImage"
ARCH=x86_64 "$APPIMAGETOOL" --no-appstream "$APPDIR" "$OUT"
echo "==> built: $OUT"
