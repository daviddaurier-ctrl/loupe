#!/usr/bin/env python3
"""Relève les infos des photos : position GPS, date de prise de vue, dimensions (lecture seule, rien n'est modifié).

Usage : python gps_sherlock.py RACINE FICHIER_CACHE
Le cache JSON {chemin_relatif: [mtime, lat, lon, "AAAA-MM-JJ", largeur, hauteur, octets]} (lat/lon à null sans GPS,
dimensions dans le sens d'affichage ; pour les vidéos, seulement la taille du fichier) est mis à jour à chaque passage : seules les photos nouvelles ou modifiées sont relues.
"""
import json, os, sys, time
from pathlib import Path

from PIL import Image
from pillow_heif import register_heif_opener

register_heif_opener()
RACINE = Path(sys.argv[1])
CACHE = Path(sys.argv[2])
EXT = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".tif", ".tiff"}
VIDEOS = {".mov", ".mp4", ".m4v", ".avi", ".mts"}


def degres(v, ref):
    d, m, s = (float(x) for x in v)
    val = d + m / 60 + s / 3600
    return -val if ref in ("S", "W") else val


def lire(p):
    with Image.open(p) as im:
        ex = im.getexif()
        w, h = im.size
        if ex.get(274) in (5, 6, 7, 8):  # photo tournée d'un quart de tour
            w, h = h, w
        gps = ex.get_ifd(0x8825)
        date = str(ex.get_ifd(0x8769).get(36867) or ex.get(306) or "")[:10].replace(":", "-")
        lat = lon = None
        if 2 in gps and 4 in gps:
            la, lo = degres(gps[2], gps.get(1, "N")), degres(gps[4], gps.get(3, "E"))
            if -90 <= la <= 90 and -180 <= lo <= 180 and (la, lo) != (0.0, 0.0):
                lat, lon = round(la, 6), round(lo, 6)
        return [lat, lon, date, w, h]


def sauver():
    """Écriture atomique : le serveur ne lit jamais un fichier à moitié écrit."""
    tmp = CACHE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache))
    os.replace(tmp, CACHE)


CACHE.parent.mkdir(parents=True, exist_ok=True)
cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
vus, nouveaux, debut = set(), 0, time.time()
for dossier, sous, fichiers in os.walk(RACINE):
    sous[:] = [d for d in sous if not d.startswith(".") and d != "A_SUPPRIMER"]
    for f in fichiers:
        ext = os.path.splitext(f)[1].lower()
        if f.startswith(".") or ext not in EXT | VIDEOS:
            continue
        p = os.path.join(dossier, f)
        rel = os.path.relpath(p, RACINE)
        vus.add(rel)
        try:
            st = os.stat(p)
        except OSError:
            continue
        mtime = int(st.st_mtime)
        if rel in cache and cache[rel][0] == mtime and len(cache[rel]) > 6:
            continue
        try:
            r = lire(p) if ext in EXT else [None, None, "", None, None]
        except Exception:
            r = [None, None, "", None, None]
        cache[rel] = [mtime] + r + [st.st_size]
        nouveaux += 1
        if nouveaux % 500 == 0:
            print(f"{nouveaux} photos lues", flush=True)
            sauver()  # sauvegarde régulière : reprise possible
for rel in list(cache):
    if rel not in vus:
        del cache[rel]  # photo supprimée ou déplacée
sauver()
avec = sum(1 for v in cache.values() if v[1] is not None)
print(f"terminé : {len(cache)} photos, {avec} avec GPS, {nouveaux} lues en {time.time() - debut:.0f} s", flush=True)
