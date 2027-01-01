#!/usr/bin/env python3
"""Serveur local de « Recherche Photos » : interface web + rclip + vignettes (sips). Python 3.9, bibliothèque standard."""
import hashlib, json, os, re, secrets, shutil, sqlite3, subprocess, sys, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RACINE = os.environ.get("RP_RACINE", "/Volumes/DAVID PHOTOS/Photos perso")
PORT = int(os.environ.get("RP_PORT", "8766"))
ICI = Path(__file__).resolve().parent
CACHE = Path(os.environ.get("RP_CACHE", Path.home() / "Library/Caches/RecherchePhotos"))
TRAD_PY = Path.home() / ".traducteur_venv/bin/python"
os.environ["PATH"] = f"{Path.home()}/.local/bin:/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", "")
CACHE.mkdir(parents=True, exist_ok=True)
DONNEES = Path.home() / "Library/Application Support/SherlockPics"
DONNEES.mkdir(parents=True, exist_ok=True)
JETON = secrets.token_hex(16)  # exigé pour toute action qui modifie quelque chose : une autre page web ne peut pas le connaître


class Requete(ValueError):
    """Paramètre manquant ou invalide : réponse 400 avec un message clair."""
etat = {"derniere": time.time(), "index": "", "traducteur": "prêt" if TRAD_PY.exists() else "absent"}


def dans_racine(rel):
    p = os.path.realpath(os.path.join(RACINE, rel))
    return p if p.startswith(os.path.realpath(RACINE) + os.sep) and os.path.isfile(p) else None


def traduire(q):
    if not TRAD_PY.exists():
        return q
    try:
        r = subprocess.run([str(TRAD_PY), str(ICI / "traduire.py"), q], capture_output=True, text=True, timeout=90)
        if not r.stdout.strip():
            print("traduction échouée :", r.returncode, r.stderr[-800:], flush=True)
        return r.stdout.strip() or q
    except Exception as e:
        print("traduction échouée :", e, flush=True)
        return q


def chercher(q, annees):
    noms, reste = noms_dans(q)
    if noms:  # « Léa à la plage » : photos où sont toutes ces personnes, filtrées par la description
        ensemble = set.intersection(*(photos_de(n) for n in noms))
        if not any(c.isalpha() for c in reste):
            l = [r for r in trier_dates(ensemble) if not annees or r.split(os.sep)[0] in annees]
            return {"traduction": " + ".join(noms), "resultats": enrichir([{"p": r} for r in l[:600]])}
        res = chercher_texte(reste, annees, ensemble)
        res["traduction"] = " + ".join(noms) + " · " + res["traduction"]
        return res
    return chercher_texte(q, annees, None)


def chercher_texte(q, annees, parmi):
    anglais = traduire(q)
    r = subprocess.run(["rclip", "--json", "-n", "-t", "900" if parmi is None else "20000", "--", anglais], cwd=RACINE,
                       capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise RuntimeError(r.stderr.strip()[-300:] or "rclip a échoué")
    base = os.path.realpath(RACINE) + os.sep
    sortie = []
    for x in json.loads(r.stdout or "[]"):
        f = os.path.realpath(x["filepath"])
        if not f.startswith(base) or not os.path.isfile(f):
            continue
        rel = f[len(base):]
        if "A_SUPPRIMER" in rel.split(os.sep) or (annees and rel.split(os.sep)[0] not in annees):
            continue
        if parmi is not None and rel not in parmi:
            continue
        sortie.append({"p": rel, "score": round(x["score"], 3)})
        if len(sortie) == 120:
            break
    return {"traduction": anglais, "resultats": enrichir(sortie)}


def vignette(chemin, taille):
    st = os.stat(chemin)
    cle = hashlib.md5(f"{chemin}|{st.st_mtime}|{taille}".encode()).hexdigest()
    out = CACHE / f"{cle}.jpg"
    if not out.exists():
        tmp = CACHE / f"{cle}.tmp.jpg"
        if chemin.lower().endswith(VIDEOS):  # vidéo : image d'aperçu de macOS (Quick Look)
            dq = CACHE / f"{cle}.ql"
            dq.mkdir(exist_ok=True)
            try:
                subprocess.run(["qlmanage", "-t", "-s", str(taille), "-o", str(dq), chemin], capture_output=True, timeout=60)
            except (OSError, subprocess.TimeoutExpired):
                pass
            png = next(dq.glob("*.png"), None)
            if png:
                subprocess.run(["sips", "-s", "format", "jpeg", str(png), "--out", str(tmp)], capture_output=True, timeout=60)
            shutil.rmtree(dq, ignore_errors=True)
        else:
            subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "80", "-Z", str(taille),
                            chemin, "--out", str(tmp)], capture_output=True, timeout=60)
        if not tmp.exists():
            return None
        os.replace(tmp, out)
    return out


VERSION = 21
CACHE_GPS = DONNEES / "infos.json"  # par fichier : [mtime, lat, lon, date, largeur, hauteur, octets]
VIDEOS = (".mov", ".mp4", ".m4v", ".avi", ".mts")
etat_gps = {"statut": "", "message": ""}
_infos = {"mtime": 0, "data": {}}
ANNEE_MAX = str(time.localtime().tm_year + 1)


def infos():
    """Cache des infos photos, relu seulement s'il a changé sur le disque."""
    try:
        mt = CACHE_GPS.stat().st_mtime
    except OSError:
        return {}
    if mt != _infos["mtime"]:
        try:
            data = json.loads(CACHE_GPS.read_text())
        except ValueError:  # fichier en cours de remplacement : on garde la version précédente
            return _infos["data"]
        photos = {os.path.splitext(r)[0].lower() for r in data if not r.lower().endswith(VIDEOS)}
        # vidéo d'une Live Photo (même nom qu'une photo) : ne s'affiche pas comme un souvenir à part
        live = {r for r in data if r.lower().endswith(VIDEOS) and os.path.splitext(r)[0].lower() in photos}
        _infos.update(mtime=mt, data=data, live=live)
    return _infos["data"]


def visibles(inf):
    """Sans les vidéos de Live Photos ni les fichiers mis à la corbeille depuis le dernier relevé."""
    return (r for r in inf if r not in _infos.get("live", ()) and r not in corbeille_session)


def date_de(rel, inf=None):
    """AAAA-MM-JJ de la prise de vue ; sinon le mois du dossier (« 2024-02 … ») ; sinon l'année."""
    v = (inf if inf is not None else infos()).get(rel)
    if v and len(v) > 3 and v[3] and "1990" <= v[3][:4] <= ANNEE_MAX:  # ignore les horloges d'appareil déréglées
        return v[3]
    parts = rel.split(os.sep)
    m = re.match(r"(\d{4})-(\d{2})", parts[1] if len(parts) > 1 else "")
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    return parts[0] if re.fullmatch(r"\d{4}", parts[0]) else ""  # dossier sans date (« A dater »…)


def enrichir(liste):
    """Ajoute dimensions, date et favori à chaque résultat (pour la grille au format des photos)."""
    inf, fav = infos(), favoris()
    for x in liste:
        v = inf.get(x["p"])
        if v and len(v) > 5 and v[4]:
            x["w"], x["h"] = v[4], v[5]
        x["d"] = date_de(x["p"], inf)
        if x["p"] in fav:
            x["fav"] = 1
        if x["p"].lower().endswith(VIDEOS):
            x["video"] = 1
        if v and len(v) > 6:
            x["taille"] = v[6]
    return liste


def plus_gros(annees, mini, genre):
    """Fichiers d'au moins `mini` octets, du plus lourd au plus léger (photos, vidéos ou tout)."""
    l = []
    inf = infos()
    for rel in visibles(inf):
        v = inf[rel]
        if len(v) < 7 or v[6] < mini or (annees and rel.split(os.sep)[0] not in annees):
            continue
        vid = rel.lower().endswith(VIDEOS)
        if genre == "tout" or (genre == "videos") == vid:
            l.append((v[6], rel))
    l.sort(reverse=True)
    return {"total": len(l), "octets": sum(t for t, _ in l), "resultats": enrichir([{"p": r} for _, r in l[:600]])}


