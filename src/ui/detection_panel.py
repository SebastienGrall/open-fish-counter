"""
Fenêtre de réglages en direct, non bloquante.

Deux onglets :
- « Image caméra » : exposition, gain et automatismes d'une caméra IC4,
  appliqués à chaud, avec la luminosité mesurée, la saturation et la
  zone de mesure de l'automatique dessinée sur l'aperçu ;
- « Détection » : méthode, filtres, déclenchement et seuils des
  cellules, avec le niveau de mouvement et le masque en direct.

L'acquisition continue pendant les réglages : chaque modification est
appliquée immédiatement, et des indicateurs montrent l'effet obtenu.

Les modifications ne sont écrites dans la configuration qu'avec le
bouton « Enregistrer ». « Annuler les modifications » revient aux
valeurs présentes à l'ouverture de la fenêtre.
"""

import copy
from collections import deque

import cv2
import numpy as np
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QImage,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ui.camera_image_controls import CameraImageControls
from ui.theme import STATUS_ERROR, STATUS_OK, STATUS_WARNING, TEXT_MUTED

COLOR_LEVEL = QColor(40, 110, 200)
COLOR_TRIGGER = QColor(220, 40, 40)
COLOR_THRESHOLD = QColor(240, 140, 0)
# Bandes de fond de l'historique : semi-transparentes, lisibles
# sur fond clair comme sombre.
COLOR_EVENT = QColor(220, 40, 40, 60)
COLOR_REJECTED = QColor(200, 200, 200)
COLOR_REJECTED_BAND = QColor(128, 128, 128, 90)
COLOR_PASS = QColor(60, 160, 60)
COLOR_FILTERED = QColor(150, 150, 150)
COLOR_WARNING = QColor(230, 120, 0)
COLOR_ROI = QColor(255, 216, 0)

# Niveau de gris à partir duquel un pixel est considéré saturé.
SATURATION_LEVEL = 250
# Part de pixels saturés au-delà de laquelle on alerte.
SATURATION_WARNING_PERCENT = 1.0


class ClickablePreview(QLabel):
    """
    Aperçu du masque. Un clic émet la position relative (0-1) dans
    l'image affichée, hors marges dues au redimensionnement, et si
    la touche Ctrl était enfoncée.
    """

    clicked = Signal(float, float, bool)

    def mousePressEvent(self, event):
        pixmap = self.pixmap()

        if pixmap is None or pixmap.isNull():
            return

        offset_x = (self.width() - pixmap.width()) / 2
        offset_y = (self.height() - pixmap.height()) / 2

        x = (event.position().x() - offset_x) / pixmap.width()
        y = (event.position().y() - offset_y) / pixmap.height()

        if 0 <= x < 1 and 0 <= y < 1:
            control = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            self.clicked.emit(x, y, control)


class MotionHistoryWidget(QWidget):
    """
    Historique des dernières secondes :
    - courbe bleue : mouvement de la cellule active la plus haute ;
    - pointillés orange : seuil de cellule le plus bas ;
    - points rouges : images où au moins une cellule déclenche ;
    - fond rose : événement en cours ;
    - fond gris : image ignorée (variation globale).
    """

    def __init__(self, capacity=300, parent=None):
        super().__init__(parent)

        self.samples = deque(maxlen=capacity)
        self.capacity = capacity
        self.seconds_shown = 0.0

        self.setMinimumHeight(110)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        self.setToolTip(
            "Bleu : mouvement maximal parmi les cellules actives.\n"
            "Pointillés orange : seuil de cellule.\n"
            "Points rouges : cellule déclenchée.\n"
            "Fond rose : événement en cours (enregistrement).\n"
            "Fond gris : image ignorée (variation globale)."
        )

    def clear(self):
        self.samples.clear()
        self.update()

    def add_sample(
        self,
        level,
        threshold,
        triggered,
        event_active,
        rejected,
        seconds_shown,
    ):
        self.samples.append((level, threshold, triggered, event_active, rejected))
        self.seconds_shown = seconds_shown
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect().adjusted(34, 6, -6, -18)
        painter.fillRect(self.rect(), self.palette().base())

        if not self.samples or rect.width() <= 0:
            painter.setPen(self.palette().text().color())
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "En attente d'images…",
            )
            return

        levels = [s[0] for s in self.samples]
        thresholds = [s[1] for s in self.samples]

        # Échelle : on garde toujours le seuil bien visible.
        top = (
            max(
                max(levels),
                max(thresholds) * 2,
                1.0,
            )
            * 1.1
        )

        step = rect.width() / max(1, self.capacity - 1)
        offset = self.capacity - len(self.samples)

        def x_at(index):
            return rect.left() + (offset + index) * step

        def y_at(value):
            return rect.bottom() - (min(value, top) / top * rect.height())

        # Bandes d'arrière-plan.
        for index, sample in enumerate(self.samples):
            _, _, _, event_active, rejected = sample

            if not (event_active or rejected):
                continue

            color = COLOR_REJECTED_BAND if rejected else COLOR_EVENT
            painter.fillRect(
                QRectF(
                    x_at(index) - step / 2,
                    rect.top(),
                    step + 1,
                    rect.height(),
                ),
                color,
            )

        # Axes et graduations.
        painter.setPen(QPen(self.palette().mid().color(), 1))
        painter.drawRect(rect)
        painter.setPen(self.palette().text().color())

        for value in (0.0, top / 2, top):
            painter.drawText(
                QRectF(0, y_at(value) - 7, 30, 14),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"{value:.0f}" if top >= 10 else f"{value:.1f}",
            )

        painter.drawText(
            QRectF(rect.left(), rect.bottom() + 2, rect.width(), 14),
            Qt.AlignmentFlag.AlignLeft,
            f"-{self.seconds_shown:.0f} s",
        )
        painter.drawText(
            QRectF(rect.left(), rect.bottom() + 2, rect.width(), 14),
            Qt.AlignmentFlag.AlignRight,
            "maintenant  (% de la cellule)",
        )

        # Seuil.
        threshold_pen = QPen(COLOR_THRESHOLD, 1.5)
        threshold_pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(threshold_pen)

        for index in range(1, len(self.samples)):
            painter.drawLine(
                int(x_at(index - 1)),
                int(y_at(thresholds[index - 1])),
                int(x_at(index)),
                int(y_at(thresholds[index])),
            )

        # Niveau.
        painter.setPen(QPen(COLOR_LEVEL, 1.5))

        for index in range(1, len(self.samples)):
            painter.drawLine(
                int(x_at(index - 1)),
                int(y_at(levels[index - 1])),
                int(x_at(index)),
                int(y_at(levels[index])),
            )

        # Déclenchements.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(COLOR_TRIGGER)

        for index, sample in enumerate(self.samples):
            if sample[2]:
                painter.drawEllipse(
                    QRectF(
                        x_at(index) - 2,
                        y_at(sample[0]) - 2,
                        4,
                        4,
                    )
                )


