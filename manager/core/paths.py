"""Resource and persistent data path resolution for dev & PyInstaller builds."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_bundle_root() -> Path:
    """Return root directory for bundled read-only assets."""
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parents[2]


def get_executable_dir() -> Path:
    """Return directory next to TS-Sound-Studio.exe (or repo root in dev)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def get_assets_dir() -> Path:
    return get_bundle_root() / "manager" / "assets"


def get_app_data_dir() -> Path:
    """Return persistent writable directory for settings, cache, presets, and logs."""
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    data_dir = base / "TS-Sound-Studio"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def get_log_file() -> Path:
    return get_app_data_dir() / "app.log"


def get_app_settings_file() -> Path:
    return get_app_data_dir() / "app_settings.json"


def get_presets_file() -> Path:
    return get_app_data_dir() / "presets.json"


def get_remote_cache_file() -> Path:
    return get_app_data_dir() / "remote_data_cache.json"


def get_reports_dir() -> Path:
    d = get_app_data_dir() / "reports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_bundled_dll_path() -> Path:
    """Locate compiled ts-fmod-plugin.dll bundled with the app."""
    candidates = [
        get_bundle_root() / "plugin" / "compiled" / "ts-fmod-plugin.dll",
        get_executable_dir() / "plugin" / "compiled" / "ts-fmod-plugin.dll",
        get_executable_dir() / "ts-fmod-plugin.dll",
    ]
    for p in candidates:
        if p.exists():
            return p
    return candidates[0]


def get_bundled_master_bank(game: str) -> Path:
    game_dir = "ATS" if game.upper() == "ATS" else "ETS2"
    return get_bundle_root() / "plugin" / "assets" / game_dir / "master.bank"


def has_admin_key() -> bool:
    """Check whether admin.key exists next to the executable or repo root."""
    return (
        (get_executable_dir() / "admin.key").exists()
        or (get_app_data_dir() / "admin.key").exists()
    )
