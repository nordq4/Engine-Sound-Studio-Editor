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
    "horn": "#D4A373",
}

STANDARD_ENGINE_EVENTS = {"engine/engine", "engine/exhaust", "engine/turbo", "engine/start_bad"}


@dataclass
class BankGuidInfo:
    bank_name: str
    guids_path: Path | None
    events: list[str] = field(default_factory=list)  # normalized paths without 'event:/'
    buses: list[str] = field(default_factory=list)   # normalized paths without 'bus:/'
    categories: set[str] = field(default_factory=set)
    detail_tags: list[str] = field(default_factory=list)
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

        # Engine / Exhaust / Turbo detection (standard & non-standard like Max2712 / Kriechbaum)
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

    # Fallback inspection by bus routing if events have totally opaque names
    if not info.categories and info.buses:
        for bus in info.buses:
            bl = bus.lower()
            if any(k in bl for k in ("truck_engine", "truck_exhaust", "truck_turbo")):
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

    # Build strict, clear human-readable scope list (ordered by importance)
    tags: list[str] = []
    if has_engine:
        tags.append("Двигатель")
    if has_exhaust:
        tags.append("Выхлоп")
    if has_turbo:
        tags.append("Турбина")
    if has_air_brake:
        tags.append("Пневмотормоз (Air Brake)")
    elif has_retarder_or_brake:
        tags.append("Тормоза / Ретардер")
    if has_horn:
        tags.append("Сигнал / Гудок")
    if has_interior_fx:
        tags.append("Салон / Переключатели")
    if has_warnings:
        tags.append("Предупреждения")
    if has_env:
        tags.append("Окружение / Шины")
    if has_nav:
        tags.append("Навигация")
    info.detail_tags = tags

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


def summarize_bank_scope(info: BankGuidInfo) -> str:
    """Return a strict, concise Russian classification line describing what this bank affects."""
    if info.detail_tags:
        return "Относится к: " + " • ".join(info.detail_tags)
    if not info.guids_path:
        return "Относится к: не определено (отсутствует .bank.guids)"
    if info.events:
        return f"Относится к: прочие эффекты (событий: {len(info.events)})"
    return "Относится к: пустой или служебный банк"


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

