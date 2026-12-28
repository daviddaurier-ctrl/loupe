#!/usr/bin/env python3
"""Reconnaissance des visages pour Sherlock Pics (tout reste sur le Mac ; les photos ne sont jamais modifiées).

Usage :
  visages_sherlock.py analyser RACINE BASE MODELES   repère les visages des photos nouvelles ou modifiées
  visages_sherlock.py grouper BASE                   regroupe les visages qui se ressemblent (une personne = un groupe)
BASE : base SQLite (photos, visages) écrite par ce seul programme ; les noms sont dans une base à part (noms.db). MODELES : dossier des modèles YuNet et SFace (OpenCV).
"""
import os, sqlite3, sys, time
from multiprocessing import Pool

import numpy as np

EXT = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".tif", ".tiff"}
COTE = 1280          # taille de travail : assez pour les visages d'une photo de groupe
SCORE_MIN = 0.9      # confiance minimale du détecteur
TAILLE_MIN = 40      # visages plus petits ignorés (trop flous pour être reconnus)
VOISINS, SIM_MIN = 10, 0.5  # regroupement : voisins mutuels parmi les 10 plus proches, assez ressemblants


def ouvrir_base(chemin):
    db = sqlite3.connect(chemin, timeout=60)
    db.executescript("""
      PRAGMA journal_mode=WAL;
      CREATE TABLE IF NOT EXISTS photos(rel TEXT PRIMARY KEY, mtime INTEGER, date TEXT);
      CREATE TABLE IF NOT EXISTS visages(id INTEGER PRIMARY KEY, rel TEXT, x REAL, y REAL, w REAL, h REAL,
                                         emb BLOB, vignette BLOB, groupe INTEGER);
      CREATE INDEX IF NOT EXISTS v_rel ON visages(rel);
      CREATE INDEX IF NOT EXISTS v_groupe ON visages(groupe);""")
    return db


# ---------- analyse (une photo par tâche, plusieurs processus) ----------
det = rec = None


def init(modeles):
    global det, rec
    import cv2
    cv2.setNumThreads(1)
    det = cv2.FaceDetectorYN.create(os.path.join(modeles, "face_detection_yunet_2023mar.onnx"), "", (320, 320), SCORE_MIN)
    rec = cv2.FaceRecognizerSF.create(os.path.join(modeles, "face_recognition_sface_2021dec.onnx"), "")


def charger(chemin):
    from PIL import Image, ImageOps
    from pillow_heif import register_heif_opener
    register_heif_opener()
    with Image.open(chemin) as im:
        im.draft("RGB", (COTE, COTE))  # JPEG : décodage directement en petit, bien plus rapide
        ex = im.getexif()
        date = str(ex.get_ifd(0x8769).get(36867) or ex.get(306) or "")[:10].replace(":", "-")
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((COTE, COTE))
        return np.ascontiguousarray(np.asarray(im)[:, :, ::-1]), date  # OpenCV travaille en BGR


def analyser_photo(args):
    import cv2
    chemin, rel, mtime = args
    try:
        img, date = charger(chemin)
    except Exception:
        return rel, mtime, "", []
    h, w = img.shape[:2]
    det.setInputSize((w, h))
    _, faces = det.detect(img)
    res = []
    for f in (faces if faces is not None else []):
        x, y, fw, fh = f[:4]
        if min(fw, fh) < TAILLE_MIN:
            continue
        emb = rec.feature(rec.alignCrop(img, f)).flatten()
        emb = (emb / np.linalg.norm(emb)).astype(np.float16)
        c, m = max(fw, fh) * 1.35, (x + fw / 2, y + fh / 2)  # vignette carrée un peu plus large que le visage
        x0, y0 = int(max(0, m[0] - c / 2)), int(max(0, m[1] - c / 2))
        crop = cv2.resize(img[y0:int(min(h, m[1] + c / 2)), x0:int(min(w, m[0] + c / 2))], (112, 112))
        ok, jpg = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 82])
        res.append((float(x / w), float(y / h), float(fw / w), float(fh / h), emb.tobytes(), jpg.tobytes()))
    return rel, mtime, date, res


