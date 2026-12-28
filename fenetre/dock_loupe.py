#!/usr/bin/env python3
"""Remplace l'icône « Sherlock Pics » du Dock par Loupe (une seule fois). Le Dock redémarre pour l'afficher."""
import os, plistlib, subprocess, sys, urllib.parse

loupe = os.path.expanduser("~/Applications/Loupe.app")
if not os.path.isdir(loupe):
    sys.exit(0)
brut = subprocess.run(["defaults", "export", "com.apple.dock", "-"], capture_output=True).stdout
dock = plistlib.loads(brut)
print("Dock avant :", [(t.get("tile-data", {}).get("file-label"), t.get("tile-data", {}).get("file-data", {}).get("_CFURLString")) for t in dock.get("persistent-apps", [])])
url_loupe = "file://" + urllib.parse.quote(loupe) + "/"
deja = any("Loupe.app" in t.get("tile-data", {}).get("file-data", {}).get("_CFURLString", "") for t in dock.get("persistent-apps", []))
change = False
for t in dock.get("persistent-apps", []):
    d = t.get("tile-data", {})
    url = d.get("file-data", {}).get("_CFURLString", "")
    if "Sherlock%20Pics.app" in url or d.get("file-label") == "Sherlock Pics":
        if deja:  # Loupe est déjà dans le Dock : on retire simplement l'ancienne icône
            dock["persistent-apps"].remove(t)
        else:
            d["file-label"] = "Loupe"
            d["file-data"] = {"_CFURLString": url_loupe, "_CFURLStringType": 15}
            d["bundle-identifier"] = "fr.daviddaurier.loupe"
            d.pop("book", None)
        change = True
        break
if change:
    subprocess.run(["defaults", "import", "com.apple.dock", "-"], input=plistlib.dumps(dock), check=True)
    subprocess.run(["killall", "Dock"])
print("dock mis à jour" if change else "rien à changer")
print("Dock après :", [t.get("tile-data", {}).get("file-label") for t in plistlib.loads(subprocess.run(["defaults", "export", "com.apple.dock", "-"], capture_output=True).stdout).get("persistent-apps", [])])
