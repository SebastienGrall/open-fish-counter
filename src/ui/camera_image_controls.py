"""
Réglages d'image d'une caméra IC4 : exposition, gain et automatismes.

Widget utilisé dans l'onglet « Image caméra » de la fenêtre de
réglages en direct. Il ne parle pas à la caméra : il émet `changed`
quand l'utilisateur modifie une valeur, et la fenêtre applique.

Les plages des champs sont celles lues sur la caméra
(CameraManager.get_camera_capabilities).
"""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ui.theme import STATUS_WARNING, TEXT_MUTED

AUTO_SETTING_KEYS = (
    "exposure_auto_max",
    "gain_auto_max",
    "auto_reference",
    "auto_roi",
)

ROI_LABELS = {
    "AutoFunctionsROIPreset_Full": "Image entière",
    "AutoFunctionsROIPreset_Center50Pct": "Centre (50 %)",
    "AutoFunctionsROIPreset_Center25Pct": "Centre (25 %)",
    "AutoFunctionsROIPreset_BottomHalf": "Moitié basse",
    "AutoFunctionsROIPreset_TopHalf": "Moitié haute",
    "AutoFunctionsROIPreset_Custom": "Personnalisée (définie dans IC Capture)",
}


def unit_suffix(capability, default=""):
    unit = (capability or {}).get("unit") or ""

    if unit == "us":
        unit = "µs"

    return f" {unit}" if unit else default


def format_number(value, decimals=0):
    """Nombre avec espace comme séparateur de milliers."""
    return f"{value:,.{decimals}f}".replace(",", " ")