def analyser(racine, base, modeles):
    db = ouvrir_base(base)
    connus = dict(db.execute("SELECT rel, mtime FROM photos"))
    a_faire, vus = [], set()
    annees = sorted((d for d in os.listdir(racine) if not d.startswith(".")), reverse=True)  # récentes d'abord
    for an in annees:
        for dossier, sous, fichiers in os.walk(os.path.join(racine, an)):
            sous[:] = sorted(d for d in sous if not d.startswith(".") and d != "A_SUPPRIMER")
            for f in sorted(fichiers):
                if f.startswith(".") or os.path.splitext(f)[1].lower() not in EXT:
                    continue
                p = os.path.join(dossier, f)
                rel = os.path.relpath(p, racine)
                vus.add(rel)
                try:
                    mt = int(os.path.getmtime(p))
                except OSError:
                    continue
                if connus.get(rel) != mt:
                    a_faire.append((p, rel, mt))
    partis = [r for r in connus if r not in vus]  # photos supprimées ou déplacées
    for i in range(0, len(partis), 500):
        lot = partis[i:i + 500]
        q = ",".join("?" * len(lot))
        db.execute(f"DELETE FROM visages WHERE rel IN ({q})", lot)
        db.execute(f"DELETE FROM photos WHERE rel IN ({q})", lot)
    db.commit()
    grouper(db)  # visages déjà connus : personnes disponibles tout de suite
    print(f"0 / {len(a_faire)} photos analysées", flush=True)
    n_vis, debut = 0, time.time()
    with Pool(max(1, min(4, (os.cpu_count() or 2) - 2)), initializer=init, initargs=(modeles,)) as pool:
        for k, (rel, mt, date, res) in enumerate(pool.imap(analyser_photo, a_faire, chunksize=4), 1):
            db.execute("DELETE FROM visages WHERE rel=?", (rel,))
            db.executemany("INSERT INTO visages(rel,x,y,w,h,emb,vignette) VALUES(?,?,?,?,?,?,?)", [(rel, *r) for r in res])
            db.execute("INSERT OR REPLACE INTO photos VALUES(?,?,?)", (rel, mt, date))
            n_vis += len(res)
            if k % 100 == 0 or k == len(a_faire):
                db.commit()
                reste = (time.time() - debut) / k * (len(a_faire) - k)
                print(f"{k} / {len(a_faire)} photos analysées · {n_vis} visages · encore ~{reste / 60:.0f} min", flush=True)
            if k % 4000 == 0:
                grouper(db)  # les personnes apparaissent au fur et à mesure de la première analyse
    db.commit()
    grouper(db)


# ---------- regroupement ----------
def grouper(db):
    lignes = db.execute("SELECT id, emb FROM visages").fetchall()
    if not lignes:
        return
    ids = np.array([i for i, _ in lignes])
    E = np.frombuffer(b"".join(e for _, e in lignes), dtype=np.float16).reshape(len(lignes), -1).astype(np.float32)
    parent = list(range(len(ids)))

    def racine(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    # voisins mutuels : A et B ne sont reliés que si chacun est parmi les plus proches de l'autre.
    # Cela évite les « chaînes » qui réunissent peu à peu des personnes qui se ressemblent (frères et sœurs, enfants).
    k = min(VOISINS + 1, len(ids))
    top = np.empty((len(ids), k), dtype=np.int64)
    sim = np.empty((len(ids), k), dtype=np.float32)
    for d in range(0, len(ids), 1024):
        S = E[d:d + 1024] @ E.T
        t = np.argpartition(-S, k - 1, axis=1)[:, :k]
        top[d:d + len(t)] = t
        sim[d:d + len(t)] = np.take_along_axis(S, t, axis=1)
    a_ = np.repeat(np.arange(len(ids)), k)
    b_ = top.ravel()
    ok = (sim.ravel() >= SIM_MIN) & (a_ != b_)
    a_, b_ = a_[ok], b_[ok]
    mutuel = (top[b_] == a_[:, None]).any(axis=1)
    for a, b in zip(a_[mutuel].tolist(), b_[mutuel].tolist()):
        ra, rb = racine(a), racine(b)
        if ra != rb:
            parent[ra] = rb
    groupes = [int(ids[racine(i)]) for i in range(len(ids))]  # numéro de groupe = id d'un de ses visages
    db.executemany("UPDATE visages SET groupe=? WHERE id=?", zip(groupes, ids.tolist()))
    db.commit()
    print(f"{len(set(groupes))} groupes pour {len(ids)} visages", file=sys.stderr, flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "analyser":
        analyser(*sys.argv[2:5])
    else:
        grouper(ouvrir_base(sys.argv[2]))
