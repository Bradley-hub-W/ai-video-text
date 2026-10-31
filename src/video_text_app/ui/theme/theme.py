"""Theme resolution and Qt stylesheet/palette application."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

from video_text_app.ui.theme.tokens import DARK, LIGHT, ThemeTokens, system_tokens

_STYLE_PATH = Path(__file__).with_name("style.qss")


class ThemeManager(QObject):
    changed = Signal(object)

    def __init__(self, app: QApplication, theme: str = "system") -> None:
        super().__init__()
        self._app = app
        self._theme = theme if theme in {"light", "dark", "system"} else "system"
        self._resolved = LIGHT
        self._apply_font()
        try:
            self._app.styleHints().colorSchemeChanged.connect(self._system_scheme_changed)
        except Exception:
            pass
        self.apply(self._theme, emit=False)

    @property
    def setting(self) -> str:
        return self._theme

    @property
    def resolved(self) -> ThemeTokens:
        return self._resolved

    def tokens(self) -> ThemeTokens:
        return self._resolved

    def apply(self, theme: str, *, emit: bool = True) -> None:
        if theme not in {"light", "dark", "system"}:
            theme = "system"
        self._theme = theme
        if theme == "system":
            self._resolved = system_tokens(self._system_is_dark())
        else:
            self._resolved = DARK if theme == "dark" else LIGHT
        self._apply_palette(self._resolved)
        self._app.setStyleSheet(_render_stylesheet(self._resolved))
        if emit:
            self.changed.emit(self._resolved)

    def toggle(self) -> ThemeTokens:
        current = self._resolved.name
        self.apply("light" if current == "dark" else "dark")
        return self._resolved

    def _system_scheme_changed(self, _scheme: object = None) -> None:
        if self._theme == "system":
            self.apply("system")

    @staticmethod
    def _system_is_dark() -> bool:
        try:
            return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
        except Exception:
            return False

    def _apply_font(self) -> None:
        font = QFont("Segoe UI Variable Text", 10)
        font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        self._app.setFont(font)

    def _apply_palette(self, tokens: ThemeTokens) -> None:
        palette = QPalette()
        palette.setColor(QPalette.ColorRole.Window, QColor(tokens.bg))
        palette.setColor(QPalette.ColorRole.WindowText, QColor(tokens.text))
        palette.setColor(QPalette.ColorRole.Base, QColor(tokens.input_bg))
        palette.setColor(QPalette.ColorRole.AlternateBase, QColor(tokens.table_alt))
        palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(tokens.text))
        palette.setColor(QPalette.ColorRole.ToolTipText, QColor(tokens.surface))
        palette.setColor(QPalette.ColorRole.Text, QColor(tokens.text))
        palette.setColor(QPalette.ColorRole.Button, QColor(tokens.surface))
        palette.setColor(QPalette.ColorRole.ButtonText, QColor(tokens.text))
        palette.setColor(QPalette.ColorRole.BrightText, QColor(tokens.danger))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(tokens.accent))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(tokens.on_accent))
        palette.setColor(QPalette.ColorRole.Link, QColor(tokens.link))
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(tokens.text_muted))
        palette.setColor(QPalette.ColorRole.Mid, QColor(tokens.border))
        palette.setColor(QPalette.ColorRole.Midlight, QColor(tokens.border))
        palette.setColor(QPalette.ColorRole.Light, QColor(tokens.surface_2))
        palette.setColor(QPalette.ColorRole.Dark, QColor(tokens.border_strong))
        for group in (QPalette.ColorGroup.Disabled, QPalette.ColorGroup.Inactive):
            palette.setColor(group, QPalette.ColorRole.WindowText, QColor(tokens.text_muted))
            palette.setColor(group, QPalette.ColorRole.Text, QColor(tokens.text_muted))
            palette.setColor(group, QPalette.ColorRole.ButtonText, QColor(tokens.text_muted))
        self._app.setPalette(palette)


def _render_stylesheet(tokens: ThemeTokens) -> str:
    template = _STYLE_PATH.read_text(encoding="utf-8")
    # Replace longer token names first so @surface does not corrupt @surface_2.
    for key in sorted(tokens.replacements(), key=len, reverse=True):
        template = template.replace(f"@{key}", str(tokens.replacements()[key]))
    return template


def apply_initial_theme(app: QApplication, theme: str) -> ThemeManager:
    app.setStyle("Fusion")
    return ThemeManager(app, theme)
