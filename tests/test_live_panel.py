"""
Fenêtre de réglages en direct avec une fenêtre principale et une
caméra simulées.
"""

import logging
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication
from test_camera_image_controls import CAPABILITIES

from motion.motion_detector import MotionDetector
from ui.detection_panel import DetectionPanel


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class FakeCamera:
    def __init__(self):
        self.applied = []

    def get_camera_capabilities(self):
        return {**CAPABILITIES, "auto_roi_rect": {"left": 0, "top": 0.5, "width": 1, "height": 0.5}}

    def get_recording_fps(self):
        return 20.0

    def get_image_values(self):
        return {
            "exposure_time": 50000.0,
            "gain": 2.2,
            "auto_roi_rect": {"left": 0.0, "top": 0.5, "width": 1.0, "height": 0.5},
        }


class FakeVideoWidget:
    def __init__(self):
        self.cells = {i: {"enabled": True, "threshold": 2} for i in range(4)}


class FakeFrameBuffer:
    def set_duration(self, seconds):
        self.seconds = seconds


class FakeMainWindow:
    """Le minimum de MainWindow utilisé par la fenêtre."""

    def __init__(self):
        from PySide6.QtWidgets import QWidget

        self.widget = QWidget()
        self.camera_manager = FakeCamera()
        self.motion_detector = MotionDetector(grid_rows=2, grid_cols=2)
        self.video_widget = FakeVideoWidget()
        self.frame_buffer = FakeFrameBuffer()
        self.logger = logging.getLogger("test")
        self.required_motion_frames = 3
        self.no_motion_delay = 2.0
        self.pre_event_seconds = 2.0
        self.current_cell = None
        self.event_active = False
        self.recording_enabled = True
        self.motion_frame_count = 0
        self.saved = 0
        self.image = {"exposure_auto": True, "exposure_time": 5000.0, "gain_auto": True, "gain": 0}
        self.camera_auto_settings = dict.fromkeys(
            ("exposure_auto_max", "gain_auto_max", "auto_reference", "auto_roi")
        )
        self.applied = []

    def get_camera_image_settings(self):
        return {**self.image, **self.camera_auto_settings}

    def set_camera_image_settings(self, values):
        self.image = {key: values[key] for key in self.image}
        self.camera_auto_settings = {key: values.get(key) for key in self.camera_auto_settings}
        self.applied.append(dict(values))

    def on_cell_selected(self, cell_id):
        self.current_cell = cell_id

    def save_grid_config(self):
        self.saved += 1


CREATED = []


@pytest.fixture(autouse=True)
def destroy_panels(app):
    """
    Détruit explicitement les fenêtres après chaque test : laissées au
    ramasse-miettes, la fenêtre et son parent (référence circulaire)
    peuvent être libérés dans le désordre et faire planter Python à la
    fermeture.
    """
    yield

    while CREATED:
        window, panel = CREATED.pop()
        panel.dirty = False
        panel.hide()
        panel.main_window = None
        panel.deleteLater()
        window.widget.deleteLater()

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def make_panel():
    window = FakeMainWindow()
    panel = DetectionPanel(window.widget)
    panel.main_window = window
    CREATED.append((window, panel))
    return window, panel


def test_opens_on_requested_tab(app):
    window, panel = make_panel()

    panel.open_panel("image")
    assert panel.current_tab() == "image"
    assert not panel.image_gauges_group.isHidden()
    assert panel.gauges_group.isHidden()

    panel.open_panel("detection")
    assert panel.current_tab() == "detection"
    assert panel.image_gauges_group.isHidden()
    panel.hide()


def test_image_change_is_applied_live_and_reverted(app):
    window, panel = make_panel()
    panel.open_panel("image")

    panel.image_controls.auto_reference_spinbox.setValue(90)

    assert panel.dirty
    assert window.applied[-1]["auto_reference"] == 90

    panel.revert()

    # Valeur de la caméra à l'ouverture réappliquée, puis « réglage de
    # la caméra » (None) remis dans la configuration.
    assert window.applied[-1]["auto_reference"] == 128
    assert window.camera_auto_settings["auto_reference"] is None
    assert not panel.dirty
    panel.hide()


def test_revert_without_image_change_does_not_touch_camera(app):
    window, panel = make_panel()
    panel.open_panel("detection")

    panel.min_area_spinbox.setValue(300)
    panel.revert()

    assert window.applied == []
    panel.hide()