def favoris():
    f = DONNEES / "favoris.json"
    return set(json.loads(f.read_text())) if f.exists() else set()


verrou_fav = threading.Lock()


def changer_favori(rels, on):
    with verrou_fav:
        fav = favoris()
        fav = fav | set(rels) if on else fav - set(rels)
        (DONNEES / "favoris.json").write_text(json.dumps(sorted(fav), ensure_ascii=False))
    return len(fav)


def trier_dates(rels):
    inf = infos()
    return sorted(rels, key=lambda r: (date_de(r, inf), r), reverse=True)


def chrono(annees):
    """Nombre de photos par mois (AAAA-MM), du plus récent au plus ancien."""
    c = {}
    for rel in visibles(infos()):
        if annees and rel.split(os.sep)[0] not in annees:
            continue
        m = date_de(rel)[:7]
        c[m] = c.get(m, 0) + 1
    return sorted(c.items(), reverse=True)


def photos_du_mois(m, annees=()):
    """Photos d'un mois (AAAA-MM) ou d'une année (AAAA), au plus 2000."""
    inf = infos()
    l = trier_dates([r for r in visibles(inf) if date_de(r, inf).startswith(m) and (not annees or r.split(os.sep)[0] in annees)])
    return enrichir([{"p": r} for r in l[:2000]]), len(l)


_villes = {}


def ville(lat, lon):
    """Ville la plus proche (base GeoNames hors ligne, villes de plus de 1000 habitants), à moins de 30 km."""
    import math
    if not _villes:
        d = json.loads((ICI / "villes.json").read_text(encoding="utf-8"))
        _villes["pays"] = d["pays"]
        grille = _villes.setdefault("grille", {})
        for v in d["villes"]:
            grille.setdefault((int(math.floor(v[1])), int(math.floor(v[2]))), []).append(v)
    meilleur, dmin = None, 30.0
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            for v in _villes["grille"].get((int(math.floor(lat)) + i, int(math.floor(lon)) + j), ()):
                dx = (v[2] - lon) * 111.3 * math.cos(math.radians(lat))
                dy = (v[1] - lat) * 111.3
                dist = math.hypot(dx, dy)
                if dist < dmin:
                    meilleur, dmin = v, dist
    return f"{meilleur[0]} · {_villes['pays'].get(meilleur[3], meilleur[3])}" if meilleur else None


def details(rel):
    """Infos pour la visionneuse : date et heure, appareil, lieu, personnes, dossier."""
    p = dans_racine(rel)
    if not p:
        raise Requete("photo introuvable")
    d = {"p": rel, "dossier": os.path.dirname(rel), "fichier": os.path.basename(rel), "taille": os.path.getsize(p),
         "fav": rel in favoris(), "date": date_de(rel)}
    v = infos().get(rel)
    if v and v[1] is not None:
        d["lat"], d["lon"] = v[1], v[2]
        try:
            d["ville"] = ville(v[1], v[2])
        except (OSError, ValueError):
            pass
    if v and len(v) > 5 and v[4]:
        d["w"], d["h"] = v[4], v[5]
    if exiftool():
        r = subprocess.run([exiftool(), "-j", "-DateTimeOriginal", "-CreateDate", "-Model", "--", p], capture_output=True, text=True, timeout=20)
        try:
            x = json.loads(r.stdout)[0]
            dt = str(x.get("DateTimeOriginal") or x.get("CreateDate") or "")
            if re.match(r"\d{4}:\d{2}:\d{2} \d{2}:\d{2}", dt):
                d["date"] = dt[:10].replace(":", "-") + "T" + dt[11:16]
            if x.get("Model"):
                d["appareil"] = str(x["Model"])
        except (ValueError, IndexError):
            pass
    if VIS_DB.exists():
        d["personnes"] = sorted({n for _, _, r, _, n in resolution()[0] if r == rel and n})
    return d


def preparer_envoi(rels):
    """Copies JPEG réduites (2048 px) dans un nouveau dossier du Bureau, puis ouverture dans le Finder."""
    dossier = Path.home() / "Desktop" / time.strftime("Sherlock - à envoyer %Y-%m-%d %Hh%M")
    dossier.mkdir(parents=True, exist_ok=True)
    faits = 0
    for rel in rels:
        p = dans_racine(rel)
        if not p:
            continue
        base, n = Path(p).stem, 2
        dest = dossier / f"{base}.jpg"
        while dest.exists():
            dest, n = dossier / f"{base} {n}.jpg", n + 1
        subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "85", "-Z", "2048", p, "--out", str(dest)],
                       capture_output=True, timeout=120)
        faits += dest.exists()
    subprocess.run(["open", str(dossier)])
    return {"dossier": str(dossier), "faits": faits}


def scanner_gps():
    if etat_gps["statut"] == "en cours":
        return
    etat_gps.update(statut="en cours", message="lecture des positions GPS…")
    try:
        pr = subprocess.Popen([str(PY_NUMPY), str(ICI / "gps_sherlock.py"), RACINE, str(CACHE_GPS)],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for ligne in pr.stdout:
            etat_gps["message"] = ligne.strip()
        pr.wait()
        etat_gps["statut"] = "terminé" if pr.returncode == 0 else "erreur"
    except Exception as e:
        etat_gps.update(statut="erreur", message=str(e))


def points_gps(annees):
    fav = favoris()
    return [[rel, v[1], v[2], date_de(rel), v[4] if len(v) > 5 else None, v[5] if len(v) > 5 else None, int(rel in fav)]
            for rel, v in infos().items() if v[1] is not None and rel not in corbeille_session and (not annees or rel.split(os.sep)[0] in annees)]
PY_NUMPY = Path.home() / ".tri_photos_venv/bin/python"


verrou_gps = threading.Lock()
gps_avant = {}  # chemin -> ancienne position [lat, lon] ou None (pour « Annuler »)


def exiftool():
    return shutil.which("exiftool")


def installer_exiftool():
    if not exiftool() and shutil.which("brew"):
        subprocess.run(["brew", "install", "exiftool"], capture_output=True)


def ecrire_gps(chemins, lat, lon):
    """Écrit (ou efface si lat est None) la position GPS dans les fichiers, en gardant leur date de modification."""
    if lat is None:
        args = ["-gps:all="]
    else:
        args = [f"-GPSLatitude={abs(lat)}", f"-GPSLatitudeRef={'N' if lat >= 0 else 'S'}",
                f"-GPSLongitude={abs(lon)}", f"-GPSLongitudeRef={'E' if lon >= 0 else 'W'}"]
    subprocess.run([exiftool(), "-overwrite_original", "-P", "-q", "-q", *args, "--", *chemins], capture_output=True, timeout=600)
    # relecture : on ne compte que ce qui est réellement dans les fichiers
    r = subprocess.run([exiftool(), "-j", "-n", "-GPSLatitude", "-GPSLongitude", "-DateTimeOriginal", "-CreateDate", "-ModifyDate", "--", *chemins], capture_output=True, text=True, timeout=600)
    return {x["SourceFile"]: x for x in json.loads(r.stdout or "[]")}


date_avant = {}  # chemin -> ancienne date « AAAA:MM:JJ hh:mm:ss » ou None (pour « Annuler »)


def dater(rels, dates):
    """Écrit la date de prise de vue dans les photos (rels -> « AAAA:MM:JJ hh:mm:ss » ou None pour l'effacer)."""
    if not exiftool():
        threading.Thread(target=installer_exiftool, daemon=True).start()
        raise RuntimeError("exiftool s'installe, réessaie dans une minute")
    if etat_gps["statut"] == "en cours":
        raise RuntimeError("lecture des photos en cours, réessaie dans un moment")
    faits = []
    with verrou_gps:
        cache = json.loads(CACHE_GPS.read_text()) if CACHE_GPS.exists() else {}
        for rel in rels:
            p = dans_racine(rel)
            if not p or rel.lower().endswith(VIDEOS):
                continue
            r = subprocess.run([exiftool(), "-j", "-DateTimeOriginal", "--", p], capture_output=True, text=True, timeout=30)
            try:
                ancien = json.loads(r.stdout)[0].get("DateTimeOriginal")
            except (ValueError, IndexError):
                ancien = None
            d = dates[rel]
            args = [f"-DateTimeOriginal={d}", f"-CreateDate={d}"] if d else ["-DateTimeOriginal=", "-CreateDate="]
            subprocess.run([exiftool(), "-overwrite_original", "-P", "-q", "-q", *args, "--", p], capture_output=True, timeout=60)
            r = subprocess.run([exiftool(), "-j", "-DateTimeOriginal", "--", p], capture_output=True, text=True, timeout=30)
            try:
                lu = json.loads(r.stdout)[0].get("DateTimeOriginal")
            except (ValueError, IndexError):
                lu = None
            if (lu or None) != (d or None) and not (lu and d and str(lu)[:16] == d[:16]):
                continue  # l'écriture n'a pas pris (format non modifiable)
            date_avant.setdefault(rel, ancien)
            v = (cache.get(rel) or [int(os.path.getmtime(p)), None, None, "", None, None, os.path.getsize(p)])
            v = (v + [None] * 7)[:7]
            v[3] = d[:10].replace(":", "-") if d else ""
            cache[rel] = v
            faits.append(rel)
        tmp = CACHE_GPS.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache))
        os.replace(tmp, CACHE_GPS)
    return faits


