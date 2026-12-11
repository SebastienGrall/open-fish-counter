"""
Réglages des automatismes IC4 mémorisés par CameraManager
(aucune caméra nécessaire).
"""

import pytest

from camera.camera_manager import CameraManager


def test_auto_settings_default_to_camera_values():
    camera = CameraManager()

    assert camera.get_auto_settings() == {
        "exposure_auto_max": None,
        "gain_auto_max": None,
        "auto_reference": None,
        "auto_roi": None,
    }


def test_update_settings_keeps_missing_keys_and_accepts_none():
    camera = CameraManager(exposure_auto_max=8000, auto_roi="AutoFunctionsROIPreset_BottomHalf")

    # Clé absente : inchangée.
    camera.update_settings(gain=3.0)
    assert camera.exposure_auto_max == 8000.0
    assert camera.auto_roi == "AutoFunctionsROIPreset_BottomHalf"

    # None explicite : retour au réglage de la caméra.
    camera.update_settings(exposure_auto_max=None, auto_roi=None)
    assert camera.exposure_auto_max is None
    assert camera.auto_roi is None


def test_auto_settings_are_normalized():
    camera = CameraManager(
        exposure_auto_max=0,
        gain_auto_max=-2,
        auto_reference="90",
        auto_roi="  ",
    )

    assert camera.exposure_auto_max == 1.0
    assert camera.gain_auto_max == 0.0
    assert camera.auto_reference == 90
    assert camera.auto_roi is None


def test_unknown_auto_setting_is_rejected():
    with pytest.raises(TypeError):
        CameraManager().update_settings(exposure_max=1000)


def test_live_apply_needs_an_open_ic4_camera():
    assert not CameraManager(camera_backend="opencv").apply_image_settings_live()
    assert not CameraManager(camera_backend="ic4").apply_image_settings_live()
