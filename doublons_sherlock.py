#!/usr/bin/env python3
"""Trouve les photos identiques ou quasi identiques à partir de l'index de rclip (aucune nouvelle analyse).

Usage : python doublons_sherlock.py RACINE [ANNEES séparées par des virgules] [SEUIL]
Sortie : JSON {"exactes": [groupes], "similaires": [groupes]} ; un groupe = [{"p", "taille", "sim"}...], le plus gros fichier en premier.
"""
import json, os, sqlite3, sys
from collections import defaultdict
from pathlib import Path

import numpy as np

BASE = os.path.join(os.path.realpath(sys.argv[1]), "")
ANNEES = {a for a in (sys.argv[2] if len(sys.argv) > 2 else "").split(",") if a}
SEUIL = float(sys.argv[3]) if len(sys.argv) > 3 else 0.985
DB = os.environ.get("RCLIP_DB", str(Path.home() / "Library/Application Support/rclip/db.sqlite3"))

con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
lignes = con.execute(
    "SELECT filepath, size, hash, vector FROM images WHERE deleted IS NULL AND filepath >= ? AND filepath < ?",
    (BASE, BASE[:-1] + chr(ord(BASE[-1]) + 1))).fetchall()

chemins, tailles, empreintes, vecteurs, annee_de = [], [], [], [], []
for f, taille, h, v in lignes:
    rel = f[len(BASE):]
    parts = rel.split(os.sep)
    if "A_SUPPRIMER" in parts or (ANNEES and parts[0] not in ANNEES):
        continue
    chemins.append(rel); tailles.append(taille or 0); empreintes.append(h); annee_de.append(parts[0])
    vecteurs.append(np.frombuffer(v, np.float32))
if not chemins:
    print(json.dumps({"exactes": [], "similaires": []})); sys.exit()

V = np.vstack(vecteurs).astype(np.float32)
V /= np.linalg.norm(V, axis=1, keepdims=True) + 1e-9
parent = list(range(len(chemins)))
sim_max = defaultdict(float)


def racine(x):
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def unir(a, b, s):
    ra, rb = racine(a), racine(b)
    if ra != rb:
        parent[rb] = ra
    sim_max[a] = max(sim_max[a], s); sim_max[b] = max(sim_max[b], s)


# 1) copies strictement identiques (même contenu de fichier), quel que soit le dossier
par_empreinte = defaultdict(list)
for i, h in enumerate(empreintes):
    if h:
        par_empreinte[(h, tailles[i])].append(i)
pex = list(range(len(chemins)))


def rex(x):
    while pex[x] != x:
        pex[x] = pex[pex[x]]
        x = pex[x]
    return x


def unir_exact(a, b):
    ra, rb = rex(a), rex(b)
    if ra != rb:
        pex[rb] = ra


for idx in par_empreinte.values():
    for j in idx[1:]:
        unir_exact(idx[0], j)

# 2) photos visuellement presque identiques (versions redimensionnées, rafales), comparées année par année,
#    sans les copies exactes en trop ; groupes énormes écartés (images sombres ou uniformes qui se ressemblent toutes)
par_annee = defaultdict(list)
for i, a in enumerate(annee_de):
    par_annee[a].append(i)
for idx in par_annee.values():
    idx = np.array(idx)
    W = V[idx]
    for d in range(0, len(idx), 1024):
        S = W[d:d + 1024] @ W.T
        for k, l in zip(*np.nonzero(S >= SEUIL)):
            a, b = d + k, l
            if a >= b:
                continue
            ia, ib, sim = int(idx[a]), int(idx[b]), float(S[k, l])
            if (empreintes[ia] and empreintes[ia] == empreintes[ib]) or (sim >= 0.999 and tailles[ia] == tailles[ib]):
                unir_exact(ia, ib)
            else:
                unir(ia, ib, sim)


def penalite(i):
    """Entre deux copies de même taille, on garde celle rangée dans un vrai dossier, pas « à trier » / « A dater »."""
    c = chemins[i].lower()
    return 1 if any(m in c for m in ("trier", "a dater", "à dater", "divers")) else 0


def ordre(i):
    return (-tailles[i], penalite(i), len(chemins[i]))


def sortir(groupes_idx):
    out = []
    for membres in groupes_idx:
        membres = [i for i in membres if os.path.isfile(BASE + chemins[i])]
        if len(membres) < 2:
            continue
        membres.sort(key=ordre)
        out.append([{"p": chemins[i], "taille": tailles[i], "sim": round(sim_max[i], 3)} for i in membres])
    out.sort(key=lambda g: g[0]["p"])
    return out


grp_ex = defaultdict(list)
for i in range(len(chemins)):
    grp_ex[rex(i)].append(i)
exactes = [m for m in grp_ex.values() if len(m) > 1]
en_trop = set()
for m in exactes:
    m.sort(key=ordre)
    en_trop.update(m[1:])
visuels = defaultdict(list)
for i in range(len(chemins)):
    if sim_max[i] > 0 and i not in en_trop:
        visuels[racine(i)].append(i)
print(json.dumps({"exactes": sortir(exactes),
                  "similaires": sortir([m for m in visuels.values() if 2 <= len(m) <= 6])}, ensure_ascii=False))
