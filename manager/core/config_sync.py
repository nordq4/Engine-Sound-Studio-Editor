"""Plugin config.json, selected.bank.txt, DLL installation/verification, and app settings manager."""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import shutil
import time
from pathlib import Path
from typing import Any

from manager.core.paths import (
    get_app_settings_file,
    get_bundled_dll_path,
    get_bundled_master_bank,
    get_presets_file,
)
from manager.core.steam_finder import detect_game_paths
from manager.version import PLUGIN_VERSION

logger = logging.getLogger(__name__)

DEFAULT_PLUGIN_CONFIG: dict[str, Any] = {
    "config_version": 3,
    "plugin_muted": False,
    "plugin_dimmed": False,
    "dim_percent": 60.0,
    "mute_hotkey": "F8",
    "dim_hotkey": "F9",
    "auto_mute_pause_alttab": True,
    "audio_device": {
        "index": -1,
        "name": "",
    },
    "volumes": {
        "master": 0.75,
        "engine": 0.65,
        "exhaust": 0.65,
        "turbo": 0.55,
        "brakes": 0.75,
        "interior": 0.80,
        "warnings": 0.80,
        "navigation": 0.80,
        "environment": 0.60,
    },
    "dsp": {
        "enabled": False,
        "camera_tracking": False,
        "cabin_muffle_hz": 2000.0,
        "open_window_hz": 22000.0,
        "muffle_strength": 1.00,
        "bass_gain_db": 0.0,
        "low_crossover_hz": 180.0,
    },
    "stock_replace": {
        "engine_group": True,
        "interior": False,
        "environment": False,
        "navigation": False,
    },
    "default_banks": [],
    "truck_profiles": {},
    "event_mapping": {},
}

DEFAULT_APP_SETTINGS: dict[str, Any] = {
    "language": "ru",
    "active_game": "ETS2",
    "pro_mode": False,
    "applied_default_tuning_rev": 0,
    "user_customized_tuning": False,
    "game_paths": {
        "ETS2": "",
        "ATS": "",
    },
    "autostart": False,
    "minimize_to_tray": True,
    "auto_check_updates": True,
    "auto_mute_pause_alttab": True,
    "notifications_enabled": True,
    "stock_replace_flags": {
        "engine_group": False,
        "interior": False,
        "environment": False,
        "navigation": False,
    },
}


