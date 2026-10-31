"""Design tokens for the AI Video Text desktop workbench."""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ThemeTokens:
    name: str
    bg: str
    surface: str
    surface_2: str
    surface_3: str
    border: str
    border_strong: str
    text: str
    text_secondary: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_pressed: str
    on_accent: str
    accent_soft: str
    link: str
    success: str
    success_bg: str
    warning: str
    warning_bg: str
    danger: str
    danger_bg: str
    focus: str
    highlight_bg: str
    selection_bg: str
    overlay: str
    sidebar: str
    input_bg: str
    table_alt: str
    scrollbar: str
    scrollbar_hover: str
    radius_sm: str = "6px"
    radius_md: str = "10px"
    radius_lg: str = "14px"

    def replacements(self) -> dict[str, str]:
        return asdict(self)


LIGHT = ThemeTokens(
    name="light",
    bg="#F4F6F9",
    surface="#FFFFFF",
    surface_2="#F7F9FC",
    surface_3="#E9EDF3",
    border="#DCE2EA",
    border_strong="#C2CBD7",
    text="#18202C",
    text_secondary="#4E5A6A",
    text_muted="#5F6B7A",
    accent="#2F6FED",
    accent_hover="#245CD1",
    accent_pressed="#1E4FB5",
    on_accent="#FFFFFF",
    accent_soft="#EAF1FF",
    link="#245CD1",
    success="#147A4A",
    success_bg="#E8F7EF",
    warning="#9A5B00",
    warning_bg="#FFF4DE",
    danger="#B42318",
    danger_bg="#FDECEA",
    focus="#2F6FED",
    highlight_bg="#FFF0B8",
    selection_bg="#EAF1FF",
    overlay="#0F172A",
    sidebar="#FBFCFF",
    input_bg="#FFFFFF",
    table_alt="#F9FBFD",
    scrollbar="#C9D2DE",
    scrollbar_hover="#AAB6C5",
)

DARK = ThemeTokens(
    name="dark",
    bg="#0E131A",
    surface="#151C25",
    surface_2="#1A2330",
    surface_3="#243040",
    border="#2A3646",
    border_strong="#3B4A5E",
    text="#F3F6FA",
    text_secondary="#BDC8D6",
    text_muted="#8E9AAB",
    accent="#5B8DEF",
    accent_hover="#78A3F5",
    accent_pressed="#4A7ADA",
    on_accent="#08101F",
    accent_soft="#1B2B48",
    link="#8AB4FF",
    success="#5BD39B",
    success_bg="#143327",
    warning="#F0B45C",
    warning_bg="#392B15",
    danger="#FF8B82",
    danger_bg="#3B1C1B",
    focus="#8AB4FF",
    highlight_bg="#5C4A12",
    selection_bg="#1E3155",
    overlay="#000000",
    sidebar="#111821",
    input_bg="#111821",
    table_alt="#18212C",
    scrollbar="#374357",
    scrollbar_hover="#4A5A73",
)


def system_tokens(dark: bool) -> ThemeTokens:
    return DARK if dark else LIGHT
