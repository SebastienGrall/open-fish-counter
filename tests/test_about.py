"""Fenêtre « À propos » et métadonnées de construction."""

import importlib.util
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

import version
from ui.about_dialog import AboutDialog, build_about_text
from utils.resources import resource_path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def load_version_info_module():
    path = PROJECT_ROOT / "packaging" / "windows" / "create_version_info.py"
    spec = importlib.util.spec_from_file_location("create_version_info", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_about_text_sections():
    text = build_about_text(
        camera={
            "backend": "ic4",
            "model": "DMK 33GX287",
            "serial": "123",
            "width": 720,
            "height": 540,
            "fps": 20.0,
            "is_open": True,
        },
        files={"configuration": "c.json", "recordings": "rec", "logs": "logs"},
    )

    for expected in (
        "LOGICIEL",
        f"Version : {version.APP_VERSION}",
        f"Organisme : {version.ORGANIZATION_NAME}",
        "ENVIRONNEMENT",
        "OpenCV : ",
        "The Imaging Source (IC4)",
        "DMK 33GX287 (série 123)",
        "720 × 540 px",
        "Configuration : c.json",
    ):
        assert expected in text


def test_about_text_without_camera():
    text = build_about_text()

    assert "Aucune caméra configurée." in text
    assert "FICHIERS" not in text


def test_bundled_resources_exist():
    # Mêmes chemins que dans l'application construite.
    assert resource_path("LICENSE").is_file()
    assert resource_path(Path("assets") / "icons" / "open-fish-counter-512.png").is_file()


def test_about_dialog_builds(app):
    dialog = AboutDialog(camera={"backend": "opencv", "is_open": False})

    assert "caméra non disponible" in dialog.text


def test_windows_version_info_reads_version_py():
    module = load_version_info_module()
    values = module.read_version_constants(module.VERSION_FILE)

    assert values["APP_VERSION"] == version.APP_VERSION
    assert module.version_tuple("1.1.0") == (1, 1, 0, 0)
    assert module.version_tuple("2.0.1-beta3") == (2, 0, 1, 0)

    content = module.build_content(values)
    assert f"'ProductVersion', '{version.APP_VERSION}'" in content
