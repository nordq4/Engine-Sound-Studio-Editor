"""Tab 1: Strict Sound Banks Manager, Auto Stock Sound Sync, Pro Mode, and Effect Classifier."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from manager.core.bank_manager import BankEntry, auto_order_enabled_banks, delete_bank, list_plugin_banks
from manager.core.config_sync import trigger_bank_reload
from manager.core.game_sound_replacer import restore_stock_sounds
from manager.core.guid_parser import compute_stock_flags_for_banks, is_effects_only_bank_name, summarize_bank_scope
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
        # 1. Top Toolbar (Clean in standard mode, expanded in Pro Mode)
        self._toolbar = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=6, border_width=1, border_color=P.BORDER)
        self._toolbar.pack(fill="x", pady=(0, 8))

        self._btn_import = ctk.CTkButton(self._toolbar, text="", width=148, height=30, command=self._on_import_dialog)
        self._btn_import.pack(side="left", padx=(12, 6), pady=9)

        self._btn_reload = ctk.CTkButton(
            self._toolbar,
            text="",
            width=150,
            height=30,
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_PRIMARY,
            command=self._on_reload_banks,
        )
        self._btn_reload.pack(side="left", padx=6, pady=9)

        # Pro-only toolbar buttons
        self._btn_workshop = ctk.CTkButton(
            self._toolbar,
            text="",
            width=180,
            height=30,
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_PRIMARY,
            command=self._on_scan_workshop,
        )
        self._btn_open_dir = ctk.CTkButton(
            self._toolbar,
            text="",
            width=155,
            height=30,
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_PRIMARY,
            command=self._on_open_folder,
        )

        # Right side of toolbar: Pro Mode switch + discreet hint
        self._pro_var = ctk.BooleanVar(value=self.app.is_pro_mode())
        self._sw_pro = ctk.CTkSwitch(
            self._toolbar,
            text="Режим профи",
            variable=self._pro_var,
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=P.TEXT_MUTED,
            command=lambda: self.app.set_pro_mode(bool(self._pro_var.get())),
        )
        self._sw_pro.pack(side="right", padx=(8, 14), pady=9)

        self._lbl_pro_hint = ctk.CTkLabel(
            self._toolbar,
            text="Профили, Workshop и GUID — в «Режим профи»",
            font=ctk.CTkFont(size=11),
            text_color=P.TEXT_MUTED,
        )
        self._lbl_pro_hint.pack(side="right", padx=(6, 4), pady=9)

        # 2. Pro-only Per-Truck Profile Selector bar
        self._profile_bar = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=8, border_width=1, border_color=P.BORDER)

        self._lbl_profile = ctk.CTkLabel(self._profile_bar, text="", font=ctk.CTkFont(size=12, weight="bold"))
        self._lbl_profile.pack(side="left", padx=(14, 8), pady=8)

        self._profile_var = ctk.StringVar(value="")
        self._profile_menu = ctk.CTkOptionMenu(
            self._profile_bar,
            variable=self._profile_var,
            values=[""],
            width=285,
            height=28,
            command=self._on_profile_selected,
        )
        self._profile_menu.pack(side="left", padx=4, pady=8)

        self._drop_hint_lbl = ctk.CTkLabel(
            self._profile_bar,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=P.TEXT_MUTED,
        )
        self._drop_hint_lbl.pack(side="right", padx=14, pady=8)

        # Notification / Import feedback banner
        self._banner = ctk.CTkLabel(self, text="", font=ctk.CTkFont(size=11), text_color=P.ACCENT_BRIGHT, anchor="w")
        self._banner.pack(fill="x", padx=4, pady=(0, 4))

        # 3. Strict Scrollable Banks List
        self._banks_scroll = ctk.CTkScrollableFrame(
            self, fg_color=P.BG_CARD, corner_radius=8, border_width=1, border_color=P.BORDER
        )
        self._banks_scroll.pack(fill="both", expand=True, pady=(0, 8))

        # 4. Auto-Synced Stock Game Sound Replacement Block
        self._stock_card = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=8, border_width=1, border_color=P.BORDER)
        self._stock_card.pack(fill="x")

        header_row = ctk.CTkFrame(self._stock_card, fg_color="transparent")
        header_row.pack(fill="x", padx=14, pady=(10, 2))

        self._lbl_stock_title = ctk.CTkLabel(
            header_row, text="", font=ctk.CTkFont(size=13, weight="bold"), text_color=P.ACCENT_BRIGHT
        )
        self._lbl_stock_title.pack(side="left")

        self._lbl_stock_status = ctk.CTkLabel(header_row, text="", font=ctk.CTkFont(size=11), text_color=P.TEXT_MUTED)
        self._lbl_stock_status.pack(side="right")

        self._lbl_stock_desc = ctk.CTkLabel(
            self._stock_card, text="", font=ctk.CTkFont(size=11), text_color=P.TEXT_MUTED, anchor="w"
        )
        self._lbl_stock_desc.pack(fill="x", padx=14, pady=(0, 6))

        switches_row = ctk.CTkFrame(self._stock_card, fg_color="transparent")
        switches_row.pack(fill="x", padx=14, pady=(0, 6))

        flags = self.app.settings.data.get("stock_replace_flags", {})
        self._stock_vars: dict[str, ctk.BooleanVar] = {
            "engine_group": ctk.BooleanVar(value=bool(flags.get("engine_group", False))),
            "interior": ctk.BooleanVar(value=bool(flags.get("interior", False))),
            "environment": ctk.BooleanVar(value=bool(flags.get("environment", False))),
            "navigation": ctk.BooleanVar(value=bool(flags.get("navigation", False))),
        }
        self._stock_switches: dict[str, ctk.CTkSwitch] = {}
        for key in ("engine_group", "interior", "environment", "navigation"):
            sw = ctk.CTkSwitch(
                switches_row,
                text="",
                variable=self._stock_vars[key],
                command=self._on_manual_stock_switch,
            )
            sw.pack(side="left", padx=(0, 14))
            self._stock_switches[key] = sw

        actions_row = ctk.CTkFrame(self._stock_card, fg_color="transparent")
        actions_row.pack(fill="x", padx=14, pady=(0, 10))

        self._btn_apply_stock = ctk.CTkButton(
            actions_row,
            text="",
            width=125,
            height=28,
            command=self._on_apply_stock,
        )
        self._btn_apply_stock.pack(side="left")

        self._btn_restore_stock = ctk.CTkButton(
            actions_row,
            text="",
            width=190,
            height=28,
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_PRIMARY,
            command=self._on_restore_stock,
        )
        self._btn_restore_stock.pack(side="left", padx=(8, 0))

        self._btn_pick_docs = ctk.CTkButton(
            actions_row,
            text="📁 Папка профилей",
            width=145,
            height=28,
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_PRIMARY,
            command=self._on_pick_profiles_dir,
        )

        self.refresh_pro_mode()
        self.refresh_texts()

    def refresh_pro_mode(self) -> None:
        pro = self.app.is_pro_mode()
        self._pro_var.set(pro)

        if pro:
            self._lbl_pro_hint.pack_forget()
            self._btn_workshop.pack(side="left", padx=6, pady=9)
            self._btn_open_dir.pack(side="left", padx=6, pady=9)
            self._profile_bar.pack(fill="x", pady=(0, 8), after=self._toolbar)
            self._btn_pick_docs.pack(side="right", padx=(6, 0))
            for key in ("interior", "environment", "navigation"):
                if not self._stock_switches[key].winfo_manager():
                    self._stock_switches[key].pack(side="left", padx=(0, 14))
        else:
            self._btn_workshop.pack_forget()
            self._btn_open_dir.pack_forget()
            self._profile_bar.pack_forget()
            self._btn_pick_docs.pack_forget()
            self._lbl_pro_hint.pack(side="right", padx=(6, 4), pady=9)
            for key in ("interior", "environment", "navigation"):
                self._stock_switches[key].pack_forget()

        self.refresh_banks()

    def refresh_texts(self) -> None:
        self._sw_pro.configure(text=self._t("pro_mode"))
        if self.app.i18n.language == "ru":
            self._lbl_pro_hint.configure(text="Профили, Workshop и GUID — в «Режим профи»")
        else:
            self._lbl_pro_hint.configure(text=f"Profiles, Workshop & GUID → {self._t('pro_mode')}")
        self._btn_import.configure(text=f"+ {self._t('btn_import_files')}")
        self._btn_workshop.configure(text=f"Steam: {self._t('btn_scan_workshop')}")
        self._btn_reload.configure(text=f"↻ {self._t('btn_reload_banks')}")
        self._btn_open_dir.configure(text=f"📂 {self._t('btn_open_folder')}")
        self._lbl_profile.configure(text=self._t("profile_label"))
        self._drop_hint_lbl.configure(text=self._t("drop_hint"))

        self._lbl_stock_title.configure(text=self._t("stock_replace_title"))
        if self.app.i18n.language == "ru":
            self._lbl_stock_desc.configure(
                text=(
                    "Прямая замена через FMOD игры в реальном времени — ползунки громкости в настройках ETS2/ATS "
                    "НЕ глушатся в ноль и не трогаются! При выключении банков или Mute (F8) звук игры возвращается мгновенно."
                )
            )
        else:
            self._lbl_stock_desc.configure(
                text=(
                    "Direct live FMOD bus replacement — ETS2/ATS in-game volume sliders are NEVER zeroed or modified! "
                    "Disabling banks or toggling Mute (F8) restores stock game audio instantaneously."
                )
            )
        self._stock_switches["engine_group"].configure(text=self._t("cat_engine_group"))
        self._stock_switches["interior"].configure(text=self._t("cat_interior_fx"))
        self._stock_switches["environment"].configure(text=self._t("cat_environment"))
        self._stock_switches["navigation"].configure(text=self._t("cat_navigation"))
        self._btn_apply_stock.configure(text=self._t("btn_apply_replace"))
        self._btn_restore_stock.configure(text=self._t("btn_restore_stock"))
        self._btn_pick_docs.configure(text=f"📁 {self._t('btn_pick_profiles')}")

        self._refresh_profile_options()
        self.refresh_banks()

    def _refresh_profile_options(self) -> None:
        game = self.app.active_game
        all_label = self._t("profile_all")
        self._profile_label_to_key = {all_label: "default"}
        labels = [all_label]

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
                text=self._t("banks_need_path"),
                text_color=P.TEXT_MUTED,
            ).pack(pady=36)
            return

        enabled_list = self._get_active_enabled_list()
        self._bank_entries = list_plugin_banks(plugin_dir, enabled_list)

        if not self._bank_entries:
            ctk.CTkLabel(
                self._banks_scroll,
                text=f"{self._t('banks_empty')}\n{self._t('drop_hint')}",
                text_color=P.TEXT_MUTED,
                justify="center",
            ).pack(pady=40)
            return

        has_engine_active = any(e.enabled and e.guid_info.is_engine_bank for e in self._bank_entries)
        has_effects_active = any(e.enabled and e.guid_info.is_effects_only for e in self._bank_entries)
        self._is_layered_pair = has_engine_active and has_effects_active

        for idx, entry in enumerate(self._bank_entries):
            self._render_bank_card(entry, idx, len(enabled_list))

    def _render_bank_card(self, entry: BankEntry, _idx: int, enabled_count: int) -> None:
        is_conflict = bool(entry.conflicts)
        pro = self.app.is_pro_mode()

        if is_conflict:
            card_fg = P.CONFLICT_BG
            card_border = P.CONFLICT_BORDER
        elif entry.enabled:
            card_fg = "#22262D"
            card_border = "#485362"
        else:
            card_fg = "#1B1E23"
            card_border = "#2B303A"

        card = ctk.CTkFrame(
            self._banks_scroll,
            fg_color=card_fg,
            border_width=1,
            border_color=card_border,
            corner_radius=6,
        )
        card.pack(fill="x", padx=4, pady=3)

        # Left active toggle switch
        sw_var = ctk.BooleanVar(value=entry.enabled)
        sw = ctk.CTkSwitch(
            card,
            text="",
            width=42,
            variable=sw_var,
            command=lambda n=entry.name, v=sw_var: self._on_toggle_bank(n, v.get()),
        )
        sw.pack(side="left", padx=(12, 10), pady=10)

        # Middle strict typography: Bank Name on top, strict localized classification subtitle right underneath
        mid = ctk.CTkFrame(card, fg_color="transparent")
        mid.pack(side="left", fill="x", expand=True, pady=7)

        title_line = ctk.CTkFrame(mid, fg_color="transparent")
        title_line.pack(fill="x")

        ctk.CTkLabel(
            title_line,
            text=entry.name,
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=P.CONFLICT_TEXT if is_conflict else (P.TEXT_PRIMARY if entry.enabled else P.TEXT_MUTED),
            anchor="w",
        ).pack(side="left")

        status_badge = self._t("status_active") if entry.enabled else self._t("status_off")
        ctk.CTkLabel(
            title_line,
            text=status_badge,
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=P.STATUS_GREEN if entry.enabled else "#67707D",
        ).pack(side="left", padx=(10, 0))

        if is_conflict:
            cat_names = ", ".join(self._t(f"tag_{c}") for c in entry.conflicts)
            ctk.CTkLabel(
                title_line,
                text=f"  |  {self._t('conflict_badge', categories=cat_names)}",
                font=ctk.CTkFont(size=10, weight="bold"),
                text_color=P.CONFLICT_TEXT,
            ).pack(side="left", padx=(6, 0))
        elif entry.enabled and getattr(self, "_is_layered_pair", False):
            role_note = "Совместно: слой эффектов" if entry.guid_info.is_effects_only else "Совместно: двигатель"
            ctk.CTkLabel(
                title_line,
                text=f"  •  {role_note}",
                font=ctk.CTkFont(size=10),
                text_color=P.TEXT_MUTED,
            ).pack(side="left", padx=(6, 0))

        # Strict localized classification line directly beneath bank name
        scope_line = summarize_bank_scope(entry.guid_info, self._t)
        mapped = self.app.plugin_config.get("event_mapping", {}).get(entry.name)
        if mapped and not is_effects_only_bank_name(entry.name):
            scope_line += "  [Custom GUID]"

        ctk.CTkLabel(
            mid,
            text=scope_line,
            font=ctk.CTkFont(size=11),
            text_color="#A8B3C2" if entry.enabled else "#76808E",
            anchor="w",
        ).pack(fill="x", pady=(2, 0))

        # Right actions: Delete always available; Priority & GUID wizard shown in Pro Mode
        right = ctk.CTkFrame(card, fg_color="transparent")
        right.pack(side="right", padx=10, pady=8)

        if pro and entry.enabled and enabled_count > 1:
            ctk.CTkButton(
                right,
                text="▲",
                width=26,
                height=26,
                fg_color=P.BG_INPUT,
                hover_color=P.BG_HOVER,
                text_color=P.TEXT_PRIMARY,
                command=lambda n=entry.name: self._move_bank(n, -1),
            ).pack(side="left", padx=2)
            ctk.CTkButton(
                right,
                text="▼",
                width=26,
                height=26,
                fg_color=P.BG_INPUT,
                hover_color=P.BG_HOVER,
                text_color=P.TEXT_PRIMARY,
                command=lambda n=entry.name: self._move_bank(n, +1),
            ).pack(side="left", padx=2)

        if pro and entry.guids_path and entry.guid_info.events:
            ctk.CTkButton(
                right,
                text=self._t("btn_guid_map"),
                width=54,
                height=26,
                fg_color=P.BG_INPUT,
                hover_color=P.BG_HOVER,
                text_color=P.ACCENT_BRIGHT,
                command=lambda e=entry: self._open_guid_wizard(e),
            ).pack(side="left", padx=(4, 2))

        ctk.CTkButton(
            right,
            text="✕",
            width=28,
            height=26,
            fg_color=P.BG_INPUT,
            hover_color=P.DANGER,
            text_color=P.TEXT_PRIMARY,
            command=lambda n=entry.name: self._on_delete_bank(n),
        ).pack(side="left", padx=(4, 0))

    # ------------------------------------------------------------------ Auto Stock Sound Sync (Live FMOD — NO config_local.cfg zeroing!)
    def _restore_legacy_cfg_backups_if_any(self) -> int:
        """Auto-restore any leftover v3.3.0 config_local.cfg backups so ETS2 sliders are never left zeroed."""
        from manager.core.game_sound_replacer import (
            BACKUP_SUFFIX,
            JSON_BACKUP_SUFFIX,
            find_profile_config_files,
        )

        configs = find_profile_config_files(self.app.active_game, custom_docs_dir=self._get_custom_docs_dir())
        has_legacy = any(
            cfg.with_name(cfg.name + JSON_BACKUP_SUFFIX).exists()
            or cfg.with_name(cfg.name + BACKUP_SUFFIX).exists()
            for cfg in configs
        )
        if not has_legacy:
            return 0
        res = restore_stock_sounds(self.app.active_game, custom_docs_dir=self._get_custom_docs_dir())
        return res.profiles_updated

    def sync_stock_with_active_banks(self, apply_to_disk: bool = True) -> None:
        """Sync live FMOD stock-bus replacement with active banks & Global Mute — NEVER zeroes ETS2/ATS sliders!"""
        plugin_muted = bool(self.app.plugin_config.get("plugin_muted", False))
        enabled_infos = [e.guid_info for e in self._bank_entries if e.enabled]

        if apply_to_disk:
            self._restore_legacy_cfg_backups_if_any()

        if plugin_muted or not enabled_infos:
            flags = {
                "engine_group": False,
                "interior": False,
                "environment": False,
                "navigation": False,
            }
            for k, v in flags.items():
                self._stock_vars[k].set(v)
            self._save_stock_flags(save_plugin_cfg=apply_to_disk)

            reason = "Mute активен" if plugin_muted else "все банки выключены"
            self._lbl_stock_status.configure(
                text=f"✓ Стандартные звуки активны ({reason}) — настройки игры не трогались",
                text_color=P.ACCENT_BRIGHT,
            )
            return

        flags = compute_stock_flags_for_banks(enabled_infos)
        for k, v in flags.items():
            self._stock_vars[k].set(v)
        self._save_stock_flags(save_plugin_cfg=apply_to_disk)

        if any(flags.values()):
            self._lbl_stock_status.configure(
                text="✓ Прямая замена через FMOD активна (двигатель/выхлоп/турбина) — ползунки в ETS2/ATS не тронуты!",
                text_color=P.STATUS_GREEN,
            )
        else:
            self._lbl_stock_status.configure(
                text="✓ Стандартный двигатель игры не глушится (активны только банки эффектов)",
                text_color=P.ACCENT_BRIGHT,
            )

    # ------------------------------------------------------------------ Bank Actions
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

        # Auto-layer: keep Engine banks first and Effects-only banks second so both work together seamlessly!
        plugin_dir = self.app.get_active_plugin_data_dir()
        if plugin_dir and len(banks) > 1:
            banks = auto_order_enabled_banks(plugin_dir, banks)

        self._set_active_enabled_list(banks)
        self.refresh_banks()
        self.sync_stock_with_active_banks(apply_to_disk=True)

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
        self.sync_stock_with_active_banks(apply_to_disk=True)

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
        self.set_banner(self._t("banks_reload_sent"))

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

    def _save_stock_flags(self, save_plugin_cfg: bool = True) -> None:
        flags = {k: bool(v.get()) for k, v in self._stock_vars.items()}
        self.app.settings.data["stock_replace_flags"] = flags
        self.app.settings.save()
        self.app.plugin_config["stock_replace"] = dict(flags)
        if save_plugin_cfg:
            self.app.save_plugin_config_now()

    def _on_manual_stock_switch(self) -> None:
        self._save_stock_flags(save_plugin_cfg=True)
        flags = {k: v.get() for k, v in self._stock_vars.items()}
        if not any(flags.values()):
            self._on_restore_stock()
        else:
            self._on_apply_stock()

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
        self._save_stock_flags(save_plugin_cfg=True)
        flags = {k: v.get() for k, v in self._stock_vars.items()}
        if not any(flags.values()):
            self._on_restore_stock()
            return
        self._restore_legacy_cfg_backups_if_any()
        self._lbl_stock_status.configure(
            text="✓ Применено напрямую через FMOD плагина (без перезапуска игры и без обнуления настроек ETS2/ATS)!",
            text_color=P.STATUS_GREEN,
        )

    def _on_restore_stock(self) -> None:
        for v in self._stock_vars.values():
            v.set(False)
        self._save_stock_flags(save_plugin_cfg=True)
        restored = self._restore_legacy_cfg_backups_if_any()
        if restored > 0:
            self._lbl_stock_status.configure(
                text=f"✓ Прямая замена отключена, старые профили ({restored}) восстановлены.",
                text_color=P.ACCENT_BRIGHT,
            )
        else:
            self._lbl_stock_status.configure(
                text="✓ Стандартные звуки игры возвращены мгновенно (ползунки настроек игры не трогались).",
                text_color=P.ACCENT_BRIGHT,
            )

    def set_banner(self, text: str, is_error: bool = False) -> None:
        self._banner.configure(text=text, text_color=P.DANGER if is_error else P.ACCENT_BRIGHT)
