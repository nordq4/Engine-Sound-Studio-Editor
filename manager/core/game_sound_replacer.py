"""Safe stock game sound replacement via ETS2/ATS profile config_local.cfg with backup & restore."""

from __future__ import annotations

import ctypes
import logging
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from manager.core.process_monitor import detect_running_game
from manager.core.steam_finder import STEAM_APP_IDS, find_steam_libraries

logger = logging.getLogger(__name__)

BACKUP_SUFFIX = ".ts_sound_studio.bak"

# Official ETS2 / ATS config_local.cfg sound volume AND mute cvars grouped by category
CATEGORY_VOLUME_CVARS: dict[str, list[str]] = {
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

CATEGORY_MUTE_CVARS: dict[str, list[str]] = {
    "engine_group": [
        "s_truck_engine_mute",
        "s_truck_exhaust_mute",
        "s_truck_turbo_mute",
    ],
    "interior": [
        "s_interior_mute",
        "s_truck_effects_mute",
        "s_truck_noise_mute",
    ],
    "environment": [
        "s_ambient_mute",
        "s_world_mute",
    ],
    "navigation": [
        "s_navigation_mute",
    ],
}

# Kept for backward compatibility
CATEGORY_CVARS = CATEGORY_VOLUME_CVARS

GAME_DOC_FOLDERS = {
    "ETS2": "Euro Truck Simulator 2",
    "ATS": "American Truck Simulator",
}


@dataclass
class ReplaceResult:
    profiles_updated: int
    profiles_total: int
    message: str
    game_running: bool = False


def _get_windows_known_documents() -> list[Path]:
    """Resolve real Windows Documents folder(s), respecting folder redirection & OneDrive."""
    dirs: list[Path] = []
    if os.name != "nt":
        return dirs

    # 1. Win32 SHGetKnownFolderPath(FOLDERID_Documents)
    try:
        import uuid

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_ulong),
                ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        doc_uuid = uuid.UUID("{FDD39AD0-238F-46AF-ADB4-6C85480369C7}")
        guid = _GUID(
            doc_uuid.time_low,
            doc_uuid.time_mid,
            doc_uuid.time_hi_version,
            (ctypes.c_ubyte * 8).from_buffer_copy(doc_uuid.bytes[8:]),
        )
        p_path = ctypes.c_wchar_p()
        hr = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(p_path))
        if hr == 0 and p_path.value:
            dirs.append(Path(p_path.value))
            ctypes.windll.ole32.CoTaskMemFree(p_path)
    except Exception as exc:
        logger.debug("SHGetKnownFolderPath failed: %s", exc)

    # 2. Windows Registry User Shell Folders -> Personal
    try:
        import winreg  # type: ignore

        for subkey in (
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders",
        ):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, "Personal")
                    if val:
                        dirs.append(Path(os.path.expandvars(str(val))))
            except OSError:
                continue
    except Exception:
        pass

    # 3. Standard & OneDrive candidates
    dirs.extend([
        Path.home() / "Documents",
        Path.home() / "OneDrive" / "Documents",
    ])
    for env_key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        od = os.environ.get(env_key)
        if od:
            dirs.append(Path(od) / "Documents")
            dirs.append(Path(od) / "Документы")

    return dirs


def get_documents_game_dirs(game: str) -> list[Path]:
    """Return all existing ETS2/ATS user document directories."""
    folder = GAME_DOC_FOLDERS.get(game.upper(), "Euro Truck Simulator 2")
    raw_candidates: list[Path] = []
    if os.name == "nt":
        for d in _get_windows_known_documents():
            raw_candidates.append(d / folder)
    else:
        raw_candidates.append(Path.home() / ".local" / "share" / folder)

    unique: list[Path] = []
    seen: set[str] = set()
    for p in raw_candidates:
        try:
            key = str(p.resolve()).lower() if p.exists() else str(p).lower()
        except OSError:
            key = str(p).lower()
        if key not in seen and p.exists():
            seen.add(key)
            unique.append(p)
    return unique


def get_documents_game_dir(game: str) -> Path:
    dirs = get_documents_game_dirs(game)
    if dirs:
        return dirs[0]
    folder = GAME_DOC_FOLDERS.get(game.upper(), "Euro Truck Simulator 2")
    return (Path.home() / "Documents" / folder) if os.name == "nt" else (Path.home() / ".local" / "share" / folder)


