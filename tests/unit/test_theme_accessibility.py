from __future__ import annotations

from video_text_app.ui.theme.tokens import DARK, LIGHT, ThemeTokens


def _luminance(hex_color: str) -> float:
    value = hex_color.lstrip("#")
    channels = [int(value[index : index + 2], 16) / 255 for index in (0, 2, 4)]

    def linear(channel: float) -> float:
        return channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(channel) for channel in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast(foreground: str, background: str) -> float:
    light, dark = sorted((_luminance(foreground), _luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def _assert_accessible(tokens: ThemeTokens) -> None:
    assert _contrast(tokens.text, tokens.surface) >= 4.5
    assert _contrast(tokens.text, tokens.bg) >= 4.5
    assert _contrast(tokens.text_secondary, tokens.surface) >= 4.5
    assert _contrast(tokens.text_muted, tokens.surface) >= 4.5
    assert _contrast(tokens.on_accent, tokens.accent) >= 4.5
    assert _contrast(tokens.success, tokens.success_bg) >= 4.5
    assert _contrast(tokens.warning, tokens.warning_bg) >= 4.5
    assert _contrast(tokens.danger, tokens.danger_bg) >= 4.5


def test_light_theme_contrast() -> None:
    _assert_accessible(LIGHT)


def test_dark_theme_contrast() -> None:
    _assert_accessible(DARK)