VIDEO_MAX_ECRITURE = 500 * 10 ** 6  # au-delà, la position d'une vidéo n'est pas écrite dans le fichier


def placer(rels, lat, lon, annulation=False):
    """lat/lon : position à écrire. annulation=True : rels est {chemin: ancienne position ou None}."""
    if not exiftool():
        threading.Thread(target=installer_exiftool, daemon=True).start()
        raise RuntimeError("exiftool s'installe, réessaie dans une minute")
    if etat_gps["statut"] == "en cours":
        raise RuntimeError("lecture des positions GPS en cours, réessaie dans un moment")
    with verrou_gps:
        cache = json.loads(CACHE_GPS.read_text()) if CACHE_GPS.exists() else {}
        groupes = {}  # position -> chemins
        for rel in rels:
            pos = rels[rel] if annulation else [lat, lon]
            if dans_racine(rel):
                groupes.setdefault(tuple(pos) if pos else None, []).append(rel)
        faits = []
        for pos, liste in groupes.items():
            # une grosse vidéo serait entièrement recopiée par exiftool (26 Go = de longues minutes) :
            # sa position reste dans Loupe seulement
            lourdes = [r for r in liste if r.lower().endswith(VIDEOS) and os.path.getsize(dans_racine(r)) > VIDEO_MAX_ECRITURE]
            liste = [r for r in liste if r not in lourdes]
            for rel in lourdes:
                ancien = (cache.get(rel) or [int(os.path.getmtime(dans_racine(rel))), None, None, "", None, None, os.path.getsize(dans_racine(rel))])
                ancien = (ancien + [None] * 7)[:7]
                if not annulation:
                    gps_avant.setdefault(rel, ancien[1:3] if ancien[1] is not None else None)
                else:
                    gps_avant.pop(rel, None)
                ancien[1:3] = [round(pos[0], 6), round(pos[1], 6)] if pos else [None, None]
                cache[rel] = ancien
                faits.append(rel)
            if not liste:
                continue
            lus = ecrire_gps([dans_racine(r) for r in liste], *(pos or (None, None)))
            for rel in liste:
                x = lus.get(dans_racine(rel), {})
                ok_lat, ok_lon = x.get("GPSLatitude"), x.get("GPSLongitude")
                ancien = cache.get(rel, [])
                ancien = (ancien + [None, None, "", None, None, None])[:7] if ancien else [0, None, None, "", None, None, None]
                if pos is None and ok_lat is None:
                    cache[rel] = [int(os.path.getmtime(dans_racine(rel))), None, None] + ancien[3:]
                elif pos and ok_lat is not None and abs(ok_lat - pos[0]) < 1e-4 and abs(ok_lon - pos[1]) < 1e-4:
                    if not annulation:
                        gps_avant.setdefault(rel, ancien[1:3] if ancien[1] is not None else None)
                    date = str(x.get("DateTimeOriginal") or x.get("CreateDate") or x.get("ModifyDate") or ancien[3] or "")[:10].replace(":", "-")
                    cache[rel] = [int(os.path.getmtime(dans_racine(rel))), round(ok_lat, 6), round(ok_lon, 6), date] + ancien[4:]
                else:
                    continue
                faits.append(rel)
                if annulation:
                    gps_avant.pop(rel, None)
        tmp = CACHE_GPS.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache))
        os.replace(tmp, CACHE_GPS)
    return faits


# ---------- compléter dates et lieux d'après les dossiers ----------
_compl = {"cle": None, "res": None, "villes": None}
LOTS = DONNEES / "completer_annulation.json"  # pour « Annuler » : anciennes valeurs de chaque lot écrit
IGNORES = DONNEES / "completer_ignores.json"


def villes_completer():
    import completer_sherlock as cs
    if not _compl["villes"]:
        _compl["villes"] = cs.Villes(json.loads((ICI / "villes.json").read_text(encoding="utf-8")),
                                     json.loads((ICI / "villes_etrangeres.json").read_text(encoding="utf-8")))
    return cs, _compl["villes"]


def calcul_completer():
    cs, villes = villes_completer()
    inf = infos()
    cle = (_infos["mtime"], len(corbeille_session))
    if _compl["cle"] != cle:
        try:
            noms = tous_les_noms()
        except Exception:
            noms = set()
        _compl["res"] = cs.propositions(inf, villes, noms, ANNEE_MAX, set(corbeille_session))
        _compl["cle"] = cle
    return _compl["res"]


def ignores():
    try:
        return set(json.loads(IGNORES.read_text()))
    except (OSError, ValueError):
        return set()


def resume_completer(montrer_ignores=False):
    from collections import Counter
    ign = ignores()
    l = []
    for dossier, r in sorted(calcul_completer().items()):
        if dossier in ign and not montrer_ignores:
            continue
        pd = [p for p in r["props"] if "date" in p]
        pl_ = [p for p in r["props"] if "lieu" in p]
        x = {"dossier": dossier, "total": r["total"], "ignore": dossier in ign,
             "photos": [p["p"] for p in r["props"][:8]]}
        if pd:
            ds = sorted(p["date"] for p in pd)
            x["dates"] = {"n": len(pd), "de": ds[0], "a": ds[-1], "comment": Counter(p["comment"] for p in pd).most_common(1)[0][0]}
        if pl_:
            pos, n = Counter(tuple(round(c, 4) for c in p["lieu"]) for p in pl_).most_common(1)[0]
            src = Counter(p["source"] for p in pl_).most_common(1)[0][0]
            vd = r.get("ville_dossier")
            if src == "nom du dossier" and vd:
                ville(*pos)  # charge la liste des pays
                nom = f"{vd['nom']} · {_villes['pays'].get(vd['pays'], vd['pays'])}"
            else:
                nom = ville(*pos)
            x["lieux"] = {"n": len(pl_), "lat": pos[0], "lon": pos[1], "ville": nom or "",
                          "source": Counter(p["source"] for p in pl_).most_common(1)[0][0], "varies": n < len(pl_)}
        l.append(x)
    return l


def lire_tags(chemins):
    r = subprocess.run([exiftool(), "-j", "-n", "-DateTimeOriginal", "-CreateDate", "-GPSLatitude", "-GPSLongitude", "--", *chemins],
                       capture_output=True, text=True, timeout=1200)
    return {x["SourceFile"]: x for x in json.loads(r.stdout or "[]")}


def ecrire_lot(ecritures):
    """ecritures : {chemin: [arguments exiftool]} écrits en un seul passage d'exiftool (rapide pour des centaines de photos)."""
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".args", delete=False, encoding="utf-8") as f:
        for chemin, args in ecritures.items():
            f.write("\n".join(["-overwrite_original", "-P", "-q", "-q", *args, chemin, "-execute"]) + "\n")
    try:
        subprocess.run([exiftool(), "-charset", "filename=utf8", "-@", f.name], capture_output=True, timeout=3600)
    finally:
        os.unlink(f.name)


