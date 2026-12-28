#!/usr/bin/env python3
"""Mesure la netteté et l'exposition de vignettes JPEG (lecture seule).

Entrée (stdin) : liste JSON de chemins de vignettes.
Sortie (stdout) : JSON {chemin: [moyenne, p5, p95, nettete_max]} ; nettete_max = variance du laplacien
de la zone la plus nette (grille 3x3), pour ne pas compter comme floue une photo au fond flou et au sujet net.
"""
import json, sys

import numpy as np
from PIL import Image


def mesurer(chemin):
    with Image.open(chemin) as im:
        g = np.asarray(im.convert("L"), dtype=np.float32)
    lap = g[1:-1, :-2] + g[1:-1, 2:] + g[:-2, 1:-1] + g[2:, 1:-1] - 4 * g[1:-1, 1:-1]
    h, w = lap.shape
    zones = [lap[i * h // 3:(i + 1) * h // 3, j * w // 3:(j + 1) * w // 3].var() for i in range(3) for j in range(3)]
    p5, p95 = np.percentile(g, [5, 95])
    return [round(float(g.mean()), 1), round(float(p5), 1), round(float(p95), 1), round(float(max(zones)), 1)]


res = {}
for c in json.load(sys.stdin):
    try:
        res[c] = mesurer(c)
    except Exception:
        pass
json.dump(res, sys.stdout)
