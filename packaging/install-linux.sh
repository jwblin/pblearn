#!/bin/sh
# Installs an extracted pblearn-ubuntu-latest build so it shows up as
# a real double-clickable launcher in a file manager / app menu --
# a bare extracted ELF binary either won't launch on double-click in
# some file managers, or launches inside a terminal.
#
# Usage: run from inside the extracted build directory (the one
# containing the "pblearn" executable):
#   sh install-linux.sh

set -e

src_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
install_dir="$HOME/.local/share/pblearn"

mkdir -p "$install_dir" "$HOME/.local/share/applications"
cp -r "$src_dir"/. "$install_dir"/

sed "s#__PBLEARN_INSTALL_DIR__#$install_dir#g" \
    "$install_dir/pblearn.desktop" \
    >"$HOME/.local/share/applications/pblearn.desktop"

chmod +x "$install_dir/pblearn" "$install_dir/pblearn-cli"

echo "Installed. pblearn should now appear in your application menu."
