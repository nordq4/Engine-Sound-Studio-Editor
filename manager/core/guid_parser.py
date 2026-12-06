"""Smart .bank.guids parser with binary .bank GUID filtering, strict effect classifier, and non-standard GUID detector."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

CATEGORY_COLORS: dict[str, str] = {
    "engine": "#4EA8DE",
    "brakes": "#E07A5F",
    "interior": "#81B29A",
    "warnings": "#E9C46A",
    "environment": "#9B89D9",
    "navigation": "#56CFE1",
    "horn": "#D4A373",
}

STANDARD_ENGINE_EVENTS = {"engine/engine", "engine/exhaust", "engine/turbo", "engine/start_bad"}

_DEFAULT_SCOPE_RU: dict[str, str] = {
    "bank_scope_prefix": "Относится к:",
    "scope_engine": "Двигатель",
    "scope_exhaust": "Выхлоп",
    "scope_turbo": "Турбина",
    "scope_air_brake": "Пневмотормоз (Air Brake)",
    "scope_brakes": "Тормоза / Ретардер",
    "scope_horn": "Сигнал / Гудок",
    "scope_interior": "Салон / Переключатели",
    "scope_warnings": "Предупреждения",
    "scope_environment": "Окружение / Шины",
    "scope_navigation": "Навигация",
    "scope_unknown_guids": "не определено (отсутствует .bank.guids)",
    "scope_other_events": "прочие эффекты (событий: {count})",
    "scope_empty": "пустой или служебный банк",
}

_EFFECTS_ONLY_NAME_TOKENS = (
    "_effects", "effects_", "_effect", "_fx", "interior", "cabin",
    "airbrake", "air_brake", "_brake", "_horn", "sound_fixes", "soundfixes",
)
_NAV_ONLY_NAME_TOKENS = ("_nav", "navi_", "navigation", "voice_nav")


@dataclass
class BankGuidInfo:
    bank_name: str
    guids_path: Path | None
    events: list[str] = field(default_factory=list)  # normalized paths without 'event:/'
    buses: list[str] = field(default_factory=list)   # normalized paths without 'bus:/'
    categories: set[str] = field(default_factory=set)
    detail_keys: list[str] = field(default_factory=list)
    detail_tags: list[str] = field(default_factory=list)
    engine_candidates: list[str] = field(default_factory=list)
    exhaust_candidates: list[str] = field(default_factory=list)
    turbo_candidates: list[str] = field(default_factory=list)
    needs_guid_wizard: bool = False


def _guid_to_le_bytes(guid_str: str) -> bytes | None:
    cleaned = guid_str.strip().strip("{}")
    try:
        return uuid.UUID(cleaned).bytes_le
    except ValueError:
        return None


def parse_guids_text(
    bank_name: str,
    text: str,
    guids_path: Path | None = None,
    bank_binary_bytes: bytes | None = None,
) -> BankGuidInfo:
    info = BankGuidInfo(bank_name=bank_name, guids_path=guids_path)
    raw_events: list[tuple[str, str]] = []  # (guid_str, normalized_event_path)
    seen_events: set[str] = set()

    for raw_line in text.splitlines():
        line = raw_line.lstrip("\ufeff").strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) < 2:
            continue
        guid_str, path = parts[0].strip(), parts[1].strip()
        lower_path = path.lower()

        if lower_path.startswith("event:/"):
            ev = path[7:].strip()
            if ev and ev not in seen_events:
                seen_events.add(ev)
                raw_events.append((guid_str, ev))
        elif lower_path.startswith("bus:/"):
            bus = path[5:].strip()
            if bus not in info.buses:
                info.buses.append(bus)

    # Filter shared project .bank.guids strictly to events physically present inside THIS .bank binary!
    # In FMOD Studio RIFF/FEV banks, each event's 16-byte little-endian GUID exists inside its own .bank file.
    filtered_events: list[str] = []
    binary_filtered = False
    if bank_binary_bytes and len(bank_binary_bytes) >= 256 and bank_binary_bytes[:4] == b"RIFF":
        matched = []
        for guid_str, ev in raw_events:
            le = _guid_to_le_bytes(guid_str)
            if le is not None and le in bank_binary_bytes:
                matched.append(ev)
        if matched:
            filtered_events = matched
            binary_filtered = True

    if not filtered_events:
        filtered_events = [ev for _, ev in raw_events]

    info.events = filtered_events
    _classify_events(info, binary_filtered=binary_filtered)
    return info


def parse_guids_file(bank_name: str, guids_path: Path) -> BankGuidInfo:
    if not guids_path.exists():
        return BankGuidInfo(bank_name=bank_name, guids_path=None)
    try:
        content = guids_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return BankGuidInfo(bank_name=bank_name, guids_path=guids_path)

    bank_bytes: bytes | None = None
    bank_path = guids_path.with_name(f"{bank_name}.bank")
    if bank_path.exists():
        try:
            # Read only real FMOD binaries (capped at 64 MB for safety)
            size = bank_path.stat().st_size
            if 256 <= size <= 64 * 1024 * 1024:
                bank_bytes = bank_path.read_bytes()
        except OSError:
            bank_bytes = None

    return parse_guids_text(bank_name, content, guids_path=guids_path, bank_binary_bytes=bank_bytes)


def _classify_events(info: BankGuidInfo, binary_filtered: bool = False) -> None:
    nav_markers = (
        "turn_left", "turn_right", "roundabout_", "exit_left", "exit_right",
        "keep_left", "keep_right", "go_straight", "u_turn", "recomputing", "speed_warning",
    )
    air_brake_markers = (
        "air_brake", "airbrake", "air_release", "air_cutoff", "air_dryer", "dryer",
        "compressor", "pneumatic", "park_brake", "handbrake", "parking_brake", "brake_air",
    )
    brake_markers = (
        "brake", "retarder", "jake", "exhaust_brake", "engine_brake", "intarder",
    )
    horn_markers = ("air_horn", "airhorn", "horn", "klaxon", "train_horn")
    warning_markers = ("warning", "alarm", "reverse", "beeper", "danger", "alert", "air_warning")
    interior_markers = (
        "interior/", "blinker", "stick_", "wiper", "window_", "switch", "button",
        "cabin/", "door", "seat", "key", "ignition", "gear", "shift", "splitter", "range", "clutch",
    )
    env_markers = (
        "ambient", "world/", "rain", "wind", "tire", "tyre", "asphalt", "gravel",
        "traffic", "env", "road", "suspension", "chassis", "rumble", "trailer",
    )

    lower_bank = info.bank_name.lower()
    is_effects_named_bank = any(tok in lower_bank for tok in _EFFECTS_ONLY_NAME_TOKENS)
    is_nav_named_bank = any(tok in lower_bank for tok in _NAV_ONLY_NAME_TOKENS)

    non_standard_engine = []
    non_standard_exhaust = []
    non_standard_turbo = []

    has_engine = False
    has_exhaust = False
    has_turbo = False
    has_air_brake = False
    has_retarder_or_brake = False
    has_horn = False
    has_interior_fx = False
    has_warnings = False
    has_env = False
    has_nav = False

    for ev in info.events:
        low = ev.lower()
        leaf = low.rsplit("/", 1)[-1]

        # Skip engine events if this is explicitly an effects/nav-only bank with an unfiltered shared GUIDs.txt
        allow_engine = not (not binary_filtered and (is_effects_named_bank or is_nav_named_bank))

        if allow_engine:
            if "exhaust" in low and "exhaust_brake" not in low:
                info.categories.add("engine")
                has_exhaust = True
                info.exhaust_candidates.append(ev)
                if low != "engine/exhaust":
                    non_standard_exhaust.append(ev)
            elif "turbo" in low or "blowoff" in low or "wastegate" in low:
                info.categories.add("engine")
                has_turbo = True
                info.turbo_candidates.append(ev)
                if low != "engine/turbo":
                    non_standard_turbo.append(ev)
            elif (
                low.startswith("engine/")
                or "engine" in leaf
                or leaf.startswith(("dc13", "dc16", "d13", "d16", "mx13", "om471", "v8", "motor"))
            ):
                if "engine_brake" in low:
                    info.categories.add("brakes")
                    has_retarder_or_brake = True
                elif "start_bad" not in low:
                    info.categories.add("engine")
                    has_engine = True
                    info.engine_candidates.append(ev)
                    if low != "engine/engine":
                        non_standard_engine.append(ev)

        if any(m in low for m in air_brake_markers):
            info.categories.add("brakes")
            has_air_brake = True
        elif any(m in low for m in brake_markers):
            info.categories.add("brakes")
            has_retarder_or_brake = True

        if any(m in low for m in horn_markers):
            info.categories.add("horn")
            has_horn = True

        if any(m in low for m in warning_markers):
            info.categories.add("warnings")
            has_warnings = True

        if any(m in low for m in interior_markers) and not any(m in low for m in air_brake_markers) and not any(m in low for m in horn_markers):
            info.categories.add("interior")
            has_interior_fx = True

        if any(m in low for m in env_markers):
            info.categories.add("environment")
            has_env = True

        if any(m in low for m in nav_markers) or low.startswith("navigation/"):
            info.categories.add("navigation")
            has_nav = True

    # Fallback inspection by bus routing if events have opaque names
    if not info.categories and info.buses:
        for bus in info.buses:
            bl = bus.lower()
            if not is_effects_named_bank and any(k in bl for k in ("truck_engine", "truck_exhaust", "truck_turbo")):
                info.categories.add("engine")
                has_engine = True
            elif "truck_effects" in bl:
                info.categories.add("brakes")
                has_air_brake = True
            elif "cabin/interior" in bl:
                info.categories.add("interior")
                has_interior_fx = True
            elif "navigation" in bl:
                info.categories.add("navigation")
                has_nav = True
            elif any(k in bl for k in ("truck_noise", "ambient", "world")):
                info.categories.add("environment")
                has_env = True

    # Canonical i18n detail keys (ordered by importance)
    keys: list[str] = []
    if has_engine:
        keys.append("scope_engine")
    if has_exhaust:
        keys.append("scope_exhaust")
    if has_turbo:
        keys.append("scope_turbo")
    if has_air_brake:
        keys.append("scope_air_brake")
    elif has_retarder_or_brake:
        keys.append("scope_brakes")
    if has_horn:
        keys.append("scope_horn")
    if has_interior_fx:
        keys.append("scope_interior")
    if has_warnings:
        keys.append("scope_warnings")
    if has_env:
        keys.append("scope_environment")
    if has_nav:
        keys.append("scope_navigation")

    info.detail_keys = keys
    info.detail_tags = [_DEFAULT_SCOPE_RU[k] for k in keys]

    # Only trigger Non-Standard GUID Wizard for banks that actually own engine/exhaust/turbo events!
    has_non_standard = bool(non_standard_engine or non_standard_exhaust or non_standard_turbo)
    has_multiple = (
        len(info.engine_candidates) > 1
        or len(info.exhaust_candidates) > 1
        or len(info.turbo_candidates) > 1
    )
    info.needs_guid_wizard = (not is_effects_named_bank) and (has_non_standard or has_multiple)


def summarize_bank_scope(info: BankGuidInfo, t: Callable[..., str] | None = None) -> str:
    """Return a strict, localized classification line describing what this bank affects."""
    def _tr(key: str, **kwargs: object) -> str:
        if t is not None:
            val = t(key, **kwargs)
            if val != key:
                return val
        template = _DEFAULT_SCOPE_RU.get(key, key)
        return template.format(**kwargs) if kwargs else template

    prefix = _tr("bank_scope_prefix")
    if info.detail_keys:
        parts = [_tr(k) for k in info.detail_keys]
        return f"{prefix} " + " • ".join(parts)
    if not info.guids_path:
        return f"{prefix} {_tr('scope_unknown_guids')}"
    if info.events:
        return f"{prefix} {_tr('scope_other_events', count=len(info.events))}"
    return f"{prefix} {_tr('scope_empty')}"


def compute_stock_flags_for_banks(bank_infos: list[BankGuidInfo]) -> dict[str, bool]:
    """Compute ETS2/ATS stock-sound replacement flags strictly from the currently enabled banks.

    Returns all False if bank_infos is empty (so original game sounds are restored).
    """
    flags = {
        "engine_group": False,
        "interior": False,
        "environment": False,
        "navigation": False,
    }
    for info in bank_infos:
        cats = info.categories
        if "engine" in cats:
            flags["engine_group"] = True
        if cats.intersection({"interior", "brakes", "warnings", "horn"}):
            flags["interior"] = True
        if "environment" in cats:
            flags["environment"] = True
        if "navigation" in cats:
            flags["navigation"] = True
    return flags