def _find_steam_cloud_profile_dirs(game: str) -> list[Path]:
    """Locate Steam Cloud profile folders: <Steam>/userdata/<uid>/<appid>/remote/profiles."""
    app_id = STEAM_APP_IDS.get(game.upper(), "227300")
    out: list[Path] = []
    for lib in find_steam_libraries():
        userdata = lib / "userdata"
        if not userdata.exists():
            continue
        for uid_dir in userdata.iterdir():
            if not uid_dir.is_dir():
                continue
            prof_root = uid_dir / app_id / "remote" / "profiles"
            if prof_root.exists():
                out.append(prof_root)
    return out


def find_profile_config_files(game: str, custom_docs_dir: Path | None = None) -> list[Path]:
    """Find all config_local.cfg files across Documents/profiles, steam_profiles, and Steam userdata Cloud."""
    profile_roots: list[Path] = []

    if custom_docs_dir is not None:
        base = Path(custom_docs_dir)
        if base.exists():
            # Allow passing either game docs dir (containing profiles/) OR direct profiles/ dir
            if (base / "profiles").exists():
                profile_roots.append(base / "profiles")
            if (base / "steam_profiles").exists():
                profile_roots.append(base / "steam_profiles")
            if not profile_roots:
                profile_roots.append(base)
    else:
        for base in get_documents_game_dirs(game):
            for sub in ("profiles", "steam_profiles"):
                pdir = base / sub
                if pdir.exists():
                    profile_roots.append(pdir)
        profile_roots.extend(_find_steam_cloud_profile_dirs(game))

    found: list[Path] = []
    seen: set[str] = set()

    for pdir in profile_roots:
        if not pdir.exists():
            continue
        # Direct config_local.cfg if user pointed at a single profile folder
        direct_cfg = pdir / "config_local.cfg"
        if direct_cfg.exists():
            key = str(direct_cfg.resolve()).lower()
            if key not in seen:
                seen.add(key)
                found.append(direct_cfg)

        for entry in pdir.iterdir():
            if not entry.is_dir():
                continue
            cfg = entry / "config_local.cfg"
            if cfg.exists():
                key = str(cfg.resolve()).lower()
                if key not in seen:
                    seen.add(key)
                    found.append(cfg)

    return sorted(found)


def _set_cvar_in_text(text: str, cvar: str, value: str) -> str:
    pattern = re.compile(rf'^(uset\s+{re.escape(cvar)}\s+)"[^"]*"(.*)$', re.MULTILINE)
    if pattern.search(text):
        return pattern.sub(rf'\g<1>"{value}"\g<2>', text)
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
    """Safely mute selected stock game sound categories (both *_volume and *_mute) in config_local.cfg."""
    configs = find_profile_config_files(game, custom_docs_dir=custom_docs_dir)
    if not configs:
        return ReplaceResult(
            0,
            0,
            f"Профили {game} (config_local.cfg) не найдены — укажите папку профилей вручную (📁).",
        )

    running = detect_running_game()
    is_game_running = (running == game.upper()) and (custom_docs_dir is None)

    updated = 0
    for cfg in configs:
        backup = cfg.with_name(cfg.name + BACKUP_SUFFIX)
        try:
            if not backup.exists():
                shutil.copy2(cfg, backup)

            backup_cvars = _read_cvar_map(backup.read_text(encoding="utf-8", errors="ignore"))
            text = cfg.read_text(encoding="utf-8", errors="ignore")

            for cat_key, vol_cvars in CATEGORY_VOLUME_CVARS.items():
                should_mute = bool(category_flags.get(cat_key, False))
                mute_cvars = CATEGORY_MUTE_CVARS.get(cat_key, [])

                for cvar in vol_cvars:
                    if should_mute:
                        text = _set_cvar_in_text(text, cvar, "0")
                    elif cvar in backup_cvars:
                        text = _set_cvar_in_text(text, cvar, backup_cvars[cvar])

                for mcvar in mute_cvars:
                    if should_mute:
                        text = _set_cvar_in_text(text, mcvar, "1")
                    else:
                        text = _set_cvar_in_text(text, mcvar, backup_cvars.get(mcvar, "0"))

            cfg.write_text(text, encoding="utf-8")
            updated += 1
        except OSError as exc:
            logger.error("Failed updating %s: %s", cfg, exc)

    if is_game_running:
        msg = (
            f"⚠️ Обновлено профилей {game}: {updated}/{len(configs)}, НО игра запущена! "
            "Закройте игру и нажмите «Применить» ещё раз (иначе ETS2/ATS перезапишет config_local.cfg при выходе)."
        )
    else:
        msg = f"✓ Обновлено профилей {game}: {updated}/{len(configs)} (volume=0 + mute=1, бэкап сохранён)."

    return ReplaceResult(updated, len(configs), msg, game_running=is_game_running)


