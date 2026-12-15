"""Light, dark, or the desktop's colour scheme, remembered between runs."""

from __future__ import annotations

from enum import StrEnum

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication, QStyleFactory

SETTINGS_KEY = "view/colour_scheme"


class Scheme(StrEnum):
    SYSTEM = "System"
    LIGHT = "Light"
    DARK = "Dark"


def settings() -> QSettings:
    return QSettings("DiamondLightSource", "dls-ibek-yaml-editor")


def saved_scheme() -> Scheme:
    value = settings().value(SETTINGS_KEY, Scheme.SYSTEM.value)
    try:
        return Scheme(str(value))
    except ValueError:
        return Scheme.SYSTEM


class SchemeSwitcher:
    """Applies a scheme to the application.

    Light and Dark use the Fusion style with a palette of their own, so they
    look the same whatever the desktop's theme; asking the platform for a
    scheme alone is ignored by some themes. System puts back the style and
    palette the application started with.
    """

    def __init__(self, app: QApplication):
        self.app = app
        self.system_style = app.style().name()
        self.system_palette = QPalette(app.palette())

    def apply(self, scheme: Scheme, save: bool = True) -> None:
        hints = QGuiApplication.styleHints()
        if scheme is Scheme.SYSTEM:
            hints.setColorScheme(Qt.ColorScheme.Unknown)
            if self.system_style:
                self.app.setStyle(self.system_style)
            self.app.setPalette(self.system_palette)
        else:
            light = scheme is Scheme.LIGHT
            hints.setColorScheme(Qt.ColorScheme.Light if light else Qt.ColorScheme.Dark)
            fusion = QStyleFactory.create("Fusion")
            self.app.setStyle(fusion)
            self.app.setPalette(fusion.standardPalette() if light else dark_palette())
        if save:
            settings().setValue(SETTINGS_KEY, scheme.value)


_switcher: SchemeSwitcher | None = None


def apply_scheme(scheme: Scheme, save: bool = True) -> None:
    """Apply ``scheme`` to the running application, saving it if asked."""
    global _switcher  # noqa: PLW0603 - the application's starting look, kept once
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        return
    if _switcher is None or _switcher.app is not app:
        _switcher = SchemeSwitcher(app)
    _switcher.apply(scheme, save)


def dark_palette() -> QPalette:
    palette = QPalette()
    role = QPalette.ColorRole
    window, base, text = QColor(45, 45, 48), QColor(30, 30, 32), QColor(225, 225, 225)
    for r, colour in (
        (role.Window, window),
        (role.WindowText, text),
        (role.Base, base),
        (role.AlternateBase, window),
        (role.ToolTipBase, window),
        (role.ToolTipText, text),
        (role.PlaceholderText, QColor(140, 140, 140)),
        (role.Text, text),
        (role.Button, window),
        (role.ButtonText, text),
        (role.BrightText, QColor(255, 80, 80)),
        (role.Link, QColor(90, 160, 255)),
        (role.Highlight, QColor(42, 110, 200)),
        (role.HighlightedText, QColor(255, 255, 255)),
        (role.Light, QColor(70, 70, 74)),
        (role.Midlight, QColor(58, 58, 62)),
        (role.Mid, QColor(40, 40, 42)),
        (role.Dark, QColor(25, 25, 27)),
        (role.Shadow, QColor(0, 0, 0)),
    ):
        palette.setColor(r, colour)
    disabled = QPalette.ColorGroup.Disabled
    for r in (role.Text, role.WindowText, role.ButtonText):
        palette.setColor(disabled, r, QColor(120, 120, 120))
    return palette
