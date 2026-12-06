"""Frost Dark UI color palette & Windows DWM backdrop helper."""

from __future__ import annotations

import ctypes
import logging
import os

logger = logging.getLogger(__name__)

BG_MAIN = "#1C1F24"
BG_SIDEBAR = "#22262D"
BG_CARD = "#252930"
BG_CARD_ALT = "#2A2F38"
BG_INPUT = "#2E333C"
BG_HOVER = "#323945"
BORDER = "#363D4A"

ACCENT = "#A8D8F0"
ACCENT_BRIGHT = "#BCE3F7"
ACCENT_HOVER = "#8BC6E6"
TEXT_ON_ACCENT = "#15191F"

TEXT_PRIMARY = "#EDF3F8"
TEXT_MUTED = "#9AA6B8"

CONFLICT_BG = "#3A311E"
CONFLICT_BORDER = "#E5B84B"
CONFLICT_TEXT = "#F7D372"

STATUS_GREEN = "#57CC99"
STATUS_BLUE = "#72C2F1"
STATUS_ORANGE = "#F4A261"
DANGER = "#E06C75"
DANGER_HOVER = "#C95962"


def apply_frost_window_effects(window, alpha: float = 0.96) -> None:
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

        # Request subtle Mica Alt / Transient Acrylic backdrop on Windows 11 22H2+ (ignored gracefully on Win10)
        DWMWA_SYSTEMBACKDROP_TYPE = 38
        DWMSBT_MAINWINDOW = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_SYSTEMBACKDROP_TYPE, ctypes.byref(DWMSBT_MAINWINDOW), ctypes.sizeof(DWMSBT_MAINWINDOW)
        )
    except Exception as exc:
        logger.debug("DWM backdrop fallback to -alpha: %s", exc)