def args_gps(lat, lon):
    if lat is None:
        return ["-GPSLatitude=", "-GPSLongitude=", "-GPSLatitudeRef=", "-GPSLongitudeRef="]
    return [f"-GPSLatitude={abs(lat)}", f"-GPSLatitudeRef={'N' if lat >= 0 else 'S'}",
            f"-GPSLongitude={abs(lon)}", f"-GPSLongitudeRef={'E' if lon >= 0 else 'W'}"]


def maj_cache(cache, rel, lus):
    """Recopie dans infos.json ce qui est réellement dans le fichier après écriture."""
    x = lus.get(dans_racine(rel), {})
    v = (cache.get(rel) or [0, None, None, "", None, None, os.path.getsize(dans_racine(rel))])
    v = (v + [None] * 7)[:7]
    v[0] = int(os.path.getmtime(dans_racine(rel)))
    lat, lon = x.get("GPSLatitude"), x.get("GPSLongitude")
    v[1], v[2] = (round(lat, 6), round(lon, 6)) if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) else (None, None)
    v[3] = str(x.get("DateTimeOriginal") or x.get("CreateDate") or "")[:10].replace(":", "-")
    cache[rel] = v


def completer(dossier, avec_dates, avec_lieux, date_force=None, lieu_force=None):
    if not exiftool():
        threading.Thread(target=installer_exiftool, daemon=True).start()
        raise RuntimeError("exiftool s'installe, réessaie dans une minute")
    if etat_gps["statut"] == "en cours":
        raise RuntimeError("lecture des photos en cours, réessaie dans un moment")
    r = calcul_completer().get(dossier)
    if not r:
        return {"lot": None, "dates": 0, "lieux": 0}
    ecritures, attendu = {}, {}
    for p in r["props"]:
        ch = dans_racine(p["p"])
        if not ch:
            continue
        args = []
        if avec_dates and "date" in p:
            d = (date_force or p["date"]).replace("-", ":") + " 12:00:00"
            args += [f"-DateTimeOriginal={d}", f"-CreateDate={d}"]
            attendu.setdefault(p["p"], {})["date"] = (date_force or p["date"])
        if avec_lieux and "lieu" in p:
            la, lo = lieu_force or p["lieu"]
            args += args_gps(la, lo)
            attendu.setdefault(p["p"], {})["lieu"] = (la, lo)
        if args:
            ecritures[ch] = args
    if not ecritures:
        return {"lot": None, "dates": 0, "lieux": 0}
    with verrou_gps:
        avant = lire_tags(list(ecritures))
        ecrire_lot(ecritures)
        lus = lire_tags(list(ecritures))
        cache = json.loads(CACHE_GPS.read_text()) if CACHE_GPS.exists() else {}
        lot, nd, nl = {}, 0, 0
        for rel, att in attendu.items():
            ch = dans_racine(rel)
            x = lus.get(ch, {})
            ok = False
            if "date" in att and str(x.get("DateTimeOriginal") or "")[:10].replace(":", "-") == att["date"]:
                nd += 1; ok = True
            if "lieu" in att and isinstance(x.get("GPSLatitude"), (int, float)) and abs(x["GPSLatitude"] - att["lieu"][0]) < 1e-4:
                nl += 1; ok = True
            if ok:
                a = avant.get(ch, {})
                lot[rel] = [a.get("DateTimeOriginal"), a.get("CreateDate"), a.get("GPSLatitude"), a.get("GPSLongitude")]
                maj_cache(cache, rel, lus)
        tmp = CACHE_GPS.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache))
        os.replace(tmp, CACHE_GPS)
        id_lot = None
        if lot:
            try:
                lots = json.loads(LOTS.read_text())
            except (OSError, ValueError):
                lots = {}
            id_lot = str(int(time.time() * 1000))
            lots[id_lot] = lot
            for k in sorted(lots)[:-30]:  # on garde les 30 derniers lots
                del lots[k]
            tmp = LOTS.with_suffix(".tmp")
            tmp.write_text(json.dumps(lots))
            os.replace(tmp, LOTS)
    return {"lot": id_lot, "dates": nd, "lieux": nl}


def annuler_completer(id_lot):
    try:
        lots = json.loads(LOTS.read_text())
    except (OSError, ValueError):
        lots = {}
    lot = lots.get(id_lot)
    if not lot:
        raise Requete("rien à annuler")
    ecritures = {}
    for rel, (dto, cd, la, lo) in lot.items():
        ch = dans_racine(rel)
        if ch:
            ecritures[ch] = [f"-DateTimeOriginal={dto or ''}", f"-CreateDate={cd or ''}"] + args_gps(
                la if isinstance(la, (int, float)) else None, lo)
    with verrou_gps:
        ecrire_lot(ecritures)
        lus = lire_tags(list(ecritures))
        cache = json.loads(CACHE_GPS.read_text()) if CACHE_GPS.exists() else {}
        for rel in lot:
            if dans_racine(rel):
                maj_cache(cache, rel, lus)
        tmp = CACHE_GPS.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache))
        os.replace(tmp, CACHE_GPS)
        del lots[id_lot]
        LOTS.write_text(json.dumps(lots))
    return {"faits": len(ecritures)}


# ---------- ranger les photos par événement de l'agenda ----------
AGENDA = ICI / "agenda.json"  # événements de Google Agenda, tenus à jour par Claude (jamais publié)
HEURES = DONNEES / "heures.json"  # {chemin: [mtime, "HH:MM"]} : heure de prise de vue, lue seulement quand elle sert
LOTS_EV = DONNEES / "evenements_annulation.json"
IGNORES_EV = DONNEES / "evenements_ignores.json"
_ev = {"cle": None, "res": {}}
verrou_ranger = threading.Lock()


def lire_json(f, defaut):
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaut


def ecrire_json(f, data):
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)


def heures_de(rels):
    """Heure de prise de vue (HH:MM) des photos demandées ; relue avec exiftool seulement si elle manque."""
    inf, cache = infos(), lire_json(HEURES, {})
    manque = [r for r in rels if r in inf and (cache.get(r) or [None])[0] != inf[r][0]]
    if manque and exiftool():
        import tempfile
        for i in range(0, len(manque), 2000):
            lot = manque[i:i + 2000]
            with tempfile.NamedTemporaryFile("w", suffix=".args", delete=False, encoding="utf-8") as f:
                f.write("\n".join(dans_racine(r) or "" for r in lot))
            try:
                out = subprocess.run([exiftool(), "-charset", "filename=utf8", "-j", "-d", "%H:%M",
                                      "-DateTimeOriginal", "-CreateDate", "-@", f.name], capture_output=True, text=True, timeout=1800).stdout
            finally:
                os.unlink(f.name)
            lus = {x["SourceFile"]: x for x in json.loads(out or "[]")}
            for r in lot:
                x = lus.get(dans_racine(r) or "", {})
                h = str(x.get("DateTimeOriginal") or x.get("CreateDate") or "")
                cache[r] = [inf[r][0], h if re.fullmatch(r"\d{2}:\d{2}", h) else ""]
        ecrire_json(HEURES, cache)
    return {r: (cache.get(r) or [0, ""])[1] for r in rels}


def personnes_de(rels):
    from collections import Counter
    rels = set(rels)
    vus = {(rel, n) for _, _, rel, _, n in resolution()[0] if n and rel in rels}
    return Counter(n for _, n in vus).most_common()


def calcul_evenements():
    import evenements_sherlock as es
    agenda = lire_json(AGENDA, {})
    cle = (_infos["mtime"], len(corbeille_session), agenda.get("maj"))
    if _ev["cle"] != cle:
        evts, inf = agenda.get("evenements", []), infos()
        heures = heures_de(es.jours_a_horaires(inf, evts, ANNEE_MAX))
        res = es.propositions(inf, evts, heures, personnes_de, ANNEE_MAX, set(corbeille_session) | _infos.get("live", set()))
        _ev.update(cle=cle, res={g["id"]: g for g in res})
    return _ev["res"]