def test_image_tab_live_update(app):
    window, panel = make_panel()
    panel.open_panel("image")

    frame = np.full((120, 160, 3), 60, dtype=np.uint8)
    frame[:12, :] = 255  # 10 % saturés, en haut (hors zone de mesure)

    for _ in range(panel.CAMERA_READ_INTERVAL):
        window.motion_detector.process_frame(frame)
        panel.update_live(frame, {})

    # Zone de mesure = moitié basse : la bande blanche n'y est pas.
    assert panel.brightness_gauge.value == pytest.approx(60)
    assert panel.brightness_gauge.threshold == 128
    assert panel.saturation_gauge.value == pytest.approx(10)
    assert panel.exposure_gauge.threshold == pytest.approx(50000)
    assert not panel.preview_label.pixmap().isNull()
    # En automatique, changer l'exposition manuelle ne sert à rien.
    assert "luminosité cible" in panel.image_advice_label.text()

    # Bande blanche dans des cellules désactivées : sans effet.
    window.video_widget.cells[0]["enabled"] = False
    window.video_widget.cells[1]["enabled"] = False

    for _ in range(3):
        panel.update_live(frame, {})

    assert panel.saturation_gauge.value == 0
    assert "hors des cellules actives" in panel.image_advice_label.text()
    panel.hide()


def test_ctrl_click_builds_a_multiple_selection(app):
    window, panel = make_panel()
    panel.open_panel("detection")
    cells = window.video_widget.cells

    panel.on_preview_clicked(0.1, 0.1)
    assert panel.selected_cells == [0]
    assert window.current_cell == 0

    panel.on_preview_clicked(0.9, 0.9, True)
    assert panel.selected_cells == [0, 3]
    assert window.current_cell == 3
    assert "2 cellules" in panel.selected_cell_label.text()

    # Un seuil modifié s'applique à toute la sélection.
    panel.cell_threshold_spinbox.setValue(7)
    assert [cells[i]["threshold"] for i in range(4)] == [7, 2, 2, 7]
    assert panel.dirty

    # Activation mélangée : case à état mixte, un clic aligne tout.
    cells[3]["enabled"] = False
    panel.refresh_cell_controls()
    assert panel.cell_enabled_checkbox.checkState() == Qt.CheckState.PartiallyChecked
    panel.cell_enabled_checkbox.click()
    assert cells[0]["enabled"] and cells[3]["enabled"]
    assert not panel.cell_enabled_checkbox.isTristate()

    # Ctrl+clic sur une cellule sélectionnée : la retire.
    panel.on_preview_clicked(0.9, 0.9, True)
    assert panel.selected_cells == [0]

    # Clic simple : remplace la sélection.
    panel.on_preview_clicked(0.9, 0.1)
    assert panel.selected_cells == [1]

    panel.clear_selection()
    assert panel.selected_cells == []
    assert not panel.clear_selection_button.isEnabled()

    # Une cellule choisie dans la fenêtre principale devient la sélection.
    window.on_cell_selected(2)
    panel.refresh_cell_controls()
    assert panel.selected_cells == [2]


def test_gauges_follow_the_selection(app):
    window, panel = make_panel()
    panel.open_panel("detection")
    detector = window.motion_detector
    detector.collect_stats = True

    still = np.zeros((100, 120, 3), dtype=np.uint8)
    moved = still.copy()
    moved[70:90, 80:110] = 255  # objet dans la cellule 3 (bas droite)

    detector.process_frame(still)
    levels = detector.process_frame(moved)

    def live():
        panel.update_live(moved, levels)

    live()
    assert panel.cell_gauge.note == "cellule 3"
    assert panel.area_gauge.value > 0
    assert "toutes les cellules" in panel.gauges_group.title()

    # Sélection sans mouvement : indicateurs à zéro.
    panel.select_cell(0)
    live()
    assert panel.cell_gauge.value == 0
    assert panel.area_gauge.value == 0
    assert "dans la sélection : 0 sur 0" in panel.objects_label.text()
    assert "sélection : 0.0 %" in panel.global_gauge.note
    # La jauge globale reste sur l'image entière.
    assert panel.global_gauge.value > 0

    # Ajout de la cellule 3 : l'objet revient.
    panel.select_cell(3, toggle=True)
    live()
    assert panel.cell_gauge.note == "cellule 3"
    assert panel.area_gauge.value == detector.last_stats["largest_area"]
    assert "2 cellules" in panel.gauges_group.title()

    # L'aperçu se construit avec une sélection.
    panel._refresh_preview()
    assert not panel.preview_label.pixmap().isNull()
