#!/usr/bin/env python3
"""Traduit une recherche du français vers l'anglais, hors ligne (modèle Argos Opus-MT, téléchargé une fois)."""
import io, json, sys, urllib.request, zipfile
from pathlib import Path

DOSSIER = Path.home() / ".traducteur_fr_en"
INDEX = "https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json"


def installer():
    if any(DOSSIER.rglob("model.bin")):
        return
    def lire(url, delai):
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Macintosh) SherlockPics/1.0"})
        return urllib.request.urlopen(req, timeout=delai).read()
    paquets = json.loads(lire(INDEX, 60))
    p = next(x for x in paquets if x["from_code"] == "fr" and x["to_code"] == "en")
    donnees, erreur = None, None
    for lien in p["links"]:  # plusieurs miroirs possibles
        try:
            donnees = lire(lien, 600)
            break
        except Exception as e:
            erreur = e
    if donnees is None:
        raise erreur
    DOSSIER.mkdir(exist_ok=True)
    zipfile.ZipFile(io.BytesIO(donnees)).extractall(DOSSIER)


def traduire(texte):
    import ctranslate2, sentencepiece
    modele = next(DOSSIER.rglob("model.bin")).parent
    sp = sentencepiece.SentencePieceProcessor(model_file=str(next(DOSSIER.rglob("sentencepiece.model"))))
    res = ctranslate2.Translator(str(modele), device="cpu").translate_batch([sp.encode(texte, out_type=str)])
    return "".join(res[0].hypotheses[0]).replace("\u2581", " ").strip()  # \u2581 = séparateur de mots


if __name__ == "__main__":
    installer()
    if len(sys.argv) > 1:
        print(traduire(" ".join(sys.argv[1:])))
