"""Sound bank management: 4-way import (.bank/.guids/.scs/.zip), clipboard CF_HDROP, conflict detection."""

from __future__ import annotations

import ctypes
import logging
import os
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from manager.core.guid_parser import BankGuidInfo, parse_guids_file

logger = logging.getLogger(__name__)


@dataclass
class ImportResult:
    imported_banks: list[str] = field(default_factory=list)
    imported_files: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    wizard_banks: list[BankGuidInfo] = field(default_factory=list)


@dataclass
class BankEntry:
    name: str
    bank_path: Path
    guids_path: Path | None
    guid_info: BankGuidInfo
    enabled: bool = False
    priority_index: int = -1
    conflicts: list[str] = field(default_factory=list)


def read_clipboard_file_paths() -> list[Path]:
    """Read copied file paths (CF_HDROP) from Windows Explorer clipboard."""
    if os.name != "nt":
        return []

    # Try pywin32 first
    try:
        import win32clipboard  # type: ignore
        import win32con  # type: ignore

        paths: list[Path] = []
        win32clipboard.OpenClipboard()
        try:
            if win32clipboard.IsClipboardFormatAvailable(win32con.CF_HDROP):
                data = win32clipboard.GetClipboardData(win32con.CF_HDROP)
                if data:
                    paths = [Path(p) for p in data]
        finally:
            win32clipboard.CloseClipboard()
        return paths
    except Exception:
        pass

    # Pure ctypes Win32 fallback (no pywin32 needed)
    try:
        CF_HDROP = 15
        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32

        if not user32.OpenClipboard(0):
            return []
        try:
            handle = user32.GetClipboardData(CF_HDROP)
            if not handle:
                return []
            count = shell32.DragQueryFileW(handle, 0xFFFFFFFF, None, 0)
            result: list[Path] = []
            for idx in range(count):
                length = shell32.DragQueryFileW(handle, idx, None, 0)
                buf = ctypes.create_unicode_buffer(length + 1)
                shell32.DragQueryFileW(handle, idx, buf, length + 1)
                if buf.value:
                    result.append(Path(buf.value))
            return result
        finally:
            user32.CloseClipboard()
    except Exception as exc:
        logger.debug("Clipboard CF_HDROP read failed: %s", exc)
        return []


def _is_scs_hashfs(path: Path) -> bool:
    """Detect SCS proprietary HashFS / encrypted .scs archives (magic header 'SCS#')."""
    try:
        with path.open("rb") as f:
            magic = f.read(4)
        return magic == b"SCS#"
    except OSError:
        return False


def import_sound_files(source_paths: list[Path], plugin_dir: Path) -> ImportResult:
    """Import .bank, .bank.guids, .scs, or .zip files into plugin_dir."""
    plugin_dir.mkdir(parents=True, exist_ok=True)
    res = ImportResult()
    touched_banks: set[str] = set()

    for raw_path in source_paths:
        src = Path(raw_path)
        if not src.exists():
            res.errors.append(f"Файл не найден: {src.name}")
            continue

        if src.is_dir():
            sub_files = [
                p for p in src.rglob("*")
                if p.is_file() and p.name.lower().endswith((".bank", ".bank.guids", ".scs", ".zip"))
            ]
            sub_res = import_sound_files(sub_files, plugin_dir)
            res.imported_banks.extend(sub_res.imported_banks)
            res.imported_files.extend(sub_res.imported_files)
            res.warnings.extend(sub_res.warnings)
            res.errors.extend(sub_res.errors)
            res.wizard_banks.extend(sub_res.wizard_banks)
            continue

        low = src.name.lower()

        if low.endswith(".bank.guids"):
            dst = plugin_dir / src.name
            shutil.copy2(src, dst)
            res.imported_files.append(dst)
            bank_name = src.name[:-len(".bank.guids")]
            touched_banks.add(bank_name)
        elif low.endswith(".bank"):
            if low == "master.bank":
                res.warnings.append("Файл master.bank пропущен (используется системный master.bank плагина).")
                continue
            dst = plugin_dir / src.name
            shutil.copy2(src, dst)
            res.imported_files.append(dst)
            touched_banks.add(src.stem)
            # Also auto-copy sibling .bank.guids if present right next to the .bank file
            sibling_guids = src.with_name(src.name + ".guids")
            if sibling_guids.exists() and sibling_guids not in source_paths:
                dst_g = plugin_dir / sibling_guids.name
                shutil.copy2(sibling_guids, dst_g)
                res.imported_files.append(dst_g)
        elif low.endswith((".scs", ".zip")):
            if _is_scs_hashfs(src):
                res.errors.append(
                    f"Архив '{src.name}' зашифрован/упакован в формате SCS HashFS (защищен автором). "
                    "Распакуйте .bank и .bank.guids вручную или используйте открытый .zip/.scs."
                )
                continue
            try:
                with zipfile.ZipFile(src, "r") as zf:
                    extracted_any = False
                    for info in zf.infolist():
                        if info.is_dir():
                            continue
                        fname = Path(info.filename).name
                        flow = fname.lower()
                        if not (flow.endswith(".bank") or flow.endswith(".bank.guids")):
                            continue
                        if flow == "master.bank":
                            continue
                        if info.flag_bits & 0x1:
                            res.errors.append(
                                f"Архив '{src.name}' защищён паролем/шифрованием и не может быть распакован автоматически."
                            )
                            extracted_any = True
                            break
                        try:
                            data = zf.read(info.filename)
                        except RuntimeError:
                            res.errors.append(
                                f"Архив '{src.name}' защищён паролем или использует неподдерживаемое шифрование."
                            )
                            extracted_any = True
                            break
                        dst = plugin_dir / fname
                        dst.write_bytes(data)
                        res.imported_files.append(dst)
                        extracted_any = True
                        if flow.endswith(".bank.guids"):
                            touched_banks.add(fname[:-len(".bank.guids")])
                        elif flow.endswith(".bank"):
                            touched_banks.add(Path(fname).stem)
                    if not extracted_any:
                        res.warnings.append(f"В архиве '{src.name}' не найдено файлов .bank или .bank.guids.")
            except zipfile.BadZipFile:
                res.errors.append(
                    f"Архив '{src.name}' повреждён или защищён нестандартным форматом (не ZIP)."
                )
            except OSError as exc:
                res.errors.append(f"Ошибка чтения '{src.name}': {exc}")
        else:
            res.warnings.append(f"Неподдерживаемый формат файла: {src.name}")

    for bname in sorted(touched_banks):
        if bname not in res.imported_banks:
            res.imported_banks.append(bname)
        gpath = plugin_dir / f"{bname}.bank.guids"
        if gpath.exists():
            ginfo = parse_guids_file(bname, gpath)
            if ginfo.needs_guid_wizard:
                res.wizard_banks.append(ginfo)

    return res