class CameraImageControls(QWidget):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)

        self._loading = False
        self.capabilities = {}
        self.auto_settings = dict.fromkeys(AUTO_SETTING_KEYS)
        self.auto_reference_initial = None
        self.auto_roi_initial = None
        self.fps = 0.0

        # Valeurs actuelles renvoyées par la caméra (en direct).
        self.current_exposure = None
        self.current_gain = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.unavailable_label = QLabel()
        self.unavailable_label.setWordWrap(True)
        self.unavailable_label.setStyleSheet(f"color: {STATUS_WARNING}; font-weight: bold;")
        layout.addWidget(self.unavailable_label)

        self.capabilities_label = QLabel()
        self.capabilities_label.setWordWrap(True)
        self.capabilities_label.setStyleSheet(f"color: {TEXT_MUTED};")
        layout.addWidget(self.capabilities_label)

        layout.addWidget(self._build_exposure_group())
        layout.addWidget(self._build_gain_group())
        layout.addWidget(self._build_auto_group())
        layout.addStretch()

        for widget in (
            self.exposure_time_spinbox,
            self.exposure_auto_max_spinbox,
            self.gain_spinbox,
            self.gain_auto_max_spinbox,
            self.auto_reference_spinbox,
        ):
            widget.valueChanged.connect(self._on_value_changed)

        self.auto_roi_combo.currentIndexChanged.connect(self._on_value_changed)
        self.exposure_auto_checkbox.toggled.connect(self._on_exposure_auto_toggled)
        self.gain_auto_checkbox.toggled.connect(self._on_gain_auto_toggled)

        self.update_field_states()

    # ------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------

    @staticmethod
    def _spinbox(minimum, maximum, decimals, step, suffix, tooltip, special=None):
        spinbox = QDoubleSpinBox()
        spinbox.setRange(minimum, maximum)
        spinbox.setDecimals(decimals)
        spinbox.setSingleStep(step)
        spinbox.setSuffix(suffix)
        spinbox.setToolTip(tooltip)
        # Applique à la validation, pas à chaque chiffre tapé.
        spinbox.setKeyboardTracking(False)

        if special:
            spinbox.setSpecialValueText(special)

        return spinbox

    def _build_exposure_group(self):
        group = QGroupBox("Exposition")
        form = QFormLayout(group)

        self.exposure_auto_checkbox = QCheckBox("Automatique")
        self.exposure_auto_checkbox.setToolTip(
            "La caméra adapte le temps d'exposition à la lumière.\n"
            "En passant en manuel, la valeur trouvée par l'automatique "
            "est reprise comme point de départ."
        )
        form.addRow("Mode :", self.exposure_auto_checkbox)

        self.exposure_time_spinbox = self._spinbox(
            1.0,
            1000000.0,
            0,
            500.0,
            " µs",
            "Temps pendant lequel le capteur reçoit la lumière pour "
            "chaque image.\nPlus il est court, moins les poissons en "
            "mouvement sont flous, mais plus l'image est sombre.\n"
            "Au-delà de 1/fréquence, la fréquence d'images baisse.",
        )
        form.addRow("Temps manuel :", self.exposure_time_spinbox)

        self.exposure_auto_max_spinbox = self._spinbox(
            0.0,
            1000000.0,
            0,
            500.0,
            " µs",
            "Temps d'exposition maximal autorisé à l'automatique.\n"
            "« selon la fréquence » : jusqu'à 1/fréquence (réglage "
            "d'usine).\nLe limiter (par exemple 5 000 à 10 000 µs) "
            "réduit le flou des poissons : l'automatique compense "
            "alors avec le gain.",
            special="selon la fréquence",
        )
        form.addRow("Maximum de l'automatique :", self.exposure_auto_max_spinbox)

        self.exposure_info_label = QLabel()
        self.exposure_info_label.setWordWrap(True)
        form.addRow(self.exposure_info_label)

        return group

    def _build_gain_group(self):
        group = QGroupBox("Gain")
        form = QFormLayout(group)

        self.gain_auto_checkbox = QCheckBox("Automatique")
        self.gain_auto_checkbox.setToolTip(
            "La caméra adapte l'amplification du signal à la lumière.\n"
            "En passant en manuel, la valeur trouvée par l'automatique "
            "est reprise comme point de départ."
        )
        form.addRow("Mode :", self.gain_auto_checkbox)

        self.gain_spinbox = self._spinbox(
            0.0,
            100.0,
            1,
            0.5,
            "",
            "Amplification du signal du capteur.\nUn gain élevé "
            "éclaircit l'image mais ajoute du bruit, qui peut "
            "provoquer de fausses détections.",
        )
        form.addRow("Gain manuel :", self.gain_spinbox)

        self.gain_auto_max_spinbox = self._spinbox(
            0.0,
            100.0,
            1,
            1.0,
            "",
            "Gain maximal autorisé à l'automatique.\nLe limiter évite "
            "une image trop bruitée la nuit ou en eau turbide.",
        )
        form.addRow("Maximum de l'automatique :", self.gain_auto_max_spinbox)

        self.gain_info_label = QLabel()
        self.gain_info_label.setWordWrap(True)
        self.gain_info_label.setStyleSheet(f"color: {TEXT_MUTED};")
        form.addRow(self.gain_info_label)

        return group

    def _build_auto_group(self):
        group = QGroupBox("Automatique (exposition et gain)")
        form = QFormLayout(group)

        explanation = QLabel(
            "Ces réglages ne servent qu'en mode automatique : ils "
            "indiquent à la caméra quelle luminosité viser et où la "
            "mesurer. L'image filmée et enregistrée reste entière."
        )
        explanation.setWordWrap(True)
        explanation.setStyleSheet(f"color: {TEXT_MUTED};")
        form.addRow(explanation)

        self.auto_reference_spinbox = QSpinBox()
        self.auto_reference_spinbox.setRange(0, 255)
        self.auto_reference_spinbox.setKeyboardTracking(False)
        self.auto_reference_spinbox.setToolTip(
            "Luminosité moyenne que l'automatique cherche à obtenir dans "
            "la zone de mesure (0 = noir, 255 = blanc).\nComparer avec "
            "la jauge « Luminosité mesurée ». En contre-jour, une valeur "
            "plus basse évite de saturer le fond lumineux."
        )
        form.addRow("Luminosité cible :", self.auto_reference_spinbox)

        self.auto_roi_combo = QComboBox()
        self.auto_roi_combo.setToolTip(
            "Partie de l'image où l'automatique mesure la luminosité, "
            "dessinée en pointillés jaunes sur l'aperçu.\nElle ne "
            "change pas ce qui est filmé ni la détection (gérée par "
            "les cellules).\nExemple : « Moitié basse » pour que la "
            "surface brillante en haut ne fasse pas assombrir l'image."
        )
        form.addRow("Zone de mesure :", self.auto_roi_combo)

        self.auto_disabled_label = QLabel(
            "Exposition et gain sont en manuel : ces réglages sont sans effet."
        )
        self.auto_disabled_label.setWordWrap(True)
        self.auto_disabled_label.setStyleSheet(f"color: {TEXT_MUTED}; font-style: italic;")
        form.addRow(self.auto_disabled_label)

        return group

    # ------------------------------------------------------------
    # Chargement et lecture des valeurs
    # ------------------------------------------------------------

    def load(self, values, capabilities, fps):
        """
        values : exposure_auto, exposure_time, gain_auto, gain et les
        réglages des automatismes (None = réglage de la caméra).
        """
        self._loading = True
        self.capabilities = capabilities or {}
        self.fps = float(fps or 0.0)
        self.auto_settings = {key: values.get(key) for key in AUTO_SETTING_KEYS}

        caps = self.capabilities
        available = caps.get("exposure_time") is not None
        self.setEnabled(available)

        if available:
            self.unavailable_label.hide()
        else:
            self.unavailable_label.setText(
                "Réglages disponibles uniquement avec une caméra The Imaging Source (IC4) ouverte."
            )
            self.unavailable_label.show()

        exposure = caps.get("exposure_time")
        gain = caps.get("gain")
        exposure_limit = caps.get("exposure_auto_upper_limit")
        gain_limit = caps.get("gain_auto_upper_limit")
        reference = caps.get("auto_reference")
        roi = caps.get("auto_roi")

        self.exposure_auto_checkbox.setChecked(bool(values.get("exposure_auto", True)))
        self.gain_auto_checkbox.setChecked(bool(values.get("gain_auto", True)))

        if exposure:
            self.exposure_time_spinbox.setRange(exposure["minimum"], exposure["maximum"])
            self.exposure_time_spinbox.setSuffix(unit_suffix(exposure, " µs"))

        self.exposure_time_spinbox.setValue(float(values.get("exposure_time", 5000.0)))

        if exposure_limit:
            self.exposure_auto_max_spinbox.setRange(0.0, exposure_limit["maximum"])

        self.exposure_auto_max_spinbox.setValue(float(self.auto_settings["exposure_auto_max"] or 0))

        if gain:
            self.gain_spinbox.setRange(gain["minimum"], gain["maximum"])
            self.gain_spinbox.setSuffix(unit_suffix(gain))

        self.gain_spinbox.setValue(float(values.get("gain", 0.0)))

        if gain_limit:
            self.gain_auto_max_spinbox.setRange(gain_limit["minimum"], gain_limit["maximum"])
            self.gain_auto_max_spinbox.setSuffix(unit_suffix(gain_limit))

        configured_gain_max = self.auto_settings["gain_auto_max"]
        self.gain_auto_max_spinbox.setValue(
            self.gain_auto_max_spinbox.maximum()
            if configured_gain_max is None
            else float(configured_gain_max)
        )

        # Luminosité cible : valeur enregistrée, sinon celle de la caméra.
        configured_reference = self.auto_settings["auto_reference"]

        if reference:
            self.auto_reference_spinbox.setRange(
                int(reference["minimum"]),
                int(reference["maximum"]),
            )

        if configured_reference is not None:
            self.auto_reference_spinbox.setValue(int(configured_reference))
        elif reference:
            self.auto_reference_spinbox.setValue(int(reference["value"]))
        else:
            self.auto_reference_spinbox.setValue(128)

        self.auto_reference_initial = self.auto_reference_spinbox.value()

        # Zone de mesure : liste fournie par la caméra.
        self.auto_roi_combo.clear()
        configured_roi = self.auto_settings["auto_roi"]

        if roi:
            for entry in roi["entries"]:
                self.auto_roi_combo.addItem(ROI_LABELS.get(entry, entry), entry)

            selected = configured_roi or roi["value"]
            self.auto_roi_combo.setCurrentIndex(max(0, self.auto_roi_combo.findData(selected)))
        else:
            self.auto_roi_combo.addItem("Réglage de la caméra", configured_roi)

        self.auto_roi_initial = self.auto_roi_combo.currentData()

        if exposure and gain:
            self.capabilities_label.setText(
                "Plages lues sur la caméra : exposition "
                f"{format_number(exposure['minimum'])} à "
                f"{format_number(exposure['maximum'])} µs, gain "
                f"{format_number(gain['minimum'])} à "
                f"{format_number(gain['maximum'])}{unit_suffix(gain)}."
            )
        else:
            self.capabilities_label.setText("")

        self.current_exposure = exposure["value"] if exposure else None
        self.current_gain = gain["value"] if gain else None

        self._loading = False
        self.update_field_states()

    def values(self):
        """
        Réglages actuels. Pour les automatismes, None = laisser la
        valeur de la caméra (réglage non modifié par l'utilisateur).
        """
        settings = dict(self.auto_settings)

        exposure_max = self.exposure_auto_max_spinbox.value()
        settings["exposure_auto_max"] = exposure_max if exposure_max > 0 else None

        gain_max = self.gain_auto_max_spinbox.value()
        settings["gain_auto_max"] = (
            None if gain_max >= self.gain_auto_max_spinbox.maximum() else gain_max
        )

        reference = self.auto_reference_spinbox.value()

        if reference != self.auto_reference_initial or settings["auto_reference"] is not None:
            settings["auto_reference"] = reference

        roi = self.auto_roi_combo.currentData()

        if roi != self.auto_roi_initial or settings["auto_roi"] is not None:
            settings["auto_roi"] = roi

        return {
            "exposure_auto": self.exposure_auto_checkbox.isChecked(),
            "exposure_time": self.exposure_time_spinbox.value(),
            "gain_auto": self.gain_auto_checkbox.isChecked(),
            "gain": self.gain_spinbox.value(),
            **settings,
        }

    # ------------------------------------------------------------
    # Réactions
    # ------------------------------------------------------------

    def _on_value_changed(self, *_):
        self.update_field_states()

        if not self._loading:
            self.changed.emit()

    def _on_exposure_auto_toggled(self, checked):
        # Passage en manuel : on part de la valeur trouvée par
        # l'automatique, pour ne pas changer brutalement l'image.
        if not checked and self.current_exposure is not None and not self._loading:
            self.exposure_time_spinbox.blockSignals(True)
            self.exposure_time_spinbox.setValue(self.current_exposure)
            self.exposure_time_spinbox.blockSignals(False)

        self._on_value_changed()

    def _on_gain_auto_toggled(self, checked):
        if not checked and self.current_gain is not None and not self._loading:
            self.gain_spinbox.blockSignals(True)
            self.gain_spinbox.setValue(self.current_gain)
            self.gain_spinbox.blockSignals(False)

        self._on_value_changed()

    def update_field_states(self):
        exposure_auto = self.exposure_auto_checkbox.isChecked()
        gain_auto = self.gain_auto_checkbox.isChecked()
        any_auto = exposure_auto or gain_auto

        self.exposure_time_spinbox.setEnabled(not exposure_auto)
        self.exposure_auto_max_spinbox.setEnabled(exposure_auto)
        self.gain_spinbox.setEnabled(not gain_auto)
        self.gain_auto_max_spinbox.setEnabled(gain_auto)

        # Cible et zone ne servent qu'à l'automatique.
        self.auto_reference_spinbox.setEnabled(
            any_auto and self.capabilities.get("auto_reference") is not None
        )
        self.auto_roi_combo.setEnabled(any_auto and self.capabilities.get("auto_roi") is not None)
        self.auto_disabled_label.setVisible(not any_auto)

        self.update_info()

    def set_current_values(self, exposure=None, gain=None, fps=None):
        """Valeurs lues en direct sur la caméra."""
        if exposure is not None:
            self.current_exposure = exposure

        if gain is not None:
            self.current_gain = gain

        if fps:
            self.fps = float(fps)

        self.update_info()

    def update_info(self):
        frame_time = 1000000.0 / self.fps if self.fps > 0 else 0.0
        exposure_auto = self.exposure_auto_checkbox.isChecked()
        lines = []
        warning = False

        if self.current_exposure is not None:
            lines.append(f"Actuellement : {format_number(self.current_exposure)} µs.")

        if exposure_auto:
            auto_max = self.exposure_auto_max_spinbox.value()
            limit = auto_max if auto_max > 0 else frame_time

            if (
                self.current_exposure is not None
                and limit
                and self.current_exposure >= 0.98 * min(limit, frame_time or limit)
            ):
                lines.append(
                    "L'automatique est à son maximum : l'image manque de "
                    "lumière, le gain compense (bruit)."
                )
                warning = True

            if auto_max > frame_time > 0:
                lines.append(
                    f"Au-delà de {format_number(frame_time)} µs (1/{self.fps:g} s), "
                    "la fréquence d'images baissera."
                )
                warning = True

        elif frame_time and self.exposure_time_spinbox.value() > frame_time:
            achievable = 1000000.0 / self.exposure_time_spinbox.value()
            lines.append(
                f"Au-delà de {format_number(frame_time)} µs (1/{self.fps:g} s), "
                f"la caméra ne tiendra pas {self.fps:g} FPS : environ "
                f"{achievable:.1f} FPS."
            )
            warning = True

        self.exposure_info_label.setText(" ".join(lines))
        self.exposure_info_label.setStyleSheet(
            f"color: {STATUS_WARNING};" if warning else f"color: {TEXT_MUTED};"
        )

        if self.current_gain is not None:
            gain = self.capabilities.get("gain")
            self.gain_info_label.setText(
                f"Actuellement : {self.current_gain:.1f}{unit_suffix(gain)}."
            )
        else:
            self.gain_info_label.setText("")
