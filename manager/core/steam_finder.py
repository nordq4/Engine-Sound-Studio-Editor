"""Steam library detector (ETS2 + ATS) and Steam Workshop sound mod scanner."""

from __future__ import annotations

import logging
import os
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

STEAM_APP_IDS = {
    "ETS2": "227300",
    "ATS": "270880",
}

STEAM_GAME_FOLDERS = {
    "ETS2": "Euro Truck Simulator 2",
    "ATS": "American Truck Simulator",
}


@dataclass
class WorkshopMod:
    mod_id: str
    game: str
    display_name: str
    author: str
    version: str
    mod_dir: Path
    sound_sources: list[Path] = field(default_factory=list)  # .bank, .bank.guids, .scs, .zip
    bank_names: list[str] = field(default_factory=list)


def _get_steam_root_candidates() -> list[Path]:
    candidates: list[Path] = []
    if os.name == "nt":
        try:
            import winreg  # type: ignore

            for hive, subkey, val_name in [
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
            ]:
                try:
                    with winreg.OpenKey(hive, subkey) as key:
                        val, _ = winreg.QueryValueEx(key, val_name)
                        if val:
                            candidates.append(Path(val))
                except OSError:
                    continue
        except ImportError:
            pass

        for drive in ("C:", "D:", "E:", "F:", "G:"):
            candidates.append(Path(f"{drive}\\Program Files (x86)\\Steam"))
            candidates.append(Path(f"{drive}\\Program Files\\Steam"))
            candidates.append(Path(f"{drive}\\Steam"))
            candidates.append(Path(f"{drive}\\SteamLibrary"))
    else:
        candidates.extend([
            Path.home() / ".local" / "share" / "Steam",
            Path.home() / ".steam" / "steam",
        ])

    unique: list[Path] = []
    seen: set[str] = set()
    for p in candidates:
        key = str(p).lower()
        if key not in seen and p.exists():
            seen.add(key)
            unique.append(p)
    return unique


def find_steam_libraries() -> list[Path]:
    """Return all Steam library root folders by parsing libraryfolders.vdf."""
    libraries: list[Path] = []
    seen: set[str] = set()

    def _add(path: Path) -> None:
        key = str(path).lower()
        if key not in seen and path.exists():
            seen.add(key)
            libraries.append(path)

    for root in _get_steam_root_candidates():
        _add(root)
        vdf_path = root / "steamapps" / "libraryfolders.vdf"
        if not vdf_path.exists():
            continue
        try:
            text = vdf_path.read_text(encoding="utf-8", errors="ignore")
            for match in re.finditer(r'"path"\s+"([^"]+)"', text):
                raw_path = match.group(1).replace("\\\\", "\\")
                _add(Path(raw_path))
        except OSError as exc:
            logger.debug("Could not parse libraryfolders.vdf: %s", exc)

    return libraries


def detect_game_paths() -> dict[str, Path | None]:
    """Auto-detect Steam installation paths for ETS2 and ATS."""
    found: dict[str, Path | None] = {"ETS2": None, "ATS": None}
    for lib in find_steam_libraries():
        for game, folder in STEAM_GAME_FOLDERS.items():
            if found[game] is not None:
                continue
            candidate = lib / "steamapps" / "common" / folder
            if candidate.exists():
                found[game] = candidate
    return found


def parse_manifest_sii(manifest_path: Path) -> dict[str, str]:
    """Parse SCS manifest.sii to extract display_name, author, and package_version."""
    result = {"display_name": "", "author": "", "package_version": ""}
    if not manifest_path.exists():
        return result
    try:
        text = manifest_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return result

    for field_name in ("display_name", "author", "package_version"):
        m = re.search(rf'{field_name}\s*:\s*"([^"]*)"', text)
        if m:
            result[field_name] = m.group(1).strip()
    return result


def _parse_manifest_from_zip(zf: zipfile.ZipFile) -> dict[str, str]:
    result = {"display_name": "", "author": "", "package_version": ""}
    for name in zf.namelist():
        if name.lower().endswith("manifest.sii"):
            try:
                text = zf.read(name).decode("utf-8", errors="ignore")
                for field_name in ("display_name", "author", "package_version"):
                    m = re.search(rf'{field_name}\s*:\s*"([^"]*)"', text)
                    if m:
                        result[field_name] = m.group(1).strip()
                break
            except Exception:
                continue
    return result


def scan_steam_workshop(game: str, custom_steam_libs: list[Path] | None = None) -> list[WorkshopMod]:
    """Scan steamapps/workshop/content/<appid> for ETS2 (227300) or ATS (270880) sound mods."""
    game_key = "ATS" if game.upper() == "ATS" else "ETS2"
    app_id = STEAM_APP_IDS[game_key]
    libs = custom_steam_libs if custom_steam_libs is not None else find_steam_libraries()

    mods: list[WorkshopMod] = []
    seen_ids: set[str] = set()

    for lib in libs:
        ws_dir = lib / "steamapps" / "workshop" / "content" / app_id
        if not ws_dir.exists():
            continue

        for mod_dir in sorted(ws_dir.iterdir()):
            if not mod_dir.is_dir() or mod_dir.name in seen_ids:
                continue

            meta = parse_manifest_sii(mod_dir / "manifest.sii")
            sources: list[Path] = []
            bank_names: set[str] = set()

            # Scan loose .bank / .bank.guids files and .scs / .zip archives
            for f in mod_dir.rglob("*"):
                if not f.is_file():
                    continue
                low = f.name.lower()
                if low.endswith(".bank") and low != "master.bank":
                    sources.append(f)
                    bank_names.add(f.stem)
                elif low.endswith(".bank.guids"):
                    sources.append(f)
                elif low.endswith((".scs", ".zip")):
                    try:
                        with zipfile.ZipFile(f, "r") as zf:
                            if not meta["display_name"]:
                                zmeta = _parse_manifest_from_zip(zf)
                                for k, v in zmeta.items():
                                    if v and not meta[k]:
                                        meta[k] = v
                            archive_banks = [
                                Path(n).stem
                                for n in zf.namelist()
                                if n.lower().endswith(".bank") and Path(n).name.lower() != "master.bank"
                            ]
                            if archive_banks:
                                sources.append(f)
                                bank_names.update(archive_banks)
                    except (zipfile.BadZipFile, RuntimeError, OSError):
                        continue

            if bank_names:
                seen_ids.add(mod_dir.name)
                mods.append(
                    WorkshopMod(
                        mod_id=mod_dir.name,
                        game=game_key,
                        display_name=meta["display_name"] or f"Workshop Mod #{mod_dir.name}",
                        author=meta["author"] or "Unknown",
                        version=meta["package_version"] or "",
                        mod_dir=mod_dir,
                        sound_sources=sources,
                        bank_names=sorted(bank_names),
                    )
                )

    return mods
