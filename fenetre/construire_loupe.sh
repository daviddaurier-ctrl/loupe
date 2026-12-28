#!/bin/bash
# Construit ~/Applications/Loupe.app (fenêtre Mac de Loupe) à partir de Loupe.swift. Journal : journal_loupe.txt
ICI="$(cd "$(dirname "$0")" && pwd)"
J="$ICI/../journal_loupe.txt"
APP="$HOME/Applications/Loupe.app"
TMP="$(mktemp -d)/Loupe.app"
{
  echo "$(date) construction"
  mkdir -p "$TMP/Contents/MacOS" "$TMP/Contents/Resources" "$HOME/Applications" || exit 1
  cp "$ICI/Info.plist" "$TMP/Contents/Info.plist"
  cp "$ICI/Loupe.icns" "$TMP/Contents/Resources/Loupe.icns"
  /usr/bin/swiftc -O -o "$TMP/Contents/MacOS/Loupe" "$ICI/Loupe.swift" -framework Cocoa -framework WebKit || { echo "ÉCHEC swiftc"; exit 1; }
  codesign --force --deep --sign - "$TMP" || echo "codesign a échoué"
  osascript -e 'tell application id "fr.daviddaurier.loupe" to quit' 2>/dev/null; sleep 1   # ferme l'ancienne fenêtre
  [ -d "$APP" ] && mv "$APP" "$HOME/.Trash/Loupe ancienne $(date +%s).app"
  mv "$TMP" "$APP" && touch "$APP"
  echo "$(cat "$ICI/VERSION")" > "$APP/Contents/Resources/version_loupe"
  echo "$(date) ok"
} >> "$J" 2>&1
[ -x "$APP/Contents/MacOS/Loupe" ]
