#!/bin/bash
# Lanceur de Loupe.
#   lancer.sh          construit la fenêtre Loupe si besoin et l'ouvre (c'est elle qui démarre ensuite le serveur)
#   lancer.sh serveur  démarre le serveur, ou le remplace s'il est d'une ancienne version (appelé par Loupe)
URL="http://127.0.0.1:8766/"
VERSION_ATTENDUE='"v": 20'
LOG="$HOME/Library/Logs/RecherchePhotos.log"
J="$HOME/Library/Logs/SherlockLanceur.log"
echo "$(date +%T) début $1" > "$J"
cd "$(dirname "$0")" || exit 1
if [ "$1" != "serveur" ]; then
  APP="$HOME/Applications/Loupe.app"
  if [ "$(cat "$APP/Contents/Resources/version_loupe" 2>/dev/null)" != "$(cat fenetre/VERSION)" ]; then
    bash fenetre/construire_loupe.sh   # première fois, ou nouvelle version de la fenêtre
  fi
  if [ -x "$APP/Contents/MacOS/Loupe" ]; then
    M="$HOME/Library/Application Support/SherlockPics/dock_loupe_v3"
    [ -f "$M" ] || { /usr/bin/python3 fenetre/dock_loupe.py >> journal_loupe.txt 2>&1 && touch "$M"; }   # une seule fois : le Dock garde Loupe seule
    open "$APP" && echo "$(date +%T) fenêtre Loupe ouverte" >> "$J" && exit 0
  fi
  echo "$(date +%T) Loupe indisponible : secours navigateur" >> "$J"
fi
for port in 8765 8766; do  # arrête les anciennes versions
  if [ $port = 8765 ] || ! curl -s -m 1 "${URL}ping" | grep -q "$VERSION_ATTENDUE"; then
    lsof -ti tcp:$port -sTCP:LISTEN 2>/dev/null | xargs kill 2>/dev/null
  fi
done
if ! curl -s -m 1 "${URL}ping" >/dev/null; then
  sleep 0.5
  nohup /usr/bin/python3 serveur_recherche.py > "$LOG" 2>&1 &
  for i in $(seq 1 240); do curl -s -m 1 "${URL}ping" >/dev/null && break; sleep 0.25; done
  curl -s -m 1 "${URL}ping" >/dev/null || exit 1
fi
echo "$(date +%T) serveur ok" >> "$J"
if [ "$1" = "serveur" ]; then
  APP="$HOME/Applications/Loupe.app"
  if [ "$(cat "$APP/Contents/Resources/version_loupe" 2>/dev/null)" != "$(cat fenetre/VERSION)" ]; then
    # nouvelle version de la fenêtre : on la reconstruit puis on la rouvre (l'ancienne se ferme pendant ce temps)
    nohup bash -c 'sleep 2; bash fenetre/construire_loupe.sh && open "$HOME/Applications/Loupe.app"' >/dev/null 2>&1 &
  fi
  exit 0
fi
if [ -d "/Applications/Firefox.app" ]; then open -a Firefox "$URL"; else open "$URL"; fi
exit 0
