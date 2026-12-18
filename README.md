<h1>
  Open Fish Counter
  <img
    src="assets/icons/open-fish-counter-256.png"
    alt="Logo Open Fish Counter"
    width="48"
    align="right"
  >
</h1>


Open Fish Counter est une application de vidéocomptage destinée à surveiller automatiquement une zone filmée, détecter les mouvements et enregistrer les événements vidéo associés.

Le logiciel fonctionne sous Windows et Debian avec :

- les webcams et caméras compatibles OpenCV ;
- les caméras industrielles The Imaging Source compatibles IC Imaging Control 4, notamment les caméras DMK GigE Vision.

> État du projet : version alpha. Le logiciel est fonctionnel, mais il doit encore être validé dans des conditions de terrain représentatives avant un déploiement en production.

## Fonctionnalités principales

### Acquisition vidéo

- prise en charge des webcams via OpenCV ;
- prise en charge des caméras The Imaging Source via IC4 ;
- sélection des caméras IC4 par numéro de série ;
- dédoublonnage des caméras GigE détectées sur plusieurs interfaces réseau ;
- reconnexion automatique après une perte de caméra ;
- configuration de la résolution et de la fréquence d’acquisition ;
- réglage de l’exposition et du gain (automatiques ou manuels) des caméras IC4 **en direct**, sans interrompre l'acquisition (voir ci-dessous).

### Réglage de l'image (caméras IC4)

Dans *Paramètres › Réglage de l'image (en direct)* (`Ctrl+I`), onglet *Image caméra* de la fenêtre de réglages en direct :

- exposition et gain, automatiques ou manuels, avec les plages lues sur la caméra ; en passant en manuel, la valeur trouvée par l'automatique sert de point de départ ;
- exposition maximale de l'automatique (la limiter, par exemple à 5 000–10 000 µs, réduit le flou des poissons rapides : le gain compense) et gain maximal ;
- luminosité cible et zone de mesure de l'automatique : ils ne servent que si l'exposition ou le gain est en automatique ;
- avertissement lorsque l'exposition est trop longue pour tenir la fréquence demandée.

La zone de mesure indique seulement où la caméra mesure la luminosité pour son automatique. Elle ne recadre pas l'image : tout est filmé et enregistré, et la détection se limite avec l'activation des cellules. Elle est dessinée en pointillés jaunes sur l'aperçu.

L'aperçu montre l'image entière, les pixels saturés en magenta, et des jauges : luminosité mesurée dans la zone comparée à la cible, part de pixels saturés, exposition et gain actuels de la caméra.

*Paramètres › Caméra* ne garde que le type de caméra, la résolution et la fréquence, qui demandent de redémarrer l'acquisition.

### Détection de mouvement

- découpage de l’image en grille configurable ;
- activation ou désactivation individuelle des cellules ;
- seuil de mouvement configurable pour chaque cellule ;
- seuil global de variation des pixels ;
- confirmation d’un événement après plusieurs images consécutives ;
- délai configurable avant la fin d’un événement ;
- affichage en temps réel des cellules déclenchées et du mouvement maximal.

Trois modes de détection, réglables par station :

- **différence entre images** : compare chaque image à la précédente, adapté aux scènes stables ;
- **image de fond** : compare chaque image à un fond appris en continu, plus robuste au bullage et à la turbidité, et détecte aussi les poissons lents ;
- **combiné** : union des deux.

Filtres anti-bruit applicables dans tous les modes :

- type d'objet : ne garder que les objets sombres (contre-jour) ou clairs ;
- surface minimale d'un objet, pour éliminer particules et bulles ;
- compacité minimale, pour éliminer panaches et reflets ;
- rejet des images où une trop grande partie de l'image change d'un coup (lumière, exposition automatique).

Avec ces filtres, le pourcentage par cellule ne compte que les objets conservés : un seuil de cellule de 1 à 2 % est alors suffisant.

Ces réglages se font **en direct**, sans interrompre l'acquisition, dans *Paramètres › Réglage de la détection* (`Ctrl+D`), onglet *Détection* de la fenêtre de réglages en direct. La fenêtre affiche :

- l'historique des dernières secondes : mouvement maximal, seuil de cellule, déclenchements et événements ;
- des jauges avec le seuil actuel : cellule la plus active, mouvement global, surface et compacité du plus grand objet ;
- le masque de détection, distinguant les zones conservées de celles éliminées par les filtres ; un clic sur une cellule du masque la sélectionne pour l'activer, la désactiver ou régler son seuil, et `Ctrl+clic` ajoute ou retire des cellules. Avec une sélection, l'aperçu ne montre que les mouvements de ces cellules, les indicateurs (cellule la plus active, plus grand objet, compacité, historique) se limitent à elles, et les réglages de cellule s'appliquent à toute la sélection. Le bouton *Toute l'image* revient à l'ensemble des cellules actives. Le mouvement global reste mesuré sur toute l'image, car c'est sur elle que porte le filtre de variation globale.

