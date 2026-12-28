#!/usr/bin/env bash
# Collect Umbra and its libraries in dist/Umbra. Runs in the UCRT64 shell of MSYS2.
set -euo pipefail
cd "$(dirname "$0")/.."
root=$MINGW_PREFIX
out=$PWD/dist/Umbra
rm -rf dist; mkdir -p "$out"/{app,bin,lib,share}

cp -r ./*.py ./*.svg umbra-dark.xml LICENSE VERSION templates "$out/app/"
rm "$out"/app/{test_engine,make_previews}.py

python=$(basename "$(ls -d "$root"/lib/python3.*[0-9])")
cp -r "$root/lib/$python" "$out/lib/"
(cd "$out/lib/$python"; rm -rf test idlelib tkinter turtledemo ensurepip lib2to3 config-* site-packages lib-dynload/_tkinter* lib-dynload/_test*)
mkdir "$out/lib/$python/site-packages"
cp -r "$root/lib/$python/site-packages"/{gi,cairo} "$out/lib/$python/site-packages/"

cp -r "$root/lib/girepository-1.0" "$root/lib/gdk-pixbuf-2.0" "$out/lib/"
mkdir -p "$out/lib/evince/4/backends"
cp "$root"/lib/evince/4/backends/{libpdfdocument.dll,pdfdocument.evince-backend} "$out/lib/evince/4/backends/"
mkdir -p "$out/share/glib-2.0" "$out/share/icons" "$out/etc"
cp -r "$root/share/glib-2.0/schemas" "$out/share/glib-2.0/"
cp -r "$root/share/gtksourceview-4" "$root/share/fontconfig" "$out/share/"
cp -r "$root"/share/icons/{Adwaita,hicolor} "$out/share/icons/"
cp -r "$root/etc/fonts" "$out/etc/"

rsvg-convert -w 256 -h 256 umbra.svg -o dist/umbra.png
python - <<'P'
import struct
data = open("dist/umbra.png", "rb").read()
open("dist/umbra.ico", "wb").write(struct.pack("<HHHBBBBHHII", 0, 1, 1, 0, 0, 0, 0, 1, 32, len(data), 22) + data)
P
echo '1 ICON "dist/umbra.ico"' | windres -O coff -o dist/icon.o
gcc -O2 -municode -mwindows windows/umbra.c dist/icon.o -o "$out/bin/Umbra.exe" $(python3-config --includes --ldflags --embed)

# every library that these files need, directly or not
cp "$root"/bin/{libgtk-3-0,libgtksourceview-4-0,libevdocument3-4,libevview3-3,librsvg-2-2}.dll "$out/bin/"
cp "$root/bin/gspawn-win64-helper.exe" "$out/bin/"
while :; do
  new=0
  while read -r name; do
    if [[ ! -e $out/bin/$name && -e $root/bin/$name ]]; then cp "$root/bin/$name" "$out/bin/"; new=1; fi
  done < <(find "$out" \( -name '*.dll' -o -name '*.pyd' -o -name '*.exe' \) -print0 | xargs -0 objdump -p \
           | sed -n 's/^\s*DLL Name: //p' | tr -d '\r' | sort -u)
  [[ $new = 1 ]] || break
done
find "$out" \( -name '*.a' -o -name __pycache__ \) -prune -exec rm -rf {} +

# licences of the libraries
for f in "$out"/bin/*.dll; do pacman -Qqo "$root/bin/$(basename "$f")" 2>/dev/null || true; done | sort -u > dist/packages
while read -r p; do
  d=$root/share/licenses/${p#"$MINGW_PACKAGE_PREFIX-"}
  if [[ -d $d ]]; then mkdir -p "$out/share/licenses"; cp -r "$d" "$out/share/licenses/"; fi
done < dist/packages
{ echo "Umbra is under the MIT licence. This folder also contains the libraries below, under their own licences"
  echo "(share/licenses). Evince and Poppler are under the GNU GPL. The sources are at https://packages.msys2.org."
  echo; pacman -Q $(cat dist/packages); } > "$out/LIBRARIES.txt"
du -sh "$out"; du -sh "$out"/*/* | sort -h | tail -8
