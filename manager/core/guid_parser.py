"""Smart .bank.guids parser, category tagger, and non-standard GUID detector."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

CATEGORY_COLORS: dict[str, str] = {
    "engine": "#4EA8DE",
    "brakes": "#E07A5F",
    "interior": "#81B29A",
    "warnings": "#E9C46A",
    "environment": "#9B89D9",
    "navigation": "#56CFE1",
}

STANDARD_ENGINE_EVENTS = {"engine/engine", "engine/exhaust", "engine/turbo", "engine/start_bad"}


@dataclass
class BankGuidInfo:
    bank_name: str
    guids_path: Path | None
    events: list[str] = field(default_factory=list)  # normalized paths without 'event:/'
    buses: list[str] = field(default_factory=list)   # normalized paths without 'bus:/'
    categories: set[str] = field(default_factory=set)
    engine_candidates: list[str] = field(default_factory=list)
    exhaust_candidates: list[str] = field(default_factory=list)
    turbo_candidates: list[str] = field(default_factory=list)
    needs_guid_wizard: bool = False


def parse_guids_text(bank_name: str, text: str, guids_path: Path | None = None) -> BankGuidInfo:
    info = BankGuidInfo(bank_name=bank_name, guids_path=guids_path)
    seen_events: set[str] = set()

    for raw_line in text.splitlines():
        line = raw_line.lstrip("\ufeff").strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) < 2:
            continue
        _guid, path = parts[0].strip(), parts[1].strip()
        lower_path = path.lower()

        if lower_path.startswith("event:/"):
            ev = path[7:].strip()
            if ev and ev not in seen_events:
                seen_events.add(ev)
                info.events.append(ev)
        elif lower_path.startswith("bus:/"):
            bus = path[5:].strip()
            if bus not in info.buses:
                info.buses.append(bus)

    _classify_events(info)
    return info


def parse_guids_file(bank_name: str, guids_path: Path) -> BankGuidInfo:
    if not guids_path.exists():
        return BankGuidInfo(bank_name=bank_name, guids_path=None)
    try:
        content = guids_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return BankGuidInfo(bank_name=bank_name, guids_path=guids_path)
    return parse_guids_text(bank_name, content, guids_path=guids_path)


def _classify_events(info: BankGuidInfo) -> None:
    nav_markers = (
        "turn_left", "turn_right", "roundabout_", "exit_left", "exit_right",
        "keep_left", "keep_right", "go_straight", "u_turn", "recomputing", "speed_warning",
    )
    brake_markers = ("brake", "retarder", "air_brake", "park_brake", "pneumatic", "jake")
    warning_markers = ("warning", "alarm", "reverse", "beeper", "danger")
    interior_markers = (
        "interior/", "blinker", "stick_", "wiper", "window_", "horn", "switch", "button", "cabin/",
    )
    env_markers = ("ambient", "world/", "rain", "wind", "tire", "tyre", "asphalt", "gravel", "traffic", "env")

    non_standard_engine = []
    non_standard_exhaust = []
    non_standard_turbo = []

    for ev in info.events:
        low = ev.lower()
        leaf = low.rsplit("/", 1)[-1]

        # Engine / Exhaust / Turbo detection (both standard and non-standard like Max2712)
        if "exhaust" in low:
            info.categories.add("engine")
            info.exhaust_candidates.append(ev)
            if low != "engine/exhaust":
                non_standard_exhaust.append(ev)
        elif "turbo" in low:
            info.categories.add("engine")
            info.turbo_candidates.append(ev)
            if low != "engine/turbo":
                non_standard_turbo.append(ev)
        elif low.startswith("engine/") or "engine" in leaf or leaf.startswith(("dc13", "dc16", "d13", "d16", "mx13", "om471", "v8")):
            if "start_bad" not in low:
                info.categories.add("engine")
                info.engine_candidates.append(ev)
                if low != "engine/engine":
                    non_standard_engine.append(ev)

        if any(m in low for m in brake_markers):
            info.categories.add("brakes")

        if any(m in low for m in warning_markers):
            info.categories.add("warnings")

        if any(m in low for m in interior_markers):
            info.categories.add("interior")

        if any(m in low for m in env_markers):
            info.categories.add("environment")

        if any(m in low for m in nav_markers) or low.startswith("navigation/"):
            info.categories.add("navigation")

    # Trigger Non-Standard GUID Wizard when:
    # - There are multiple engine/exhaust/turbo choices in one bank, OR
    # - A bank has non-standard engine/exhaust/turbo names (e.g., engine_dc13, engine_dc16, exhaust_v8, turbo_custom)
    has_non_standard = bool(non_standard_engine or non_standard_exhaust or non_standard_turbo)
    has_multiple = (
        len(info.engine_candidates) > 1
        or len(info.exhaust_candidates) > 1
        or len(info.turbo_candidates) > 1
    )
    info.needs_guid_wizard = has_non_standard or has_multiple