La même fenêtre règle aussi les images de confirmation, le délai de fin d'événement, le pré-buffer et le seuil de toutes les cellules actives en une fois.

Les modifications ne sont conservées qu'avec le bouton *Enregistrer* ; *Annuler les modifications* revient aux valeurs d'ouverture.

Réglage de départ pour une station en contre-jour avec bullage : mode *image de fond*, objets sombres, surface minimale 250 px, compacité 0,80, rejet au-delà de 30 %, seuil de cellule 1 %, et cellules de la surface de l'eau désactivées.

### Évaluation hors ligne des réglages

Le script `scripts/evaluate_detection.py` rejoue des vidéos d'exemple et compare plusieurs réglages :

```text
data/samples/
├── with_fish/          vidéos avec poisson
├── without_fish/       vidéos sans poisson (bullage, lumière…)
└── annotations.json    moments où le poisson est visible (facultatif)
```

```bash
python scripts/evaluate_detection.py --disable-top-rows 2
python scripts/evaluate_detection.py --preset fond_forme --export-dir out
python scripts/evaluate_detection.py --sweep --disable-top-rows 2
```

Le script indique pour chaque réglage les poissons détectés et les fausses alertes. `--export-dir` produit des vidéos de diagnostic montrant l'image, le masque et les cellules déclenchées.

### Enregistrement vidéo

- démarrage automatique d’un enregistrement lorsqu’un événement est confirmé ;
- pré-buffer configurable afin de conserver les images précédant la détection ;
- estimation de la fréquence réelle à partir du pré-buffer ;
- enregistrement MP4 ;
- arrêt propre de l’enregistrement à la fin de l’événement ;
- finalisation automatique de la vidéo lorsque l’application est fermée ou que la caméra est perdue.

### Découpage des événements longs

La durée maximale d’un fichier vidéo est configurable. Lorsqu’un événement dépasse cette durée, Open Fish Counter ouvre automatiquement une nouvelle partie sans interrompre l’événement logique.

Exemple :

```text
Station_20261214_140000_part001.mp4
Station_20261214_140000_part001.json
Station_20261214_140000_part001.motion.json
Station_20261214_140000_part002.mp4
Station_20261214_140000_part002.json
Station_20261214_140000_part002.motion.json
```

Toutes les parties partagent un identifiant d’événement commun (`event_id`) et sont regroupées par Open Fish Reader.

### Métadonnées

Pour chaque partie vidéo, un fichier JSON (`record_type` `video_part`, schéma 1) contient :

- l’identifiant de l’événement, le nom de la station, le fichier vidéo et le numéro de la partie ;
- les heures de début de l’événement, de détection, de début et de fin de la partie (ISO 8601 avec fuseau horaire) ;
- le nombre d’images, la fréquence d’enregistrement et la résolution ;
- la version d’Open Fish Counter (`software`) ;
- les réglages de détection en vigueur (`detection_settings`) : mode, seuils, filtres, images consécutives, cellules actives et seuil de chaque cellule ;
- les réglages de la caméra (`camera_settings`), avec l’exposition et le gain réellement appliqués par l’automatique sur une caméra IC4 ;
- les modèles exécutés en direct (`live_models`, vide pour l’instant) ;
- l’image de déclenchement (`trigger_frame_index`), la position de la partie dans l’événement (`first_event_frame_index`) et un résumé de la détection dans la partie (`detection_summary`).

Ces champs s’ajoutent sans changer de schéma : un lecteur du schéma 1 les ignore.

### Trace de détection

Lorsque l’enregistrement automatique est actif, chaque partie est accompagnée d’un fichier `.motion.json` (`record_type` `motion_trace`) qui décrit la détection **image par image**, dans l’ordre exact des images du MP4 (`frame_index` 0 = première image de la partie, y compris le pré-buffer) :

- l’heure réelle de capture ;
- le mouvement maximal et les cellules déclenchées ;
- le pourcentage en mouvement de chaque cellule active ;
- l’image ignorée comme variation globale, le cas échéant ;
- les zones en mouvement retenues par les filtres (`blobs`) : rectangle, surface et barycentre en pixels de la vidéo, les 50 plus grandes au maximum ;
- les résultats des modèles exécutés en direct (`model_outputs`), le cas échéant.

