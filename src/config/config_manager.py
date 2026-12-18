import json
from copy import deepcopy
from pathlib import Path

from logging_utils.log_manager import (
    get_logger,
)


def get_default_recordings_directory():
    home_directory = Path.home()

    videos_directory = home_directory / "Videos"

    if videos_directory.exists():
        return str(videos_directory / "OpenFishCounter")

    return str(home_directory / "OpenFishCounter")


DEFAULT_CONFIG = {
    "station": {
        "name": "Station",
    },
    "camera": {
        "backend": "opencv",
        "serial": None,
        "index": 0,
        "width": 720,
        "height": 540,
        "fps": 30.0,
        "exposure_auto": True,
        "exposure_time": 5000.0,
        "gain_auto": True,
        "gain": 0.0,
        # Automatismes IC4 : null = réglage de la caméra conservé
        # (exposition auto plafonnée selon la fréquence, gain auto
        # jusqu'au maximum).
        "exposure_auto_max": None,
        "gain_auto_max": None,
        "auto_reference": None,
        "auto_roi": None,
    },
    "detection": {
        "pixel_threshold": 25,
        "mode": "difference",
        "background_history": 300,
        "background_threshold": 25.0,
        "min_blob_area": 0,
        "min_blob_solidity": 0.0,
        "object_polarity": "any",
        "global_change_limit": 0.0,
        "required_motion_frames": 3,
        "no_motion_delay": 1.0,
    },
    "recording": {
        "pre_event_seconds": 1.0,
        "output_directory": "",
        "snapshots_enabled": False,
        "disk_warning_percent": 90,
        "disk_stop_percent": 95,
        "max_video_duration_minutes": 10,
    },
    "grid": {
        "rows": 8,
        "cols": 8,
    },
    "cells": {},
    "interface": {
        # Thème : "system" (suit le système), "light" ou "dark".
        "theme": "system",
    },
}


class ConfigManager:
    def __init__(self, config_path):
        self.config_path = Path(config_path)
        self.config = deepcopy(DEFAULT_CONFIG)
        self.logger = get_logger("config")

    def load(self):
        """
        Charge la configuration depuis le fichier JSON.

        Si le fichier n'existe pas ou est invalide,
        les valeurs par défaut sont conservées.
        """
        self.config = deepcopy(DEFAULT_CONFIG)

        if not self.config_path.exists():
            print("Aucune configuration existante, utilisation des valeurs par défaut.")

            return deepcopy(self.config)

        try:
            with self.config_path.open(
                "r",
                encoding="utf-8",
            ) as config_file:
                loaded_config = json.load(config_file)

            self._merge_config(
                self.config,
                loaded_config,
            )

            self.logger.info(
                "Configuration chargée depuis : %s",
                self.config_path,
            )

        except json.JSONDecodeError as error:
            print(f"Le fichier de configuration contient un JSON invalide : {error}")

        except OSError as error:
            print(f"Impossible de lire la configuration : {error}")

        return deepcopy(self.config)

    def save(self, config):
        """
        Sauvegarde atomiquement la configuration.

        Le contenu est d'abord écrit dans un fichier
        temporaire, puis ce fichier remplace le JSON.
        """
        self.config = deepcopy(config)

        self.config_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        temporary_path = self.config_path.with_suffix(".json.tmp")

        try:
            with temporary_path.open(
                "w",
                encoding="utf-8",
            ) as config_file:
                json.dump(
                    self.config,
                    config_file,
                    indent=4,
                    ensure_ascii=False,
                )

            temporary_path.replace(self.config_path)

            self.logger.info(
                "Configuration sauvegardée dans : %s",
                self.config_path,
            )

            return True

        except OSError as error:
            print(f"Impossible de sauvegarder la configuration : {error}")

            return False

    def get_section(self, section_name):
        """
        Renvoie une copie d'une section complète.
        """
        section = self.config.get(
            section_name,
            {},
        )

        if not isinstance(section, dict):
            return {}

        return deepcopy(section)

    def get_value(
        self,
        section_name,
        key,
        default=None,
    ):
        """
        Renvoie une valeur précise de la configuration.
        """
        section = self.config.get(
            section_name,
            {},
        )

        if not isinstance(section, dict):
            return default

        return section.get(
            key,
            default,
        )

    def _merge_config(
        self,
        default_config,
        loaded_config,
    ):
        """
        Fusionne récursivement le JSON chargé avec les
        valeurs par défaut.

        Cela permet aux anciennes configurations de rester
        compatibles lorsque de nouveaux paramètres sont ajoutés.
        """
        if not isinstance(loaded_config, dict):
            return

        for key, loaded_value in loaded_config.items():
            if (
                key in default_config
                and isinstance(
                    default_config[key],
                    dict,
                )
                and isinstance(
                    loaded_value,
                    dict,
                )
            ):
                self._merge_config(
                    default_config[key],
                    loaded_value,
                )

            else:
                default_config[key] = loaded_value
