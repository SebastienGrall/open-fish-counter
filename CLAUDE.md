# Open Fish Counter

Contexte commun avec Open Fish Reader (contrat de données, conventions,
packaging, règles de travail) :

@../open-fish-commun.md

## Architecture

Application PySide6 + OpenCV, code à plat dans `src/` (lancé par `src/main.py`,
`src` dans le chemin d'import) :

- `camera/camera_manager.py` : webcams OpenCV et caméras IC4 (réglages image,
  capacités lues sur la caméra, `None` = laisser le réglage de la caméra).
- `motion/motion_detector.py` : détection par différence d'images sur une grille
  de cellules actives, modes de détection et filtres anti-bruit.
- `recording/` : tampon pré-événement (chaque image y garde sa trace de
  détection) et `video_recorder.py`, qui écrit les MP4, les JSON `video_part`
  lus par le Reader et les traces `.motion.json` calées image par image.
- `analysis/live_model.py` : point d'accroche pour un modèle exécuté en
  direct (aucun branché pour l'instant, `MainWindow.live_models`).
- `ui/` : fenêtre principale, Paramètres (onglets), « Réglages en direct »
  (`detection_panel.py`, onglets Image caméra / Détection, sans arrêter la
  capture), « À propos ».
- `config/` : configuration utilisateur `grid_config.json`
  (`%LOCALAPPDATA%\OpenFishCounter` ou `~/.config/open-fish-counter`).
- `scripts/` (évaluation de la détection, rapport journalier), `tools/`
  (diagnostic des caméras IC4 / OpenCV).

## Commandes (Windows, depuis la racine)

- Python : `.venv/Scripts/python` (le `python` de Git Bash est le raccourci du
  Microsoft Store).
- Tests : `QT_QPA_PLATFORM=offscreen .venv/Scripts/python -m pytest -q`
- Lint : `.venv/Scripts/python -m ruff format --check .` et `... -m ruff check .`
- Build Windows : `packaging/windows/build-installer.ps1` (`-SkipChecks` pour
  passer ruff et pytest) → `packaging/windows/output/OpenFishCounter-<version>-Setup.exe`
- Build Debian (sur le poste Debian) : `./packaging/linux/build-deb.sh`
  (`SKIP_CHECKS=1` possible) → `packaging/linux/output/`

## Précautions propres au Counter

- Avant d'ouvrir la caméra IC4 dans un script, vérifier que l'application ne
  tourne pas (`tasklist | grep -i python`) : une seule connexion possible.
- Lecture seule sur la caméra réelle ; ne lui écrire aucune valeur sans accord.
- Ne pas lancer l'exe construit : il utiliserait la caméra et la configuration
  réelles. Tester l'interface en offscreen avec une fausse caméra.
