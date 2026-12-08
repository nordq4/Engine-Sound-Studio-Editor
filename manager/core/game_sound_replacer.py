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
        Path.home() / "Документы",
        Path.home() / "OneDrive" / "Documents",
        Path.home() / "OneDrive" / "Документы",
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


def _remove_cvar_from_text(text: str, cvar: str) -> str:
    pattern = re.compile(rf'^uset\s+{re.escape(cvar)}\s+"[^"]*"[^\n]*\n?', re.MULTILINE)
    return pattern.sub("", text)


def _read_cvar_map(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in re.finditer(r'^uset\s+([a-zA-Z0-9_]+)\s+"([^"]*)"', text, re.MULTILINE):
        out[m.group(1)] = m.group(2)
    return out


JSON_BACKUP_SUFFIX = ".ts_sound_studio.json"


def _load_surgical_backup(cfg: Path) -> dict[str, dict[str, object]]:
    """Load exact saved original cvar records from JSON sidecar (or migrate legacy .bak)."""
    import json

    jpath = cfg.with_name(cfg.name + JSON_BACKUP_SUFFIX)
    if jpath.exists():
        try:
            raw = json.loads(jpath.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("cvars"), dict):
                return raw["cvars"]
        except Exception as exc:
            logger.warning("Failed reading %s: %s", jpath, exc)

    # Migrate legacy full-file .ts_sound_studio.bak if present
    legacy = cfg.with_name(cfg.name + BACKUP_SUFFIX)
    if legacy.exists():
        try:
            lmap = _read_cvar_map(legacy.read_text(encoding="utf-8", errors="ignore"))
            migrated: dict[str, dict[str, object]] = {}
            for cat_key in CATEGORY_VOLUME_CVARS:
                for cvar in CATEGORY_VOLUME_CVARS[cat_key] + CATEGORY_MUTE_CVARS.get(cat_key, []):
                    if cvar in lmap:
                        migrated[cvar] = {"existed": True, "value": lmap[cvar]}
            return migrated
        except OSError:
            pass
    return {}


def _save_surgical_backup(cfg: Path, saved_cvars: dict[str, dict[str, object]]) -> None:
    import json

    jpath = cfg.with_name(cfg.name + JSON_BACKUP_SUFFIX)
    if saved_cvars:
        jpath.write_text(json.dumps({"cvars": saved_cvars}, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        jpath.unlink(missing_ok=True)
        cfg.with_name(cfg.name + BACKUP_SUFFIX).unlink(missing_ok=True)


def _restore_single_cvar(text: str, cvar: str, record: dict[str, object], is_mute: bool) -> str:
    existed = bool(record.get("existed", True))
    val = str(record.get("value", "0" if is_mute else "0.5"))
    if not existed:
        return _remove_cvar_from_text(text, cvar)
    # Guard against corrupt backup that saved an already-muted zero state
    if is_mute and val == "1":
        val = "0"
    elif (not is_mute) and val in ("0", "0.0", "0.00"):
        val = "0.5"
    return _set_cvar_in_text(text, cvar, val)


def apply_stock_sound_replacement(
    game: str,
    category_flags: dict[str, bool],
    custom_docs_dir: Path | None = None,
) -> ReplaceResult:
    """Surgically mute ONLY selected stock sound categories (default: engine/exhaust/turbo only).

    Unselected categories are NEVER modified (and if previously muted by TS-Sound-Studio, are cleanly restored
    to their exact original values). When all flags are False, delegates directly to restore_stock_sounds().
    """
    if not any(bool(category_flags.get(k, False)) for k in CATEGORY_VOLUME_CVARS):
        return restore_stock_sounds(game, custom_docs_dir=custom_docs_dir)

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
        try:
            saved_cvars = _load_surgical_backup(cfg)
            text = cfg.read_text(encoding="utf-8", errors="ignore")
            cur_cvars = _read_cvar_map(text)

            for cat_key, vol_cvars in CATEGORY_VOLUME_CVARS.items():
                should_mute = bool(category_flags.get(cat_key, False))
                mute_cvars = CATEGORY_MUTE_CVARS.get(cat_key, [])

                if should_mute:
                    for cvar in vol_cvars:
                        if cvar not in saved_cvars:
                            existed = cvar in cur_cvars
                            orig_val = cur_cvars.get(cvar, "0.5")
                            if existed and orig_val in ("0", "0.0", "0.00"):
                                orig_val = "0.5"
                            saved_cvars[cvar] = {"existed": existed, "value": orig_val}
                        text = _set_cvar_in_text(text, cvar, "0")

                    for mcvar in mute_cvars:
                        if mcvar not in saved_cvars:
                            existed = mcvar in cur_cvars
                            orig_val = cur_cvars.get(mcvar, "0")
                            if existed and orig_val == "1":
                                orig_val = "0"
                            saved_cvars[mcvar] = {"existed": existed, "value": orig_val}
                        text = _set_cvar_in_text(text, mcvar, "1")
                else:
                    # NEVER touch unselected categories unless WE previously muted them — if so, restore cleanly!
                    for cvar in vol_cvars:
                        if cvar in saved_cvars:
                            text = _restore_single_cvar(text, cvar, saved_cvars.pop(cvar), is_mute=False)
                    for mcvar in mute_cvars:
                        if mcvar in saved_cvars:
                            text = _restore_single_cvar(text, mcvar, saved_cvars.pop(mcvar), is_mute=True)

            cfg.write_text(text, encoding="utf-8")
            _save_surgical_backup(cfg, saved_cvars)
            # Clean up legacy .bak after migrating to surgical JSON backup
            cfg.with_name(cfg.name + BACKUP_SUFFIX).unlink(missing_ok=True)
            updated += 1
        except OSError as exc:
            logger.error("Failed updating %s: %s", cfg, exc)

    if is_game_running:
        msg = (
            f"⚠️ Обновлено профилей {game}: {updated}/{len(configs)}, НО игра запущена! "
            "Закройте игру и нажмите «Применить» ещё раз (иначе ETS2/ATS перезапишет config_local.cfg при выходе)."
        )
    else:
        msg = f"✓ Замена применена ({updated}/{len(configs)}): глушатся только выбранные каналы, остальные звуки не тронуты."

    return ReplaceResult(updated, len(configs), msg, game_running=is_game_running)


def restore_stock_sounds(game: str, custom_docs_dir: Path | None = None) -> ReplaceResult:
    """Transparently restore original config_local.cfg values (exact values & remove any lines we added)."""
    configs = find_profile_config_files(game, custom_docs_dir=custom_docs_dir)
    if not configs:
        return ReplaceResult(0, 0, f"Профили {game} не найдены.")

    running = detect_running_game()
    is_game_running = (running == game.upper()) and (custom_docs_dir is None)

    restored = 0
    for cfg in configs:
        jpath = cfg.with_name(cfg.name + JSON_BACKUP_SUFFIX)
        legacy = cfg.with_name(cfg.name + BACKUP_SUFFIX)
        try:
            saved_cvars = _load_surgical_backup(cfg)
            text = cfg.read_text(encoding="utf-8", errors="ignore")
            cur_cvars = _read_cvar_map(text)
            changed = False

            if saved_cvars:
                all_mute_cvars = {m for lst in CATEGORY_MUTE_CVARS.values() for m in lst}
                for cvar, rec in saved_cvars.items():
                    text = _restore_single_cvar(text, cvar, rec, is_mute=(cvar in all_mute_cvars))
                changed = True
            else:
                # Self-heal: if engine/exhaust/turbo (or legacy interior) were left muted at 0 + mute=1 without backup
                for cat_key in ("engine_group", "interior"):
                    v_list = CATEGORY_VOLUME_CVARS[cat_key]
                    m_list = CATEGORY_MUTE_CVARS[cat_key]
                    for v_cvar, m_cvar in zip(v_list, m_list):
                        if cur_cvars.get(m_cvar) == "1" and cur_cvars.get(v_cvar) in ("0", "0.0", "0.00"):
                            text = _set_cvar_in_text(text, v_cvar, "0.5")
                            text = _set_cvar_in_text(text, m_cvar, "0")
                            changed = True

            if changed:
                cfg.write_text(text, encoding="utf-8")
                restored += 1
            jpath.unlink(missing_ok=True)
            legacy.unlink(missing_ok=True)
        except OSError as exc:
            logger.error("Failed restoring %s: %s", cfg, exc)

    if restored == 0:
        return ReplaceResult(0, len(configs), "Оригинальные звуки игры уже активны (ничего не заблокировано).")

    if is_game_running:
        msg = f"⚠️ Восстановлено {restored} профил(ей), но игра запущена — закройте игру и повторите."
    else:
        msg = f"✓ Оригинальные звуки полностью возвращены на место ({restored} профил.)."

    return ReplaceResult(restored, len(configs), msg, game_running=is_game_running)




