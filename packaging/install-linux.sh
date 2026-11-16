#!/usr/bin/env bash
# Install a built NOVA (dist/NOVA) into ~/.local with an application-menu entry.
# Usage: packaging/install-linux.sh            (after: python packaging/build.py)
#        packaging/install-linux.sh --uninstall
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$HOME/.local/opt/nova-mod-hub"
BIN="$HOME/.local/bin/nova-mod-hub"
DESKTOP="$HOME/.local/share/applications/nova-mod-hub.desktop"
ICON="$HOME/.local/share/icons/hicolor/256x256/apps/nova-mod-hub.png"

if [[ "${1:-}" == "--uninstall" ]]; then
  rm -rf "$DEST" "$BIN" "$DESKTOP" "$ICON"
  echo "NOVA removed (your settings stay in ~/.local/share/nova-mod-hub)."
  exit 0
fi

[[ -x "$ROOT/dist/NOVA/NOVA" ]] || { echo "Build first: python packaging/build.py"; exit 1; }
rm -rf "$DEST"
mkdir -p "$DEST" "$(dirname "$BIN")" "$(dirname "$DESKTOP")" "$(dirname "$ICON")"
cp -r "$ROOT/dist/NOVA/." "$DEST/"
ln -sf "$DEST/NOVA" "$BIN"
cp "$ROOT/packaging/assets/nova.png" "$ICON"
cat > "$DESKTOP" <<DESK
[Desktop Entry]
Type=Application
Name=NOVA Mod Hub
Comment=Open mod browser and installer for Nuclear Option
Exec=$DEST/NOVA %u
MimeType=x-scheme-handler/nova;
Icon=nova-mod-hub
Categories=Game;Utility;
Terminal=false
StartupWMClass=NOVA
DESK
update-desktop-database "$(dirname "$DESKTOP")" 2>/dev/null || true
xdg-mime default nova-mod-hub.desktop x-scheme-handler/nova 2>/dev/null || true  # nova://pack/ links
echo "Installed. Launch 'NOVA Mod Hub' from your app menu, or run: nova-mod-hub"
