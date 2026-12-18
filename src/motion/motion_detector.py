import cv2
import numpy as np

DETECTION_MODES = (
    "difference",  # image courante comparée à l'image précédente
    "background",  # image courante comparée à un modèle de fond appris
    "combined",  # union des deux masques
)

OBJECT_POLARITIES = (
    "any",  # tout changement de luminosité
    "dark",  # objets plus sombres que la référence (contre-jour)
    "bright",  # objets plus clairs que la référence
)

# Réglages par défaut : équivalents au détecteur historique
# (différence entre images successives, sans filtre).
DEFAULT_DETECTOR_SETTINGS = {
    "pixel_threshold": 25,
    "mode": "difference",
    "background_history": 300,
    "background_threshold": 25.0,
    "min_blob_area": 0,
    "min_blob_solidity": 0.0,
    "object_polarity": "any",
    "global_change_limit": 0.0,
}


class MotionDetector:
    """
    Calcule, pour chaque cellule de la grille, le pourcentage de pixels
    considérés en mouvement.

    Chaîne de traitement :
    1. niveaux de gris + flou ;
    2. masque de mouvement selon le mode (différence, fond ou combiné) ;
    3. nettoyage morphologique ;
    4. polarité : ne garder que les pixels plus sombres (ou plus
       clairs) que la référence ;
    5. rejet des variations globales (lumière, exposition automatique) ;
    6. suppression des zones trop petites (particules, bulles) ou trop
       peu compactes (panaches, reflets) ;
    7. pourcentage de pixels en mouvement par cellule.
    """

    def __init__(
        self,
        grid_rows=8,
        grid_cols=8,
        **settings,
    ):
        self.grid_rows = grid_rows
        self.grid_cols = grid_cols

        # Indique si la dernière image a été ignorée comme variation
        # globale. Utile pour l'affichage ou le diagnostic.
        self.last_frame_rejected = False

        # Dernier masque après filtrage, pour le diagnostic.
        self.last_mask = None

        # Masque avant le filtre des objets (surface, compacité),
        # pour montrer ce que les filtres éliminent.
        self.last_raw_mask = None

        # Statistiques de la dernière image, calculées seulement si
        # collect_stats est vrai (fenêtre de réglage ouverte).
        self.collect_stats = False
        self.last_stats = empty_stats()

        # Objets candidats de la dernière image (seulement si
        # collect_stats) : étiquettes, statistiques OpenCV et objets
        # conservés par les filtres. Permet de limiter les
        # indicateurs à une partie de l'image.
        self.last_blobs = None

        self.previous_frame = None
        self.background_subtractor = None

        # Images traitées depuis la dernière réinitialisation
        # (suivi de l'apprentissage du fond).
        self.processed_frames = 0

        # Valeurs par défaut, puis réglages fournis.
        for key, value in DEFAULT_DETECTOR_SETTINGS.items():
            setattr(self, key, value)

        self.apply_settings(settings)

    def get_settings(self):
        """Réglages du détecteur, tels qu'enregistrés en configuration."""
        return {key: getattr(self, key) for key in DEFAULT_DETECTOR_SETTINGS}

    def apply_settings(self, settings):
        """
        Applique les réglages connus présents dans settings.
        Les clés inconnues sont ignorées. Le modèle de fond est
        réinitialisé si le mode ou ses paramètres changent.
        """
        previous = self.get_settings()

        if "pixel_threshold" in settings:
            # Différence minimale de luminosité pour considérer
            # qu'un pixel a changé.
            self.pixel_threshold = int(min(255, max(1, int(settings["pixel_threshold"]))))

        if "mode" in settings:
            self.mode = normalize_detection_mode(settings["mode"])

        if "background_history" in settings:
            # Nombre d'images utilisées pour apprendre le fond.
            # Plus la valeur est grande, plus le fond évolue lentement.
            self.background_history = max(
                1,
                int(settings["background_history"]),
            )

        if "background_threshold" in settings:
            # Écart au fond (distance de Mahalanobis au carré)
            # au-delà duquel un pixel est considéré comme du premier
            # plan. Valeur plus haute = moins sensible.
            self.background_threshold = max(
                1.0,
                float(settings["background_threshold"]),
            )

        if "min_blob_area" in settings:
            # Surface minimale, en pixels de l'image d'origine, d'une
            # zone en mouvement pour être conservée. 0 = pas de filtre.
            self.min_blob_area = max(
                0,
                int(settings["min_blob_area"]),
            )

        if "min_blob_solidity" in settings:
            # Compacité minimale d'une zone : surface / surface de son
            # enveloppe convexe. Un poisson est plein (~0,9), un
            # panache ou un reflet est découpé (< 0,8). 0 = pas de
            # filtre.
            self.min_blob_solidity = min(
                1.0,
                max(0.0, float(settings["min_blob_solidity"])),
            )

        if "object_polarity" in settings:
            # Sens du changement de luminosité à conserver.
            self.object_polarity = normalize_object_polarity(settings["object_polarity"])

        if "global_change_limit" in settings:
            # Pourcentage de l'image en mouvement au-delà duquel
            # l'image est considérée comme une variation globale
            # (lumière, exposition) et ignorée. 0 = désactivé.
            self.global_change_limit = min(
                100.0,
                max(0.0, float(settings["global_change_limit"])),
            )

        current = self.get_settings()

        if any(
            previous[key] != current[key]
            for key in (
                "mode",
                "background_history",
                "background_threshold",
            )
        ):
            self.reset()

    def process_frame(self, frame):
        gray_frame = cv2.cvtColor(
            frame,
            cv2.COLOR_BGR2GRAY,
        )

        gray_frame = cv2.GaussianBlur(
            gray_frame,
            (5, 5),
            0,
        )

        movement_mask = self._compute_mask(gray_frame)

        self.previous_frame = gray_frame
        self.processed_frames += 1

        stats = empty_stats()

        if movement_mask is None:
            self.last_mask = None
            self.last_raw_mask = None
            self.last_blobs = None
            self.last_stats = stats
            return {}

        movement_mask = cv2.morphologyEx(
            movement_mask,
            cv2.MORPH_OPEN,
            np.ones((3, 3), dtype=np.uint8),
        )

        self.last_frame_rejected = False

        if self.global_change_limit > 0 or self.collect_stats:
            stats["moving_percent"] = cv2.countNonZero(movement_mask) / movement_mask.size * 100

            if self.global_change_limit > 0 and stats["moving_percent"] >= self.global_change_limit:
                self.last_frame_rejected = True
                stats["rejected"] = True
                movement_mask[:] = 0

        self.last_raw_mask = movement_mask if self.collect_stats else None
        self.last_blobs = None

        if self.min_blob_area > 0 or self.min_blob_solidity > 0 or self.collect_stats:
            movement_mask = self._filter_blobs(
                movement_mask,
                stats,
            )

        self.last_mask = movement_mask
        self.last_stats = stats

        return self._compute_cell_levels(movement_mask)

    def _compute_mask(self, gray_frame):
        difference_mask = None
        background_mask = None
        background_image = None

        if self.mode in ("difference", "combined"):
            if self.previous_frame is not None:
                frame_difference = cv2.absdiff(
                    self.previous_frame,
                    gray_frame,
                )

                _, difference_mask = cv2.threshold(
                    frame_difference,
                    self.pixel_threshold,
                    255,
                    cv2.THRESH_BINARY,
                )

                difference_mask = self._apply_polarity(
                    difference_mask,
                    gray_frame,
                    self.previous_frame,
                )

        if self.mode in ("background", "combined"):
            if self.background_subtractor is None:
                self.background_subtractor = cv2.createBackgroundSubtractorMOG2(
                    history=self.background_history,
                    varThreshold=self.background_threshold,
                    detectShadows=False,
                )

                # La première image ne sert qu'à initialiser le fond.
                self.background_subtractor.apply(gray_frame)

            else:
                background_mask = self.background_subtractor.apply(gray_frame)

                if self.object_polarity != "any":
                    background_image = self.background_subtractor.getBackgroundImage()

                    background_mask = self._apply_polarity(
                        background_mask,
                        gray_frame,
                        background_image,
                    )

        if difference_mask is None:
            return background_mask

        if background_mask is None:
            # En mode combiné, on attend que le fond soit initialisé.
            if self.mode == "combined":
                return None

            return difference_mask

        return cv2.bitwise_or(
            difference_mask,
            background_mask,
        )

    def _apply_polarity(
        self,
        mask,
        gray_frame,
        reference,
    ):
        if self.object_polarity == "any" or reference is None:
            return mask

        if reference.ndim == 3:
            reference = cv2.cvtColor(
                reference,
                cv2.COLOR_BGR2GRAY,
            )

        if self.object_polarity == "dark":
            direction = cv2.compare(
                gray_frame,
                reference,
                cv2.CMP_LT,
            )
        else:
            direction = cv2.compare(
                gray_frame,
                reference,
                cv2.CMP_GT,
            )

        return cv2.bitwise_and(mask, direction)

    def _filter_blobs(self, movement_mask, frame_stats):
        (
            label_count,
            labels,
            stats,
            _,
        ) = cv2.connectedComponentsWithStats(
            movement_mask,
            connectivity=8,
        )

        if label_count <= 1:
            return movement_mask

        areas = stats[:, cv2.CC_STAT_AREA]

        keep = areas >= self.min_blob_area
        keep[0] = False  # fond

        solidities = {}

        if self.min_blob_solidity > 0:
            for label in np.flatnonzero(keep):
                solidities[label] = self._blob_solidity(
                    labels,
                    stats,
                    label,
                )

                if solidities[label] < self.min_blob_solidity:
                    keep[label] = False

        if self.collect_stats:
            # Plus grand objet candidat, conservé ou non : permet de
            # voir quel filtre élimine un poisson.
            largest = 1 + int(np.argmax(areas[1:]))

            if largest not in solidities:
                solidities[largest] = self._blob_solidity(
                    labels,
                    stats,
                    largest,
                )

            frame_stats["blob_count"] = label_count - 1
            frame_stats["kept_count"] = int(keep.sum())
            frame_stats["largest_area"] = int(areas[largest])
            frame_stats["largest_solidity"] = float(solidities[largest])
            frame_stats["largest_kept"] = bool(keep[largest])

            self.last_blobs = {
                "labels": labels,
                "stats": stats,
                "keep": keep.copy(),
            }

        if keep[1:].all():
            return movement_mask

        return np.where(
            keep[labels],
            255,
            0,
        ).astype(np.uint8)

    def blob_stats_in_region(self, region_mask):
        """
        Statistiques des objets candidats qui touchent region_mask
        (booléen, taille de l'image), pour la dernière image : mêmes
        clés que empty_stats() pour les objets. None si les objets ne
        sont pas disponibles (collect_stats désactivé).
        """
        if self.last_blobs is None:
            if self.last_raw_mask is None:
                return None

            # Aucun objet candidat sur l'image.
            return {
                "blob_count": 0,
                "kept_count": 0,
                "largest_area": 0,
                "largest_solidity": 0.0,
                "largest_kept": False,
            }

        labels = self.last_blobs["labels"]
        stats = self.last_blobs["stats"]
        keep = self.last_blobs["keep"]

        touched = np.unique(labels[region_mask])
        touched = touched[touched > 0]

        if touched.size == 0:
            return {
                "blob_count": 0,
                "kept_count": 0,
                "largest_area": 0,
                "largest_solidity": 0.0,
                "largest_kept": False,
            }

        areas = stats[touched, cv2.CC_STAT_AREA]
        largest = int(touched[int(np.argmax(areas))])

        return {
            "blob_count": int(touched.size),
            "kept_count": int(keep[touched].sum()),
            "largest_area": int(stats[largest, cv2.CC_STAT_AREA]),
            "largest_solidity": float(self._blob_solidity(labels, stats, largest)),
            "largest_kept": bool(keep[largest]),
        }

    @staticmethod
    def _blob_solidity(labels, stats, label):
        x = stats[label, cv2.CC_STAT_LEFT]
        y = stats[label, cv2.CC_STAT_TOP]
        w = stats[label, cv2.CC_STAT_WIDTH]
        h = stats[label, cv2.CC_STAT_HEIGHT]

        blob = (labels[y : y + h, x : x + w] == label).astype(np.uint8)

        contours, _ = cv2.findContours(
            blob,
            cv2.RETR_EXTERNAL,
            cv2.CHAIN_APPROX_SIMPLE,
        )

        if not contours:
            return 0.0

        hull_area = cv2.contourArea(cv2.convexHull(np.vstack(contours)))

        if hull_area <= 0:
            return 1.0

        return min(
            1.0,
            stats[label, cv2.CC_STAT_AREA] / hull_area,
        )

    def _compute_cell_levels(self, movement_mask):
        height, width = movement_mask.shape

        # Bornes identiques à celles de la grille affichée.
        y_edges = [row * height // self.grid_rows for row in range(self.grid_rows + 1)]
        x_edges = [col * width // self.grid_cols for col in range(self.grid_cols + 1)]

        # Somme cumulée 2D : la somme de chaque cellule
        # se lit ensuite en quatre accès.
        integral = cv2.integral((movement_mask > 0).astype(np.uint8))

        motion_levels = {}

        for row in range(self.grid_rows):
            y1 = y_edges[row]
            y2 = y_edges[row + 1]

            for col in range(self.grid_cols):
                x1 = x_edges[col]
                x2 = x_edges[col + 1]

                cell_id = row * self.grid_cols + col
                total_pixels = (y2 - y1) * (x2 - x1)

                if total_pixels <= 0:
                    motion_levels[cell_id] = 0.0
                    continue

                moving_pixels = (
                    integral[y2, x2] - integral[y1, x2] - integral[y2, x1] + integral[y1, x1]
                )

                motion_levels[cell_id] = float(moving_pixels / total_pixels * 100)

        return motion_levels

    def extract_blobs(self, max_count=50):
        """
        Zones en mouvement de la dernière image traitée, après tous
        les filtres : ce sont elles qui comptent pour le déclenchement.

        Retourne (nombre total de zones, zones conservées). Chaque zone
        est [x, y, largeur, hauteur, surface, cx, cy] en pixels de
        l'image d'origine (cx, cy : barycentre). Seules les max_count
        plus grandes sont gardées.
        """
        if self.last_mask is None or not cv2.countNonZero(self.last_mask):
            return 0, []

        label_count, _, stats, centroids = cv2.connectedComponentsWithStats(
            self.last_mask,
            connectivity=8,
        )

        if label_count <= 1:
            return 0, []

        labels = np.arange(1, label_count)
        order = labels[np.argsort(-stats[1:, cv2.CC_STAT_AREA], kind="stable")]

        blobs = [
            [
                int(stats[label, cv2.CC_STAT_LEFT]),
                int(stats[label, cv2.CC_STAT_TOP]),
                int(stats[label, cv2.CC_STAT_WIDTH]),
                int(stats[label, cv2.CC_STAT_HEIGHT]),
                int(stats[label, cv2.CC_STAT_AREA]),
                round(float(centroids[label][0]), 1),
                round(float(centroids[label][1]), 1),
            ]
            for label in order[: max(0, int(max_count))]
        ]

        return label_count - 1, blobs

    def reset(self):
        self.previous_frame = None
        self.background_subtractor = None
        self.last_mask = None
        self.last_raw_mask = None
        self.last_blobs = None
        self.last_frame_rejected = False
        self.last_stats = empty_stats()
        self.processed_frames = 0

    def is_learning_background(self):
        """Vrai tant que le fond n'a pas vu assez d'images."""
        return (
            self.mode in ("background", "combined")
            and self.processed_frames < self.background_history
        )


def empty_stats():
    return {
        # Pourcentage de l'image en mouvement, avant filtre objets.
        "moving_percent": 0.0,
        # Image ignorée comme variation globale.
        "rejected": False,
        # Nombre de zones candidates et de zones conservées.
        "blob_count": 0,
        "kept_count": 0,
        # Plus grand objet candidat.
        "largest_area": 0,
        "largest_solidity": 0.0,
        "largest_kept": False,
    }


def normalize_object_polarity(polarity):
    polarity = str(polarity or "").strip().lower()

    if polarity not in OBJECT_POLARITIES:
        return "any"

    return polarity


def normalize_detection_mode(mode):
    mode = str(mode or "").strip().lower()

    if mode not in DETECTION_MODES:
        return "difference"

    return mode
