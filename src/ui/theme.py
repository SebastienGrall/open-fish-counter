"""
Thèmes clair et sombre, sur le modèle d'Open Fish Reader : style Fusion
pour toute la session, palette claire ou sombre selon le choix de
l'utilisateur (Système, Clair, Sombre).
"""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QProxyStyle,
    QStyle,
    QStyleFactory,
)

THEMES = (
    ("system", "Système"),
    ("light", "Clair"),
    ("dark", "Sombre"),
)

DEFAULT_THEME = "system"

# Couleurs d'état des étiquettes, lisibles sur fond clair comme sombre.
STATUS_OK = "#2e9e44"
STATUS_WARNING = "#d97706"
STATUS_ERROR = "#e53935"
TEXT_MUTED = "#8a8f98"

# Contour des cases à cocher et boutons radio sur fond sombre.
DARK_INDICATOR_BORDER = QColor("#9AA0A6")
DARK_INDICATOR_BORDER_DISABLED = QColor("#5F6368")


def normalize_theme(theme):
    theme = str(theme or "").strip().lower()

    if theme not in dict(THEMES):
        return DEFAULT_THEME

    return theme


class CounterStyle(QProxyStyle):
    """
    Fusion, avec un contour lisible pour les cases à cocher en thème
    sombre : Fusion trace ce contour un peu plus sombre que le fond,
    invisible quand le fond est déjà sombre.
    """

    def __init__(self):
        super().__init__(QStyleFactory.create("Fusion"))

    def drawPrimitive(self, element, option, painter, widget=None):
        super().drawPrimitive(element, option, painter, widget)

        if element not in (
            QStyle.PrimitiveElement.PE_IndicatorCheckBox,
            QStyle.PrimitiveElement.PE_IndicatorRadioButton,
        ):
            return

        if option.palette.color(QPalette.ColorRole.Window).lightness() >= 128:
            return

        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(
            QPen(
                DARK_INDICATOR_BORDER if enabled else DARK_INDICATOR_BORDER_DISABLED,
                1,
            )
        )
        rect = QRectF(option.rect).adjusted(0.5, 0.5, -0.5, -0.5)

        if element == QStyle.PrimitiveElement.PE_IndicatorRadioButton:
            painter.drawEllipse(rect)
        else:
            painter.drawRoundedRect(rect, 1.5, 1.5)

        painter.restore()


def create_dark_palette():
    """Même palette sombre que celle d'Open Fish Reader."""
    palette = QPalette()

    colors = {
        QPalette.ColorRole.Window: "#202124",
        QPalette.ColorRole.WindowText: "#E8EAED",
        QPalette.ColorRole.Base: "#292B30",
        QPalette.ColorRole.AlternateBase: "#34363C",
        QPalette.ColorRole.Text: "#E8EAED",
        QPalette.ColorRole.Button: "#34363C",
        QPalette.ColorRole.ButtonText: "#E8EAED",
        QPalette.ColorRole.BrightText: "#FFFFFF",
        QPalette.ColorRole.Highlight: "#3978C6",
        QPalette.ColorRole.HighlightedText: "#FFFFFF",
        QPalette.ColorRole.ToolTipBase: "#34363C",
        QPalette.ColorRole.ToolTipText: "#FFFFFF",
        QPalette.ColorRole.Link: "#8AB4F8",
        QPalette.ColorRole.Light: "#555861",
        QPalette.ColorRole.Midlight: "#454850",
        QPalette.ColorRole.Mid: "#484B52",
        QPalette.ColorRole.Dark: "#17181B",
        QPalette.ColorRole.Shadow: "#101114",
        QPalette.ColorRole.PlaceholderText: "#A0A4AC",
    }

    for role, color in colors.items():
        palette.setColor(role, QColor(color))

    for role in (
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
        QPalette.ColorRole.WindowText,
    ):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor("#858992"))

    return palette


class ThemeManager:
    def __init__(self, app):
        self._app = app
        self.theme = DEFAULT_THEME

        # Un seul style Qt pendant toute la session.
        self._app.setStyle(CounterStyle())

        self._light_palette = QPalette(self._app.style().standardPalette())
        self._dark_palette = create_dark_palette()

        # Mode Système : suit le réglage clair / sombre du système,
        # y compris s'il change pendant que le logiciel est ouvert.
        hints = self._app.styleHints()
        hints.colorSchemeChanged.connect(self._on_system_scheme_changed)

    def system_is_dark(self):
        return self._app.styleHints().colorScheme() == Qt.ColorScheme.Dark

    def is_dark(self):
        if self.theme == "dark":
            return True

        if self.theme == "light":
            return False

        return self.system_is_dark()

    def apply(self, theme):
        self.theme = normalize_theme(theme)
        palette = self._dark_palette if self.is_dark() else self._light_palette

        self._app.setPalette(QPalette(palette))
        refresh_styled_widgets(self._app)

    def _on_system_scheme_changed(self, *_):
        if self.theme == "system":
            self.apply("system")


def refresh_styled_widgets(app):
    """
    Applique la nouvelle palette aux widgets dotés d'une feuille de
    style : Qt fige leur palette quand la feuille est appliquée.
    """
    for widget in app.allWidgets():
        style_sheet = widget.styleSheet()

        if style_sheet:
            widget.setStyleSheet("")
            widget.setStyleSheet(style_sheet)

    for widget in app.allWidgets():
        widget.update()
