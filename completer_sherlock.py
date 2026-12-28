"""Propose une date et un lieu aux photos qui n'en ont pas, d'après leur dossier et les photos voisines.

Rien n'est écrit ici : le serveur montre les propositions, et n'écrit dans les fichiers qu'après validation.
Données d'entrée : infos.json {chemin: [mtime, lat, lon, "AAAA-MM-JJ", l, h, octets]}.
"""
import math, os, re, unicodedata

PHOTOS = (".jpg", ".jpeg", ".heic", ".heif", ".tif", ".tiff", ".png")
MOIS = {"janvier": 1, "janv": 1, "fevrier": 2, "fevr": 2, "fev": 2, "mars": 3, "avril": 4, "avr": 4, "mai": 5, "juin": 6,
        "juillet": 7, "juil": 7, "aout": 8, "septembre": 9, "sept": 9, "octobre": 10, "oct": 10, "novembre": 11, "nov": 11,
        "decembre": 12, "dec": 12, "ete": 7, "noel": 12}
# mots de dossier qui ne sont jamais un lieu (évite « Mars », « Time »… pris pour des villes)
MOTS_VIDES = set("""photos photo iphone telephone portable video videos films film a dater trier elements du de des la le les et
chez avec pour sur en au aux un une mon ma mes nos dossier library originals modified data noindex booth anniversaire mariage
enterrement vie garcon fete soiree week end weekend nuit vacances promenade tournage concert spectacle repetition nouvel an
ete hiver printemps automne famille amis copains naissance bapteme photo-booth selfie selfies divers vrac autres camera
scan scans perso maison jardin travaux appartement rue noel paques elections election canon nikon sony olympus
panasonic fuji gopro dcim sdcf root piano centre centrale street scala time plan reine carrefour paradise ville
entree hotel bar cafe restaurant logos rasta part lafayette""".split())
# noms français de villes étrangères (la base les donne en anglais)
EXONYMES = {"moscou": "Moscow", "bruxelles": "Brussels", "athenes": "Athens", "londres": "London", "rome": "Rome",
            "venise": "Venice", "florence": "Florence", "naples": "Naples", "turin": "Turin", "genes": "Genoa",
            "munich": "Munich", "cologne": "Cologne", "varsovie": "Warsaw", "cracovie": "Krakow", "prague": "Prague",
            "lisbonne": "Lisbon", "seville": "Seville", "barcelone": "Barcelona", "geneve": "Geneva", "bale": "Basel",
            "zurich": "Zurich", "pekin": "Beijing", "le caire": "Cairo", "alger": "Algiers", "tanger": "Tangier",
            "beyrouth": "Beirut", "jerusalem": "Jerusalem", "saint petersbourg": "Saint Petersburg",
            "copenhague": "Copenhagen", "edimbourg": "Edinburgh", "anvers": "Antwerpen", "gand": "Gent", "bruges": "Brugge",
            "bucarest": "Bucharest", "belgrade": "Belgrade", "montreal": "Montreal", "quebec": "Quebec", "vienne autriche": "Vienna",
            "mexico": "Mexico City", "la havane": "Havana", "new york": "New York City", "berlin": "Berlin", "madrid": "Madrid"}
def _perso():
    """perso.json (à côté du programme, jamais publié) : lieux absents de la base (villages de moins de 1000 habitants)
    et mots à ne jamais prendre pour une ville (prénoms…). Ex. {"lieux": [["Mon village", 48.1, -1.6, "FR"]], "mots": ["paul"]}"""
    import json
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "perso.json"), encoding="utf-8") as f:
            d = json.load(f)
        return d.get("lieux", []), set(d.get("mots", []))
    except (OSError, ValueError):
        return [], set()


LIEUX_PERSO, MOTS_PERSO = _perso()
RAYON_KM = 15
VOISINAGE = 20  # une date de voisine ne vaut que pour les photos proches dans l'ordre des noms  # positions considérées comme « le même endroit »


def sans_accents(t):
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def valide(d, annee_max):
    return bool(d) and len(d) >= 10 and "1990" <= d[:4] <= annee_max


