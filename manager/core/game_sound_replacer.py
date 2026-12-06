"""Safe stock game sound replacement via ETS2/ATS profile config_local.cfg with backup & restore."""

from __future__ import annotations

import logging
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

BACKUP_SUFFIX = ".ts_sound_studio.bak"

# Official ETS2 / ATS config_local.cfg sound volume cvars grouped by category
CATEGORY_CVARS: dict[str, list[str]] = {
    "engine_group": [
        "s_truck_engine_volume",
        "s_truck_exhaust_volume",
        "s_truck_turbo_volume",
    ],
    "interior": [
        "s_interior_volume",
        "s_truck_effects_volume",
        "s_truck_noise_volume",
    ],
    "environment": [
        "s_ambient_volume",
        "s_world_volume",
    ],
    "navigation": [
        "s_navigation_volume",
    ],
}

GAME_DOC_FOLDERS = {
    "ETS2": "Euro Truck Simulator 2",
    "ATS": "American Truck Simulator",
}


@dataclass
class ReplaceResult:
    profiles_updated: int
    profiles_total: int
    message: str


def get_documents_game_dir(game: str) -> Path:
    folder = GAME_DOC_FOLDERS.get(game.upper(), "Euro Truck Simulator 2")
    if os.name == "nt":
        # Respect Windows Documents path (including OneDrive redirection if standard Documents missing)
        user_docs = Path.home() / "Documents" / folder
        if user_docs.exists():
            return user_docs
        onedrive_docs = Path.home() / "OneDrive" / "Documents" / folder
        if onedrive_docs.exists():
            return onedrive_docs
        return user_docs
    return Path.home() / ".local" / "share" / folder


def find_profile_config_files(game: str, custom_docs_dir: Path | None = None) -> list[Path]:
    """Find all config_local.cfg files across profiles/ and steam_profiles/."""
    base = custom_docs_dir or get_documents_game_dir(game)
    found: list[Path] = []
    if not base.exists():
        return found

    for sub in ("profiles", "steam_profiles"):
        pdir = base / sub
        if not pdir.exists():
            continue
        for entry in pdir.iterdir():
            if not entry.is_dir():
                continue
            cfg = entry / "config_local.cfg"
            if cfg.exists():
                found.append(cfg)
    return sorted(found)


def _set_cvar_in_text(text: str, cvar: str, value: str) -> str:
    pattern = re.compile(rf'^(uset\s+{re.escape(cvar)}\s+)"[^"]*"(.*)$', re.MULTILINE)
    if pattern.search(text):
        return pattern.sub(rf'\g<1>"{value}"\g<2>', text)
    # Append if cvar was not yet written in config_local.cfg
    sep = "" if (not text or text.endswith("\n")) else "\n"
    return f'{text}{sep}uset {cvar} "{value}"\n'


def _read_cvar_map(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in re.finditer(r'^uset\s+([a-zA-Z0-9_]+)\s+"([^"]*)"', text, re.MULTILINE):
        out[m.group(1)] = m.group(2)
    return out


def apply_stock_sound_replacement(
    game: str,
    category_flags: dict[str, bool],
    custom_docs_dir: Path | None = None,
) -> ReplaceResult:
    """Safely mute selected stock game sound categories in config_local.cfg with automatic backup."""
    configs = find_profile_config_files(game, custom_docs_dir=custom_docs_dir)
    if not configs:
        return ReplaceResult(0, 0, f"Профили {game} (config_local.cfg) не найдены.")

    updated = 0
    for cfg in configs:
        backup = cfg.with_name(cfg.name + BACKUP_SUFFIX)
        try:
            if not backup.exists():
                shutil.copy2(cfg, backup)

            backup_cvars = _read_cvar_map(backup.read_text(encoding="utf-8", errors="ignore"))
            text = cfg.read_text(encoding="utf-8", errors="ignore")

            for cat_key, cvars in CATEGORY_CVARS.items():
                should_mute = bool(category_flags.get(cat_key, False))
                for cvar in cvars:
                    if should_mute:
                        text = _set_cvar_in_text(text, cvar, "0")
                    elif cvar in backup_cvars:
                        text = _set_cvar_in_text(text, cvar, backup_cvars[cvar])

            cfg.write_text(text, encoding="utf-8")
            updated += 1
        except OSError as exc:
            logger.error("Failed updating %s: %s", cfg, exc)

    return ReplaceResult(
        updated,
        len(configs),
        f"Обновлено профилей {game}: {updated}/{len(configs)} (бэкап сохранён).",
    )


def restore_stock_sounds(game: str, custom_docs_dir: Path | None = None) -> ReplaceResult:
    """Restore original config_local.cfg values from backup for all ETS2/ATS profiles."""
    configs = find_profile_config_files(game, custom_docs_dir=custom_docs_dir)
    if not configs:
        return ReplaceResult(0, 0, f"Профили {game} не найдены.")

    restored = 0
    for cfg in configs:
        backup = cfg.with_name(cfg.name + BACKUP_SUFFIX)
        if not backup.exists():
            continue
        try:
            backup_cvars = _read_cvar_map(backup.read_text(encoding="utf-8", errors="ignore"))
            text = cfg.read_text(encoding="utf-8", errors="ignore")
            for cvars in CATEGORY_CVARS.values():
                for cvar in cvars:
                    if cvar in backup_cvars:
                        text = _set_cvar_in_text(text, cvar, backup_cvars[cvar])
                    else:
                        text = _set_cvar_in_text(text, cvar, "0.5")
            cfg.write_text(text, encoding="utf-8")
            backup.unlink(missing_ok=True)
            restored += 1
        except OSError as exc:
            logger.error("Failed restoring %s: %s", cfg, exc)

    if restored == 0:
        return ReplaceResult(0, len(configs), "Резервные копии не найдены — стандартные звуки уже активны.")

    return ReplaceResult(restored, len(configs), f"Восстановлены стандартные звуки для {restored} профил(ей).")
