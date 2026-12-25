"""Color themes for the Telegram scheduler GUI (Scheme A: clean professional).

The GUI uses one flat palette dict per theme so every widget can be recolored
from a single source of truth.  Theme preference is stored in ui_prefs.json
next to the existing ``language`` preference.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

THEME_LIGHT = "light"
THEME_DARK = "dark"
DEFAULT_THEME = THEME_LIGHT
THEMES = (THEME_LIGHT, THEME_DARK)

FONT_SIZE_DEFAULT = 10
FONT_SIZE_MIN = 8
FONT_SIZE_MAX = 12
FONT_SIZE_STEP = 1

LIGHT = {
    "bg": "#F3F6FA",
    "surface": "#FFFFFF",
    "surface_alt": "#F8FAFC",
    "border": "#D9E2EC",
    "border_soft": "#E8EEF5",
    "text": "#182230",
    "text_secondary": "#344054",
    "muted": "#667085",
    "subtle": "#98A2B3",
    "title": "#0F172A",
    "subtitle": "#64748B",
    "accent": "#0E9384",
    "accent_soft": "#EAF8F5",
    "accent_border": "#9ADFD4",
    "accent_text": "#FFFFFF",
    "primary_bg": "#0C7E72",
    "primary_hover": "#0A6A60",
    "primary_pressed": "#08584F",
    "primary_disabled_bg": "#9CA3AF",
    "primary_disabled_fg": "#F1F5F9",
    "disabled_bg": "#EEF2F6",
    "disabled_fg": "#98A2B3",
    "field_bg": "#F9FBFD",
    "field_border": "#CBD5E1",
    "field_fg": "#182230",
    "button_bg": "#FFFFFF",
    "button_fg": "#344054",
    "button_hover": "#F1F8F6",
    "button_pressed": "#E3F2EF",
    "button_border": "#D9E2EC",
    "tree_bg": "#FFFFFF",
    "tree_fg": "#182230",
    "tree_heading_bg": "#F1F4F8",
    "tree_heading_fg": "#475467",
    "tree_select_bg": "#EAF8F5",
    "tree_select_fg": "#0A7A6E",
    "tab_bg": "#E8EEF5",
    "tab_fg": "#667085",
    "tab_selected_bg": "#FFFFFF",
    "tab_selected_fg": "#0A7A6E",
    "check_bg": "#FFFFFF",
    "check_fg": "#344054",
    "scroll_bg": "#E8EEF5",
    "scroll_trough": "#F8FAFC",
    "log_bg": "#0B1725",
    "log_fg": "#D7E3F0",
    "log_insert": "#D7E3F0",
    "status_bg": "#F3F6FA",
    "status_fg": "#667085",
}

DARK = {
    "bg": "#0B1220",
    "surface": "#111B2B",
    "surface_alt": "#0E1826",
    "border": "#223047",
    "border_soft": "#1C2A3D",
    "text": "#E7EEF8",
    "text_secondary": "#C9D6E6",
    "muted": "#90A2B7",
    "subtle": "#6E8096",
    "title": "#E7EEF8",
    "subtitle": "#90A2B7",
    "accent": "#2DD4BF",
    "accent_soft": "#12302F",
    "accent_border": "#2C9387",
    "accent_text": "#062B28",
    "primary_bg": "#0C7E72",
    "primary_hover": "#0A6A60",
    "primary_pressed": "#08584F",
    "primary_disabled_bg": "#3B4A5A",
    "primary_disabled_fg": "#94A3B8",
    "disabled_bg": "#132033",
    "disabled_fg": "#6E8096",
    "field_bg": "#0D1827",
    "field_border": "#2C3D54",
    "field_fg": "#E7EEF8",
    "button_bg": "#111B2B",
    "button_fg": "#C9D6E6",
    "button_hover": "#1A2B3E",
    "button_pressed": "#0F2433",
    "button_border": "#2C3D54",
    "tree_bg": "#0E1928",
    "tree_fg": "#DCE6F2",
    "tree_heading_bg": "#162334",
    "tree_heading_fg": "#B4C2D4",
    "tree_select_bg": "#12302F",
    "tree_select_fg": "#5EEAD4",
    "tab_bg": "#0D1827",
    "tab_fg": "#90A2B7",
    "tab_selected_bg": "#111B2B",
    "tab_selected_fg": "#5EEAD4",
    "check_bg": "#111B2B",
    "check_fg": "#C9D6E6",
    "scroll_bg": "#1A2B3E",
    "scroll_trough": "#0E1826",
    "log_bg": "#060C14",
    "log_fg": "#D7E3F0",
    "log_insert": "#D7E3F0",
    "status_bg": "#0B1220",
    "status_fg": "#90A2B7",
}

THEME_PALETTES = {THEME_LIGHT: LIGHT, THEME_DARK: DARK}


def get_palette(theme: str) -> dict[str, str]:
    """Return a copy of the palette for ``theme`` (unknown -> light)."""
    return dict(THEME_PALETTES.get(theme, LIGHT))


def load_theme(path: Path | str) -> str:
    """Read the saved theme from ui_prefs.json; default to light."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        theme = data.get("theme")
        if theme in THEME_PALETTES:
            return theme
    except Exception:
        pass
    return DEFAULT_THEME


def save_theme(path: Path | str, theme: str) -> None:
    """Persist only the theme key, preserving other preferences (e.g. language)."""
    if theme not in THEME_PALETTES:
        return
    path = Path(path)
    data: dict[str, object] = {}
    try:
        existing = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(existing, dict):
            data.update(existing)
    except Exception:
        pass
    data["theme"] = theme
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        pass


def clamp_font_size(value: object) -> int:
    """Return a valid integer font size, falling back to the default."""
    try:
        if isinstance(value, bool):
            raise ValueError("bool")
        size = int(value)
    except (TypeError, ValueError):
        return FONT_SIZE_DEFAULT
    return max(FONT_SIZE_MIN, min(FONT_SIZE_MAX, size))


def load_font_size(path: Path | str) -> int:
    """Read the saved UI font size from ui_prefs.json."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data, dict) and "font_size" in data:
            return clamp_font_size(data.get("font_size"))
    except Exception:
        pass
    return FONT_SIZE_DEFAULT


def save_font_size(path: Path | str, size: object) -> int:
    """Persist the font size while preserving other UI preferences."""
    normalized = clamp_font_size(size)
    path = Path(path)
    data: dict[str, object] = {}
    try:
        existing = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(existing, dict):
            data.update(existing)
    except Exception:
        pass
    data["font_size"] = normalized
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        pass
    return normalized
