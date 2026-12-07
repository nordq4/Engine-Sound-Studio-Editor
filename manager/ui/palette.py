"""Strict Graphite Dark Studio color palette & Windows DWM backdrop helper."""

from __future__ import annotations

import ctypes
import logging
import os

logger = logging.getLogger(__name__)

BG_MAIN = "#15171A"
BG_SIDEBAR = "#1B1E23"
BG_CARD = "#1F2329"
BG_CARD_ALT = "#252A31"
BG_INPUT = "#282D35"
BG_HOVER = "#323842"
BORDER = "#303640"

# Strict restrained steel-slate accent (minimal blue, crisp monochrome studio contrast)
ACCENT = "#48586A"
ACCENT_BRIGHT = "#D8E0E8"
ACCENT_HOVER = "#586B80"
TEXT_ON_ACCENT = "#F2F5F8"

TEXT_PRIMARY = "#EAEFF4"
TEXT_MUTED = "#8E98A6"

CONFLICT_BG = "#332B1C"
CONFLICT_BORDER = "#C99E3D"
CONFLICT_TEXT = "#ECCB74"

STATUS_GREEN = "#54B88A"
STATUS_BLUE = "#8CA8C4"
STATUS_ORANGE = "#D99455"
DANGER = "#C95D66"
DANGER_HOVER = "#B24B54"


def apply_frost_window_effects(window, alpha: float = 0.98) -> None:
    """Apply subtle transparency and Windows 10/11 dark titlebar + Mica/Acrylic hint."""
    try:
        window.attributes("-alpha", alpha)
    except Exception:
        pass

    if os.name != "nt":
        return

    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        if not hwnd:
            hwnd = window.winfo_id()
        dwmapi = ctypes.windll.dwmapi

        # Enable dark titlebar (Windows 10 20H1+ / Windows 11)
        DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        dark_val = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark_val), ctypes.sizeof(dark_val)
        )

        # Request subtle Mica backdrop on Windows 11 22H2+ (ignored gracefully on Win10)
        DWMWA_SYSTEMBACKDROP_TYPE = 38
        DWMSBT_MAINWINDOW = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_SYSTEMBACKDROP_TYPE, ctypes.byref(DWMSBT_MAINWINDOW), ctypes.sizeof(DWMSBT_MAINWINDOW)
        )
    except Exception as exc:
        logger.debug("DWM backdrop fallback to -alpha: %s", exc)
