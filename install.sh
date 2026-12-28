#!/usr/bin/env bash
# Adds "Umbra" and its icon to the application menu.   ./install.sh [--remove]
set -euo pipefail
here=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
menu=${XDG_DATA_HOME:-$HOME/.local/share}/applications/io.github.hontonoshin.Umbra.desktop
mark=X-Umbra-Installer=1
icons=${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor
icon=$icons/scalable/apps/io.github.hontonoshin.Umbra.svg
if [[ $here == *[\"\\\$\`%]* ]]; then echo "This folder's path has a character a launcher cannot use" >&2; exit 1; fi
# A launcher is ours if it is a normal file with our mark; anything else at that place is left alone.
if [[ -e $menu || -L $menu ]] && ! { [[ -f $menu && ! -L $menu ]] && grep -qxF "$mark" "$menu"; }; then
  echo "$menu is not from this installer; nothing changed" >&2; exit 1
fi
case ${1:-} in
  --remove) rm -f "$menu" "$icon"; echo "Removed."; exit;;
  '') ;;
  *) echo "usage: $0 [--remove]" >&2; exit 2;;
esac
mkdir -p "$(dirname "$menu")"
mkdir -p "$(dirname "$icon")"
install -m 644 "$here/umbra.svg" "$icon"
t=$(mktemp "$menu.XXXXXX")
cat > "$t" <<END
[Desktop Entry]
Type=Application
Name=Umbra
GenericName=LaTeX editor
Keywords=tex;latex;
Comment=LaTeX code and PDF side by side, offline
Exec="$here/umbra.py" %f
Icon=io.github.hontonoshin.Umbra
MimeType=text/x-tex;
Categories=Office;
$mark
END
chmod 644 "$t"; mv -fT "$t" "$menu"
touch "$icons"      # so that running programs notice the new icon
echo "Installed."