Elle permet d’afficher en surimpression, dans un logiciel de dépouillement, ce qui a déclenché l’enregistrement, et de proposer ces zones comme point de départ pour l’annotation.

Un modèle (classifieur poisson / bullage par exemple) pourra être branché en direct : voir `src/analysis/live_model.py`.

### Banque d’images

- création facultative d’un snapshot par événement ;
- sélection de l’image présentant le niveau de mouvement maximal ;
- enregistrement du snapshot dans un dossier dédié.

### Surveillance du stockage

- affichage du pourcentage d’occupation du disque d’enregistrement ;
- affichage de l’espace disponible ;
- seuil d’avertissement configurable ;
- seuil critique configurable ;
- finalisation de la vidéo en cours lorsque le seuil critique est atteint ;
- blocage des nouveaux enregistrements tant que l’espace disque reste insuffisant ;
- reprise automatique lorsque suffisamment d’espace est à nouveau disponible.

### Configuration et journalisation

- menu *Paramètres* : réglage de l'image et de la détection en direct, station et enregistrement, caméra ;
- thème clair ou sombre dans *Paramètres › Apparence* : *Système* suit le réglage clair / sombre de Windows ou de Debian, *Clair* et *Sombre* l'imposent ; le choix est enregistré dans la configuration (section `interface`) ;
- paramètres de la station, de l'enregistrement et de la caméra regroupés par onglets, avec défilement pour les petits écrans ;
- sauvegarde de la configuration dans le dossier utilisateur ;
- migration d’une ancienne configuration du projet ;
- chemins compatibles Windows et Linux ;
- journalisation des opérations et des erreurs ;
- conservation de la configuration et des vidéos lors d’une désinstallation.

## Plateformes prises en charge

### Windows

- Windows 10 ou Windows 11 64 bits ;
- exécutable construit avec PyInstaller ;
- installateur construit avec Inno Setup ;
- configuration utilisateur dans :

```text
%LOCALAPPDATA%\OpenFishCounter\grid_config.json
```

### Debian Linux

- Debian x86_64 avec environnement graphique ;
- paquet `.deb` ;
- entrée dans le menu des applications ;
- configuration utilisateur dans :

```text
~/.config/open-fish-counter/grid_config.json
```

## Installation depuis les sources

### Préparation générale

```bash
git clone https://github.com/SebastienGrall/open-fish-counter.git
cd open-fish-counter
python3 -m venv .venv
```

Sous Debian :

```bash
source .venv/bin/activate
```

Sous Windows PowerShell :

```powershell
.\.venv\Scripts\Activate.ps1
```

Installer les dépendances principales :

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Pour le support IC4 :

```bash
python -m pip install -r requirements-ic4.txt
```

Lancer l’application :

```bash
python src/main.py
```

## Caméras The Imaging Source et IC4

Le paquet Python `imagingcontrol4` ne suffit pas à lui seul. Le GenTL Producer correspondant au type de caméra doit également être installé.

Pour les caméras DMK GigE Vision, installer le GenTL Producer GigE Vision fourni par The Imaging Source.

Sous Debian, le chemin utilisé lors des tests est :

```text
/usr/lib/x86_64-linux-gnu/gentl/tis
```

La variable suivante peut être nécessaire :

```bash
export GENICAM_GENTL64_PATH=/usr/lib/x86_64-linux-gnu/gentl/tis
```

Une documentation détaillée est disponible dans :

```text
packaging/linux/ic4-debian-installation-et-depannage.md
packaging/linux/ic4-installation.md
packaging/linux/deploiement_debian_open_fish_counter.md

```

## Outils de diagnostic caméra

Les scripts du dossier `tools/` testent le matériel ; ils ne font pas partie des tests automatiques.

Énumérer les webcams OpenCV :

```bash
python tools/list_opencv_cameras.py
```

Énumérer les caméras IC4 :

```bash
python tools/list_ic4_cameras.py
```

Afficher les capacités réelles d'une caméra IC4 (plages d'exposition et de gain, automatismes, niveau de noir, gamma), en lecture seule :

```bash
python tools/ic4_properties.py --serial NUMERO_DE_SERIE
```

Tester le flux d’une caméra IC4 :

```bash
python tools/check_ic4_stream.py --serial NUMERO_DE_SERIE
```

## Développement

Installer les outils de développement dans l'environnement virtuel (activé) :

```bash
python -m pip install -r requirements-dev.txt
```

