"""Regroupe les photos par événement de l'agenda (vacances, fêtes, tournages…) et propose un nom de dossier.

Rien n'est déplacé ici : le serveur montre les propositions et ne range qu'après validation.
agenda.json (à côté du programme, jamais publié) :
{"maj": "…", "evenements": [{"id", "titre", "debut", "fin", "journee", "agenda", "lieu"}]}
  journee=true : debut/fin en "AAAA-MM-JJ", fin exclue (comme Google Agenda)
  journee=false : debut/fin en "AAAA-MM-JJTHH:MM", heure de Paris
"""
import datetime as dt
import os
import re
import unicodedata

PHOTOS = (".jpg", ".jpeg", ".heic", ".heif", ".tif", ".tiff", ".png")
VIDEOS = (".mov", ".mp4", ".m4v", ".avi", ".mts")
MIN_PHOTOS = 2        # un événement avec une seule photo n'est pas proposé
MARGE_AVANT = 60      # minutes : photos prises juste avant un rendez-vous
MARGE_APRES = 120     # minutes : et juste après
FOND_JOURS = 31       # au-delà, un événement est un fond (« Congé maternité », « Vacances d'été ») : il ne nomme que les jours sans autre événement
# vacances scolaires et jours fériés recopiés dans l'agenda : ce ne sont pas des souvenirs
EXCLUS = re.compile(r"(?i)\bzones? [abc](/[abc])*\b|- corse\s*$|\bf[ée]ri[ée]s?\b")


def sans_accents(t):
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def titre_propre(t):
    """« VACANCES EN ITALIE! » → « Vacances en italie » : lisible dans un nom de dossier."""
    t = re.sub(r"[/\\:*?\"<>|]", "-", t)
    t = re.sub(r"[^\w\s'’&,.()-]", "", t)  # émojis, points d'exclamation…
    t = re.sub(r"\s+", " ", t).strip(" .,-")
    if t and t == t.upper() and any(c.isalpha() for c in t):
        t = t.lower()
        t = t[0].upper() + t[1:]
    return t


def nom_dossier(debut, titre, personnes):
    nom = f"{debut[:4]}-{debut[5:7]}-{titre}"
    if personnes:
        nom += "-" + " ".join(personnes)
    return nom[:180]


def _jours(e):
    """Jours (AAAA-MM-JJ) couverts par l'événement."""
    d0 = dt.date.fromisoformat(e["debut"][:10])
    if e["journee"]:
        d1 = dt.date.fromisoformat(e["fin"][:10]) - dt.timedelta(days=1)
    else:
        d1 = dt.date.fromisoformat(e["fin"][:10])
    n = (d1 - d0).days
    return [(d0 + dt.timedelta(days=i)).isoformat() for i in range(max(n, 0) + 1)] if n < 400 else []


def duree(e):
    a = dt.datetime.fromisoformat(e["debut"] if "T" in e["debut"] else e["debut"] + "T00:00")
    b = dt.datetime.fromisoformat(e["fin"] if "T" in e["fin"] else e["fin"] + "T00:00")
    return (b - a).total_seconds()


def index_jours(evenements):
    """jour -> (événements sur la journée entière, événements à heure précise)."""
    idx = {}
    for e in evenements:
        if not e.get("titre") or not e.get("debut") or not e.get("fin") or EXCLUS.search(e["titre"]):
            continue
        for j in _jours(e):
            idx.setdefault(j, ([], []))[0 if e["journee"] else 1].append(e)
    return idx


def dans_creneau(e, jour, heure):
    if not heure:
        return False
    t = dt.datetime.fromisoformat(f"{jour}T{heure}")
    a = dt.datetime.fromisoformat(e["debut"]) - dt.timedelta(minutes=MARGE_AVANT)
    b = dt.datetime.fromisoformat(e["fin"]) + dt.timedelta(minutes=MARGE_APRES)
    return a <= t <= b


def jours_a_horaires(inf, evenements, annee_max="2100"):
    """Photos dont il faut l'heure : prises un jour où seul un rendez-vous à heure précise pourrait les nommer."""
    idx = index_jours(evenements)
    return [rel for rel, v in inf.items() if len(v) > 3 and v[3] and "1990" <= v[3][:4] <= annee_max
            and v[3] in idx and not idx[v[3]][0] and idx[v[3]][1]]


def propositions(inf, evenements, heures, personnes_de, annee_max="2100", exclus=()):
    """Un groupe par événement : les photos prises pendant, un nom de dossier et les mots-clés à écrire.

    inf : infos.json ; heures : {chemin: "HH:MM"} ; personnes_de(chemins) -> [(nom, nb de photos)].
    """
    idx = index_jours(evenements)
    groupes = {}
    for rel, v in inf.items():
        if rel in exclus or rel.split(os.sep)[0] in ("A_SUPPRIMER", "_a_verifier"):
            continue
        if not rel.lower().endswith(PHOTOS + VIDEOS) or len(v) < 4 or not v[3] or not ("1990" <= v[3][:4] <= annee_max):
            continue
        jour = v[3][:10]
        if jour not in idx:
            continue
        entiers, horaires = idx[jour]
        # le plus long d'abord (« Vacances en Italie » plutôt qu’« 1 nuit à Rome »), les longs fonds en dernier
        couvrants = sorted(entiers, key=lambda e: (duree(e) > FOND_JOURS * 86400, -duree(e)))
        if not couvrants:  # seulement des rendez-vous : la photo doit avoir été prise pendant
            couvrants = sorted((e for e in horaires if dans_creneau(e, jour, heures.get(rel))), key=duree, reverse=True)
        if not couvrants:
            continue
        principal = couvrants[0]
        g = groupes.setdefault(principal["id"], {"e": principal, "photos": [], "mots": {}})
        g["photos"].append(rel)
        for e in couvrants:
            if duree(e) <= FOND_JOURS * 86400 or e is principal:
                g["mots"].setdefault(titre_propre(e["titre"]), None)
    res = []
    for g in groupes.values():
        e, rels = g["e"], sorted(g["photos"])
        titre = titre_propre(e["titre"])
        cle = sans_accents(titre)
        # déjà rangées dans un dossier qui porte le nom de l'événement : rien à proposer
        a_ranger = [r for r in rels if cle not in sans_accents(os.path.basename(os.path.dirname(r)))]
        photos = [r for r in a_ranger if r.lower().endswith(PHOTOS)]
        if len(photos) < MIN_PHOTOS:
            continue
        noms = [n for n, k in personnes_de(photos) if k >= max(2, len(photos) // 20)]
        dossiers = {}
        for r in a_ranger:
            dossiers[os.path.dirname(r)] = dossiers.get(os.path.dirname(r), 0) + 1
        res.append({
            "id": e["id"], "titre": titre, "titre_agenda": e["titre"], "agenda": e.get("agenda", ""),
            "lieu": e.get("lieu", ""), "debut": e["debut"], "fin": e["fin"], "journee": e["journee"],
            "nom": nom_dossier(e["debut"], titre, noms), "personnes": noms,
            "mots": list(g["mots"]) + noms, "photos": a_ranger, "nb_photos": len(photos),
            "nb_videos": len(a_ranger) - len(photos),
            "dossiers": sorted(dossiers.items(), key=lambda x: -x[1]),
        })
    res.sort(key=lambda x: x["debut"], reverse=True)
    return res
