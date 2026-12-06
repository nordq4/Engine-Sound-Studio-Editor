"""Known ETS2 & ATS truck profiles for per-truck audio binding."""

from __future__ import annotations

ETS2_TRUCKS: list[tuple[str, str]] = [
    ("daf", "DAF (Все модели)"),
    ("daf.xf", "DAF XF 105"),
    ("daf.xf_euro6", "DAF XF Euro 6"),
    ("daf.2021", "DAF NGD XG / XG+ / XF"),
    ("scania", "Scania (Все модели)"),
    ("scania.r", "Scania R 2009"),
    ("scania.streamline", "Scania Streamline"),
    ("scania.r_2016", "Scania R NextGen"),
    ("scania.s_2016", "Scania S NextGen"),
    ("volvo", "Volvo (Все модели)"),
    ("volvo.fh16", "Volvo FH16 Classic"),
    ("volvo.fh16_2012", "Volvo FH 2012"),
    ("volvo.fh16_2024", "Volvo FH Aero / 2024"),
    ("man", "MAN (Все модели)"),
    ("man.tgx", "MAN TGX Euro 5"),
    ("man.tgx_euro6", "MAN TGX Euro 6"),
    ("man.tgx_2020", "MAN TGX 2020"),
    ("mercedes", "Mercedes-Benz (Все модели)"),
    ("mercedes.actros", "Mercedes Actros MP3"),
    ("mercedes.actros2014", "Mercedes New Actros MP4/MP5"),
    ("renault", "Renault (Все модели)"),
    ("renault.magnum", "Renault Magnum"),
    ("renault.premium", "Renault Premium"),
    ("renault.t", "Renault Range T"),
    ("iveco", "Iveco (Все модели)"),
    ("iveco.stralis", "Iveco Stralis"),
    ("iveco.hiway", "Iveco Hi-Way"),
    ("iveco.sway", "Iveco S-Way"),
    ("kamaz", "КамАЗ (Все модели)"),
    ("kamaz.5490", "КамАЗ 5490 Neo"),
    ("kamaz.54901", "КамАЗ 54901 K5"),
    ("kamaz.4310", "КамАЗ 4310 / 5320"),
]

ATS_TRUCKS: list[tuple[str, str]] = [
    ("freightliner", "Freightliner (All models)"),
    ("freightliner.cascadia2019", "Freightliner Cascadia"),
    ("kenworth", "Kenworth (All models)"),
    ("kenworth.t680", "Kenworth T680"),
    ("kenworth.t680_2022", "Kenworth T680 Next Gen"),
    ("kenworth.w900", "Kenworth W900"),
    ("peterbilt", "Peterbilt (All models)"),
    ("peterbilt.389", "Peterbilt 389"),
    ("peterbilt.579", "Peterbilt 579"),
    ("intnational", "International (All models)"),
    ("intnational.lonestar", "International LoneStar"),
    ("intnational.lt", "International LT"),
    ("intnational.9900i", "International 9900i"),
    ("mack", "Mack (All models)"),
    ("mack.anthem", "Mack Anthem"),
    ("mack.pinnacle", "Mack Pinnacle"),
    ("volvo.vnl", "Volvo VNL"),
    ("volvo.vnl2018", "Volvo VNL 2018"),
    ("westernstar", "Western Star (All models)"),
    ("westernstar.49x", "Western Star 49X"),
    ("westernstar.57x", "Western Star 57X"),
]


def get_trucks_for_game(game: str) -> list[tuple[str, str]]:
    return ATS_TRUCKS if game.upper() == "ATS" else ETS2_TRUCKS


def get_truck_label(truck_id: str, game: str = "ETS2") -> str:
    if not truck_id or truck_id == "default":
        return "Для всех грузовиков"
    for tid, label in ETS2_TRUCKS + ATS_TRUCKS:
        if tid == truck_id.lower():
            return f"{label} ({tid})"
    return truck_id
