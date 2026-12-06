"""Windows startup (HKCU Run) registry helper."""

from __future__ import annotations

import logging
import os
import sys

from manager.version import APP_NAME

logger = logging.getLogger(__name__)
RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"


def set_windows_autostart(enabled: bool) -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg  # type: ignore

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}" --minimized'
                else:
                    cmd = f'"{sys.executable}" -m manager.main --minimized'
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception as exc:
        logger.warning("Autostart registry update failed: %s", exc)
        return False