def resume_evenements(tous=False):
    ign = set(lire_json(IGNORES_EV, []))
    l = []
    for g in calcul_evenements().values():
        if g["id"] in ign and not tous:
            continue
        x = {k: v for k, v in g.items() if k != "photos"}
        x["ignore"] = g["id"] in ign
        x["apercu"] = [r for r in g["photos"] if not r.lower().endswith(VIDEOS)][:8]
        l.append(x)
    maj = lire_json(AGENDA, {}).get("maj", "")
    return {"evenements": l, "agenda": maj, "sans_agenda": not AGENDA.exists()}


def nom_valide(nom):
    nom = re.sub(r"[/\\:]", "-", nom).strip(" .")
    if not nom or nom.startswith("."):
        raise Requete("nom de dossier invalide")
    return nom[:180]


def args_mots(titre, mots, jpeg):
    a = [f"-XMP-dc:Title={titre}"]
    for m in mots:
        a += [f"-XMP-dc:Subject-={m}", f"-XMP-dc:Subject+={m}"]
        if jpeg:
            a += [f"-IPTC:Keywords-={m}", f"-IPTC:Keywords+={m}"]
    if jpeg:
        a += ["-IPTC:CodedCharacterSet=UTF8", f"-IPTC:ObjectName={titre[:64]}"]
    return a


def lire_mots(chemins):
    if not chemins:
        return {}
    r = subprocess.run([exiftool(), "-j", "-XMP-dc:Title", "-XMP-dc:Subject", "-IPTC:Keywords", "-IPTC:ObjectName", "--", *chemins],
                       capture_output=True, text=True, timeout=1800)
    return {x["SourceFile"]: x for x in json.loads(r.stdout or "[]")}


def en_liste(v):
    return [] if v is None else [str(x) for x in v] if isinstance(v, list) else [str(v)]


def deplacer_refs(paires):
    """Après un déplacement : infos.json, visages, favoris et heures suivent les fichiers (ancien chemin -> nouveau)."""
    if not paires:
        return
    with verrou_gps:
        cache = lire_json(CACHE_GPS, {})
        for a, b in paires:
            if a in cache:
                cache[b] = cache.pop(a)
        ecrire_json(CACHE_GPS, cache)
    h = lire_json(HEURES, {})
    for a, b in paires:
        if a in h:
            h[b] = h.pop(a)
    ecrire_json(HEURES, h)
    if VIS_DB.exists():
        db = base_vis()
        db.executemany("UPDATE photos SET rel=? WHERE rel=?", [(b, a) for a, b in paires])
        db.executemany("UPDATE visages SET rel=? WHERE rel=?", [(b, a) for a, b in paires])
        db.commit()
    with verrou_fav:
        fav = favoris()
        if fav & {a for a, _ in paires}:
            d = dict(paires)
            (DONNEES / "favoris.json").write_text(json.dumps(sorted(d.get(r, r) for r in fav), ensure_ascii=False))


def vider_dossiers(dossiers):
    """Supprime les dossiers devenus vides (un .DS_Store seul compte comme vide) ; renvoie ceux supprimés."""
    faits = []
    for rel in sorted(set(dossiers), key=len, reverse=True):
        p = os.path.join(RACINE, rel)
        try:
            restes = [f for f in os.listdir(p) if f != ".DS_Store"]
            if rel and not restes:
                if os.path.exists(os.path.join(p, ".DS_Store")):
                    os.remove(os.path.join(p, ".DS_Store"))
                os.rmdir(p)
                faits.append(rel)
        except OSError:
            pass
    return faits


def ranger(id_ev, nom, avec_mots):
    if etat_vis["statut"] == "en cours" or etat_gps["statut"] == "en cours":
        raise RuntimeError("une analyse des photos est en cours, réessaie quand elle est finie")
    if avec_mots and not exiftool():
        threading.Thread(target=installer_exiftool, daemon=True).start()
        raise RuntimeError("exiftool s'installe, réessaie dans une minute")
    g = calcul_evenements().get(id_ev)
    if not g:
        raise Requete("événement inconnu")
    nom = nom_valide(nom)
    dest_rel = os.path.join(g["debut"][:4], nom)
    with verrou_ranger:
        # chaque photo emmène sa vidéo de Live Photo (même nom, même dossier)
        fichiers = list(g["photos"])
        deja = set(fichiers)
        inf = infos()
        for r in g["photos"]:
            base = os.path.splitext(r)[0]
            for ext in VIDEOS + tuple(e.upper() for e in VIDEOS):
                if base + ext in inf and base + ext not in deja:
                    fichiers.append(base + ext); deja.add(base + ext)
        lot = {"dest": dest_rel, "deplaces": [], "mots": {}, "dossiers": []}
        photos = [r for r in fichiers if not r.lower().endswith(VIDEOS) and dans_racine(r)]
        if avec_mots and photos:
            chemins = [dans_racine(r) for r in photos]
            avant = lire_mots(chemins)
            ecrire_lot({c: args_mots(g["titre"], g["mots"], c.lower().endswith((".jpg", ".jpeg"))) for c in chemins})
            for r, c in zip(photos, chemins):
                x = avant.get(c, {})
                lot["mots"][r] = [x.get("Title"), en_liste(x.get("Subject")), en_liste(x.get("Keywords")), x.get("ObjectName")]
        os.makedirs(os.path.join(RACINE, dest_rel), exist_ok=True)
        sources = set()
        for r in fichiers:
            src = dans_racine(r)
            if not src or not os.path.exists(src):
                continue
            if os.path.dirname(r) == dest_rel:
                continue
            b, ext = os.path.splitext(os.path.basename(r))
            dst_rel, n = os.path.join(dest_rel, b + ext), 2
            while os.path.exists(os.path.join(RACINE, dst_rel)):
                dst_rel, n = os.path.join(dest_rel, f"{b} {n}{ext}"), n + 1
            shutil.move(src, os.path.join(RACINE, dst_rel))
            lot["deplaces"].append([r, dst_rel])
            sources.add(os.path.dirname(r))
        lot["mots"] = {dict(lot["deplaces"]).get(r, r): v for r, v in lot["mots"].items()}
        deplacer_refs(lot["deplaces"])
        lot["dossiers"] = vider_dossiers(sources)
        lots = lire_json(LOTS_EV, {})
        id_lot = str(int(time.time() * 1000))
        lots[id_lot] = lot
        for k in sorted(lots)[:-30]:
            del lots[k]
        ecrire_json(LOTS_EV, lots)
    threading.Thread(target=maj_index, daemon=True).start()  # la recherche suit les nouveaux chemins
    return {"lot": id_lot, "deplaces": len(lot["deplaces"]), "mots": len(lot["mots"]), "dossier": dest_rel}


def annuler_ranger(id_lot):
    lots = lire_json(LOTS_EV, {})
    lot = lots.get(id_lot)
    if not lot:
        raise Requete("rien à annuler")
    with verrou_ranger:
        retour = []
        for a, b in lot["deplaces"]:
            src = os.path.join(RACINE, b)
            if os.path.exists(src) and not os.path.exists(os.path.join(RACINE, a)):
                os.makedirs(os.path.dirname(os.path.join(RACINE, a)), exist_ok=True)
                shutil.move(src, os.path.join(RACINE, a))
                retour.append([b, a])
        deplacer_refs(retour)
        chemin_de = {b: a for b, a in retour}
        ecritures = {}
        for r, (titre, sujets, mots, objet) in lot["mots"].items():
            c = dans_racine(chemin_de.get(r, r))
            if not c or not os.path.exists(c):
                continue
            a = [f"-XMP-dc:Title={titre or ''}", "-XMP-dc:Subject="] + [f"-XMP-dc:Subject+={m}" for m in sujets]
            if c.lower().endswith((".jpg", ".jpeg")):
                a += ["-IPTC:Keywords="] + [f"-IPTC:Keywords+={m}" for m in mots] + [f"-IPTC:ObjectName={objet or ''}"]
            ecritures[c] = a
        if ecritures and exiftool():
            ecrire_lot(ecritures)
        vider_dossiers([lot["dest"]])
        del lots[id_lot]
        ecrire_json(LOTS_EV, lots)
    threading.Thread(target=maj_index, daemon=True).start()
    return {"faits": len(retour)}


