"""Tab 1: Loaded .bank files, 4-way Import, Conflict Detector, Stock Sound Replacement & Per-Truck Binding."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from tkinter import filedialog
from typing import Any

import customtkinter as ctk

from manager.core.bank_manager import BankEntry, delete_bank, list_plugin_banks
from manager.core.config_sync import trigger_bank_reload
from manager.core.game_sound_replacer import apply_stock_sound_replacement, restore_stock_sounds
from manager.core.guid_parser import CATEGORY_COLORS
from manager.core.steam_finder import scan_steam_workshop
from manager.core.truck_catalog import get_trucks_for_game
from manager.ui import palette as P
from manager.ui.modals import GuidWizardModal, WorkshopScannerModal


class BanksTab(ctk.CTkFrame):
    def __init__(self, master, app) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._selected_profile_key = "default"
        self._profile_label_to_key: dict[str, str] = {}
        self._bank_entries: list[BankEntry] = []

        self._build_ui()

    def _t(self, key: str, **kwargs: object) -> str:
        return self.app.i18n.t(key, **kwargs)

    def _build_ui(self) -> None:
        # 1. Top Toolbar: Reload, Open Folder, Import Files, Scan Steam Workshop
        toolbar = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=10)
        toolbar.pack(fill="x", pady=(0, 10))

        self._btn_import = ctk.CTkButton(toolbar, text="", width=140, command=self._on_import_dialog)
        self._btn_import.pack(side="left", padx=(12, 6), pady=10)

        self._btn_workshop = ctk.CTkButton(
            toolbar,
            text="",
            width=190,
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_PRIMARY,
            command=self._on_scan_workshop,
        )
        self._btn_workshop.pack(side="left", padx=6, pady=10)

        self._btn_open_dir = ctk.CTkButton(
            toolbar,
            text="",
            width=165,
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_PRIMARY,
            command=self._on_open_folder,
        )
        self._btn_open_dir.pack(side="right", padx=(6, 12), pady=10)

        self._btn_reload = ctk.CTkButton(
            toolbar,
            text="",
            width=160,
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_PRIMARY,
            command=self._on_reload_banks,
        )
        self._btn_reload.pack(side="right", padx=6, pady=10)

        # 2. Per-Truck Profile Selector + Drop Zone Banner
        profile_bar = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=10)
        profile_bar.pack(fill="x", pady=(0, 10))

        self._lbl_profile = ctk.CTkLabel(profile_bar, text="", font=ctk.CTkFont(size=13, weight="bold"))
        self._lbl_profile.pack(side="left", padx=(14, 8), pady=10)

        self._profile_var = ctk.StringVar(value="")
        self._profile_menu = ctk.CTkOptionMenu(
            profile_bar,
            variable=self._profile_var,
            values=[""],
            width=290,
            command=self._on_profile_selected,
        )
        self._profile_menu.pack(side="left", padx=4, pady=10)

        self._drop_hint_lbl = ctk.CTkLabel(
            profile_bar,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=P.TEXT_MUTED,
        )
        self._drop_hint_lbl.pack(side="right", padx=14, pady=10)

        # Notification / Import feedback banner
        self._banner = ctk.CTkLabel(self, text="", font=ctk.CTkFont(size=12), text_color=P.ACCENT_BRIGHT, anchor="w")
        self._banner.pack(fill="x", padx=4, pady=(0, 4))

        # 3. Scrollable Banks List
        self._banks_scroll = ctk.CTkScrollableFrame(self, fg_color=P.BG_CARD, corner_radius=10)
        self._banks_scroll.pack(fill="both", expand=True, pady=(0, 10))

        # 4. Stock Game Sound Replacement Block
        stock_card = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=10)
        stock_card.pack(fill="x")

        header_row = ctk.CTkFrame(stock_card, fg_color="transparent")
        header_row.pack(fill="x", padx=14, pady=(10, 2))

        self._lbl_stock_title = ctk.CTkLabel(
            header_row, text="", font=ctk.CTkFont(size=13, weight="bold"), text_color=P.ACCENT_BRIGHT
        )
        self._lbl_stock_title.pack(side="left")

        self._lbl_stock_status = ctk.CTkLabel(header_row, text="", font=ctk.CTkFont(size=11), text_color=P.TEXT_MUTED)
        self._lbl_stock_status.pack(side="right")

        self._lbl_stock_desc = ctk.CTkLabel(
            stock_card, text="", font=ctk.CTkFont(size=11), text_color=P.TEXT_MUTED, anchor="w"
        )
        self._lbl_stock_desc.pack(fill="x", padx=14, pady=(0, 6))

        controls_row = ctk.CTkFrame(stock_card, fg_color="transparent")
        controls_row.pack(fill="x", padx=14, pady=(0, 10))

        flags = self.app.settings.data.get("stock_replace_flags", {})
        self._stock_vars: dict[str, ctk.BooleanVar] = {
            "engine_group": ctk.BooleanVar(value=bool(flags.get("engine_group", True))),
            "interior": ctk.BooleanVar(value=bool(flags.get("interior", False))),
            "environment": ctk.BooleanVar(value=bool(flags.get("environment", False))),
            "navigation": ctk.BooleanVar(value=bool(flags.get("navigation", False))),
        }
        self._stock_switches: dict[str, ctk.CTkSwitch] = {}
        for key in ("engine_group", "interior", "environment", "navigation"):
            sw = ctk.CTkSwitch(
                controls_row,
                text="",
                variable=self._stock_vars[key],
                command=self._save_stock_flags,
            )
            sw.pack(side="left", padx=(0, 14))
            self._stock_switches[key] = sw

        self._btn_pick_docs = ctk.CTkButton(
            controls_row,
            text="📁",
            width=36,
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_PRIMARY,
            command=self._on_pick_profiles_dir,
        )
        self._btn_pick_docs.pack(side="right", padx=(6, 0))

        self._btn_restore_stock = ctk.CTkButton(
            controls_row,
            text="",
            width=165,
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_PRIMARY,
            command=self._on_restore_stock,
        )
        self._btn_restore_stock.pack(side="right", padx=(6, 0))

        self._btn_apply_stock = ctk.CTkButton(
            controls_row,
            text="",
            width=115,
            command=self._on_apply_stock,
        )
        self._btn_apply_stock.pack(side="right")

        self.refresh_texts()

    def refresh_texts(self) -> None:
        self._btn_import.configure(text=f"+ {self._t('btn_import_files')}")
        self._btn_workshop.configure(text=f"Steam: {self._t('btn_scan_workshop')}")
        self._btn_reload.configure(text=f"↻ {self._t('btn_reload_banks')}")
        self._btn_open_dir.configure(text=f"📂 {self._t('btn_open_folder')}")
        self._lbl_profile.configure(text=self._t("profile_label"))
        self._drop_hint_lbl.configure(text=self._t("drop_hint"))

        self._lbl_stock_title.configure(text=self._t("stock_replace_title"))
        self._lbl_stock_desc.configure(text=self._t("stock_replace_desc"))
        self._stock_switches["engine_group"].configure(text=self._t("cat_engine_group"))
        self._stock_switches["interior"].configure(text=self._t("cat_interior"))
        self._stock_switches["environment"].configure(text=self._t("cat_environment"))
        self._stock_switches["navigation"].configure(text=self._t("cat_navigation"))
        self._btn_apply_stock.configure(text=self._t("btn_apply_replace"))
        self._btn_restore_stock.configure(text=self._t("btn_restore_stock"))

        self._refresh_profile_options()
        self.refresh_banks()

    def _refresh_profile_options(self) -> None:
        game = self.app.active_game
        all_label = self._t("profile_all")
        self._profile_label_to_key = {all_label: "default"}
        labels = [all_label]

        # Include any custom truck ID currently configured or detected in telemetry
        known_ids = set()
        for tid, label in get_trucks_for_game(game):
            full_label = f"{label} [{tid}]"
            self._profile_label_to_key[full_label] = tid
            labels.append(full_label)
            known_ids.add(tid)

        for tid in self.app.plugin_config.get("truck_profiles", {}).keys():
            if tid not in known_ids:
                full_label = f"{tid} (Custom)"
                self._profile_label_to_key[full_label] = tid
                labels.append(full_label)

        self._profile_menu.configure(values=labels)
        # Keep selection matched to current key
        chosen = all_label
        for lbl, key in self._profile_label_to_key.items():
            if key == self._selected_profile_key:
                chosen = lbl
                break
        else:
            self._selected_profile_key = "default"
        self._profile_var.set(chosen)

    def _get_active_enabled_list(self) -> list[str]:
        if self._selected_profile_key == "default":
            return list(self.app.plugin_config.get("default_banks", []))
        return list(self.app.plugin_config.get("truck_profiles", {}).get(self._selected_profile_key, []))

    def _set_active_enabled_list(self, banks: list[str]) -> None:
        if self._selected_profile_key == "default":
            self.app.plugin_config["default_banks"] = banks
        else:
            profiles = self.app.plugin_config.setdefault("truck_profiles", {})
            if banks:
                profiles[self._selected_profile_key] = banks
            else:
                profiles.pop(self._selected_profile_key, None)
        self.app.save_plugin_config_now()

    def get_current_conflicts(self) -> list[str]:
        cats: set[str] = set()
        for entry in self._bank_entries:
            cats.update(entry.conflicts)
        return sorted(cats)

    def refresh_banks(self) -> None:
        for w in self._banks_scroll.winfo_children():
            w.destroy()

        plugin_dir = self.app.get_active_plugin_data_dir()
        if not plugin_dir:
            ctk.CTkLabel(
                self._banks_scroll,
                text="Укажите путь к папке ETS2 или ATS на вкладке «Настройки».",
                text_color=P.TEXT_MUTED,
            ).pack(pady=36)
            return

        enabled_list = self._get_active_enabled_list()
        self._bank_entries = list_plugin_banks(plugin_dir, enabled_list)

        if not self._bank_entries:
            ctk.CTkLabel(
                self._banks_scroll,
                text=f"Звуковые банки (.bank) пока не загружены.\n{self._t('drop_hint')}",
                text_color=P.TEXT_MUTED,
                justify="center",
            ).pack(pady=40)
            return

        for idx, entry in enumerate(self._bank_entries):
            self._render_bank_card(entry, idx, len(enabled_list))

    def _render_bank_card(self, entry: BankEntry, idx: int, enabled_count: int) -> None:
        is_conflict = bool(entry.conflicts)
        card_fg = P.CONFLICT_BG if is_conflict else P.BG_CARD_ALT
        card_border = P.CONFLICT_BORDER if is_conflict else P.BORDER

        card = ctk.CTkFrame(
            self._banks_scroll,
            fg_color=card_fg,
            border_width=1,
            border_color=card_border,
            corner_radius=9,
        )
        card.pack(fill="x", padx=6, pady=4)

        # Left switch
        sw_var = ctk.BooleanVar(value=entry.enabled)
        sw = ctk.CTkSwitch(
            card,
            text="",
            width=44,
            variable=sw_var,
            command=lambda n=entry.name, v=sw_var: self._on_toggle_bank(n, v.get()),
        )
        sw.pack(side="left", padx=(12, 8), pady=10)

        # Middle info + category tags + conflict label
        mid = ctk.CTkFrame(card, fg_color="transparent")
        mid.pack(side="left", fill="x", expand=True, pady=8)

        title_line = ctk.CTkFrame(mid, fg_color="transparent")
        title_line.pack(fill="x")

        ctk.CTkLabel(
            title_line,
            text=entry.name,
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=P.CONFLICT_TEXT if is_conflict else P.TEXT_PRIMARY,
        ).pack(side="left")

        if is_conflict:
            cat_names = ", ".join(self._t(f"tag_{c}") for c in entry.conflicts)
            ctk.CTkLabel(
                title_line,
                text=self._t("conflict_badge", categories=cat_names),
                font=ctk.CTkFont(size=11, weight="bold"),
                text_color=P.CONFLICT_TEXT,
            ).pack(side="left", padx=(12, 0))

        # Category tags row
        tags_row = ctk.CTkFrame(mid, fg_color="transparent")
        tags_row.pack(fill="x", pady=(4, 0))

        if entry.guid_info.categories:
            for cat in sorted(entry.guid_info.categories):
                color = CATEGORY_COLORS.get(cat, P.ACCENT)
                pill = ctk.CTkLabel(
                    tags_row,
                    text=self._t(f"tag_{cat}"),
                    font=ctk.CTkFont(size=10, weight="bold"),
                    fg_color=color,
                    text_color=P.TEXT_ON_ACCENT,
                    corner_radius=6,
                    padx=7,
                    pady=1,
                )
                pill.pack(side="left", padx=(0, 5))
        else:
            missing_txt = "Нет .bank.guids" if not entry.guids_path else f"Событий: {len(entry.guid_info.events)}"
            ctk.CTkLabel(
                tags_row, text=missing_txt, font=ctk.CTkFont(size=10), text_color=P.TEXT_MUTED
            ).pack(side="left")

        # Show custom event_mapping badge if configured
        mapped = self.app.plugin_config.get("event_mapping", {}).get(entry.name)
        if mapped:
            ctk.CTkLabel(
                tags_row,
                text="✦ Custom GUID",
                font=ctk.CTkFont(size=10, weight="bold"),
                text_color=P.ACCENT_BRIGHT,
            ).pack(side="left", padx=(6, 0))

        # Right action buttons: priority up/down (when enabled), GUID map wizard, Delete
        right = ctk.CTkFrame(card, fg_color="transparent")
        right.pack(side="right", padx=10, pady=8)

        if entry.enabled and enabled_count > 1:
            ctk.CTkButton(
                right,
                text="▲",
                width=28,
                height=26,
                fg_color=P.BG_INPUT,
                hover_color=P.BG_HOVER,
                text_color=P.TEXT_PRIMARY,
                command=lambda n=entry.name: self._move_bank(n, -1),
            ).pack(side="left", padx=2)
            ctk.CTkButton(
                right,
                text="▼",
                width=28,
                height=26,
                fg_color=P.BG_INPUT,
                hover_color=P.BG_HOVER,
                text_color=P.TEXT_PRIMARY,
                command=lambda n=entry.name: self._move_bank(n, +1),
            ).pack(side="left", padx=2)

        if entry.guids_path and entry.guid_info.events:
            ctk.CTkButton(
                right,
                text=self._t("btn_guid_map"),
                width=58,
                height=26,
                fg_color=P.BG_INPUT,
                hover_color=P.BG_HOVER,
                text_color=P.ACCENT_BRIGHT,
                command=lambda e=entry: self._open_guid_wizard(e),
            ).pack(side="left", padx=(6, 2))

        ctk.CTkButton(
            right,
            text="✕",
            width=30,
            height=26,
            fg_color=P.BG_INPUT,
            hover_color=P.DANGER,
            text_color=P.TEXT_PRIMARY,
            command=lambda n=entry.name: self._on_delete_bank(n),
        ).pack(side="left", padx=(4, 0))

    def _on_profile_selected(self, label: str) -> None:
        self._selected_profile_key = self._profile_label_to_key.get(label, "default")
        self.refresh_banks()

    def _on_toggle_bank(self, bank_name: str, enabled: bool) -> None:
        banks = self._get_active_enabled_list()
        if enabled:
            if bank_name not in banks:
                banks.append(bank_name)
        else:
            banks = [b for b in banks if b != bank_name]
        self._set_active_enabled_list(banks)
        self.refresh_banks()

    def _move_bank(self, bank_name: str, delta: int) -> None:
        banks = self._get_active_enabled_list()
        if bank_name not in banks:
            return
        idx = banks.index(bank_name)
        new_idx = max(0, min(len(banks) - 1, idx + delta))
        if new_idx == idx:
            return
        banks.insert(new_idx, banks.pop(idx))
        self._set_active_enabled_list(banks)
        self.refresh_banks()

    def _on_delete_bank(self, bank_name: str) -> None:
        plugin_dir = self.app.get_active_plugin_data_dir()
        if not plugin_dir:
            return
        delete_bank(plugin_dir, bank_name)
        # Clean from default_banks, truck_profiles, and event_mapping
        self.app.plugin_config["default_banks"] = [
            b for b in self.app.plugin_config.get("default_banks", []) if b != bank_name
        ]
        for k in list(self.app.plugin_config.get("truck_profiles", {}).keys()):
            self.app.plugin_config["truck_profiles"][k] = [
                b for b in self.app.plugin_config["truck_profiles"][k] if b != bank_name
            ]
        self.app.plugin_config.get("event_mapping", {}).pop(bank_name, None)
        self.app.save_plugin_config_now()
        self.refresh_banks()

    def _open_guid_wizard(self, entry: BankEntry) -> None:
        existing = self.app.plugin_config.get("event_mapping", {}).get(entry.name, {})

        def _save_map(bname: str, mapping: dict[str, str]) -> None:
            em = self.app.plugin_config.setdefault("event_mapping", {})
            if mapping:
                em[bname] = mapping
            else:
                em.pop(bname, None)
            self.app.save_plugin_config_now()
            self.refresh_banks()

        GuidWizardModal(self.app, entry.guid_info, existing, self._t, _save_map)

    def _on_import_dialog(self) -> None:
        paths = filedialog.askopenfilenames(
            title=self._t("btn_import_files"),
            filetypes=[
                ("Sound Banks & Mods", "*.bank *.guids *.scs *.zip"),
                ("All Files", "*.*"),
            ],
        )
        if paths:
            self.app.handle_import_paths([Path(p) for p in paths])

    def _on_scan_workshop(self) -> None:
        mods = scan_steam_workshop(self.app.active_game)
        WorkshopScannerModal(
            self.app,
            self.app.active_game,
            mods,
            self._t,
            on_import=lambda files: self.app.handle_import_paths(files),
        )

    def _on_reload_banks(self) -> None:
        plugin_dir = self.app.get_active_plugin_data_dir()
        trigger_bank_reload(plugin_dir)
        self.refresh_banks()
        self.set_banner("Сигнал перезагрузки отправлен плагину (hot-reload ~1 сек).")

    def _on_open_folder(self) -> None:
        plugin_dir = self.app.get_active_plugin_data_dir()
        if not plugin_dir:
            return
        plugin_dir.mkdir(parents=True, exist_ok=True)
        try:
            if os.name == "nt":
                os.startfile(str(plugin_dir))  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", str(plugin_dir)])
        except Exception:
            pass

    def _save_stock_flags(self) -> None:
        self.app.settings.data["stock_replace_flags"] = {k: v.get() for k, v in self._stock_vars.items()}
        self.app.settings.save()

    def _get_custom_docs_dir(self) -> Path | None:
        raw = self.app.settings.data.get("custom_docs_paths", {}).get(self.app.active_game, "")
        return Path(raw) if raw else None

    def _on_pick_profiles_dir(self) -> None:
        chosen = filedialog.askdirectory(
            title=f"Выберите папку документов {self.app.active_game} (где лежат profiles / steam_profiles)"
        )
        if chosen:
            self.app.settings.data.setdefault("custom_docs_paths", {})[self.app.active_game] = chosen
            self.app.settings.save()
            self._lbl_stock_status.configure(text=f"Папка профилей: {chosen}", text_color=P.ACCENT_BRIGHT)

    def _on_apply_stock(self) -> None:
        self._save_stock_flags()
        flags = {k: v.get() for k, v in self._stock_vars.items()}
        res = apply_stock_sound_replacement(
            self.app.active_game, flags, custom_docs_dir=self._get_custom_docs_dir()
        )
        color = P.STATUS_ORANGE if (res.game_running or res.profiles_updated == 0) else P.STATUS_GREEN
        self._lbl_stock_status.configure(text=res.message, text_color=color)

    def _on_restore_stock(self) -> None:
        res = restore_stock_sounds(self.app.active_game, custom_docs_dir=self._get_custom_docs_dir())
        color = P.STATUS_ORANGE if res.game_running else P.ACCENT_BRIGHT
        self._lbl_stock_status.configure(text=res.message, text_color=color)

    def set_banner(self, text: str, is_error: bool = False) -> None:
        self._banner.configure(text=text, text_color=P.DANGER if is_error else P.ACCENT_BRIGHT)