def detect_bank_conflicts(enabled_entries: list[BankEntry]) -> dict[str, list[str]]:
    """Detect real category conflicts among enabled banks in priority order.

    Smart Layering Rule:
    - Pairing an Engine+Effects bank (e.g. scania_2016) with a dedicated Effects-only bank
      (e.g. scania_ng_effects or 6series_effects) is INTENTIONAL layering (Engine from bank 1,
      Effects from bank 2), NOT an error conflict!
    - Real conflicts are flagged when:
      * 2+ enabled banks provide 'engine' (all except the last engine bank conflict on 'engine')
      * 2+ enabled non-engine banks provide the same effect/interior/horn/navigation category
      * 2+ enabled engine banks share secondary categories without an effects-only override
    """
    active = [e for e in enabled_entries if e.enabled]
    conflicts_by_bank: dict[str, list[str]] = {}

    # 1. Engine banks competing with each other
    engine_banks = [e for e in active if e.guid_info.is_engine_bank]
    if len(engine_banks) > 1:
        for shadowed in engine_banks[:-1]:
            conflicts_by_bank.setdefault(shadowed.name, []).append("engine")

    # 2. Dedicated non-engine banks (effects/interior/horn/nav) competing with EACH OTHER
    non_engine_banks = [e for e in active if not e.guid_info.is_engine_bank]
    cat_holders_non_eng: dict[str, list[str]] = {}
    for entry in non_engine_banks:
        for cat in entry.guid_info.categories:
            cat_holders_non_eng.setdefault(cat, []).append(entry.name)

    for cat, names in cat_holders_non_eng.items():
        if len(names) > 1:
            for shadowed_name in names[:-1]:
                if cat not in conflicts_by_bank.get(shadowed_name, []):
                    conflicts_by_bank.setdefault(shadowed_name, []).append(cat)

    for b in conflicts_by_bank:
        conflicts_by_bank[b].sort()
    return conflicts_by_bank


def auto_order_enabled_banks(plugin_dir: Path, enabled_list: list[str]) -> list[str]:
    """Ensure Engine/full banks load FIRST (base layer) and Effects-only banks load SECOND (override layer).

    This guarantees Engine + Effects packs (e.g. scania_2016 + scania_ng_effects) ALWAYS work together!
    """
    if len(enabled_list) <= 1 or not plugin_dir.exists():
        return list(enabled_list)

    base_banks: list[str] = []
    overlay_banks: list[str] = []
    for name in enabled_list:
        gpath = plugin_dir / f"{name}.bank.guids"
        ginfo = parse_guids_file(name, gpath)
        if ginfo.is_effects_only:
            overlay_banks.append(name)
        else:
            base_banks.append(name)
    return base_banks + overlay_banks


def list_plugin_banks(plugin_dir: Path, enabled_list: list[str]) -> list[BankEntry]:
    """Scan plugin_dir for available .bank files, parse their .guids, and compute conflicts."""
    if not plugin_dir.exists():
        return []

    enabled_order = {name: idx for idx, name in enumerate(enabled_list)}
    raw_entries: list[BankEntry] = []

    for f in sorted(plugin_dir.iterdir(), key=lambda p: p.name.lower()):
        if not f.is_file() or not f.name.lower().endswith(".bank"):
            continue
        if f.name.lower() == "master.bank":
            continue
        bank_name = f.stem
        guids_path = plugin_dir / f"{bank_name}.bank.guids"
        ginfo = parse_guids_file(bank_name, guids_path)
        is_enabled = bank_name in enabled_order
        raw_entries.append(
            BankEntry(
                name=bank_name,
                bank_path=f,
                guids_path=guids_path if guids_path.exists() else None,
                guid_info=ginfo,
                enabled=is_enabled,
                priority_index=enabled_order.get(bank_name, -1),
            )
        )

    # Order enabled banks first by priority order, then disabled alphabetically
    enabled_entries = sorted([e for e in raw_entries if e.enabled], key=lambda e: e.priority_index)
    disabled_entries = sorted([e for e in raw_entries if not e.enabled], key=lambda e: e.name.lower())

    conflicts = detect_bank_conflicts(enabled_entries)
    for entry in enabled_entries:
        entry.conflicts = conflicts.get(entry.name, [])

    return enabled_entries + disabled_entries


def delete_bank(plugin_dir: Path, bank_name: str) -> None:
    """Remove .bank and companion .bank.guids from plugin_dir."""
    for suffix in (".bank", ".bank.guids"):
        p = plugin_dir / f"{bank_name}{suffix}"
        if p.exists():
            try:
                p.unlink()
            except OSError as exc:
                logger.warning("Failed to delete %s: %s", p, exc)