def doublons(annees, seuil):
    if not PY_NUMPY.exists():
        raise RuntimeError("outil d'analyse absent (.tri_photos_venv)")
    r = subprocess.run([str(PY_NUMPY), str(ICI / "doublons_sherlock.py"), RACINE, ",".join(sorted(annees)), str(seuil)],
                       capture_output=True, text=True, timeout=900)
    if r.returncode:
        raise RuntimeError(r.stderr.strip()[-300:] or "analyse des doublons échouée")
    res = json.loads(r.stdout)
    for groupes in res.values():
        for g in groupes:
            enrichir(g)
    return res
REQUETES_RATEES = [("floue", "a blurry out of focus photo"), ("floue", "a motion blurred shaky photo"),
                   ("sombre", "a very dark black photo"), ("brulee", "an overexposed white washed out photo"),
                   ("erreur", "a photo taken by accident inside a pocket"), ("erreur", "an accidental photo of the floor"),
                   ("erreur", "a finger covering the camera lens")]
SEUILS = {"nette": 50, "sombre": 30, "brulee": 225, "erreur": 0.26, "erreur_nette": 150}  # réglés sur les photos de 2024


def rclip_top(q, n):
    r = subprocess.run(["rclip", "--json", "-n", "-t", str(n), "--", q], cwd=RACINE, capture_output=True, text=True, timeout=600)
    base = os.path.realpath(RACINE) + os.sep
    for x in json.loads(r.stdout or "[]"):
        f = os.path.realpath(x["filepath"])
        if f.startswith(base) and os.path.isfile(f):
            yield f[len(base):], x["score"]


def ratees(annees, brut=False):
    """Candidats proposés par l'IA (rclip), puis vérifiés sur l'image : netteté et exposition."""
    from concurrent.futures import ThreadPoolExecutor
    cand = {}
    with ThreadPoolExecutor(2) as ex:
        for (cat, q), res in zip(REQUETES_RATEES, ex.map(lambda cq: list(rclip_top(cq[1], 1500)), REQUETES_RATEES)):
            for rel, sc in res:
                parts = rel.split(os.sep)
                if "A_SUPPRIMER" in parts or (annees and parts[0] not in annees):
                    continue
                d = cand.setdefault(rel, {})
                d[cat] = max(d.get(cat, 0), round(sc, 3))
    with ThreadPoolExecutor(4) as ex:
        vig = dict(zip(cand, ex.map(lambda r: vignette(dans_racine(r), 420) if dans_racine(r) else None, cand)))
    r = subprocess.run([str(PY_NUMPY), str(ICI / "mesures_sherlock.py")], input=json.dumps([str(v) for v in vig.values() if v]),
                       capture_output=True, text=True, timeout=900)
    mes = json.loads(r.stdout or "{}")
    sortie = []
    for rel, sc in cand.items():
        m = mes.get(str(vig[rel])) if vig[rel] else None
        if not m:
            continue
        moy, p5, p95, nette = m
        if brut:
            sortie.append({"p": rel, "scores": sc, "mesures": m})
            continue
        raison = ("sombre" if p95 < 3 * SEUILS["sombre"] and moy < SEUILS["sombre"] else
                  "brulee" if moy > SEUILS["brulee"] and p5 > 150 else
                  "erreur" if sc.get("erreur", 0) >= SEUILS["erreur"] and nette < SEUILS["erreur_nette"] else
                  "floue" if "floue" in sc and nette < SEUILS["nette"] else None)
        if raison:
            sortie.append({"p": rel, "taille": os.path.getsize(dans_racine(rel)), "raison": raison, "nette": nette})
    enrichir(sortie)
    ordre = ["floue", "sombre", "brulee", "erreur"]
    sortie.sort(key=lambda x: (ordre.index(x["raison"]), x["nette"]) if not brut else 0)
    return sortie


# ---------- visages ----------
VIS_DB = Path.home() / "Library/Application Support/SherlockPics/visages.db"
NOMS_DB = VIS_DB.with_name("noms.db")  # à part : la base des visages est occupée en écriture pendant l'analyse
etat_vis = {"statut": "", "message": ""}


def base_vis():
    VIS_DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(VIS_DB), timeout=60)
    db.execute("ATTACH DATABASE ? AS n", (str(NOMS_DB),))
    db.execute("CREATE TABLE IF NOT EXISTS n.noms(visage INTEGER PRIMARY KEY, nom TEXT)")
    return db


def opencv_pret():
    return subprocess.run([str(PY_NUMPY), "-c", "import cv2"], capture_output=True).returncode == 0