def restore_stock_sounds(game: str, custom_docs_dir: Path | None = None) -> ReplaceResult:
    """Restore original config_local.cfg values (both *_volume and *_mute) from backup."""
    configs = find_profile_config_files(game, custom_docs_dir=custom_docs_dir)
    if not configs:
        return ReplaceResult(0, 0, f"Профили {game} не найдены.")

    running = detect_running_game()
    is_game_running = (running == game.upper()) and (custom_docs_dir is None)

    restored = 0
    for cfg in configs:
        backup = cfg.with_name(cfg.name + BACKUP_SUFFIX)
        if not backup.exists():
            continue
        try:
            backup_cvars = _read_cvar_map(backup.read_text(encoding="utf-8", errors="ignore"))
            text = cfg.read_text(encoding="utf-8", errors="ignore")

            for vol_cvars in CATEGORY_VOLUME_CVARS.values():
                for cvar in vol_cvars:
                    text = _set_cvar_in_text(text, cvar, backup_cvars.get(cvar, "0.5"))

            for mute_cvars in CATEGORY_MUTE_CVARS.values():
                for mcvar in mute_cvars:
                    text = _set_cvar_in_text(text, mcvar, backup_cvars.get(mcvar, "0"))

            cfg.write_text(text, encoding="utf-8")
            backup.unlink(missing_ok=True)
            restored += 1
        except OSError as exc:
            logger.error("Failed restoring %s: %s", cfg, exc)

    if restored == 0:
        return ReplaceResult(0, len(configs), "Резервные копии не найдены — стандартные звуки уже активны.")

    if is_game_running:
        msg = f"⚠️ Восстановлено {restored} профил(ей), но игра запущена — закройте игру и нажмите снова."
    else:
        msg = f"✓ Восстановлены стандартные звуки для {restored} профил(ей)."

    return ReplaceResult(restored, len(configs), msg, game_running=is_game_running)


_SCS_KEY_TO_VK_NAME: dict[str, str] = {
    "lbracket": "[",
    "rbracket": "]",
    "semicolon": ";",
    "apostrophe": "'",
    "comma": ",",
    "period": ".",
    "slash": "/",
    "backslash": "\\",
    "minus": "-",
    "equal": "=",
    "grave": "`",
    "pgup": "PAGEUP",
    "pgdn": "PAGEDOWN",
    "home": "HOME",
    "end": "END",
    "ins": "INSERT",
    "del": "DELETE",
    "uarrow": "UP",
    "darrow": "DOWN",
    "larrow": "LEFT",
    "rarrow": "RIGHT",
    "num0": "NUMPAD0",
    "num1": "NUMPAD1",
    "num2": "NUMPAD2",
    "num3": "NUMPAD3",
    "num4": "NUMPAD4",
    "num5": "NUMPAD5",
    "num6": "NUMPAD6",
    "num7": "NUMPAD7",
    "num8": "NUMPAD8",
    "num9": "NUMPAD9",
    "numplus": "ADD",
    "numminus": "SUBTRACT",
    "nummultiply": "MULTIPLY",
    "numdivide": "DIVIDE",
    "numperiod": "DECIMAL",
}


def detect_window_keys_from_profiles(game: str, custom_docs_dir: Path | None = None) -> dict[str, str]:
    """Read-only scan of ETS2/ATS controls.sii files to extract the user's bound window open/close keys."""
    configs = find_profile_config_files(game, custom_docs_dir=custom_docs_dir)
    control_files: list[Path] = []
    for cfg in configs:
        ctrl = cfg.parent / "controls.sii"
        if ctrl.exists():
            control_files.append(ctrl)

    # Prefer the most recently modified profile
    control_files.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0.0, reverse=True)

    scs_mix_map = {
        "win_open_l": "window_left_open_key",
        "win_close_l": "window_left_close_key",
        "win_open_r": "window_right_open_key",
        "win_close_r": "window_right_close_key",
    }
    found: dict[str, str] = {}

    for ctrl in control_files:
        try:
            text = ctrl.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        for scs_mix, dst_key in scs_mix_map.items():
            if dst_key in found:
                continue
            m = re.search(rf"mix\s+{scs_mix}\s+`[^`]*keyboard\.([a-z0-9_]+)\?", text, re.IGNORECASE)
            if m:
                raw = m.group(1).lower()
                mapped = _SCS_KEY_TO_VK_NAME.get(raw, raw.upper())
                found[dst_key] = mapped

        if len(found) >= 2:
            break

    return found

