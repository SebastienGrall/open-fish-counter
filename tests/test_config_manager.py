"""
Compatibilité des configurations : un fichier créé par une version
précédente doit se charger avec les nouveaux réglages par défaut.
"""

import json

from config.config_manager import DEFAULT_CONFIG, ConfigManager
from motion.motion_detector import DEFAULT_DETECTOR_SETTINGS, MotionDetector


def test_old_config_gets_new_detection_defaults(tmp_path):
    config_path = tmp_path / "grid_config.json"
    config_path.write_text(
        json.dumps(
            {
                "station": {"name": "Ancienne station"},
                "detection": {
                    "pixel_threshold": 30,
                    "required_motion_frames": 5,
                    "no_motion_delay": 2.0,
                },
                "cells": {"0": {"enabled": False, "threshold": 4}},
            }
        ),
        encoding="utf-8",
    )

    config = ConfigManager(config_path).load()
    detection = config["detection"]

    # Valeurs conservées.
    assert config["station"]["name"] == "Ancienne station"
    assert detection["pixel_threshold"] == 30
    assert detection["required_motion_frames"] == 5
    assert config["cells"]["0"] == {"enabled": False, "threshold": 4}

    # Nouveaux réglages : comportement historique par défaut.
    assert detection["mode"] == "difference"
    assert detection["min_blob_area"] == 0
    assert detection["object_polarity"] == "any"

    detector = MotionDetector()
    detector.apply_settings(detection)

    assert detector.get_settings() == {
        **DEFAULT_DETECTOR_SETTINGS,
        "pixel_threshold": 30,
    }


def test_default_config_covers_all_detector_settings():
    for key, value in DEFAULT_DETECTOR_SETTINGS.items():
        assert DEFAULT_CONFIG["detection"][key] == value


def test_missing_file_returns_defaults(tmp_path):
    config = ConfigManager(tmp_path / "absent.json").load()
    assert config == DEFAULT_CONFIG


def test_save_then_load_roundtrip(tmp_path):
    config_path = tmp_path / "grid_config.json"
    manager = ConfigManager(config_path)

    config = manager.load()
    config["detection"]["mode"] = "background"
    config["detection"]["min_blob_solidity"] = 0.8
    manager.save(config)

    reloaded = ConfigManager(config_path).load()

    assert reloaded["detection"]["mode"] == "background"
    assert reloaded["detection"]["min_blob_solidity"] == 0.8