def date_du_dossier(dossier):
    """(année, mois, jour) tirés des noms de dossiers, du plus profond au plus haut ; None si rien."""
    x = re.search(r"((?:19|20)\d{2})/(0[1-9]|1[0-2])(?:/([0-3]\d))?(?:/|$)", dossier)  # « 2015/08/25 »
    y = re.search(r"(?<!\d)((?:19|20)\d{2})(0[1-9]|1[0-2])([0-3]\d)(?!\d)", dossier)  # « 20150825 »
    if y and 1 <= int(y.group(3)) <= 31:
        return int(y.group(1)), int(y.group(2)), int(y.group(3))
    if x:
        return int(x.group(1)), int(x.group(2)), int(x.group(3)) if x.group(3) and 1 <= int(x.group(3)) <= 31 else None
    parts = [p for p in dossier.split(os.sep) if p]
    annee = mois = jour = None
    for p in reversed(parts):
        t = sans_accents(p)
        a = m = j = None
        x = re.search(r"\b((?:19|20)\d{2})[ _.-]?(0[1-9]|1[0-2])\b", t)
        if x:
            a, m = int(x.group(1)), int(x.group(2))
        else:
            x = re.search(r"\b((?:19|20)\d{2})\b", t)
            if x:
                a = int(x.group(1))
            x = re.search(r"\b(?:(\d{1,2}) )?(" + "|".join(sorted(MOIS, key=len, reverse=True)) + r")\.?(?: ((?:19|20)?\d{2}))?\b", t)
            if x:
                m = MOIS[x.group(2)]
                if x.group(1) and 1 <= int(x.group(1)) <= 31:
                    j = int(x.group(1))
                if x.group(3) and not a:
                    y = int(x.group(3))
                    a = y if y > 1900 else 2000 + y if y < 50 else 1900 + y
        if mois is None and m:
            mois, jour = m, j
        if annee is None and a:
            annee = a
        if annee and mois:
            break
    if annee is None:
        return None
    return annee, mois, jour if mois else None


def km(a, b):
    dx = (b[1] - a[1]) * 111.3 * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(dx, (b[0] - a[0]) * 111.3)


