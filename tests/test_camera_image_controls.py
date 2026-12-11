"""
Réglages d'image IC4 (onglet « Image caméra ») avec des capacités
simulées : aucune caméra nécessaire.
"""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from ui.camera_image_controls import CameraImageControls

# Valeurs lues sur une DMK 33GX287.
CAPABILITIES = {
    "backend": "ic4",
    "exposure_time": {
        "minimum": 1.0,
        "maximum": 30000000.0,
        "increment": None,
        "unit": "us",
        "value": 50000.0,
    },
    "gain": {"minimum": 0.0, "maximum": 48.0, "increment": None, "unit": "dB", "value": 2.2},
    "exposure_auto_upper_limit": {
        "minimum": 1.0,
        "maximum": 30000000.0,
        "increment": None,
        "unit": "us",
        "value": 50000.0,
    },
    "gain_auto_upper_limit": {
        "minimum": 0.0,
        "maximum": 48.0,
        "increment": None,
        "unit": "dB",
        "value": 48.0,
    },
    "auto_reference": {
        "minimum": 0.0,
        "maximum": 255.0,
        "increment": 1.0,
        "unit": "",
        "value": 128,
    },
    "auto_roi": {
        "entries": [
            "AutoFunctionsROIPreset_Full",
            "AutoFunctionsROIPreset_Center50Pct",
            "AutoFunctionsROIPreset_BottomHalf",
        ],
        "value": "AutoFunctionsROIPreset_Center50Pct",
    },
}

UNSET = {
    "exposure_auto_max": None,
    "gain_auto_max": None,
    "auto_reference": None,
    "auto_roi": None,
}


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def make_controls(capabilities=CAPABILITIES, fps=20.0, **values):
    settings = {
        "exposure_auto": True,
        "exposure_time": 5000.0,
        "gain_auto": True,
        "gain": 0.0,
        **UNSET,
    }
    settings.update(values)

    controls = CameraImageControls()
    controls.load(settings, capabilities, fps)
    return controls


def auto_part(values):
    return {key: values[key] for key in UNSET}


def test_ranges_come_from_camera(app):
    controls = make_controls()

    assert controls.isEnabled()
    assert controls.exposure_time_spinbox.maximum() == 30000000.0
    assert controls.gain_spinbox.maximum() == 48.0
    assert controls.gain_spinbox.suffix() == " dB"
    assert controls.exposure_time_spinbox.suffix() == " µs"


def test_untouched_auto_settings_stay_unset(app):
    controls = make_controls()

    # La caméra garde ses propres réglages tant qu'on n'y touche pas.
    assert auto_part(controls.values()) == UNSET
    assert controls.auto_reference_spinbox.value() == 128
    assert controls.auto_roi_combo.currentData() == "AutoFunctionsROIPreset_Center50Pct"


def test_changes_emit_and_are_returned(app):
    controls = make_controls()
    emitted = []
    controls.changed.connect(lambda: emitted.append(True))

    controls.exposure_auto_max_spinbox.setValue(8000)
    controls.gain_auto_max_spinbox.setValue(12)
    controls.auto_reference_spinbox.setValue(100)
    controls.auto_roi_combo.setCurrentIndex(
        controls.auto_roi_combo.findData("AutoFunctionsROIPreset_BottomHalf")
    )

    assert len(emitted) == 4
    assert auto_part(controls.values()) == {
        "exposure_auto_max": 8000.0,
        "gain_auto_max": 12.0,
        "auto_reference": 100,
        "auto_roi": "AutoFunctionsROIPreset_BottomHalf",
    }


def test_loading_does_not_emit(app):
    controls = CameraImageControls()
    emitted = []
    controls.changed.connect(lambda: emitted.append(True))

    controls.load({"exposure_auto": False, "exposure_time": 3000.0, **UNSET}, CAPABILITIES, 20)

    assert emitted == []


def test_saved_auto_settings_are_displayed_and_kept(app):
    saved = {
        "exposure_auto_max": 6000.0,
        "gain_auto_max": 20.0,
        "auto_reference": 90,
        "auto_roi": "AutoFunctionsROIPreset_Full",
    }
    controls = make_controls(**saved)

    assert controls.exposure_auto_max_spinbox.value() == 6000.0
    assert controls.auto_reference_spinbox.value() == 90
    assert auto_part(controls.values()) == saved


def test_switching_to_manual_starts_from_current_values(app):
    controls = make_controls()
    controls.set_current_values(exposure=42000.0, gain=3.5)

    controls.exposure_auto_checkbox.setChecked(False)
    controls.gain_auto_checkbox.setChecked(False)

    values = controls.values()
    assert values["exposure_time"] == 42000.0
    assert values["gain"] == pytest.approx(3.5)
    assert controls.exposure_time_spinbox.isEnabled()
    assert not controls.exposure_auto_max_spinbox.isEnabled()


def test_auto_target_and_zone_only_when_an_auto_is_on(app):
    controls = make_controls()

    assert controls.auto_reference_spinbox.isEnabled()
    assert controls.auto_disabled_label.isHidden()

    controls.exposure_auto_checkbox.setChecked(False)
    assert controls.auto_roi_combo.isEnabled()

    controls.gain_auto_checkbox.setChecked(False)
    assert not controls.auto_reference_spinbox.isEnabled()
    assert not controls.auto_roi_combo.isEnabled()
    assert not controls.auto_disabled_label.isHidden()


def test_warnings(app):
    controls = make_controls()

    # Automatique bloqué à 1/fréquence (50 000 µs à 20 FPS).
    assert "maximum" in controls.exposure_info_label.text()

    # Exposition manuelle plus longue que 1/fréquence.
    controls.exposure_auto_checkbox.setChecked(False)
    controls.exposure_time_spinbox.setValue(100000)
    assert "10.0 FPS" in controls.exposure_info_label.text()

    controls.exposure_time_spinbox.setValue(10000)
    assert "FPS" not in controls.exposure_info_label.text()


def test_without_ic4_camera_is_disabled(app):
    controls = make_controls(capabilities={"backend": "opencv"})

    assert not controls.isEnabled()
    assert not controls.unavailable_label.isHidden()
    assert controls.values()["auto_roi"] is None
