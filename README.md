# Loupe

Photothèque locale pour Mac : retrouver, ranger et compléter des dizaines de milliers de photos de famille, sans rien envoyer sur Internet.

![Icône de Loupe](fenetre/Loupe.png)

## Ce que fait Loupe

- **Recherche en français** par description (« un concert », « la plage en été ») grâce à CLIP ([rclip](https://github.com/yurijmikhalevich/rclip)), traduite hors ligne vers l'anglais.
- **Personnes** : détection et regroupement des visages (YuNet + SFace d'OpenCV), que l'on nomme soi-même. On peut combiner un prénom et une description : « Léa à la plage ».
- **Chronologie**, **Carte** (Leaflet, hors ligne), **Favoris**, **Taille** des fichiers.
- **Doublons et photos ratées** (floues, sombres, brûlées), avec une corbeille réversible.
- **Dates et lieux** : propose une date et un lieu aux photos qui n'en ont pas. Les propositions viennent des photos voisines, du nom du dossier (« 2012-Annecy Août ») et des photos prises le même jour. Rien n'est écrit sans validation, et tout s'annule.
- **Dater** ou **placer sur la carte** une photo à la main : la date et la position sont écrites dans le fichier (exiftool).
- Visionneuse avec ville et mini-carte, comparaison côte à côte, préparation de photos pour l'envoi.
- Fenêtre Mac native (WKWebView), mode clair et sombre.

## Organisation

| Fichier | Rôle |
| --- | --- |
| `serveur_recherche.py` | serveur local (Python 3.9, bibliothèque standard) sur `127.0.0.1:8766` |
| `recherche_photos.html` | toute l'interface, en un seul fichier |
| `completer_sherlock.py` | propositions de dates et de lieux d'après les dossiers |
| `gps_sherlock.py` | lecture des dates, positions et tailles de toutes les photos |
| `visages_sherlock.py` | analyse et regroupement des visages |
| `doublons_sherlock.py`, `mesures_sherlock.py` | doublons et photos ratées |
| `traduire.py` | traduction français → anglais hors ligne (Argos / Opus-MT) |
| `fenetre/` | l'app Mac `Loupe.app` (Swift), construite sur place par `construire_loupe.sh` |
| `carte/` | Leaflet et Leaflet.markercluster |
| `villes.json`, `villes_etrangeres.json` | villes du monde (GeoNames), pour nommer les lieux hors ligne |

## Installation

Loupe a été écrite pour un Mac précis : les photos sont sur un disque externe nommé `DAVID PHOTOS`, dans `Photos perso/`, et le programme est dans `_Outils_tri/` sur ce même disque. Pour une autre installation, change ces chemins dans `serveur_recherche.py` (`RACINE`, ou la variable d'environnement `RP_RACINE`) et dans `fenetre/Loupe.swift` (`DISQUE`).

Il faut :

- macOS avec les outils en ligne de commande d'Xcode (`swiftc`), Python 3 et [Homebrew](https://brew.sh) ;
- `brew install exiftool` ;
- [rclip](https://github.com/yurijmikhalevich/rclip) pour la recherche par description ;
- un environnement Python `~/.tri_photos_venv` avec `pillow pillow-heif numpy opencv-python-headless` ;
- les deux modèles de visages d'[OpenCV Zoo](https://github.com/opencv/opencv_zoo), à placer dans `modeles/` : `face_detection_yunet_2023mar.onnx` et `face_recognition_sface_2021dec.onnx`.

Lancer ensuite `bash lancer.sh` : il construit `~/Applications/Loupe.app` et l'ouvre. C'est la fenêtre qui démarre le serveur, et qui l'arrête en quittant ou quand on éjecte le disque.

### Réglages personnels

Copie `perso.exemple.json` en `perso.json` (ce fichier n'est jamais publié) pour ajouter :

- `lieux` : des villages absents de la base, qui ne contient que les communes de plus de 1000 habitants ;
- `mots` : des mots à ne jamais prendre pour une ville, comme des prénoms.

## Données

Toutes les données restent sur le Mac, dans `~/Library/Application Support/SherlockPics/` : dates et positions relevées, visages, noms, favoris. Le serveur n'écoute que sur `127.0.0.1`, et toute action qui modifie quelque chose exige un jeton propre à la session.

## Licences

- Code : MIT, voir `LICENSE`.
- Villes : [GeoNames](https://www.geonames.org), CC BY 4.0 (`villes_LICENCE.txt`).
- Leaflet et Leaflet.markercluster : licence BSD 2 clauses.
- Modèles YuNet et SFace (à télécharger) : licences d'OpenCV Zoo.