class ThresholdGauge(QWidget):
    """
    Barre horizontale avec un repère de seuil.

    above_color : couleur quand la valeur dépasse le seuil ;
    below_color : couleur quand elle est en dessous.
    """

    def __init__(
        self,
        above_color,
        below_color,
        fixed_maximum=None,
        decimals=1,
        unit="",
        threshold_label="seuil",
        inactive_text="(filtre désactivé)",
        parent=None,
    ):
        super().__init__(parent)

        self.above_color = above_color
        self.below_color = below_color
        self.fixed_maximum = fixed_maximum
        self.decimals = decimals
        self.unit = unit
        self.threshold_label = threshold_label
        self.inactive_text = inactive_text

        self.value = 0.0
        self.threshold = 0.0
        self.peak = 0.0
        self.note = ""

        self.setMinimumHeight(22)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )

    def set_values(self, value, threshold, note=""):
        self.value = float(value)
        self.threshold = float(threshold)
        self.note = note

        # Pic qui décroît lentement : l'échelle reste stable.
        self.peak = max(self.value, self.peak * 0.995)
        self.update()

    def _maximum(self):
        if self.fixed_maximum is not None:
            return self.fixed_maximum

        return max(
            self.threshold * 2,
            self.peak * 1.1,
            1.0,
        )

    def _format(self, value):
        text = f"{value:,.{self.decimals}f}".replace(",", " ")
        return f"{text}{self.unit}"

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect().adjusted(1, 1, -1, -1)
        maximum = self._maximum()

        painter.fillRect(rect, self.palette().base())

        fill_width = min(1.0, self.value / maximum) * rect.width()
        active = self.threshold > 0
        color = self.above_color if active and self.value >= self.threshold else self.below_color

        painter.fillRect(
            QRectF(rect.left(), rect.top(), fill_width, rect.height()),
            color,
        )

        painter.setPen(QPen(self.palette().mid().color(), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)

        if active:
            x = (
                rect.left()
                + min(
                    1.0,
                    self.threshold / maximum,
                )
                * rect.width()
            )
            painter.setPen(QPen(COLOR_THRESHOLD, 3))
            painter.drawLine(
                int(x),
                rect.top(),
                int(x),
                rect.bottom(),
            )

        text = self._format(self.value)

        if active:
            text += f"   ({self.threshold_label} {self._format(self.threshold)})"
        elif self.inactive_text:
            text += f"   {self.inactive_text}"

        if self.note:
            text += f"   {self.note}"

        painter.setPen(self.palette().text().color())
        painter.drawText(
            rect.adjusted(6, 0, -6, 0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            text,
        )


class DetectionPanel(QDialog):
    """Fenêtre de réglages en direct : image caméra et détection."""

    HISTORY_SECONDS = 10.0
    PREVIEW_WIDTH = 360
    TABS = ("image", "detection")
    # Lecture des valeurs de la caméra : une image sur N.
    CAMERA_READ_INTERVAL = 10

    def __init__(self, main_window):
        super().__init__(main_window)

        self.main_window = main_window
        self.snapshot = None
        self.dirty = False
        self.frame_counter = 0
        self.last_frame = None
        self.camera_capabilities = {}
        # Zone de mesure de l'automatique, en fractions de l'image.
        self.auto_roi_rect = None

        # Cellules sélectionnées sur le masque (Ctrl+clic pour en
        # ajouter). Si la liste n'est pas vide, les indicateurs et
        # l'aperçu se limitent à ces cellules. La dernière cliquée est
        # aussi la cellule courante de la fenêtre principale.
        self.selected_cells = []
        self._synced_cell = None
        self._selection_mask_cache = None

        self.setWindowTitle("Réglages en direct")
        self.setModal(False)
        self.resize(1150, 800)

        root_layout = QVBoxLayout(self)

        intro = QLabel(
            "L'acquisition continue pendant le réglage : chaque "
            "modification s'applique immédiatement. Cliquez sur "
            "« Enregistrer » pour la conserver."
        )
        intro.setWordWrap(True)
        root_layout.addWidget(intro)

        body = QHBoxLayout()
        root_layout.addLayout(body, 1)

        self.settings_tabs = QTabWidget()
        self.settings_tabs.addTab(self._build_image_settings_tab(), "Image caméra")
        self.settings_tabs.addTab(self._build_settings_column(), "Détection")

        # Colonne de gauche défilante : sur un petit écran (1366 × 768),
        # la fenêtre tient en hauteur.
        live_scroll = QScrollArea()
        live_scroll.setWidgetResizable(True)
        live_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        live_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        live_scroll.setWidget(self._build_live_column())
        body.addWidget(live_scroll, 3)
        body.addWidget(self.settings_tabs, 2)

        root_layout.addLayout(self._build_buttons())

        self.settings_tabs.currentChanged.connect(self.on_tab_changed)
        self.on_tab_changed()

    # ------------------------------------------------------------
    # Construction de l'interface
    # ------------------------------------------------------------

    def _build_live_column(self):
        column = QWidget()
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)

        state_group = QGroupBox("État en direct")
        state_layout = QVBoxLayout(state_group)

        self.state_label = QLabel("En attente d'images…")
        self.state_label.setStyleSheet("font-weight: bold;")
        state_layout.addWidget(self.state_label)

        self.learning_label = QLabel("")
        self.learning_label.setStyleSheet(f"color: {STATUS_WARNING};")
        state_layout.addWidget(self.learning_label)

        self.history_widget = MotionHistoryWidget()
        state_layout.addWidget(self.history_widget)

        layout.addWidget(state_group)
        self.state_group = state_group

        layout.addWidget(self._build_image_gauges_group())

        gauges_group = QGroupBox("Indicateurs et seuils actuels")
        self.gauges_group = gauges_group
        gauges_layout = QFormLayout(gauges_group)

        self.cell_gauge = ThresholdGauge(
            above_color=COLOR_TRIGGER,
            below_color=COLOR_LEVEL,
            unit=" %",
        )
        self.cell_gauge.setToolTip(
            "Pourcentage de la cellule active la plus haute occupé "
            "par des objets en mouvement, comparé au seuil de cette "
            "cellule. Rouge = la cellule déclenche."
        )
        gauges_layout.addRow(
            "Cellule la plus active :",
            self.cell_gauge,
        )

        self.global_gauge = ThresholdGauge(
            above_color=COLOR_REJECTED.darker(130),
            below_color=COLOR_LEVEL,
            unit=" %",
        )
        self.global_gauge.setToolTip(
            "Part de toute l'image en mouvement (avant le filtre "
            "des objets). Au-delà du seuil, l'image est ignorée : "
            "variation de lumière ou d'exposition."
        )
        gauges_layout.addRow(
            "Mouvement global :",
            self.global_gauge,
        )

        self.area_gauge = ThresholdGauge(
            above_color=COLOR_PASS,
            below_color=COLOR_FILTERED,
            decimals=0,
            unit=" px",
        )
        self.area_gauge.setToolTip(
            "Surface du plus grand objet en mouvement. Vert = assez "
            "grand pour être conservé, gris = éliminé.\n"
            "Pour régler : regarder la valeur au passage d'un "
            "poisson et placer le seuil nettement en dessous."
        )
        gauges_layout.addRow(
            "Plus grand objet :",
            self.area_gauge,
        )

        self.solidity_gauge = ThresholdGauge(
            above_color=COLOR_PASS,
            below_color=COLOR_FILTERED,
            fixed_maximum=1.0,
            decimals=2,
        )
        self.solidity_gauge.setToolTip(
            "Compacité du plus grand objet (1 = forme pleine). "
            "Un poisson est compact, un panache ou un reflet "
            "est découpé."
        )
        gauges_layout.addRow(
            "Compacité de cet objet :",
            self.solidity_gauge,
        )

        self.objects_label = QLabel("Objets : -")
        gauges_layout.addRow("", self.objects_label)

        layout.addWidget(gauges_group)

        preview_group = QGroupBox("Masque de détection")
        self.preview_group = preview_group
        preview_layout = QVBoxLayout(preview_group)

        self.preview_checkbox = QCheckBox("Afficher l'aperçu")
        self.preview_checkbox.setChecked(True)

        self.selection_label = QLabel("")
        self.selection_label.setWordWrap(True)

        self.clear_selection_button = QPushButton("Toute l'image")
        self.clear_selection_button.setToolTip(
            "Désélectionne les cellules : les indicateurs et l'aperçu "
            "portent de nouveau sur toutes les cellules actives."
        )
        self.clear_selection_button.clicked.connect(self.clear_selection)

        preview_top = QHBoxLayout()
        preview_top.addWidget(self.preview_checkbox)
        preview_top.addWidget(self.selection_label, 1)
        preview_top.addWidget(self.clear_selection_button)
        self.preview_top_widgets = (self.selection_label, self.clear_selection_button)
        preview_layout.addLayout(preview_top)

        self.preview_label = ClickablePreview()
        self.preview_label.clicked.connect(self.on_preview_clicked)
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumHeight(160)
        # Taille imposée par la mise en page, pas par l'image :
        # évite que la fenêtre grandisse à chaque rafraîchissement.
        self.preview_label.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Ignored,
        )
        preview_layout.addWidget(self.preview_label, 1)

        self.detection_legend = QLabel(
            "<span style='color:#e02020'>■</span> conservé (compte "
            "pour la détection) &nbsp; "
            "<span style='color:#f0a000'>■</span> éliminé par les "
            "filtres d'objet &nbsp; "
            "<span style='color:#808080'>■</span> cellule désactivée"
            " &nbsp; <span style='color:#ffd800'>□</span> cellules "
            "sélectionnées : clic = une cellule, Ctrl+clic = ajouter "
            "ou retirer. Les indicateurs et l'aperçu se limitent alors "
            "à la sélection."
        )
        self.detection_legend.setWordWrap(True)
        preview_layout.addWidget(self.detection_legend)

        self.image_legend = QLabel(
            "Image complète, telle qu'elle est filmée et enregistrée. "
            "<span style='color:#ff00ff'>■</span> pixels saturés (blanc "
            "pur : détail perdu) &nbsp; "
            "<span style='color:#e0b000'>┅</span> zone où l'automatique "
            "mesure la luminosité (elle ne recadre pas l'image ; la "
            "détection se règle avec les cellules)."
        )
        self.image_legend.setWordWrap(True)
        preview_layout.addWidget(self.image_legend)

        layout.addWidget(preview_group, 1)

        return column

    def _build_image_gauges_group(self):
        group = QGroupBox("Image en direct")
        self.image_gauges_group = group
        form = QFormLayout(group)

        self.brightness_gauge = ThresholdGauge(
            above_color=COLOR_LEVEL,
            below_color=COLOR_LEVEL,
            fixed_maximum=255.0,
            decimals=0,
            threshold_label="cible",
            inactive_text="(exposition et gain en manuel)",
        )
        self.brightness_gauge.setToolTip(
            "Luminosité moyenne de l'image dans la zone de mesure "
            "(0 = noir, 255 = blanc), comparée à la luminosité cible "
            "de l'automatique (repère orange).\nEn automatique, la "
            "caméra ajuste exposition et gain pour s'en approcher.\n"
            "Valeur approximative : calculée sur l'image reçue."
        )
        form.addRow("Luminosité mesurée :", self.brightness_gauge)

        self.saturation_gauge = ThresholdGauge(
            above_color=COLOR_WARNING,
            below_color=COLOR_PASS,
            unit=" %",
            threshold_label="alerte au-delà de",
        )
        self.saturation_gauge.setToolTip(
            "Part des cellules actives complètement blanche (saturée), en "
            "magenta sur l'aperçu ; à droite, la part sur l'image entière.\n"
            "Les reflets hors des cellules actives sont sans effet.\n"
            "Un poisson qui passe devant une zone saturée "
            "est mal vu : baisser l'exposition, le gain ou la "
            "luminosité cible."
        )
        form.addRow("Saturés (cellules actives) :", self.saturation_gauge)

        self.image_advice_label = QLabel("")
        self.image_advice_label.setWordWrap(True)
        self.image_advice_label.setStyleSheet(f"color: {STATUS_WARNING};")
        form.addRow(self.image_advice_label)

        self.exposure_gauge = ThresholdGauge(
            above_color=COLOR_WARNING,
            below_color=COLOR_LEVEL,
            decimals=0,
            unit=" µs",
            threshold_label="1/fréquence =",
            inactive_text="",
        )
        self.exposure_gauge.setToolTip(
            "Temps d'exposition utilisé par la caméra en ce moment.\n"
            "Plus il est long, plus les poissons rapides sont flous.\n"
            "Au-delà de 1/fréquence (repère orange), la caméra ne "
            "tient plus la fréquence d'images demandée."
        )
        form.addRow("Exposition actuelle :", self.exposure_gauge)

        self.gain_gauge = ThresholdGauge(
            above_color=COLOR_WARNING,
            below_color=COLOR_LEVEL,
            threshold_label="max. auto",
            inactive_text="",
        )
        self.gain_gauge.setToolTip(
            "Gain utilisé par la caméra en ce moment. Un gain élevé "
            "ajoute du bruit, source de fausses détections."
        )
        form.addRow("Gain actuel :", self.gain_gauge)

        self.camera_values_label = QLabel("")
        self.camera_values_label.setWordWrap(True)
        self.camera_values_label.setStyleSheet(f"color: {TEXT_MUTED};")
        form.addRow(self.camera_values_label)

        return group

    def _build_image_settings_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)

        self.image_controls = CameraImageControls()
        self.image_controls.changed.connect(self.on_image_setting_changed)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.addWidget(self.image_controls)
        scroll.setWidget(content)

        return scroll

    def _build_settings_column(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 6, 0)
        scroll.setWidget(content)

        # Méthode -------------------------------------------------
        method_group = QGroupBox("Méthode")
        method_layout = QFormLayout(method_group)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem(
            "Différence entre images",
            "difference",
        )
        self.mode_combo.addItem("Image de fond", "background")
        self.mode_combo.addItem(
            "Combiné (différence + fond)",
            "combined",
        )
        self.mode_combo.setToolTip(
            "Différence : compare chaque image à la précédente. "
            "Réactif, adapté aux scènes stables.\n"
            "Image de fond : compare chaque image à un fond appris "
            "en continu. Plus robuste au bullage et à la turbidité, "
            "détecte aussi les poissons lents.\n"
            "Combiné : union des deux.\n"
            "Changer de mode relance l'apprentissage du fond."
        )
        method_layout.addRow("Mode :", self.mode_combo)

        self.pixel_threshold_spinbox = self._int_spinbox(
            1,
            255,
            "Différence minimale de luminosité pour considérer "
            "qu'un pixel a changé (modes différence et combiné).",
        )
        method_layout.addRow(
            "Variation minimale d'un pixel :",
            self.pixel_threshold_spinbox,
        )

        self.background_history_spinbox = self._int_spinbox(
            10,
            5000,
            "Nombre d'images sur lesquelles le fond est appris.\n"
            "Plus la valeur est grande, plus le fond évolue "
            "lentement.\nModifier cette valeur relance "
            "l'apprentissage du fond.",
            suffix=" images",
        )
        method_layout.addRow(
            "Mémoire du fond :",
            self.background_history_spinbox,
        )

        self.background_threshold_spinbox = self._double_spinbox(
            1.0,
            200.0,
            0,
            1.0,
            "Écart au fond nécessaire pour qu'un pixel soit "
            "considéré en mouvement. Valeur plus haute = moins "
            "sensible.\nModifier cette valeur relance "
            "l'apprentissage du fond.",
        )
        method_layout.addRow(
            "Sensibilité au fond :",
            self.background_threshold_spinbox,
        )

        self.relearn_button = QPushButton("Réapprendre le fond")
        self.relearn_button.setToolTip(
            "Oublie le fond actuel et le réapprend à partir des "
            "prochaines images (à faire quand la scène est vide)."
        )
        method_layout.addRow("", self.relearn_button)

        layout.addWidget(method_group)

        # Filtres --------------------------------------------------
        filters_group = QGroupBox("Filtres anti-bruit")
        filters_layout = QFormLayout(filters_group)

        self.polarity_combo = QComboBox()
        self.polarity_combo.addItem("Tous les changements", "any")
        self.polarity_combo.addItem(
            "Objets sombres (contre-jour)",
            "dark",
        )
        self.polarity_combo.addItem("Objets clairs", "bright")
        self.polarity_combo.setToolTip(
            "Ne garde que les pixels devenus plus sombres (ou plus "
            "clairs) que la référence.\nEn contre-jour, les poissons "
            "sont sombres : ce filtre élimine reflets et taches de "
            "lumière."
        )
        filters_layout.addRow("Type d'objet :", self.polarity_combo)

        self.min_area_spinbox = self._int_spinbox(
            0,
            100000,
            "Surface minimale d'un objet, en pixels de l'image "
            "caméra. Élimine particules et bulles.\nRegarder "
            "l'indicateur « Plus grand objet » au passage d'un "
            "poisson et choisir une valeur nettement inférieure.",
            suffix=" px",
            step=10,
            special="désactivé",
        )
        filters_layout.addRow(
            "Surface minimale :",
            self.min_area_spinbox,
        )

        self.min_solidity_spinbox = self._double_spinbox(
            0.0,
            1.0,
            2,
            0.05,
            "Compacité minimale d'un objet (1 = forme pleine).\n"
            "Un poisson est compact (environ 0,9), un panache ou un "
            "reflet est découpé. Valeur conseillée : 0,80.",
            special="désactivé",
        )
        filters_layout.addRow(
            "Compacité minimale :",
            self.min_solidity_spinbox,
        )

        self.global_limit_spinbox = self._double_spinbox(
            0.0,
            100.0,
            0,
            1.0,
            "Si une plus grande part de l'image change d'un coup, "
            "l'image est ignorée : variation de lumière (nuage, "
            "exposition automatique), pas un poisson.",
            suffix=" %",
            special="désactivé",
        )
        filters_layout.addRow(
            "Ignorer l'image au-delà de :",
            self.global_limit_spinbox,
        )

        layout.addWidget(filters_group)

        # Déclenchement -------------------------------------------
        trigger_group = QGroupBox("Déclenchement et pré-buffer")
        trigger_layout = QFormLayout(trigger_group)

        self.required_frames_spinbox = self._int_spinbox(
            1,
            100,
            "Nombre d'images consécutives avec mouvement nécessaires pour confirmer un événement.",
        )
        trigger_layout.addRow(
            "Images de confirmation :",
            self.required_frames_spinbox,
        )

        self.no_motion_delay_spinbox = self._double_spinbox(
            0.1,
            60.0,
            1,
            0.1,
            "Durée sans mouvement avant de terminer l'événement et fermer la vidéo.",
            suffix=" s",
        )
        trigger_layout.addRow(
            "Délai de fin d'événement :",
            self.no_motion_delay_spinbox,
        )

        self.pre_event_spinbox = self._double_spinbox(
            0.0,
            30.0,
            1,
            0.1,
            "Durée vidéo conservée avant la confirmation du "
            "mouvement, ajoutée au début de chaque vidéo.\n"
            "À augmenter si l'arrivée du poisson manque au début "
            "des vidéos.",
            suffix=" s",
        )
        trigger_layout.addRow(
            "Pré-buffer :",
            self.pre_event_spinbox,
        )

        layout.addWidget(trigger_group)

        # Cellules -------------------------------------------------
        cells_group = QGroupBox("Seuil des cellules")
        cells_layout = QFormLayout(cells_group)

        self.cells_summary_label = QLabel("")
        self.cells_summary_label.setWordWrap(True)
        cells_layout.addRow(self.cells_summary_label)

        self.selected_cell_label = QLabel()
        self.selected_cell_label.setStyleSheet("font-weight: bold;")
        cells_layout.addRow(
            "Sélection :",
            self.selected_cell_label,
        )

        self.cell_enabled_checkbox = QCheckBox("Activée")
        self.cell_enabled_checkbox.setToolTip(
            "Une cellule désactivée ne déclenche jamais (surface de l'eau, reflet fixe...)."
        )

        self.cell_threshold_spinbox = self._int_spinbox(
            0,
            100,
            "Pourcentage de la cellule qui doit être occupé par "
            "des objets en mouvement pour qu'elle déclenche.",
            suffix=" %",
        )

        cell_row = QHBoxLayout()
        cell_row.addWidget(self.cell_enabled_checkbox)
        cell_row.addWidget(QLabel("Seuil :"))
        cell_row.addWidget(self.cell_threshold_spinbox, 1)
        cells_layout.addRow("", cell_row)

        self.all_cells_threshold_spinbox = self._int_spinbox(
            0,
            100,
            "Seuil à appliquer à toutes les cellules actives.\n"
            "Avec les filtres d'objet, 1 à 2 % suffit.\n"
            "Le seuil d'une cellule se règle en cliquant dessus "
            "dans le masque (Ctrl+clic pour en régler plusieurs).",
            suffix=" %",
        )
        self.all_cells_threshold_spinbox.setValue(1)

        self.apply_all_cells_button = QPushButton("Appliquer à toutes les cellules actives")

        cells_row = QHBoxLayout()
        cells_row.addWidget(self.all_cells_threshold_spinbox)
        cells_row.addWidget(self.apply_all_cells_button, 1)
        cells_layout.addRow("Toutes les cellules :", cells_row)

        layout.addWidget(cells_group)
        layout.addStretch()

        # La colonne garde toujours la largeur de ses champs.
        scroll.setMinimumWidth(
            content.sizeHint().width() + scroll.verticalScrollBar().sizeHint().width() + 4
        )

        # Connexions ----------------------------------------------
        for combo in (self.mode_combo, self.polarity_combo):
            combo.currentIndexChanged.connect(self.on_setting_changed)

        for spinbox in (
            self.pixel_threshold_spinbox,
            self.background_history_spinbox,
            self.background_threshold_spinbox,
            self.min_area_spinbox,
            self.min_solidity_spinbox,
            self.global_limit_spinbox,
            self.required_frames_spinbox,
            self.no_motion_delay_spinbox,
            self.pre_event_spinbox,
        ):
            spinbox.valueChanged.connect(self.on_setting_changed)

        # clicked : seulement les actions de l'utilisateur (la case
        # peut afficher un état mixte pour une sélection multiple).
        self.cell_enabled_checkbox.clicked.connect(self.on_cell_enabled_clicked)
        self.cell_threshold_spinbox.valueChanged.connect(self.on_cell_threshold_changed)

        self.relearn_button.clicked.connect(self.relearn_background)
        self.apply_all_cells_button.clicked.connect(self.apply_threshold_to_all_cells)

        return scroll

    def _build_buttons(self):
        layout = QHBoxLayout()

        self.dirty_label = QLabel("")
        self.dirty_label.setStyleSheet(f"color: {STATUS_WARNING}; font-weight: bold;")
        layout.addWidget(self.dirty_label, 1)

        self.revert_button = QPushButton("Annuler les modifications")
        self.save_button = QPushButton("Enregistrer")
        self.save_button.setDefault(True)
        close_button = QPushButton("Fermer")

        self.revert_button.clicked.connect(self.revert)
        self.save_button.clicked.connect(self.save)
        close_button.clicked.connect(self.close)

        layout.addWidget(self.revert_button)
        layout.addWidget(self.save_button)
        layout.addWidget(close_button)

        return layout

    @staticmethod
    def _int_spinbox(
        minimum,
        maximum,
        tooltip,
        suffix="",
        step=1,
        special=None,
    ):
        spinbox = QSpinBox()
        spinbox.setRange(minimum, maximum)
        spinbox.setSingleStep(step)
        spinbox.setToolTip(tooltip)
        # Évite d'appliquer chaque chiffre pendant la saisie.
        spinbox.setKeyboardTracking(False)

        if suffix:
            spinbox.setSuffix(suffix)

        if special:
            spinbox.setSpecialValueText(special)

        return spinbox

    @staticmethod
    def _double_spinbox(
        minimum,
        maximum,
        decimals,
        step,
        tooltip,
        suffix="",
        special=None,
    ):
        spinbox = QDoubleSpinBox()
        spinbox.setRange(minimum, maximum)
        spinbox.setDecimals(decimals)
        spinbox.setSingleStep(step)
        spinbox.setToolTip(tooltip)
        spinbox.setKeyboardTracking(False)

        if suffix:
            spinbox.setSuffix(suffix)

        if special:
            spinbox.setSpecialValueText(special)

        return spinbox

    # ------------------------------------------------------------
    # Ouverture, enregistrement, annulation
    # ------------------------------------------------------------

    def open_panel(self, tab="detection"):
        if not self.isVisible():
            self.camera_capabilities = self.main_window.camera_manager.get_camera_capabilities()
            self.auto_roi_rect = self.camera_capabilities.get("auto_roi_rect")
            self.snapshot = self._capture_state()
            self._load_controls(self.snapshot)
            self._set_dirty(False)
            self.history_widget.clear()
            self._fit_to_screen()

        if tab in self.TABS:
            self.settings_tabs.setCurrentIndex(self.TABS.index(tab))

        self.show()
        self.raise_()
        self.activateWindow()

    def _fit_to_screen(self):
        """
        Taille souhaitée (1150 × 800), réduite à l'espace disponible de
        l'écran de la fenêtre principale (barre des tâches déduite), et
        fenêtre gardée entièrement visible.
        """
        screen = self.main_window.screen() if hasattr(self.main_window, "screen") else None
        screen = screen or QGuiApplication.primaryScreen()

        if screen is None:
            return

        available = screen.availableGeometry()
        # Marge pour la barre de titre et le cadre de la fenêtre.
        width = min(1150, available.width() - 20)
        height = min(800, available.height() - 50)
        self.resize(max(600, width), max(400, height))

        # Centrée dans l'espace disponible (barre de titre comprise).
        x = available.left() + (available.width() - self.width()) // 2
        y = available.top() + (available.height() - self.height() - 30) // 2
        self.move(max(available.left(), x), max(available.top(), y))

    def current_tab(self):
        return self.TABS[self.settings_tabs.currentIndex()]

    def on_tab_changed(self, *_):
        image = self.current_tab() == "image"

        self.image_gauges_group.setVisible(image)
        self.state_group.setVisible(not image)
        self.gauges_group.setVisible(not image)
        self.image_legend.setVisible(image)
        self.detection_legend.setVisible(not image)

        for widget in self.preview_top_widgets:
            widget.setVisible(not image)

        if image:
            self.preview_group.setTitle("Image caméra")
            self.preview_label.setCursor(Qt.CursorShape.ArrowCursor)
            self.preview_label.setToolTip("")
        else:
            self.preview_group.setTitle("Masque de détection")
            self.preview_label.setCursor(Qt.CursorShape.PointingHandCursor)
            self.preview_label.setToolTip(
                "Clic : sélectionner une cellule et régler son seuil.\n"
                "Ctrl+clic : ajouter ou retirer une cellule de la sélection.\n"
                "Les indicateurs se limitent alors aux cellules sélectionnées."
            )

        if self.last_frame is not None:
            self._refresh_preview()

    def _capture_state(self):
        window = self.main_window

        return {
            "detector": window.motion_detector.get_settings(),
            "required_motion_frames": (window.required_motion_frames),
            "no_motion_delay": window.no_motion_delay,
            "pre_event_seconds": window.pre_event_seconds,
            "cells": copy.deepcopy(window.video_widget.cells),
            "camera_image": dict(window.get_camera_image_settings()),
        }

    def _load_controls(self, state):
        self.image_controls.load(
            state["camera_image"],
            self.camera_capabilities,
            self.main_window.camera_manager.get_recording_fps(),
        )

        detector = state["detector"]

        widgets = (
            self.mode_combo,
            self.polarity_combo,
            self.pixel_threshold_spinbox,
            self.background_history_spinbox,
            self.background_threshold_spinbox,
            self.min_area_spinbox,
            self.min_solidity_spinbox,
            self.global_limit_spinbox,
            self.required_frames_spinbox,
            self.no_motion_delay_spinbox,
            self.pre_event_spinbox,
        )

        for widget in widgets:
            widget.blockSignals(True)

        self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(detector["mode"])))
        self.polarity_combo.setCurrentIndex(
            max(
                0,
                self.polarity_combo.findData(detector["object_polarity"]),
            )
        )
        self.pixel_threshold_spinbox.setValue(int(detector["pixel_threshold"]))
        self.background_history_spinbox.setValue(int(detector["background_history"]))
        self.background_threshold_spinbox.setValue(float(detector["background_threshold"]))
        self.min_area_spinbox.setValue(int(detector["min_blob_area"]))
        self.min_solidity_spinbox.setValue(float(detector["min_blob_solidity"]))
        self.global_limit_spinbox.setValue(float(detector["global_change_limit"]))
        self.required_frames_spinbox.setValue(int(state["required_motion_frames"]))
        self.no_motion_delay_spinbox.setValue(float(state["no_motion_delay"]))
        self.pre_event_spinbox.setValue(float(state["pre_event_seconds"]))

        for widget in widgets:
            widget.blockSignals(False)

        self._update_field_states()
        self.refresh_cell_controls()

    def _set_dirty(self, dirty):
        self.dirty = dirty
        self.dirty_label.setText("Modifications non enregistrées" if dirty else "")
        self.revert_button.setEnabled(dirty)

    def on_setting_changed(self, *_):
        window = self.main_window

        window.motion_detector.apply_settings(
            {
                "mode": self.mode_combo.currentData(),
                "object_polarity": (self.polarity_combo.currentData()),
                "pixel_threshold": (self.pixel_threshold_spinbox.value()),
                "background_history": (self.background_history_spinbox.value()),
                "background_threshold": (self.background_threshold_spinbox.value()),
                "min_blob_area": self.min_area_spinbox.value(),
                "min_blob_solidity": (self.min_solidity_spinbox.value()),
                "global_change_limit": (self.global_limit_spinbox.value()),
            }
        )

        window.required_motion_frames = self.required_frames_spinbox.value()
        window.no_motion_delay = self.no_motion_delay_spinbox.value()
        self._set_pre_event_seconds(self.pre_event_spinbox.value())

        self._update_field_states()
        self._set_dirty(True)

    def on_image_setting_changed(self):
        self.main_window.set_camera_image_settings(self.image_controls.values())
        self._set_dirty(True)
        # Relecture rapide : l'effet (zone de mesure, valeurs) s'affiche
        # sans attendre la prochaine lecture périodique.
        self._read_camera_values()

    def _set_pre_event_seconds(self, seconds):
        window = self.main_window

        if seconds != window.pre_event_seconds:
            window.pre_event_seconds = seconds
            window.frame_buffer.set_duration(seconds)

    def _update_field_states(self):
        mode = self.mode_combo.currentData()
        uses_difference = mode in ("difference", "combined")
        uses_background = mode in ("background", "combined")

        self.pixel_threshold_spinbox.setEnabled(uses_difference)
        self.background_history_spinbox.setEnabled(uses_background)
        self.background_threshold_spinbox.setEnabled(uses_background)
        self.relearn_button.setEnabled(uses_background)

    def on_preview_clicked(self, x_ratio, y_ratio, control=False):
        # Sélection de cellule : seulement sur l'onglet Détection.
        if self.current_tab() != "detection":
            return

        detector = self.main_window.motion_detector

        col = min(detector.grid_cols - 1, int(x_ratio * detector.grid_cols))
        row = min(detector.grid_rows - 1, int(y_ratio * detector.grid_rows))
        cell_id = row * detector.grid_cols + col

        self.select_cell(cell_id, toggle=control)

    def select_cell(self, cell_id, toggle=False):
        """
        Clic : sélectionne une seule cellule. Ctrl+clic (toggle) :
        ajoute la cellule à la sélection, ou l'en retire.
        """
        if not toggle:
            self.selected_cells = [cell_id]
        elif cell_id in self.selected_cells:
            self.selected_cells.remove(cell_id)
        else:
            self.selected_cells.append(cell_id)

        self._selection_mask_cache = None

        if self.selected_cells:
            current = self.selected_cells[-1]
            self._synced_cell = current

            # Passe par la fenêtre principale : sa sélection et son
            # panneau latéral restent synchronisés.
            self.main_window.on_cell_selected(current)
        else:
            self._synced_cell = self.main_window.current_cell

        self.refresh_cell_controls()

        if self.last_frame is not None:
            self._refresh_preview()

    def clear_selection(self):
        """Indicateurs et aperçu de nouveau sur toute l'image."""
        self.selected_cells = []
        self._selection_mask_cache = None
        self._synced_cell = self.main_window.current_cell
        self.refresh_cell_controls()

        if self.last_frame is not None:
            self._refresh_preview()

    def _sync_selection_with_main_window(self):
        """
        Une cellule cliquée dans la fenêtre principale devient la
        sélection de la fenêtre de réglage.
        """
        current = self.main_window.current_cell

        if current != self._synced_cell:
            self._synced_cell = current
            self.selected_cells = [current] if current is not None else []
            self._selection_mask_cache = None

    def refresh_cell_controls(self):
        """Affiche la sélection et les réglages de ses cellules."""
        self._sync_selection_with_main_window()

        window = self.main_window
        cells = window.video_widget.cells
        selected = [cell_id for cell_id in self.selected_cells if cell_id in cells]

        self.cell_enabled_checkbox.blockSignals(True)
        self.cell_threshold_spinbox.blockSignals(True)

        if not selected:
            self.selected_cell_label.setText("aucune (cliquer sur le masque)")
            self.cell_enabled_checkbox.setTristate(False)
            self.cell_enabled_checkbox.setChecked(False)
            self.cell_threshold_spinbox.setValue(0)
        else:
            enabled = {bool(cells[cell_id]["enabled"]) for cell_id in selected}

            if len(selected) == 1:
                self.selected_cell_label.setText(f"cellule {selected[0]}")
            else:
                listed = ", ".join(str(cell_id) for cell_id in sorted(selected))
                self.selected_cell_label.setText(f"{len(selected)} cellules ({listed})")

            if len(enabled) == 1:
                self.cell_enabled_checkbox.setTristate(False)
                self.cell_enabled_checkbox.setChecked(enabled.pop())
            else:
                # Cellules activées et désactivées mélangées.
                self.cell_enabled_checkbox.setTristate(True)
                self.cell_enabled_checkbox.setCheckState(Qt.CheckState.PartiallyChecked)

            # Seuil de la dernière cellule cliquée ; une modification
            # s'applique à toute la sélection.
            self.cell_threshold_spinbox.setValue(int(cells[selected[-1]]["threshold"]))

        self.cell_enabled_checkbox.blockSignals(False)
        self.cell_threshold_spinbox.blockSignals(False)

        self.cell_enabled_checkbox.setEnabled(bool(selected))
        self.cell_threshold_spinbox.setEnabled(bool(selected))

        self._update_selection_label()

    def _update_selection_label(self):
        count = len(self.selected_cells)

        if count:
            text = (
                f"Indicateurs limités à {count} cellule{'s' if count > 1 else ''} sélectionnée"
                f"{'s' if count > 1 else ''}."
            )
        else:
            text = "Indicateurs sur toutes les cellules actives."

        self.selection_label.setText(text)
        self.clear_selection_button.setEnabled(bool(count))

    def _selected_existing_cells(self):
        cells = self.main_window.video_widget.cells
        return [cell_id for cell_id in self.selected_cells if cell_id in cells]

    def _after_cells_changed(self):
        window = self.main_window

        # Met à jour le panneau latéral sans réenregistrer :
        # l'enregistrement passe par le bouton « Enregistrer ».
        if window.current_cell is not None:
            self._synced_cell = window.current_cell
            window.on_cell_selected(window.current_cell)

        self.refresh_cell_controls()
        self._set_dirty(True)

        if self.last_frame is not None:
            self._refresh_preview()

    def on_cell_enabled_clicked(self, *_):
        selected = self._selected_existing_cells()

        if not selected:
            return

        # Après un clic, la case n'a plus d'état mixte.
        checked = self.cell_enabled_checkbox.checkState() != Qt.CheckState.Unchecked
        self.cell_enabled_checkbox.setTristate(False)

        for cell_id in selected:
            self.main_window.video_widget.cells[cell_id]["enabled"] = checked

        self._after_cells_changed()

    def on_cell_threshold_changed(self, value):
        selected = self._selected_existing_cells()

        if not selected:
            return

        for cell_id in selected:
            self.main_window.video_widget.cells[cell_id]["threshold"] = int(value)

        self._after_cells_changed()

    def relearn_background(self):
        self.main_window.motion_detector.reset()
        self.history_widget.clear()

    def apply_threshold_to_all_cells(self):
        value = self.all_cells_threshold_spinbox.value()
        window = self.main_window

        for cell in window.video_widget.cells.values():
            if cell["enabled"]:
                cell["threshold"] = value

        # Met à jour le panneau de la cellule sélectionnée.
        if window.current_cell is not None:
            window.on_cell_selected(window.current_cell)

        self._set_dirty(True)

    def save(self):
        self.main_window.save_grid_config()
        self.main_window.logger.info(
            "Réglages enregistrés : détection %s | confirmation=%d | délai=%.1f s | image %s",
            self.main_window.motion_detector.get_settings(),
            self.main_window.required_motion_frames,
            self.main_window.no_motion_delay,
            self.main_window.get_camera_image_settings(),
        )

        self.snapshot = self._capture_state()
        self._set_dirty(False)

    def _revert_camera_image(self, saved):
        """
        Remet la caméra dans l'état de l'ouverture de la fenêtre.

        Un automatisme à None signifie « réglage laissé à la caméra » :
        s'il a été modifié entre-temps, on réapplique la valeur lue sur
        la caméra à l'ouverture, puis on remet None dans la
        configuration.
        """
        window = self.main_window

        if window.get_camera_image_settings() == saved:
            return

        to_apply = dict(saved)
        caps = self.camera_capabilities

        for key in ("auto_reference", "auto_roi"):
            if to_apply.get(key) is None and caps.get(key):
                to_apply[key] = caps[key].get("value")

        window.set_camera_image_settings(to_apply)
        window.camera_auto_settings = {key: saved.get(key) for key in window.camera_auto_settings}

    def revert(self):
        if self.snapshot is None:
            return

        window = self.main_window
        state = self.snapshot

        self._revert_camera_image(state["camera_image"])
        window.motion_detector.apply_settings(state["detector"])
        window.required_motion_frames = state["required_motion_frames"]
        window.no_motion_delay = state["no_motion_delay"]
        self._set_pre_event_seconds(state["pre_event_seconds"])
        window.video_widget.cells = copy.deepcopy(state["cells"])

        if window.current_cell is not None:
            window.on_cell_selected(window.current_cell)

        # Une modification de cellule faite entre-temps dans la
        # fenêtre principale a pu être enregistrée : on réécrit la
        # configuration pour revenir exactement à l'état initial.
        window.save_grid_config()

        self._load_controls(state)
        self._set_dirty(False)

    def closeEvent(self, event):
        if self.dirty:
            answer = QMessageBox.question(
                self,
                "Modifications non enregistrées",
                "Les réglages ont été modifiés.\nVoulez-vous les enregistrer ?",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save,
            )

            if answer == QMessageBox.StandardButton.Cancel:
                event.ignore()
                return

            if answer == QMessageBox.StandardButton.Save:
                self.save()
            else:
                self.revert()

        # Pas d'appel à QDialog.closeEvent : il rappellerait
        # reject(), redirigé ici vers close().
        event.accept()

    def reject(self):
        # Touche Échap : même comportement que « Fermer ».
        self.close()

    def showEvent(self, event):
        self.main_window.motion_detector.collect_stats = True
        super().showEvent(event)

    def hideEvent(self, event):
        self.main_window.motion_detector.collect_stats = False
        super().hideEvent(event)

    # ------------------------------------------------------------
    # Mise à jour en direct
    # ------------------------------------------------------------

    def update_live(self, frame, motion_levels):
        window = self.main_window
        detector = window.motion_detector
        cells = window.video_widget.cells
        stats = detector.last_stats

        self.frame_counter += 1
        self.last_frame = frame

        enabled_cells = [cell_id for cell_id, cell in cells.items() if cell["enabled"]]

        # Cellules prises en compte par les indicateurs : la sélection
        # (cellules actives seulement), sinon toutes les cellules actives.
        selection = self._selected_existing_cells()

        if selection:
            focus_cells = [cell_id for cell_id in selection if cells[cell_id]["enabled"]]
        else:
            focus_cells = enabled_cells

        best_cell = None
        best_level = 0.0

        for cell_id in focus_cells:
            level = motion_levels.get(cell_id, 0.0)

            if best_cell is None or level > best_level:
                best_cell = cell_id
                best_level = level

        if focus_cells:
            lowest_threshold = min(cells[cell_id]["threshold"] for cell_id in focus_cells)
        else:
            lowest_threshold = 0

        # État réel de la détection : toutes les cellules actives.
        triggered = any(
            motion_levels.get(cell_id, 0.0) >= cells[cell_id]["threshold"]
            for cell_id in enabled_cells
        )

        focus_triggered = any(
            motion_levels.get(cell_id, 0.0) >= cells[cell_id]["threshold"]
            for cell_id in focus_cells
        )

        object_stats = stats
        selection_moving = None

        if selection:
            region = self._selection_mask(detector)

            if region is not None:
                in_region = detector.blob_stats_in_region(region)

                if in_region is not None:
                    object_stats = {**stats, **in_region}

                if detector.last_raw_mask is not None and region.any():
                    selection_moving = (
                        np.count_nonzero(detector.last_raw_mask[region]) * 100.0 / region.sum()
                    )

        fps = window.camera_manager.get_recording_fps() or 25.0
        capacity = self.history_widget.capacity

        self.history_widget.add_sample(
            best_level,
            lowest_threshold,
            focus_triggered and bool(motion_levels),
            window.event_active,
            stats["rejected"],
            seconds_shown=capacity / fps,
        )

        best_threshold = cells[best_cell]["threshold"] if best_cell is not None else 0

        if best_cell is not None:
            cell_note = f"cellule {best_cell}"
        elif selection:
            cell_note = "aucune cellule active sélectionnée"
        else:
            cell_note = ""

        self.cell_gauge.set_values(
            best_level,
            best_threshold,
            note=cell_note,
        )

        # Le filtre de variation globale porte toujours sur toute
        # l'image : la jauge reste sur l'image entière.
        if stats["rejected"]:
            global_note = "IMAGE IGNORÉE"
        elif selection_moving is not None:
            global_note = f"sélection : {selection_moving:.1f} %"
        else:
            global_note = ""

        self.global_gauge.set_values(
            stats["moving_percent"],
            detector.global_change_limit,
            note=global_note,
        )

        self.area_gauge.set_values(
            object_stats["largest_area"],
            detector.min_blob_area,
        )

        self.solidity_gauge.set_values(
            object_stats["largest_solidity"],
            detector.min_blob_solidity,
        )

        where = " dans la sélection" if selection else ""
        self.objects_label.setText(
            f"Objets conservés{where} : {object_stats['kept_count']} "
            f"sur {object_stats['blob_count']} candidats"
        )

        if selection:
            self.gauges_group.setTitle(
                f"Indicateurs et seuils actuels – sélection ({len(selection)} cellule"
                f"{'s' if len(selection) > 1 else ''})"
            )
        else:
            self.gauges_group.setTitle("Indicateurs et seuils actuels – toutes les cellules")

        self._update_state_label(triggered)

        if detector.is_learning_background():
            self.learning_label.setText(
                "Apprentissage du fond en cours : "
                f"{detector.processed_frames}"
                f"/{detector.background_history} images. "
                "Les détections ne sont pas encore fiables."
            )
        else:
            self.learning_label.setText("")

        self.cells_summary_label.setText(self._cells_summary(cells, enabled_cells))

        image_tab = self.current_tab() == "image"

        if image_tab and self.frame_counter % self.CAMERA_READ_INTERVAL == 0:
            self._read_camera_values()

        # Aperçu et mesures d'image plus coûteux : une image sur trois.
        if self.frame_counter % 3 == 0:
            if image_tab:
                self._update_image_gauges(frame)

            if self.preview_checkbox.isChecked():
                self._refresh_preview()

    def _selection_mask(self, detector):
        """
        Masque booléen des cellules sélectionnées, à la taille du
        masque de détection (mêmes bornes que la grille). None si
        aucune image n'a encore été analysée.
        """
        mask = detector.last_raw_mask if detector.last_raw_mask is not None else detector.last_mask

        if mask is None:
            return None

        height, width = mask.shape[:2]
        rows, cols = detector.grid_rows, detector.grid_cols
        key = (height, width, rows, cols, tuple(self.selected_cells))

        if self._selection_mask_cache is not None and self._selection_mask_cache[0] == key:
            return self._selection_mask_cache[1]

        region = np.zeros((height, width), dtype=bool)

        for cell_id in self.selected_cells:
            if cell_id >= rows * cols:
                continue

            row, col = divmod(cell_id, cols)
            region[
                row * height // rows : (row + 1) * height // rows,
                col * width // cols : (col + 1) * width // cols,
            ] = True

        self._selection_mask_cache = (key, region)
        return region

    def _refresh_preview(self):
        if self.current_tab() == "image":
            self._update_image_preview(self.last_frame)
        else:
            self._update_preview(self.last_frame, self.main_window.video_widget.cells)

    def _read_camera_values(self):
        """Exposition, gain et zone de mesure actuels de la caméra."""
        camera = self.main_window.camera_manager
        values = camera.get_image_values()
        fps = camera.get_recording_fps()

        if values is None:
            self.exposure_gauge.setVisible(False)
            self.gain_gauge.setVisible(False)
            self.camera_values_label.setText(
                "Exposition et gain ne sont lisibles qu'avec une caméra The Imaging Source (IC4)."
            )
            return

        self.camera_values_label.setText("")
        self.auto_roi_rect = values.get("auto_roi_rect")
        exposure = values.get("exposure_time")
        gain = values.get("gain")

        self.image_controls.set_current_values(exposure, gain, fps)
        settings = self.main_window.get_camera_image_settings()

        self.exposure_gauge.setVisible(exposure is not None)

        if exposure is not None:
            self.exposure_gauge.set_values(
                exposure,
                1000000.0 / fps if fps else 0.0,
                note="(auto)" if settings["exposure_auto"] else "(manuel)",
            )

        self.gain_gauge.setVisible(gain is not None)

        if gain is not None:
            gain_capability = self.camera_capabilities.get("gain") or {}
            self.gain_gauge.unit = (
                f" {gain_capability['unit']}" if gain_capability.get("unit") else ""
            )
            self.gain_gauge.fixed_maximum = gain_capability.get("maximum")
            gain_max = settings.get("gain_auto_max")

            if settings["gain_auto"] and gain_max is not None:
                limit = float(gain_max)
            else:
                limit = 0.0

            self.gain_gauge.set_values(
                gain,
                limit,
                note="(auto)" if settings["gain_auto"] else "(manuel)",
            )

    def _roi_bounds(self, width, height):
        """Zone de mesure en pixels (x1, y1, x2, y2), image entière par défaut."""
        rect = self.auto_roi_rect or {"left": 0.0, "top": 0.0, "width": 1.0, "height": 1.0}

        x1 = int(round(rect["left"] * width))
        y1 = int(round(rect["top"] * height))
        x2 = int(round((rect["left"] + rect["width"]) * width))
        y2 = int(round((rect["top"] + rect["height"]) * height))

        x1 = min(max(0, x1), width - 1)
        y1 = min(max(0, y1), height - 1)

        return x1, y1, max(x1 + 1, min(width, x2)), max(y1 + 1, min(height, y2))

    def _update_image_gauges(self, frame):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        height, width = gray.shape[:2]
        x1, y1, x2, y2 = self._roi_bounds(width, height)

        brightness = float(gray[y1:y2, x1:x2].mean())
        saturated_mask = gray >= SATURATION_LEVEL
        saturated_all = float(np.count_nonzero(saturated_mask)) * 100.0 / gray.size
        saturated_active = self._saturation_in_active_cells(saturated_mask)

        settings = self.main_window.get_camera_image_settings()
        any_auto = settings["exposure_auto"] or settings["gain_auto"]
        target = self.image_controls.auto_reference_spinbox.value() if any_auto else 0

        if self.camera_capabilities.get("auto_reference") is None:
            # Pas de luminosité cible connue (caméra OpenCV).
            self.brightness_gauge.inactive_text = ""
            target = 0
        else:
            self.brightness_gauge.inactive_text = "(exposition et gain en manuel)"

        self.brightness_gauge.set_values(brightness, target)
        self.saturation_gauge.set_values(
            saturated_active,
            SATURATION_WARNING_PERCENT,
            note=f"image entière : {saturated_all:.1f} %",
        )
        self.image_advice_label.setText(
            self._saturation_advice(saturated_active, saturated_all, settings, brightness, target)
        )

    def _saturation_in_active_cells(self, saturated_mask):
        """Part de pixels saturés dans les cellules actives (en %)."""
        detector = self.main_window.motion_detector
        cells = self.main_window.video_widget.cells
        rows, cols = detector.grid_rows, detector.grid_cols
        height, width = saturated_mask.shape[:2]
        count = 0
        total = 0

        for cell_id, cell in cells.items():
            if not cell["enabled"] or cell_id >= rows * cols:
                continue

            row, col = divmod(cell_id, cols)
            region = saturated_mask[
                row * height // rows : (row + 1) * height // rows,
                col * width // cols : (col + 1) * width // cols,
            ]
            count += int(np.count_nonzero(region))
            total += region.size

        return count * 100.0 / total if total else 0.0

    @staticmethod
    def _saturation_advice(saturated_active, saturated_all, settings, brightness, target):
        if saturated_active < SATURATION_WARNING_PERCENT:
            if saturated_all >= SATURATION_WARNING_PERCENT:
                return (
                    "Les pixels saturés sont hors des cellules actives (reflets de "
                    "surface, éclairage…) : sans effet sur la détection."
                )
            return ""

        if settings["exposure_auto"] or settings["gain_auto"]:
            text = (
                "Saturation dans les cellules actives. En automatique, la caméra "
                "règle seule l'exposition pour obtenir la luminosité cible dans la "
                "zone de mesure : changer le temps ou le gain manuel est sans effet, "
                "et le maximum de l'automatique ne fait que plafonner. Baisser la "
                "luminosité cible, ou passer en manuel."
            )
            if target and brightness < target * 0.9:
                text += (
                    " La zone de mesure est plus sombre que la cible : l'automatique "
                    "éclaircit tout et brûle les parties claires. Choisir une zone "
                    "de mesure sur la partie claire (centre) aide aussi."
                )
            return text

        if settings["gain"] > 0:
            return (
                "Saturation dans les cellules actives : baisser d'abord le gain "
                "(il ajoute du bruit), puis le temps d'exposition."
            )

        return "Saturation dans les cellules actives : baisser le temps d'exposition."

    def _update_image_preview(self, frame):
        height, width = frame.shape[:2]
        scale = self.PREVIEW_WIDTH / width
        size = (
            self.PREVIEW_WIDTH,
            max(1, int(round(height * scale))),
        )

        if frame.ndim == 2:
            frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)

        small = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        preview = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
        preview[gray >= SATURATION_LEVEL] = (255, 0, 255)

        # Grille des cellules, discrète : repère pour comparer avec
        # l'onglet Détection.
        detector = self.main_window.motion_detector
        rows = detector.grid_rows
        cols = detector.grid_cols
        preview_height, preview_width = preview.shape[:2]

        for row in range(1, rows):
            y = row * preview_height // rows
            preview[y, :] = (preview[y, :] * 0.5 + 64).astype(np.uint8)

        for col in range(1, cols):
            x = col * preview_width // cols
            preview[:, x] = (preview[:, x] * 0.5 + 64).astype(np.uint8)

        pixmap = self._to_pixmap(preview)

        # Zone de mesure en pointillés, dessinée après la mise à
        # l'échelle pour rester nette.
        if self.auto_roi_rect is not None and pixmap.width() > 0:
            x1, y1, x2, y2 = self._roi_bounds(pixmap.width(), pixmap.height())
            painter = QPainter(pixmap)
            pen = QPen(COLOR_ROI, 2)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawRect(x1 + 1, y1 + 1, x2 - x1 - 3, y2 - y1 - 3)

            painter.fillRect(QRectF(x1 + 3, y1 + 3, 190, 16), QColor(0, 0, 0, 150))
            painter.setPen(COLOR_ROI)
            painter.drawText(
                QRectF(x1 + 6, y1 + 3, 186, 16),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                "mesure de l'automatique",
            )
            painter.end()

        self.preview_label.setPixmap(pixmap)

    def _to_pixmap(self, preview):
        """Image RGB numpy vers QPixmap à la taille de l'aperçu."""
        preview = np.ascontiguousarray(preview)
        preview_height, preview_width = preview.shape[:2]
        image = QImage(
            preview.data,
            preview_width,
            preview_height,
            preview_width * 3,
            QImage.Format.Format_RGB888,
        ).copy()

        return QPixmap.fromImage(image).scaled(
            self.preview_label.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )

    def _update_state_label(self, triggered):
        window = self.main_window

        if window.event_active:
            text = "MOUVEMENT DÉTECTÉ (événement en cours)"
            color = STATUS_ERROR
        elif triggered:
            text = (
                "Confirmation en cours : "
                f"{window.motion_frame_count}"
                f"/{window.required_motion_frames} images"
            )
            color = STATUS_WARNING
        else:
            text = "Aucun mouvement"
            color = STATUS_OK

        if not window.recording_enabled:
            text += "  –  enregistrement désactivé"

        self.state_label.setText(text)
        self.state_label.setStyleSheet(f"font-weight: bold; color: {color};")

    @staticmethod
    def _cells_summary(cells, enabled_cells):
        if not enabled_cells:
            return "Aucune cellule active."

        thresholds = sorted({cells[c]["threshold"] for c in enabled_cells})

        if len(thresholds) == 1:
            threshold_text = f"seuil {thresholds[0]} %"
        else:
            threshold_text = f"seuils de {thresholds[0]} à {thresholds[-1]} %"

        return f"{len(enabled_cells)} cellules actives sur {len(cells)}, {threshold_text}."

    def _update_preview(self, frame, cells):
        detector = self.main_window.motion_detector
        kept = detector.last_mask
        raw = detector.last_raw_mask

        height, width = frame.shape[:2]
        scale = self.PREVIEW_WIDTH / width
        size = (
            self.PREVIEW_WIDTH,
            max(1, int(round(height * scale))),
        )

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.resize(gray, size, interpolation=cv2.INTER_AREA)
        preview = cv2.cvtColor(
            (gray * 0.6).astype(np.uint8),
            cv2.COLOR_GRAY2RGB,
        )
        background = preview.copy()

        if raw is not None:
            raw_small = cv2.resize(
                raw,
                size,
                interpolation=cv2.INTER_NEAREST,
            )
            preview[raw_small > 0] = (240, 160, 0)

        if kept is not None:
            kept_small = cv2.resize(
                kept,
                size,
                interpolation=cv2.INTER_NEAREST,
            )
            preview[kept_small > 0] = (224, 32, 32)

        rows = detector.grid_rows
        cols = detector.grid_cols
        preview_height, preview_width = preview.shape[:2]
        selection = set(self._selected_existing_cells())

        for row in range(rows):
            for col in range(cols):
                cell_id = row * cols + col
                cell = cells.get(cell_id)

                if selection and cell_id not in selection:
                    # Hors sélection : image assombrie, sans les
                    # mouvements.
                    x1 = col * preview_width // cols
                    x2 = (col + 1) * preview_width // cols
                    y1 = row * preview_height // rows
                    y2 = (row + 1) * preview_height // rows
                    preview[y1:y2, x1:x2] = (background[y1:y2, x1:x2] * 0.45).astype(np.uint8)

                if cell is None or cell["enabled"]:
                    continue

                x1 = col * preview_width // cols
                x2 = (col + 1) * preview_width // cols
                y1 = row * preview_height // rows
                y2 = (row + 1) * preview_height // rows

                region = preview[y1:y2, x1:x2]
                region[:] = (region * 0.35 + 70).astype(np.uint8)

        for row in range(1, rows):
            y = row * preview_height // rows
            preview[y, :] = (90, 90, 90)

        for col in range(1, cols):
            x = col * preview_width // cols
            preview[:, x] = (90, 90, 90)

        for selected in selection:
            if selected >= rows * cols:
                continue

            row, col = divmod(selected, cols)
            cv2.rectangle(
                preview,
                (col * preview_width // cols, row * preview_height // rows),
                (
                    (col + 1) * preview_width // cols - 1,
                    (row + 1) * preview_height // rows - 1,
                ),
                (255, 216, 0),
                2,
            )

        self.preview_label.setPixmap(self._to_pixmap(preview))
