"""Thèmes clair et sombre."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QLabel

from ui.theme import THEMES, ThemeManager, normalize_theme


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def manager(app):
    manager = ThemeManager(app)
    yield manager
    # Les autres tests gardent le thème clair.
    manager.apply("light")


def window_lightness(app):
    return app.palette().color(QPalette.ColorRole.Window).lightness()


def test_normalize_theme():
    assert [theme for theme, _ in THEMES] == ["system", "light", "dark"]
    assert normalize_theme("Dark") == "dark"
    assert normalize_theme(None) == "system"
    assert normalize_theme("violet") == "system"


def test_dark_and_light_palettes(app, manager):
    manager.apply("dark")
    assert manager.is_dark()
    assert window_lightness(app) < 64

    manager.apply("light")
    assert not manager.is_dark()
    assert window_lightness(app) > 192


def test_system_follows_the_system_scheme(app, manager):
    manager.apply("system")
    assert manager.is_dark() == manager.system_is_dark()


def test_styled_widgets_take_the_new_palette(app, manager):
    label = QLabel("état")
    label.setStyleSheet("font-weight: bold;")
    label.show()

    def label_lightness():
        app.processEvents()
        return label.palette().color(QPalette.ColorRole.WindowText).lightness()

    manager.apply("dark")
    assert label_lightness() > 192  # texte clair sur fond sombre

    manager.apply("light")
    assert label_lightness() < 64

    label.deleteLater()