def _deep_merge(defaults: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(defaults)
    for k, v in incoming.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def get_effective_default_tuning(remote_data: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return effective default sound tuning (volumes, dsp, dim_percent, revision), overridden by remote_data.json."""
    base = {
        "revision": 1,
        "dim_percent": copy.deepcopy(DEFAULT_PLUGIN_CONFIG["dim_percent"]),
        "volumes": copy.deepcopy(DEFAULT_PLUGIN_CONFIG["volumes"]),
        "dsp": copy.deepcopy(DEFAULT_PLUGIN_CONFIG["dsp"]),
    }
    if isinstance(remote_data, dict):
        rt_tuning = remote_data.get("default_tuning")
        if isinstance(rt_tuning, dict):
            base = _deep_merge(base, rt_tuning)
    return base


def extract_tuning_snapshot(plugin_config: dict[str, Any], revision: int = 1) -> dict[str, Any]:
    """Extract a clean remote_data.json default_tuning payload from the current plugin_config."""
    vols = plugin_config.get("volumes", {})
    dsp = plugin_config.get("dsp", {})
    return {
        "revision": int(revision),
        "dim_percent": float(plugin_config.get("dim_percent", 60.0)),
        "volumes": {
            k: round(float(vols.get(k, DEFAULT_PLUGIN_CONFIG["volumes"][k])), 2)
            for k in DEFAULT_PLUGIN_CONFIG["volumes"]
        },
        "dsp": {
            "enabled": bool(dsp.get("enabled", False)),
            "camera_tracking": bool(dsp.get("camera_tracking", False)),
            "cabin_muffle_hz": round(float(dsp.get("cabin_muffle_hz", 2000.0)), 0),
            "open_window_hz": round(float(dsp.get("open_window_hz", 22000.0)), 0),
            "muffle_strength": round(float(dsp.get("muffle_strength", 1.00)), 2),
            "bass_gain_db": round(float(dsp.get("bass_gain_db", 0.0)) * 2.0) / 2.0,
            "low_crossover_hz": round(float(dsp.get("low_crossover_hz", 180.0)), 0),
        },
    }


def apply_remote_default_tuning_if_needed(
    plugin_config: dict[str, Any],
    settings_data: dict[str, Any],
    remote_data: dict[str, Any] | None,
    force: bool = False,
) -> bool:
    """Apply author-published default_tuning from remote_data.json for new/non-customized users (or on Reset)."""
    eff = get_effective_default_tuning(remote_data)
    remote_rev = int(eff.get("revision", 1) or 1)
    applied_rev = int(settings_data.get("applied_default_tuning_rev", 0) or 0)
    customized = bool(settings_data.get("user_customized_tuning", False))

    if not force and (customized or remote_rev <= applied_rev):
        return False

    plugin_config["volumes"] = _deep_merge(DEFAULT_PLUGIN_CONFIG["volumes"], eff.get("volumes", {}))
    plugin_config["dsp"] = _deep_merge(DEFAULT_PLUGIN_CONFIG["dsp"], eff.get("dsp", {}))
    plugin_config["dim_percent"] = float(eff.get("dim_percent", DEFAULT_PLUGIN_CONFIG["dim_percent"]))
    settings_data["applied_default_tuning_rev"] = remote_rev
    if force:
        settings_data["user_customized_tuning"] = False
    return True


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def get_plugins_root(game_dir: Path) -> Path:
    return game_dir / "bin" / "win_x64" / "plugins"


def get_plugin_data_dir(game_dir: Path) -> Path:
    return get_plugins_root(game_dir) / "ts-fmod-plugin"


CONFLICTING_DLL_NAMES = {
    "ts-fmod.dll",
    "ts_fmod.dll",
    "tsfmod.dll",
    "ts-fmod-v2.dll",
    "ts-fmod-plugin-v2.dll",
    "ts-fmod-manager.dll",
    "ts_fmod_plugin.dll",
}

_CONFLICT_TEXT_MARKERS = (
    "Open TS-FMOD Manager",
    "doesn't support Euro Truck Simulator 2",
    "doesn't support American Truck Simulator",
    "TS-FMOD 2.",
    "Sound Plugin for ATS/ETS2",
)


def _is_conflicting_fmod_dll(dll_path: Path) -> bool:
    """Return True if dll_path is another TS-FMOD plugin (e.g. TS-FMOD 2.0.6 / TS-FMOD Manager), never our own or unrelated plugins."""
    name_low = dll_path.name.lower()
    if name_low == "ts-fmod-plugin.dll":
        return False

    try:
        data = dll_path.read_bytes()[:4 * 1024 * 1024]
    except OSError:
        return name_low in CONFLICTING_DLL_NAMES

    # Never touch our own plugin binary even if renamed
    if b"TS-Sound-Studio" in data or "TS-Sound-Studio".encode("utf-16le") in data:
        return False

    if name_low in CONFLICTING_DLL_NAMES:
        return True

    for marker in _CONFLICT_TEXT_MARKERS:
        if marker.encode("ascii") in data or marker.encode("utf-16le") in data:
            return True

    # Also detect renamed forks of dariowouters/Baldy09 ts-fmod-plugin that link fmodstudio.dll
    has_fmod = (b"fmodstudio.dll" in data.lower()) if len(data) <= 4 * 1024 * 1024 else False
    if has_fmod and (b"ts-fmod" in data.lower() or b"ts_fmod" in data.lower()):
        return True

    return False


def find_conflicting_fmod_dlls(game_dir: Path | None) -> list[Path]:
    """Find conflicting third-party TS-FMOD DLLs in bin/win_x64/plugins (never touches unrelated telemetry plugins)."""
    if not game_dir or not game_dir.exists():
        return []
    plugins_root = get_plugins_root(game_dir)
    if not plugins_root.exists():
        return []

    conflicts: list[Path] = []
    try:
        for entry in sorted(plugins_root.iterdir()):
            if entry.is_file() and entry.suffix.lower() == ".dll" and _is_conflicting_fmod_dll(entry):
                conflicts.append(entry)
    except OSError:
        pass
    return conflicts


def cleanup_conflicting_fmod_dlls(game_dir: Path | None) -> tuple[list[str], list[str]]:
    """Quarantine conflicting third-party TS-FMOD DLLs out of plugins/ so ETS2/ATS never loads them.

    Returns (removed_names, locked_names).
    """
    conflicts = find_conflicting_fmod_dlls(game_dir)
    if not conflicts or not game_dir:
        return ([], [])

    quarantine_dir = get_plugin_data_dir(game_dir) / "disabled_conflicts"
    removed: list[str] = []
    locked: list[str] = []

    for dll in conflicts:
        try:
            quarantine_dir.mkdir(parents=True, exist_ok=True)
            dest = quarantine_dir / f"{dll.name}.disabled"
            if dest.exists():
                dest.unlink()
            shutil.move(str(dll), str(dest))
            removed.append(dll.name)
            logger.info("Quarantined conflicting FMOD plugin %s -> %s", dll, dest)
        except OSError as exc:
            logger.warning("Could not remove conflicting DLL %s (game running?): %s", dll, exc)
            locked.append(dll.name)

    return (removed, locked)


def check_dll_status(game_dir: Path | None, game: str) -> tuple[str, str]:
    """Return (status_code, detail).

    status_code: 'ok', 'missing_game', 'missing_dll', 'outdated_dll', 'missing_master', 'conflict_dll'
    """
    if not game_dir or not game_dir.exists():
        return ("missing_game", f"Папка {game} не указана")

    plugins_root = get_plugins_root(game_dir)
    installed_dll = plugins_root / "ts-fmod-plugin.dll"
    data_dir = get_plugin_data_dir(game_dir)
    master_bank = data_dir / "master.bank"

    if not installed_dll.exists():
        return ("missing_dll", "ts-fmod-plugin.dll не установлен")

    bundled_dll = get_bundled_dll_path()
    if bundled_dll.exists():
        try:
            if _file_sha256(installed_dll) != _file_sha256(bundled_dll):
                return ("outdated_dll", f"Доступна новая DLL v{PLUGIN_VERSION}")
        except OSError:
            pass

    conflicts = find_conflicting_fmod_dlls(game_dir)
    if conflicts:
        names = ", ".join(p.name for p in conflicts[:2])
        return ("conflict_dll", f"Конфликтный плагин: {names}")

    if not master_bank.exists():
        return ("missing_master", "Отсутствует master.bank")

    return ("ok", "DLL актуальна")


def install_or_update_plugin(game_dir: Path, game: str) -> tuple[bool, str]:
    """Install/update ts-fmod-plugin.dll, master.bank, default config.json, and remove conflicting TS-FMOD DLLs."""
    if not game_dir or not game_dir.exists():
        return (False, f"Папка игры {game} не найдена.")

    plugins_root = get_plugins_root(game_dir)
    data_dir = get_plugin_data_dir(game_dir)
    plugins_root.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    messages: list[str] = []

    removed_conflicts, locked_conflicts = cleanup_conflicting_fmod_dlls(game_dir)
    if removed_conflicts:
        messages.append(f"убран конфликтный плагин ({', '.join(removed_conflicts)})")
    if locked_conflicts:
        return (
            False,
            f"Закройте игру и повторите — не удалось убрать конфликтный плагин: {', '.join(locked_conflicts)}",
        )

    bundled_dll = get_bundled_dll_path()
    if bundled_dll.exists():
        try:
            shutil.copy2(bundled_dll, plugins_root / "ts-fmod-plugin.dll")
            messages.append("DLL установлена")
        except PermissionError:
            return (False, "Не удалось перезаписать ts-fmod-plugin.dll — закройте игру и повторите.")
        except OSError as exc:
            return (False, f"Ошибка копирования DLL: {exc}")
    else:
        messages.append("Скомпилируйте ts-fmod-plugin.dll через build.bat")

    bundled_master = get_bundled_master_bank(game)
    if bundled_master.exists():
        try:
            shutil.copy2(bundled_master, data_dir / "master.bank")
            messages.append(f"master.bank ({game}) обновлён")
        except OSError as exc:
            messages.append(f"Ошибка master.bank: {exc}")

    cfg_path = data_dir / "config.json"
    if not cfg_path.exists():
        save_plugin_config(data_dir, copy.deepcopy(DEFAULT_PLUGIN_CONFIG))
        messages.append("config.json создан")

    return (True, "; ".join(messages))


def load_plugin_config(plugin_data_dir: Path | None) -> dict[str, Any]:
    if not plugin_data_dir:
        return copy.deepcopy(DEFAULT_PLUGIN_CONFIG)
    cfg_path = plugin_data_dir / "config.json"
    if not cfg_path.exists():
        return copy.deepcopy(DEFAULT_PLUGIN_CONFIG)
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            merged = _deep_merge(DEFAULT_PLUGIN_CONFIG, raw)
            dsp = merged.setdefault("dsp", {})
            # Strip legacy window/camera keybind fields from older configs
            for legacy_k in (
                "window_toggle_key",
                "window_left_open_key",
                "window_left_close_key",
                "window_right_open_key",
                "window_right_close_key",
                "camera_keys",
                "window_open_override",
                "window_bass_comp_db",
                "tin_can_cut_db",
            ):
                dsp.pop(legacy_k, None)
            return merged
    except Exception as exc:
        logger.warning("Failed reading config.json: %s", exc)
    return copy.deepcopy(DEFAULT_PLUGIN_CONFIG)


def save_plugin_config(plugin_data_dir: Path | None, config_data: dict[str, Any]) -> bool:
    # Always push live DSP & volume sliders to C++ immediately via Shared Memory (0 ms latency!)
    try:
        from manager.core.shared_acoustics import push_live_control

        push_live_control(config_data)
    except Exception:
        pass

    if not plugin_data_dir:
        return False
    try:
        plugin_data_dir.mkdir(parents=True, exist_ok=True)
        cfg_path = plugin_data_dir / "config.json"
        payload = json.dumps(config_data, indent=4, ensure_ascii=False)
        tmp = cfg_path.with_suffix(".json.tmp")
        tmp.write_text(payload, encoding="utf-8")

        # Windows-safe atomic replace with brief retry in case ETS2 DLL holds config.json open for a millisecond
        replaced = False
        for attempt in range(5):
            try:
                tmp.replace(cfg_path)
                replaced = True
                break
            except PermissionError:
                time.sleep(0.015 * (attempt + 1))
        if not replaced:
            cfg_path.write_text(payload, encoding="utf-8")
            tmp.unlink(missing_ok=True)

        # Also maintain selected.bank.txt for backward compatibility & hot-reload trigger
        selected_path = plugin_data_dir / "selected.bank.txt"
        default_banks = config_data.get("default_banks", [])
        selected_path.write_text("\n".join(default_banks) + ("\n" if default_banks else ""), encoding="utf-8")
        return True
    except OSError as exc:
        logger.error("Failed saving plugin config.json: %s", exc)
        return False


def trigger_bank_reload(plugin_data_dir: Path | None) -> None:
    """Touch reload.trigger so the C++ DLL hot-reloads banks within 1 second."""
    if not plugin_data_dir or not plugin_data_dir.exists():
        return
    try:
        (plugin_data_dir / "reload.trigger").write_text(str(time.time()), encoding="utf-8")
    except OSError as exc:
        logger.warning("Failed writing reload.trigger: %s", exc)


def read_runtime_status(plugin_data_dir: Path | None) -> dict[str, Any]:
    """Read live runtime_status.json written by the C++ DLL."""
    if not plugin_data_dir:
        return {}
    status_path = plugin_data_dir / "runtime_status.json"
    if not status_path.exists():
        return {}
    try:
        data = json.loads(status_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


class AppSettingsStore:
    """Persistent GUI application settings & custom sound presets."""

    def __init__(self, path: Path | None = None, presets_path: Path | None = None) -> None:
        self._path = path or get_app_settings_file()
        self._presets_path = presets_path or get_presets_file()
        self.data: dict[str, Any] = copy.deepcopy(DEFAULT_APP_SETTINGS)
        self.presets: dict[str, dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        if self._path.exists():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self.data = _deep_merge(DEFAULT_APP_SETTINGS, raw)
            except Exception as exc:
                logger.warning("Failed loading app_settings.json: %s", exc)

        # Auto-detect ETS2 / ATS if paths not configured yet
        detected = detect_game_paths()
        for game in ("ETS2", "ATS"):
            if not self.data["game_paths"].get(game) and detected.get(game):
                self.data["game_paths"][game] = str(detected[game])

        if self._presets_path.exists():
            try:
                raw_p = json.loads(self._presets_path.read_text(encoding="utf-8"))
                if isinstance(raw_p, dict):
                    self.presets = raw_p
            except Exception as exc:
                logger.warning("Failed loading presets.json: %s", exc)

    def save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            logger.error("Failed saving app_settings.json: %s", exc)

    def save_presets(self) -> None:
        try:
            self._presets_path.parent.mkdir(parents=True, exist_ok=True)
            self._presets_path.write_text(json.dumps(self.presets, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            logger.error("Failed saving presets.json: %s", exc)

    def get_game_path(self, game: str) -> Path | None:
        raw = self.data.get("game_paths", {}).get(game.upper(), "")
        return Path(raw) if raw else None

    def set_game_path(self, game: str, path_str: str) -> None:
        self.data.setdefault("game_paths", {})[game.upper()] = path_str
        self.save()