def scanner_visages():
    if etat_vis["statut"] == "en cours" or not PY_NUMPY.exists():
        return
    etat_vis.update(statut="en cours", message="préparation de l'analyse des visages…")
    subprocess.run(["pkill", "-f", "visages_sherlock.py"])  # une analyse laissée par une ancienne version
    try:
        if not opencv_pret():
            subprocess.run([str(PY_NUMPY), "-m", "pip", "install", "-q", "opencv-python-headless"], capture_output=True)
        pr = subprocess.Popen([str(PY_NUMPY), str(ICI / "visages_sherlock.py"), "analyser", RACINE, str(VIS_DB), str(ICI / "modeles")],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        for ligne in pr.stdout:
            etat_vis["message"] = ligne.strip()
        pr.wait()
        etat_vis["statut"] = "terminé" if pr.returncode == 0 else "erreur"
    except Exception as e:
        etat_vis.update(statut="erreur", message=str(e))


def normaliser(t):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


EXCLU = "—"  # visage retiré d'une personne (« ce n'est pas elle ») sans autre nom


def resolution():
    """Nom de chaque visage : son nom donné à la main, sinon le nom majoritaire de son groupe.
    Renvoie (liste [(id, groupe, rel, aire, nom ou None)], {groupe: nom majoritaire})."""
    if not VIS_DB.exists():
        return [], {}
    db = base_vis()
    explicites = dict(db.execute("SELECT visage, nom FROM n.noms"))
    lignes = db.execute("SELECT id, groupe, rel, w*h FROM visages WHERE groupe IS NOT NULL").fetchall()
    votes = {}
    for i, g, _, _ in lignes:
        n = explicites.get(i)
        if n and n != EXCLU:
            votes.setdefault(g, {}).setdefault(n, 0)
            votes[g][n] += 1
    majo = {g: max(v, key=v.get) for g, v in votes.items()}
    res = []
    for i, g, rel, aire in lignes:
        n = explicites.get(i)
        res.append((i, g, rel, aire, None if n == EXCLU else (n or majo.get(g))))
    return res, majo


def tous_les_noms():
    return {n for *_, n in resolution()[0] if n}


def noms_dans(q):
    """Repère les noms de personnes connus dans la recherche ; renvoie (noms, texte restant)."""
    import re
    trouves, reste = [], normaliser(q)
    for nom in sorted(tous_les_noms(), key=len, reverse=True):
        motif = r"\b" + re.escape(normaliser(nom)) + r"\b"
        if re.search(motif, reste):
            trouves.append(nom)
            reste = re.sub(motif, " ", reste)
    reste = re.sub(r"^(\s|,|et\b|avec\b)+|(\s|,|et\b|avec\b)+$", "", reste)
    return trouves, (reste if trouves else q)


def photos_de(nom):
    return {rel for _, _, rel, _, n in resolution()[0] if n == nom}


def personnes():
    """Une carte par personne nommée, et une par groupe de visages encore sans nom (3 photos ou plus)."""
    grp = {}
    for i, g, rel, aire, nom in resolution()[0]:
        cle = ("n", nom) if nom else ("g", g)
        d = grp.setdefault(cle, {"rels": set(), "rep": (-1, i), "groupes": set()})
        d["rels"].add(rel); d["groupes"].add(g)
        if (aire or 0) > d["rep"][0]:
            d["rep"] = (aire or 0, i)
    l = [{"nom": c[1] if c[0] == "n" else "", "groupe": c[1] if c[0] == "g" else min(d["groupes"]), "n": len(d["rels"]), "visage": d["rep"][1]}
         for c, d in grp.items() if c[0] == "n" or len(d["rels"]) >= 3]
    l.sort(key=lambda x: (not x["nom"], x["nom"].lower() if x["nom"] else -x["n"]))
    nommes = [x for x in l if x["nom"]]
    return nommes + [x for x in l if not x["nom"]][:200]


def visages_de(nom, groupe):
    """Visages d'une personne nommée (nom) ou d'un groupe encore sans nom."""
    return [(i, rel) for i, g, rel, _, n in resolution()[0] if (n == nom if nom else (g == groupe and not n))]


def nommer(groupe, nom, ancien=""):
    """Donne un nom à une personne : tous ses visages (personne déjà nommée `ancien`, sinon le groupe sans nom)."""
    ids = [i for i, _ in visages_de(ancien, groupe)]
    return nommer_visages(ids, nom, effacer=not nom)


def nommer_visages(ids, nom, effacer=False):
    """Nom posé à la main sur des visages précis. nom vide : « ce n'est pas cette personne »."""
    db = base_vis()
    if effacer:
        db.executemany("DELETE FROM n.noms WHERE visage=?", [(i,) for i in ids])
    else:
        db.executemany("INSERT OR REPLACE INTO n.noms VALUES(?,?)", [(i, nom or EXCLU) for i in ids])
    db.commit()
    return len(ids)


corbeille_session = {}  # chemin dans la corbeille -> chemin d'origine (pour « Annuler »)


def dossier_corbeille(chemin):
    """Corbeille du volume qui contient le fichier (comme le Finder), sinon celle de l'utilisateur."""
    vol = chemin.split(os.sep)
    if len(vol) > 2 and vol[1] == "Volumes":
        return os.path.join(os.sep, vol[1], vol[2], ".Trashes", str(os.getuid()))
    return str(Path.home() / ".Trash")


def mettre_corbeille(rels):
    faits = []
    for rel in rels:
        p = dans_racine(rel)
        if not p:
            continue
        dest_dir = dossier_corbeille(p)
        os.makedirs(dest_dir, mode=0o700, exist_ok=True)
        base, ext = os.path.splitext(os.path.basename(p))
        dest, n = os.path.join(dest_dir, base + ext), 2
        while os.path.exists(dest):
            dest, n = os.path.join(dest_dir, f"{base} {n}{ext}"), n + 1
        shutil.move(p, dest)
        corbeille_session[rel] = dest
        faits.append(rel)
    return faits


def restaurer(rels):
    faits = []
    for rel in rels:
        dest = corbeille_session.get(rel)
        orig = os.path.join(RACINE, rel)
        if dest and os.path.exists(dest) and not os.path.exists(orig):
            os.makedirs(os.path.dirname(orig), exist_ok=True)
            shutil.move(dest, orig)
            corbeille_session.pop(rel)
            faits.append(rel)
    return faits


def annees():
    try:
        return sorted(d for d in os.listdir(RACINE) if d.isdigit() and len(d) == 4)
    except OSError:
        return []


def maj_index():
    etat["index"] = "en cours"
    r = subprocess.run(["rclip", "-t", "1", "photo"], cwd=RACINE, capture_output=True, text=True)
    etat["index"] = "terminé" if r.returncode == 0 else "erreur"


def installer_traducteur():
    if TRAD_PY.exists():
        return
    etat["traducteur"] = "installation"
    script = f'''command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
UV=$(command -v uv || echo "$HOME/.local/bin/uv")
"$UV" venv --python 3.12 "$HOME/.traducteur_venv" && VIRTUAL_ENV="$HOME/.traducteur_venv" "$UV" pip install -q ctranslate2 sentencepiece \
&& "$HOME/.traducteur_venv/bin/python" "{ICI / 'traduire.py'}" test'''
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    etat["traducteur"] = "prêt" if r.returncode == 0 and TRAD_PY.exists() else "absent"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def envoyer(self, code, corps, type_="application/json; charset=utf-8", cache=False):
        if isinstance(corps, (dict, list)):
            corps = json.dumps(corps, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(corps)))
        if cache:
            self.send_header("Cache-Control", "max-age=86400")
        elif type_.startswith("text/html"):
            self.send_header("Cache-Control", "no-store")  # toujours la dernière version de l'interface
        try:
            self.end_headers()
            self.wfile.write(corps)
        except (BrokenPipeError, ConnectionResetError):
            pass  # la page a été fermée ou a changé avant la fin de l'envoi

    MODIFIANTES = {"/api/corbeille", "/api/restaurer", "/api/placer", "/api/annuler_gps", "/api/dater", "/api/annuler_date", "/api/completer", "/api/annuler_completer", "/api/ignorer_dossier", "/api/ranger", "/api/annuler_ranger", "/api/ignorer_evenement", "/api/nommer", "/api/nommer_visages", "/api/finder",
                   "/api/ouvrir", "/api/favori", "/api/envoi", "/api/maj_index"}

    def do_GET(self):
        etat["derniere"] = time.time()
        u = urllib.parse.urlparse(self.path)
        a = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        if self.headers.get("Host") not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
            return self.envoyer(403, {"erreur": "accès refusé"})  # protège contre une page web qui se ferait passer pour le serveur
        if u.path in self.MODIFIANTES and self.headers.get("X-Sherlock") != JETON:
            return self.envoyer(403, {"erreur": "action refusée : recharge la page"})
        try:
            self.router(u.path, a)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (Requete, KeyError, json.JSONDecodeError) as e:
            self.envoyer(400, {"erreur": str(e) if isinstance(e, Requete) else "paramètre manquant ou invalide"})
        except Exception as e:
            self.envoyer(500, {"erreur": str(e)})

    def router(self, chemin, a):
        def liste_p():
            v = json.loads(a.get("p", "[]"))
            if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                raise Requete("liste de photos invalide")
            return v

        def nombre(cle, mini, maxi, defaut=None):
            try:
                v = float(a[cle]) if cle in a or defaut is None else defaut
            except ValueError:
                raise Requete(f"{cle} invalide")
            if not (mini <= v <= maxi):  # rejette aussi NaN
                raise Requete(f"{cle} hors limites")
            return v

        ans = {x for x in a.get("annees", "").split(",") if x}
        if chemin == "/":
            page = (ICI / "recherche_photos.html").read_text(encoding="utf-8").replace("__JETON__", JETON)
            return self.envoyer(200, page.encode(), "text/html; charset=utf-8")
        if chemin.startswith("/carte/"):
            f = ICI / "carte" / os.path.basename(chemin)
            if f.suffix in (".js", ".css") and f.is_file():
                typ = "text/css" if f.suffix == ".css" else "application/javascript"
                return self.envoyer(200, f.read_bytes(), typ + "; charset=utf-8", cache=True)
            return self.envoyer(404, {"erreur": "introuvable"})
        if chemin == "/ping":
            return self.envoyer(200, {"ok": True, "v": VERSION})
        if chemin == "/api/etat":
            return self.envoyer(200, {"annees": annees(), "disque": os.path.isdir(RACINE), "index": etat["index"],
                                      "traducteur": etat["traducteur"], "infos": etat_gps, "visages": etat_vis})
        if chemin == "/api/chercher":
            q = a.get("q", "").strip()
            if not q:
                raise Requete("recherche vide")
            return self.envoyer(200, chercher(q, ans))
        if chemin in ("/vignette", "/grande"):
            p = dans_racine(a.get("p", ""))
            v = p and vignette(p, 420 if chemin == "/vignette" else 2000)
            if not v:
                return self.envoyer(404, {"erreur": "image illisible"})
            return self.envoyer(200, v.read_bytes(), "image/jpeg", cache=True)
        if chemin in ("/api/finder", "/api/ouvrir"):
            p = dans_racine(a.get("p", ""))
            if p:
                subprocess.run(["open", "-R", p] if chemin == "/api/finder" else ["open", p])
            return self.envoyer(200, {"ok": bool(p)})
        if chemin == "/api/infos":
            return self.envoyer(200, details(a.get("p", "")))
        if chemin == "/api/gps":
            if not CACHE_GPS.exists() or a.get("maj"):
                threading.Thread(target=scanner_gps, daemon=True).start()
                time.sleep(0.3)
            return self.envoyer(200, {"points": points_gps(ans), "statut": etat_gps["statut"], "message": etat_gps["message"]})
        if chemin == "/api/placer":
            return self.envoyer(200, {"faits": placer(liste_p(), nombre("lat", -90, 90), nombre("lon", -180, 180))})
        if chemin == "/api/annuler_gps":
            rels = [r for r in liste_p() if r in gps_avant]
            return self.envoyer(200, {"faits": placer({r: gps_avant[r] for r in rels}, None, None, annulation=True)})
        if chemin == "/api/dater":
            jour, heure = a.get("date", ""), a.get("heure", "") or "12:00"
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", jour) or not re.fullmatch(r"\d{2}:\d{2}", heure):
                raise Requete("date invalide")
            try:
                time.strptime(jour + " " + heure, "%Y-%m-%d %H:%M")
            except ValueError:
                raise Requete("date invalide")
            d = jour.replace("-", ":") + " " + heure + ":00"
            rels = liste_p()
            return self.envoyer(200, {"faits": dater(rels, {r: d for r in rels})})
        if chemin == "/api/annuler_date":
            rels = [r for r in liste_p() if r in date_avant]
            faits = dater(rels, {r: date_avant[r] for r in rels})
            for r in faits:
                date_avant.pop(r, None)
            return self.envoyer(200, {"faits": faits})
        if chemin == "/api/propositions":
            return self.envoyer(200, {"dossiers": resume_completer(bool(a.get("tous"))), "statut": etat_gps["statut"]})
        if chemin == "/api/completer":
            df = a.get("date") or None
            if df and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", df):
                raise Requete("date invalide")
            lf = (nombre("lat", -90, 90), nombre("lon", -180, 180)) if "lat" in a else None
            return self.envoyer(200, completer(a["dossier"], a.get("dates") == "1", a.get("lieux") == "1", df, lf))
        if chemin == "/api/annuler_completer":
            return self.envoyer(200, annuler_completer(a.get("lot", "")))
        if chemin == "/api/evenements":
            return self.envoyer(200, resume_evenements(bool(a.get("tous"))))
        if chemin == "/api/ranger":
            return self.envoyer(200, ranger(a.get("id", ""), a.get("nom", ""), a.get("mots") == "1"))
        if chemin == "/api/annuler_ranger":
            return self.envoyer(200, annuler_ranger(a.get("lot", "")))
        if chemin == "/api/ignorer_evenement":
            ign = set(lire_json(IGNORES_EV, []))
            (ign.discard if a.get("non") else ign.add)(a.get("id", ""))
            ecrire_json(IGNORES_EV, sorted(ign))
            return self.envoyer(200, {"ok": True})
        if chemin == "/api/ignorer_dossier":
            ign = ignores()
            (ign.discard if a.get("non") else ign.add)(a["dossier"])
            IGNORES.write_text(json.dumps(sorted(ign)))
            return self.envoyer(200, {"ok": True})
        if chemin == "/api/geocoder":
            _, villes = villes_completer()
            v = villes.chercher(a.get("q", "").strip().title())
            return self.envoyer(200, {"ville": v and {"nom": v["nom"], "lat": v["lat"], "lon": v["lon"], "texte": (ville(v["lat"], v["lon"]) or "") and f"{v['nom']} · {_villes['pays'].get(v['pays'], v['pays'])}"}})
        if chemin == "/api/chrono":
            return self.envoyer(200, {"mois": chrono(ans), "statut": etat_gps["statut"]})
        if chemin == "/api/mois":
            m = a.get("m", "")
            if not re.fullmatch(r"\d{4}(-\d{2})?", m):
                raise Requete("mois invalide")
            res, total = photos_du_mois(m, ans)
            return self.envoyer(200, {"resultats": res, "total": total})
        if chemin == "/api/taille":
            genre = a.get("genre", "tout")
            if genre not in ("tout", "photos", "videos"):
                raise Requete("genre invalide")
            return self.envoyer(200, plus_gros(ans, int(nombre("min", 0, 1e5, 0) * 1e6), genre))
        if chemin == "/api/favoris":
            l = [r for r in trier_dates(favoris()) if dans_racine(r) and (not ans or r.split(os.sep)[0] in ans)]
            return self.envoyer(200, {"resultats": enrichir([{"p": r} for r in l])})
        if chemin == "/api/favori":
            return self.envoyer(200, {"total": changer_favori(liste_p(), a.get("on") == "1")})
        if chemin == "/api/envoi":
            rels = liste_p()
            if not rels:
                raise Requete("aucune photo choisie")
            return self.envoyer(200, preparer_envoi(rels))
        if chemin == "/api/personnes":
            return self.envoyer(200, {"personnes": personnes(), "statut": etat_vis["statut"], "message": etat_vis["message"]})
        if chemin == "/api/groupe":
            g = int(nombre("g", 0, 1e12))
            rels = {r for (r,) in base_vis().execute("SELECT DISTINCT rel FROM visages WHERE groupe=?", (g,))}
            return self.envoyer(200, {"resultats": enrichir([{"p": r} for r in trier_dates(rels)[:600]])})
        if chemin == "/visage":
            row = base_vis().execute("SELECT vignette FROM visages WHERE id=?", (int(nombre("id", 0, 1e12)),)).fetchone()
            return self.envoyer(200, row[0], "image/jpeg", cache=True) if row else self.envoyer(404, {"erreur": "absent"})
        if chemin == "/api/nommer":
            if "nom" not in a and a.get("effacer") != "1":
                raise Requete("nom manquant")
            nom = " ".join(a.get("nom", "").split())[:40]
            return self.envoyer(200, {"visages": nommer(int(nombre("groupe", 0, 1e12)), nom, a.get("ancien", ""))})
        if chemin == "/api/visages":
            nom = a.get("nom", "")
            l = visages_de(nom, None if nom else int(nombre("groupe", 0, 1e12)))
            inf = infos()
            l.sort(key=lambda x: (date_de(x[1], inf), x[0]), reverse=True)
            return self.envoyer(200, {"visages": [{"id": i, "p": r, "d": date_de(r, inf)} for i, r in l[:3000]], "total": len(l)})
        if chemin == "/api/nommer_visages":
            ids = json.loads(a.get("ids", "[]"))
            if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
                raise Requete("liste de visages invalide")
            nom = " ".join(a.get("nom", "").split())[:40]
            return self.envoyer(200, {"visages": nommer_visages(ids, nom, effacer=a.get("effacer") == "1")})
        if chemin == "/api/ratees":
            return self.envoyer(200, ratees(ans, brut=bool(a.get("brut"))))
        if chemin == "/api/doublons":
            return self.envoyer(200, doublons(ans, nombre("seuil", 0.9, 1, 0.985)))
        if chemin in ("/api/corbeille", "/api/restaurer"):
            rels = liste_p()
            faits = mettre_corbeille(rels) if chemin == "/api/corbeille" else restaurer(rels)
            return self.envoyer(200, {"faits": faits})
        if chemin == "/api/maj_index":
            if etat["index"] != "en cours":
                threading.Thread(target=maj_index, daemon=True).start()
            return self.envoyer(200, {"ok": True})
        self.envoyer(404, {"erreur": "inconnu"})


def surveiller():  # s'arrête tout seul après 3 h sans utilisation (sauf pendant l'analyse des visages)
    while time.time() - etat["derniere"] < 3 * 3600 or etat_vis["statut"] == "en cours":
        time.sleep(60)
    os._exit(0)


if __name__ == "__main__":
    threading.Thread(target=surveiller, daemon=True).start()
    threading.Thread(target=installer_traducteur, daemon=True).start()
    threading.Thread(target=installer_exiftool, daemon=True).start()
    threading.Thread(target=scanner_gps, daemon=True).start()  # infos des nouvelles photos (lieu, date, format, taille)
    threading.Thread(target=scanner_visages, daemon=True).start()  # visages des nouvelles photos
    ThreadingHTTPServer.request_queue_size = 128  # beaucoup de vignettes demandées d'un coup
    ThreadingHTTPServer.daemon_threads = True
    import completer_sherlock, evenements_sherlock  # noqa: F401  (chargés maintenant : plus rien à lire sur le disque ensuite)
    os.chdir(Path.home())  # le dossier courant ne doit pas être sur le disque photo, sinon il ne s'éjecte pas
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