def centre_serre(points):
    """Médiane des positions si elles tiennent dans RAYON_KM ; sinon None (lieux trop différents)."""
    if not points:
        return None
    lat = sorted(p[0] for p in points)[len(points) // 2]
    lon = sorted(p[1] for p in points)[len(points) // 2]
    c = (lat, lon)
    proches = [p for p in points if km(c, p) <= RAYON_KM]
    return c if len(proches) >= 0.8 * len(points) else None


class Villes:
    """Toutes les communes françaises ; à l'étranger, seulement les villes de plus de 50 000 habitants
    (sinon « Alice », « Piano » ou « Root » deviennent des hameaux lointains)."""
    def __init__(self, data, etrangeres):
        self.noms = {}
        for v in LIEUX_PERSO + [v for v in data["villes"] if v[3] == "FR"]:
            self.noms.setdefault(sans_accents(v[0]), []).append(v + [10 ** 9])  # en France d'abord
        for n, la, lo, cc, pop, alts in etrangeres:
            self.noms.setdefault(sans_accents(n), []).append([n, la, lo, cc, pop])
        for fr, en in EXONYMES.items():
            cand = self.noms.get(sans_accents(en))
            if cand:
                self.noms.setdefault(fr, []).append(max(cand, key=lambda c: c[4]))

    def chercher(self, texte, exclus=()):
        """Première ville reconnue dans le texte (2-3 mots d'abord : « Saint Malo », « La Roque d'Anthéron »)."""
        if re.search(r"\b75\d{3}\b", texte):
            texte += " Paris"
        # une rue n'est pas une ville : « rue Lamarck », « 48, bd barbes »
        texte = re.sub(r"(?i)\b(rue|bd|boulevard|avenue|av|place|impasse|allee|allée|quai|chemin)\b.*", " ", texte)
        orig = [m for m in re.split(r"[^A-Za-zÀ-ÿ']+", re.sub(r"\d+", " ", texte).replace("'", "' ")) if m]
        mots = [sans_accents(m) for m in orig]
        for n in (4, 3, 2, 1):
            for i in range(len(mots) - n + 1):
                bloc = mots[i:i + n]
                if any(m in exclus for m in bloc):
                    continue
                if n == 1 and (bloc[0] in MOTS_VIDES or bloc[0] in MOIS or len(bloc[0]) < 4 or not orig[i][0].isupper()):
                    continue  # un seul mot : il doit commencer par une majuscule (« Clisson », pas « arcade »)
                for essai in (" ".join(bloc), "-".join(bloc), " ".join(bloc).replace("' ", "'"), "-".join(bloc).replace("'-", "'")):
                    cand = self.noms.get(essai)
                    if cand:
                        v = max(cand, key=lambda c: c[4])
                        return {"nom": v[0], "lat": v[1], "lon": v[2], "pays": v[3]}
        return None


def propositions(inf, villes, exclus_noms=(), annee_max="2100", corbeille=()):
    """Par dossier : propositions de date et de lieu pour chaque photo qui en manque."""
    dossiers = {}
    for rel, v in inf.items():
        if not rel.lower().endswith(PHOTOS) or rel in corbeille or rel.split(os.sep)[0] in ("A_SUPPRIMER", "_a_verifier"):
            continue
        dossiers.setdefault(os.path.dirname(rel), []).append(rel)
    par_jour = {}  # jour -> positions GPS des photos de ce jour (tous dossiers)
    for rel, v in inf.items():
        if len(v) > 3 and v[1] is not None and valide(v[3], annee_max):
            par_jour.setdefault(v[3], []).append((v[1], v[2]))
    exclus = {m for n in exclus_noms for m in re.split(r"[^a-z]+", sans_accents(n)) if len(m) > 2} | {sans_accents(m) for m in MOTS_PERSO}
    res = {}
    for dossier, rels in dossiers.items():
        rels.sort()
        dd = date_du_dossier(dossier)
        dates = [inf[r][3] if valide(inf[r][3], annee_max) else None for r in rels]
        if dd:  # horloge d'appareil fausse : une date d'une autre année que le dossier ne sert pas de voisine
            dates_voisines = [d if d and int(d[:4]) == dd[0] else None for d in dates]
        else:
            dates_voisines = dates
        gps = [(inf[r][1], inf[r][2]) if inf[r][1] is not None else None for r in rels]
        centre = centre_serre([g for g in gps if g])
        # nom du lieu : on enlève « - Léa, Paul… » (liste de personnes) avant de chercher une ville
        nom_lieu = re.split(r"\s-\s", os.path.basename(dossier))[0] if " - " in os.path.basename(dossier) else os.path.basename(dossier)
        ville_dossier = None
        for partie in [nom_lieu] + list(reversed(dossier.split(os.sep)[:-1])):
            ville_dossier = villes.chercher(partie, exclus)
            if ville_dossier:
                break
        avant, apres, k = [None] * len(rels), [None] * len(rels), None
        for i in range(len(rels)):
            avant[i] = k
            if dates_voisines[i]:
                k = i
        k = None
        for i in range(len(rels) - 1, -1, -1):
            apres[i] = k
            if dates_voisines[i]:
                k = i
        props = []
        for i, rel in enumerate(rels):
            p = {"p": rel}
            jour = dates[i]
            if not jour:
                g, d_ = avant[i], apres[i]  # photo datée la plus proche dans l'ordre des noms (IMG_0012 près d'IMG_0013)
                j = g if d_ is None or (g is not None and i - g <= d_ - i) else d_
                voisine = dates_voisines[j] if j is not None and abs(i - j) <= VOISINAGE else None
                if voisine:
                    p["date"], p["comment"] = voisine, "voisines"
                elif dd and dd[1]:
                    p["date"], p["comment"] = f"{dd[0]:04d}-{dd[1]:02d}-{(dd[2] or 15):02d}", "jour du dossier" if dd[2] else "mois du dossier"
                elif dd:
                    p["date"], p["comment"] = f"{dd[0]:04d}-07-01", "année du dossier"
                jour = voisine  # seule une vraie date de voisine sert à chercher le lieu du même jour
            if gps[i] is None:
                meme_jour = [g for j, g in enumerate(gps) if g and (dates[j] or dates_voisines[j]) == jour] if jour else []
                c = centre_serre(meme_jour)
                if c:
                    p["lieu"], p["source"] = c, "photos du même jour"
                elif centre:
                    p["lieu"], p["source"] = centre, "photos du dossier"
                elif ville_dossier:
                    p["lieu"], p["source"] = (ville_dossier["lat"], ville_dossier["lon"]), "nom du dossier"
                elif jour and centre_serre(par_jour.get(jour, [])):
                    p["lieu"], p["source"] = centre_serre(par_jour[jour]), "photos du même jour (autre dossier)"
            if "date" in p or "lieu" in p:
                props.append(p)
        if props:
            res[dossier] = {"props": props, "ville_dossier": ville_dossier, "total": len(rels)}
    return res