Lancer les tests automatiques (détecteur, configuration, script d'évaluation ; aucune caméra ni vidéo nécessaire) :

```bash
pytest
```

Vérifier le code :

```bash
ruff check .
ruff check --fix .   # corrige automatiquement ce qui peut l'être
```

La configuration de ruff et de pytest se trouve dans `pyproject.toml`.

## Construction Windows

Prérequis : Windows 10/11 x64, environnement virtuel actif avec `requirements.txt`, `requirements-ic4.txt` et `requirements-dev.txt`, et [Inno Setup](https://jrsoftware.org/isinfo.php) 6 ou 7.

La version, l'organisme, la description, le copyright et la licence sont définis à un seul endroit, `src/version.py`. Ils alimentent la fenêtre *Aide › À propos*, les propriétés de l'exécutable Windows et l'installateur. Pour une nouvelle version, il suffit de modifier `APP_VERSION`.

Construire l’application et l’installateur, depuis la racine du projet :

```powershell
powershell -ExecutionPolicy Bypass -File packaging\windows\build-installer.ps1
```

Le script :

1. vérifie Python et PyInstaller ;
2. contrôle le projet (compilation, `ruff format --check`, `ruff check`, `pytest`) ; l'option `-SkipChecks` saute ruff et pytest ;
3. génère les métadonnées de l'exécutable à partir de `src/version.py` ;
4. construit l'application portable ;
5. construit l'installateur.

Résultats :

- `dist/OpenFishCounter/` : application portable ;
- `packaging/windows/output/OpenFishCounter-X.Y.Z-Setup.exe` : installateur.

Tester l'installateur sur un poste sans Python avant une livraison.

## Construction du paquet Debian

Depuis la racine du projet, environnement virtuel actif (avec `requirements.txt`, `requirements-ic4.txt` et `requirements-dev.txt`) :

```bash
source .venv/bin/activate
chmod +x packaging/linux/build-deb.sh
./packaging/linux/build-deb.sh
```

Le script vérifie l'environnement (PyInstaller, installation de PySide6), contrôle le projet (`ruff format --check`, `ruff check`, `pytest`), construit l'application puis le paquet. Version, description, organisme et licence du paquet viennent de `src/version.py`. `SKIP_CHECKS=1 ./packaging/linux/build-deb.sh` saute ruff et pytest.

Le paquet est généré dans :

```text
packaging/linux/output/
```

Installation locale :

```bash
sudo apt install ./packaging/linux/output/open-fish-counter_*.deb
```

## Organisation des enregistrements

```text
Dossier racine/
└── Nom_de_la_station/
    └── AAAA-MM-JJ/
        ├── videos/
        │   ├── evenement_part001.mp4
        │   ├── evenement_part001.json
        │   └── evenement_part001.motion.json
        └── snapshots/
            └── evenement_max_motion.jpg
```

## Avertissements

- Le logiciel est en version alpha.
- La détection repose actuellement sur des variations de pixels et doit être réglée selon la scène, l’éclairage et la caméra.
- Les automatismes d’exposition et de gain peuvent provoquer des variations globales de luminosité et influencer la détection.
- Les caméras GigE doivent utiliser des adresses IP uniques et un sous-réseau compatible avec l’interface Ethernet du PC.
- Il est recommandé d’utiliser un réseau caméra distinct du Wi-Fi.
- Le projet ne remplace pas une validation scientifique ou réglementaire du protocole de comptage.

## Licence

© 2026 Seine-Normandie Migrateurs.

Le code propre à Open Fish Counter est distribué sous la licence **PolyForm Noncommercial 1.0.0**.

Cette licence autorise notamment l’utilisation, l’étude, la modification et la redistribution du logiciel pour des finalités non commerciales, sous réserve du respect de ses conditions.

Toute vente, intégration dans une offre commerciale, prestation commerciale, exploitation commerciale ou utilisation dans un produit ou service commercial nécessite une autorisation écrite distincte du titulaire des droits.

Consultez le fichier [`LICENSE`](LICENSE) pour le texte complet de la licence.

Les bibliothèques, pilotes et composants tiers conservent leurs propres licences. Cela concerne notamment Python, PySide6, OpenCV, NumPy, PyInstaller, IC Imaging Control 4 et le GenTL Producer de The Imaging Source.

### Demande d’autorisation commerciale

Pour demander une autorisation ou une licence commerciale, ouvrez une issue dans le dépôt ou contactez le titulaire des droits par le moyen indiqué dans le profil du dépôt.

## Contribution

Les rapports de bugs et propositions d’amélioration sont les bienvenus via les issues du dépôt.

Avant de proposer une modification importante :

1. ouvrir une issue décrivant le besoin ;
2. préciser le système utilisé, la caméra, le backend et les étapes de reproduction ;
3. éviter d’inclure des vidéos, chemins, numéros de série ou données sensibles sans les anonymiser.

## Auteur

Projet développé par Sébastien Grall.
