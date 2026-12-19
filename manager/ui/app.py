"""Main Frost Desktop Application Window for TS-Sound-Studio."""

from __future__ import annotations

import logging
import threading
import tkinter as tk
from pathlib import Path
from typing import Any

import customtkinter as ctk

from manager.core.audio_devices import AudioDevice, enumerate_output_devices
from manager.core.bank_manager import import_sound_files, read_clipboard_file_paths
from manager.core.config_sync import (
    AppSettingsStore,
    apply_remote_default_tuning_if_needed,
    check_dll_status,
    extract_tuning_snapshot,
    get_plugin_data_dir,
    install_or_update_plugin,
    load_plugin_config,
    read_runtime_status,
    save_plugin_config,
    trigger_bank_reload,
)
from manager.core.i18n import I18nManager
from manager.core.paths import get_assets_dir, has_admin_key
from manager.core.process_monitor import GameProcessMonitor
from manager.core.remote_data import RemoteDataService
from manager.core.shared_acoustics import close_live_control, push_live_control, read_shared_acoustics
from manager.core.tray_manager import SystemTrayManager, show_windows_toast
from manager.ui import palette as P
from manager.ui.modals import AdminMenuModal, GuidWizardModal
from manager.ui.tab_banks import BanksTab
from manager.ui.tab_catalog import CatalogTab
from manager.ui.tab_donate import DonateTab
from manager.ui.tab_feedback import FeedbackTab
from manager.ui.tab_launcher import LauncherTab
from manager.ui.tab_settings import SettingsTab
from manager.ui.tab_tuning import TuningTab
from manager.version import APP_NAME, APP_VERSION

logger = logging.getLogger(__name__)

# Optional Drag-and-Drop wrapper (tkinterdnd2)
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD  # type: ignore

    class _BaseWindow(ctk.CTk, TkinterDnD.DnDWrapper):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            try:
                self.TkdndVersion = TkinterDnD._require(self)
                self._dnd_available = True
            except Exception as exc:
                logger.info("tkinterdnd2 init fallback: %s", exc)
                self._dnd_available = False
except Exception:
    DND_FILES = None

    class _BaseWindow(ctk.CTk):  # type: ignore[no-redef]
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._dnd_available = False


class TSSoundStudioApp(_BaseWindow):
    def __init__(self, start_minimized: bool = False) -> None:
        ctk.set_appearance_mode("Dark")
        theme_path = get_assets_dir() / "theme_frost.json"
        if theme_path.exists():
            ctk.set_default_color_theme(str(theme_path))

        super().__init__()
        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry("1160x760")
        self.minsize(980, 660)
        self.configure(fg_color=P.BG_MAIN)

        icon_ico = get_assets_dir() / "icon.ico"
        if icon_ico.exists():
            try:
                self.iconbitmap(str(icon_ico))
            except Exception:
                pass

        P.apply_frost_window_effects(self, alpha=0.96)

        # Core services
        self.settings = AppSettingsStore()
        self.i18n = I18nManager(default_lang=self.settings.data.get("language", "ru"))
        self.i18n.subscribe(self._on_language_changed)
        self.remote_service = RemoteDataService()

        self.active_game: str = self.settings.data.get("active_game", "ETS2").upper()
        if self.active_game not in ("ETS2", "ATS"):
            self.active_game = "ETS2"

        self.plugin_config: dict[str, Any] = load_plugin_config(self.get_active_plugin_data_dir())
        if apply_remote_default_tuning_if_needed(self.plugin_config, self.settings.data, self.remote_service.data):
            self.settings.save()
            save_plugin_config(self.get_active_plugin_data_dir(), self.plugin_config)

        self.runtime_status: dict[str, Any] = read_runtime_status(self.get_active_plugin_data_dir())
        self._running_game: str | None = None
        self._audio_devices: list[AudioDevice] = []
        self._active_tab_key = "banks"

        # Layout & widgets
        self._nav_buttons: dict[str, ctk.CTkButton] = {}
        self._tabs: dict[str, Any] = {}
        self._build_layout()
        self._setup_dnd_and_shortcuts()

        # System tray & background game process monitor
        self.tray = SystemTrayManager(
            on_open=lambda: self.after(0, self.show_from_tray),
            on_toggle_mute=lambda: self.after(0, self.toggle_mute),
            on_toggle_dim=lambda: self.after(0, self.toggle_dim),
            on_exit=lambda: self.after(0, self.quit_app),
            label_getter=self.i18n.t,
        )
        self.tray.start()

        self.monitor = GameProcessMonitor(
            on_game_launched=lambda g: self.after(0, lambda: self._on_game_launched(g)),
            on_game_exited=lambda g: self.after(0, lambda: self._on_game_exited(g)),
            on_poll_tick=lambda g: self.after(0, lambda: self._on_monitor_tick(g)),
            interval_sec=0.25,
        )
        self.monitor.start()

        self.protocol("WM_DELETE_WINDOW", self._on_close_requested)

        # Async fetch remote catalog / partner links / default tuning & optional update check
        threading.Thread(target=self._startup_background_tasks, daemon=True).start()

        if start_minimized:
            self.withdraw()

    # ------------------------------------------------------------------ Helpers
    def get_active_plugin_data_dir(self) -> Path | None:
        gpath = self.settings.get_game_path(self.active_game)
        if not gpath:
            return None
        return get_plugin_data_dir(gpath)

    def save_plugin_config_now(self) -> None:
        save_plugin_config(self.get_active_plugin_data_dir(), self.plugin_config)

    def publish_current_tuning_as_global_defaults(self) -> int:
        """Save current Tuning tab values as remote_data.json default_tuning for all users (Admin only)."""
        cur_def = self.remote_service.data.get("default_tuning", {})
        next_rev = int(cur_def.get("revision", 0) or 0) + 1
        new_data = dict(self.remote_service.data)
        new_data["default_tuning"] = extract_tuning_snapshot(self.plugin_config, revision=next_rev)
        self.remote_service.save_remote_data(new_data)
        self.settings.data["applied_default_tuning_rev"] = next_rev
        self.settings.save()
        return next_rev

    # ------------------------------------------------------------------ UI Build
    def _build_layout(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # Top Mini-Bar (spans above content, anchored top-left with Audio Device + Mute + Quiet Mode)
        self._topbar = ctk.CTkFrame(self, fg_color=P.BG_SIDEBAR, height=52, corner_radius=0)
        self._topbar.grid(row=0, column=0, columnspan=2, sticky="ew")
        self._topbar.grid_propagate(False)

        # Left Mini-Menu: Audio Output Device + Mute + Quiet Mode
        self._lbl_device = ctk.CTkLabel(
            self._topbar, text="", font=ctk.CTkFont(size=12, weight="bold"), text_color=P.TEXT_MUTED
        )
        self._lbl_device.pack(side="left", padx=(14, 6), pady=10)

        self._device_var = ctk.StringVar(value="")
        self._device_menu = ctk.CTkOptionMenu(
            self._topbar,
            variable=self._device_var,
            values=["По умолчанию (Система)"],
            width=250,
            height=30,
            command=self._on_audio_device_selected,
        )
        self._device_menu.pack(side="left", padx=(0, 10), pady=10)

        self._btn_mute = ctk.CTkButton(
            self._topbar,
            text="",
            width=128,
            height=30,
            command=self.toggle_mute,
        )
        self._btn_mute.pack(side="left", padx=(0, 6), pady=10)

        self._btn_dim = ctk.CTkButton(
            self._topbar,
            text="",
            width=155,
            height=30,
            command=self.toggle_dim,
        )
        self._btn_dim.pack(side="left", padx=(0, 10), pady=10)

        # Right side of top bar: strict brand title + quick Check Updates button
        ctk.CTkLabel(
            self._topbar,
            text=f"{APP_NAME}  v{APP_VERSION}",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=P.TEXT_PRIMARY,
        ).pack(side="right", padx=(6, 16))

        self._update_download_url: str = ""
        self._btn_top_update = ctk.CTkButton(
            self._topbar,
            text="↻ Обновления",
            width=148,
            height=29,
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            border_width=1,
            border_color="#495361",
            text_color=P.TEXT_PRIMARY,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._on_top_update_clicked,
        )
        self._btn_top_update.pack(side="right", padx=(6, 4), pady=10)

        # Left Sidebar
        self._sidebar = ctk.CTkFrame(self, fg_color=P.BG_SIDEBAR, width=236, corner_radius=0)
        self._sidebar.grid(row=1, column=0, sticky="nsw")
        self._sidebar.grid_propagate(False)

        # Compact ETS2 / ATS Switcher at top of sidebar
        self._game_switcher = ctk.CTkSegmentedButton(
            self._sidebar,
            values=["ETS2", "ATS"],
            command=self._on_game_switched,
            height=34,
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        self._game_switcher.set(self.active_game)
        self._game_switcher.pack(fill="x", padx=14, pady=(14, 12))

        # Main Navigation Tabs (1..6)
        nav_items = [
            ("banks", "🔊", "nav_banks"),
            ("tuning", "🎚", "nav_tuning"),
            ("catalog", "📦", "nav_catalog"),
            ("settings", "⚙", "nav_settings"),
            ("launcher", "🚀", "nav_launcher"),
            ("feedback", "💬", "nav_feedback"),
        ]
        for key, icon, tkey in nav_items:
            btn = ctk.CTkButton(
                self._sidebar,
                text=f"  {icon}  {self.i18n.t(tkey)}",
                anchor="w",
                height=38,
                corner_radius=8,
                font=ctk.CTkFont(size=13),
                command=lambda k=key: self.select_tab(k),
            )
            btn.pack(fill="x", padx=12, pady=3)
            self._nav_buttons[key] = btn

        # Bottom of Sidebar: Live Status Widget (at very bottom) + compact Donate button right above it
        self._status_card = ctk.CTkFrame(
            self._sidebar, fg_color=P.BG_CARD, border_width=1, border_color=P.BORDER, corner_radius=10
        )
        self._status_card.pack(side="bottom", fill="x", padx=12, pady=(6, 12))

        self._status_dot_lbl = ctk.CTkLabel(
            self._status_card,
            text="●",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=P.STATUS_GREEN,
            wraplength=192,
            justify="left",
            anchor="w",
        )
        self._status_dot_lbl.pack(fill="x", padx=10, pady=(10, 4))

        self._status_detail_lbl = ctk.CTkLabel(
            self._status_card,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=P.TEXT_MUTED,
            wraplength=192,
            justify="left",
            anchor="w",
        )
        self._status_detail_lbl.pack(fill="x", padx=10, pady=(0, 8))

        self._btn_status_fix = ctk.CTkButton(
            self._status_card,
            text="",
            height=28,
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self._on_status_quick_fix,
        )
        # Shown dynamically when DLL update/install or reload is needed

        # Discreet, compact Donate button right above the status widget
        self._btn_donate = ctk.CTkButton(
            self._sidebar,
            text="",
            anchor="w",
            height=32,
            corner_radius=8,
            font=ctk.CTkFont(size=12),
            fg_color="transparent",
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_MUTED,
            command=lambda: self.select_tab("donate"),
        )
        self._btn_donate.pack(side="bottom", fill="x", padx=12, pady=(4, 4))
        self._nav_buttons["donate"] = self._btn_donate

        # Discreet Admin shortcut ONLY if admin.key exists locally
        if has_admin_key():
            ctk.CTkButton(
                self._sidebar,
                text="  🛠  Admin Editor",
                anchor="w",
                height=28,
                fg_color="transparent",
                hover_color=P.BG_HOVER,
                text_color=P.ACCENT,
                font=ctk.CTkFont(size=11),
                command=self.open_admin_menu,
            ).pack(side="bottom", fill="x", padx=12, pady=(0, 2))

        # Main Content Area
        self._content = ctk.CTkFrame(self, fg_color=P.BG_MAIN, corner_radius=0)
        self._content.grid(row=1, column=1, sticky="nsew", padx=14, pady=12)
        self._content.grid_columnconfigure(0, weight=1)
        self._content.grid_rowconfigure(0, weight=1)

        # Instantiate all 7 tabs
        self._tabs = {
            "banks": BanksTab(self._content, self),
            "tuning": TuningTab(self._content, self),
            "catalog": CatalogTab(self._content, self),
            "settings": SettingsTab(self._content, self),
            "launcher": LauncherTab(self._content, self),
            "feedback": FeedbackTab(self._content, self),
            "donate": DonateTab(self._content, self),
        }

        self.refresh_audio_devices()
        self.refresh_top_controls()
        self.refresh_sidebar_status()
        self._update_nav_texts()
        self.select_tab("banks")

    # ------------------------------------------------------------------ Shortcuts & DnD
    def _setup_dnd_and_shortcuts(self) -> None:
        # Ctrl+V: Paste copied files from Windows Explorer
        self.bind_all("<Control-v>", self._on_ctrl_v)
        self.bind_all("<Control-V>", self._on_ctrl_v)

        # Ctrl+Shift+A: Hidden Admin Menu
        self.bind_all("<Control-Shift-A>", lambda _e: self.open_admin_menu())
        self.bind_all("<Control-Shift-a>", lambda _e: self.open_admin_menu())

        # Drag-and-Drop onto main window
        if getattr(self, "_dnd_available", False) and DND_FILES is not None:
            try:
                self.drop_target_register(DND_FILES)  # type: ignore[attr-defined]
                self.dnd_bind("<<Drop>>", self._on_dnd_drop)  # type: ignore[attr-defined]
            except Exception as exc:
                logger.info("DnD registration skipped: %s", exc)

    def _on_ctrl_v(self, _event=None) -> None:
        # Don't intercept Ctrl+V when typing inside Entry or Textbox widgets!
        focused = self.focus_get()
        if isinstance(focused, (tk.Entry, tk.Text)):
            return
        files = read_clipboard_file_paths()
        if files:
            self.handle_import_paths(files)

    def _on_dnd_drop(self, event) -> None:
        try:
            raw_list = self.tk.splitlist(event.data)
            paths = [Path(p) for p in raw_list if p]
            if paths:
                self.handle_import_paths(paths)
        except Exception as exc:
            logger.warning("DnD drop parse error: %s", exc)

    def handle_import_paths(self, paths: list[Path]) -> None:
        plugin_dir = self.get_active_plugin_data_dir()
        if not plugin_dir:
            self._tabs["banks"].set_banner(self.i18n.t("banks_need_path"), is_error=True)
            return

        res = import_sound_files(paths, plugin_dir)
        self.select_tab("banks")
        self._tabs["banks"].refresh_banks()

        if res.errors:
            self._tabs["banks"].set_banner(" | ".join(res.errors), is_error=True)
        elif res.imported_banks:
            self._tabs["banks"].set_banner(self.i18n.t("banks_imported", banks=", ".join(res.imported_banks)))
        elif res.warnings:
            self._tabs["banks"].set_banner(" | ".join(res.warnings), is_error=False)

        # Open Non-Standard GUID Wizard automatically if non-standard / multi-engine bank detected!
        for ginfo in res.wizard_banks:
            existing = self.plugin_config.get("event_mapping", {}).get(ginfo.bank_name, {})

            def _save_map(bname: str, mapping: dict[str, str]) -> None:
                em = self.plugin_config.setdefault("event_mapping", {})
                if mapping:
                    em[bname] = mapping
                self.save_plugin_config_now()
                self._tabs["banks"].refresh_banks()

            GuidWizardModal(self, ginfo, existing, self.i18n.t, _save_map)

    # ------------------------------------------------------------------ Navigation & Language
    def select_tab(self, tab_key: str) -> None:
        self._active_tab_key = tab_key
        for k, frame in self._tabs.items():
            if k == tab_key:
                frame.grid(row=0, column=0, sticky="nsew")
            else:
                frame.grid_forget()

        for k, btn in self._nav_buttons.items():
            if k == tab_key:
                btn.configure(fg_color=P.ACCENT, hover_color=P.ACCENT_HOVER, text_color=P.TEXT_ON_ACCENT)
            else:
                btn.configure(
                    fg_color="transparent",
                    hover_color=P.BG_HOVER,
                    text_color=P.TEXT_MUTED if k == "donate" else P.TEXT_PRIMARY,
                )

    def _update_nav_texts(self) -> None:
        t = self.i18n.t
        self._lbl_device.configure(text=f"🎧 {t('audio_device')}:")
        mapping = [
            ("banks", "🔊", "nav_banks"),
            ("tuning", "🎚", "nav_tuning"),
            ("catalog", "📦", "nav_catalog"),
            ("settings", "⚙", "nav_settings"),
            ("launcher", "🚀", "nav_launcher"),
            ("feedback", "💬", "nav_feedback"),
            ("donate", "❄", "nav_donate"),
        ]
        for k, icon, tkey in mapping:
            if k in self._nav_buttons:
                self._nav_buttons[k].configure(text=f"  {icon}  {t(tkey)}")
        if not self._update_download_url:
            self._btn_top_update.configure(text=f"↻ {t('launcher_check_updates')}")

    def _on_language_changed(self, _lang_code: str) -> None:
        self._update_nav_texts()
        self.refresh_audio_devices()
        self.refresh_top_controls()
        self.refresh_sidebar_status()
        for tab in self._tabs.values():
            if hasattr(tab, "refresh_texts"):
                tab.refresh_texts()
        self.refresh_remote_driven_tabs()

    # ------------------------------------------------------------------ Top Controls & Audio Devices
    def refresh_audio_devices(self) -> None:
        self._audio_devices = enumerate_output_devices(self.runtime_status)
        default_label = self.i18n.t("device_default")
        values = [default_label] + [d.name for d in self._audio_devices if d.index >= 0]
        self._device_menu.configure(values=values)

        saved_name = self.plugin_config.get("audio_device", {}).get("name", "")
        if saved_name and saved_name in values:
            self._device_var.set(saved_name)
        else:
            self._device_var.set(default_label)

    def _on_audio_device_selected(self, chosen_name: str) -> None:
        default_label = self.i18n.t("device_default")
        if chosen_name == default_label:
            self.plugin_config["audio_device"] = {"index": -1, "name": ""}
        else:
            idx = -1
            for d in self._audio_devices:
                if d.name == chosen_name:
                    idx = d.index
                    break
            self.plugin_config["audio_device"] = {"index": idx, "name": chosen_name}
        self.save_plugin_config_now()

    def refresh_top_controls(self) -> None:
        muted = bool(self.plugin_config.get("plugin_muted", False))
        dimmed = bool(self.plugin_config.get("plugin_dimmed", False))
        mute_hk = self.plugin_config.get("mute_hotkey", "F8")
        dim_hk = self.plugin_config.get("dim_hotkey", "F9")

        if muted:
            self._btn_mute.configure(
                text=f"🔇 {self.i18n.t('btn_muted')} [{mute_hk}]",
                fg_color=P.DANGER,
                hover_color=P.DANGER_HOVER,
                text_color="#FFFFFF",
            )
        else:
            self._btn_mute.configure(
                text=f"🔊 {self.i18n.t('btn_mute')} [{mute_hk}]",
                fg_color=P.BG_INPUT,
                hover_color=P.BG_HOVER,
                text_color=P.TEXT_PRIMARY,
            )

        if dimmed:
            self._btn_dim.configure(
                text=f"🔉 {self.i18n.t('btn_dimmed')} [{dim_hk}]",
                fg_color=P.ACCENT,
                hover_color=P.ACCENT_HOVER,
                text_color=P.TEXT_ON_ACCENT,
            )
        else:
            self._btn_dim.configure(
                text=f"🔉 {self.i18n.t('btn_dim')} [{dim_hk}]",
                fg_color=P.BG_INPUT,
                hover_color=P.BG_HOVER,
                text_color=P.TEXT_PRIMARY,
            )

    def is_pro_mode(self) -> bool:
        return bool(self.settings.data.get("pro_mode", False))

    def set_pro_mode(self, enabled: bool) -> None:
        self.settings.data["pro_mode"] = bool(enabled)
        self.settings.save()
        for tab in self._tabs.values():
            if hasattr(tab, "refresh_pro_mode"):
                tab.refresh_pro_mode()

    def sync_stock_sounds_with_banks(self, apply_to_disk: bool = True) -> None:
        """Keep ETS2/ATS stock-sound replacement switches & config_local.cfg strictly in sync with active banks and Global Mute."""
        banks_tab = self._tabs.get("banks")
        if banks_tab is not None and hasattr(banks_tab, "sync_stock_with_active_banks"):
            banks_tab.sync_stock_with_active_banks(apply_to_disk=apply_to_disk)

    def toggle_mute(self) -> None:
        self.plugin_config["plugin_muted"] = not bool(self.plugin_config.get("plugin_muted", False))
        self.save_plugin_config_now()
        self.refresh_top_controls()
        self.sync_stock_sounds_with_banks(apply_to_disk=True)

    def toggle_dim(self) -> None:
        self.plugin_config["plugin_dimmed"] = not bool(self.plugin_config.get("plugin_dimmed", False))
        self.save_plugin_config_now()
        self.refresh_top_controls()

    # ------------------------------------------------------------------ Game Switching & Live Status
    def _on_game_switched(self, game: str) -> None:
        self.active_game = game.upper()
        self.settings.data["active_game"] = self.active_game
        self.settings.save()
        self.reload_active_game_state()

    def reload_active_game_state(self) -> None:
        plugin_dir = self.get_active_plugin_data_dir()
        self.plugin_config = load_plugin_config(plugin_dir)
        self.runtime_status = read_runtime_status(plugin_dir)
        self.refresh_audio_devices()
        self.refresh_top_controls()
        self._tabs["banks"].refresh_texts()
        self._tabs["tuning"].load_from_config()
        self.refresh_sidebar_status()

    def refresh_sidebar_status(self) -> None:
        game = self.active_game
        gpath = self.settings.get_game_path(game)
        dll_code, dll_detail = check_dll_status(gpath, game)
        rt = self.runtime_status

        if dll_code != "ok":
            self._status_dot_lbl.configure(
                text=f"🟠 {self.i18n.t('status_update_needed')}",
                text_color=P.STATUS_ORANGE,
            )
            self._status_detail_lbl.configure(text=dll_detail)
            self._btn_status_fix.configure(text=self.i18n.t("btn_fix_dll"))
            self._btn_status_fix.pack(fill="x", padx=10, pady=(0, 10))
            return

        if self._running_game == game:
            brand = str(rt.get("truck_brand") or "").strip()
            name = str(rt.get("truck_name") or "").strip()
            truck_str = f"{brand} {name}".strip() or str(rt.get("truck_id") or "")
            if truck_str:
                status_text = f"🔵 {self.i18n.t('status_connected', game=game, truck=truck_str)}"
            else:
                status_text = f"🔵 {self.i18n.t('status_running_waiting', game=game)}"

            banks = rt.get("loaded_banks", [])
            detail = f"Банки: {', '.join(banks[:2])}" if banks else "Ожидание банков..."
            self._status_dot_lbl.configure(text=status_text, text_color=P.STATUS_BLUE)
            self._status_detail_lbl.configure(text=detail)
            self._btn_status_fix.configure(text=f"↻ {self.i18n.t('btn_reload_banks')}")
            self._btn_status_fix.pack(fill="x", padx=10, pady=(0, 10))
        else:
            self._status_dot_lbl.configure(
                text=f"🟢 {self.i18n.t('status_ready', game=game)}",
                text_color=P.STATUS_GREEN,
            )
            banks = self.plugin_config.get("default_banks", [])
            self._status_detail_lbl.configure(
                text=f"Активных банков: {len(banks)}" if banks else "DLL готова к работе"
            )
            self._btn_status_fix.pack_forget()

    def _on_status_quick_fix(self) -> None:
        game = self.active_game
        gpath = self.settings.get_game_path(game)
        dll_code, _ = check_dll_status(gpath, game)
        if dll_code != "ok" and gpath:
            install_or_update_plugin(gpath, game)
        elif dll_code == "ok":
            trigger_bank_reload(self.get_active_plugin_data_dir())
        self.refresh_sidebar_status()

    # ------------------------------------------------------------------ Process Monitor Events
    def _on_game_launched(self, game: str) -> None:
        self._running_game = game
        if game != self.active_game:
            self.active_game = game
            self._game_switcher.set(game)
            self.reload_active_game_state()
        else:
            self.refresh_sidebar_status()
        push_live_control(self.plugin_config)

        # Windows bottom-right Toast notification on every new game launch
        toasts_on = bool(self.settings.data.get("notifications_enabled", True))
        if toasts_on:
            banks = self.plugin_config.get("default_banks", [])
            profile_label = ", ".join(banks) if banks else "Глобальный профиль"
            hotkey = self.plugin_config.get("mute_hotkey", "F8")
            show_windows_toast(
                f"{APP_NAME} — {game}",
                self.i18n.t("toast_launched", profile=profile_label, hotkey=hotkey),
                enabled=True,
            )

            conflicts = self._tabs["banks"].get_current_conflicts()
            if conflicts:
                cat_names = ", ".join(self.i18n.t(f"tag_{c}") for c in conflicts)
                show_windows_toast(
                    f"⚠️ {APP_NAME}",
                    self.i18n.t("toast_conflict", categories=cat_names),
                    enabled=True,
                )

    def _on_game_exited(self, _game: str) -> None:
        self._running_game = None
        self.runtime_status = {}
        self.refresh_sidebar_status()
        if "tuning" in self._tabs:
            self._tabs["tuning"].update_live_acoustics({})
        # Auto-clean any previously locked conflicting TS-FMOD DLLs & sync legacy config backups after game exits
        self.after(1500, self._post_game_exit_cleanup)

    def _post_game_exit_cleanup(self) -> None:
        threading.Thread(target=self._auto_sync_plugin_installations, daemon=True).start()
        self.sync_stock_sounds_with_banks(apply_to_disk=True)

    def _on_monitor_tick(self, running_game: str | None) -> None:
        self._running_game = running_game
        if running_game == self.active_game:
            rt = read_runtime_status(self.get_active_plugin_data_dir())
            shm = read_shared_acoustics()
            if shm and shm.get("connected"):
                rt = {**rt, **shm}
            if rt:
                prev_devs = self.runtime_status.get("output_devices")
                self.runtime_status = rt
                # Sync in-game Mute/Dim hotkey toggles back to top bar UI
                if "plugin_muted" in rt and bool(rt["plugin_muted"]) != bool(self.plugin_config.get("plugin_muted")):
                    self.plugin_config["plugin_muted"] = bool(rt["plugin_muted"])
                    self.refresh_top_controls()
                    self.sync_stock_sounds_with_banks(apply_to_disk=False)
                if "plugin_dimmed" in rt and bool(rt["plugin_dimmed"]) != bool(self.plugin_config.get("plugin_dimmed")):
                    self.plugin_config["plugin_dimmed"] = bool(rt["plugin_dimmed"])
                    self.refresh_top_controls()
                if rt.get("output_devices") and rt.get("output_devices") != prev_devs:
                    self.refresh_audio_devices()
                if "tuning" in self._tabs:
                    self._tabs["tuning"].update_live_acoustics(rt)
        self.refresh_sidebar_status()

    # ------------------------------------------------------------------ Admin Menu & Remote Refresh
    def open_admin_menu(self) -> None:
        def _on_saved(new_data: dict[str, Any]) -> None:
            self.remote_service.save_remote_data(new_data)
            self.refresh_remote_driven_tabs()

        AdminMenuModal(
            self,
            self.remote_service.data,
            self.i18n.t,
            _on_saved,
            current_plugin_config=self.plugin_config,
        )

    def refresh_remote_driven_tabs(self) -> None:
        if apply_remote_default_tuning_if_needed(self.plugin_config, self.settings.data, self.remote_service.data):
            self.settings.save()
            self.save_plugin_config_now()
            if "tuning" in self._tabs:
                self._tabs["tuning"].load_from_config()
        self._tabs["catalog"].render_cards()
        self._tabs["launcher"].render_remote_data()
        self._tabs["donate"].render_remote_data()

    def _on_top_update_clicked(self) -> None:
        if self._update_download_url:
            self.start_self_update(self._update_download_url, getattr(self, "_update_version", ""))
            return
        self._btn_top_update.configure(text="⏳ Проверка...", state="disabled")
        self._tabs["launcher"].check_updates_async()

    def start_self_update(self, url: str, version: str) -> None:
        """Download versioned Setup EXE directly into %TEMP%, launch it, and exit so upgrade overwrites cleanly."""
        if not url.lower().endswith(".exe"):
            import webbrowser

            webbrowser.open(url)
            return

        self._btn_top_update.configure(text="⏳ Загрузка 0%...", state="disabled")

        def _worker() -> None:
            import os
            import subprocess
            import webbrowser

            try:
                from manager.core.remote_data import download_installer_to_temp

                def _prog(pct: int) -> None:
                    self.after(0, lambda p=pct: self._btn_top_update.configure(text=f"⏳ Загрузка {p}%..."))

                exe_path, err = download_installer_to_temp(url, version, progress_cb=_prog)
                if exe_path and exe_path.exists():
                    def _launch() -> None:
                        try:
                            if os.name == "nt":
                                os.startfile(str(exe_path))  # type: ignore[attr-defined]
                            else:
                                subprocess.Popen([str(exe_path)])
                            self.after(300, self.quit_app)
                        except Exception:
                            webbrowser.open(url)
                            self._btn_top_update.configure(text=f"⬇ Обновить v{version}", state="normal")

                    self.after(0, _launch)
                else:
                    logger.warning("Direct update download failed (%s), falling back to browser", err)
                    webbrowser.open(url)
                    self.after(0, lambda: self._btn_top_update.configure(text=f"⬇ Обновить v{version}", state="normal"))
            except Exception as exc:
                logger.error("Unexpected self-update error: %s", exc)
                webbrowser.open(url)
                self.after(0, lambda: self._btn_top_update.configure(text=f"⬇ Обновить v{version}", state="normal"))

        threading.Thread(target=_worker, daemon=True).start()

    def apply_update_status(self, res: dict[str, Any]) -> None:
        self._btn_top_update.configure(state="normal")
        if res.get("ok") and res.get("has_update"):
            ver = str(res.get("latest_version") or "")
            self._update_version = ver
            self._update_download_url = str(res.get("download_url") or "")
            self._btn_top_update.configure(
                text=f"⬇ Обновить v{ver}",
                fg_color=P.ACCENT,
                hover_color=P.ACCENT_HOVER,
                border_color=P.ACCENT_BRIGHT,
                text_color=P.TEXT_ON_ACCENT,
            )
        elif res.get("ok"):
            self._update_version = ""
            self._update_download_url = ""
            self._btn_top_update.configure(
                text=f"✓ v{APP_VERSION}",
                fg_color="#243330",
                hover_color="#2C3F3B",
                border_color=P.STATUS_GREEN,
                text_color=P.STATUS_GREEN,
            )
            def _reset_btn() -> None:
                if not self._update_download_url:
                    self._btn_top_update.configure(
                        text=f"↻ {self.i18n.t('launcher_check_updates')}",
                        fg_color=P.BG_INPUT,
                        hover_color=P.BG_HOVER,
                        border_color="#495361",
                        text_color=P.TEXT_PRIMARY,
                    )

            self.after(4000, _reset_btn)
        else:
            self._btn_top_update.configure(
                text=f"↻ {self.i18n.t('launcher_check_updates')}",
                fg_color=P.BG_INPUT,
                hover_color=P.BG_HOVER,
                border_color=P.STATUS_ORANGE,
                text_color=P.STATUS_ORANGE,
            )

    def _auto_sync_plugin_installations(self) -> None:
        """Silently keep our ts-fmod-plugin.dll up-to-date and quarantine conflicting TS-FMOD DLLs when game is closed."""
        from manager.core.process_monitor import detect_running_game

        running = detect_running_game()
        changed = False
        for game in ("ETS2", "ATS"):
            if running == game:
                continue
            gpath = self.settings.get_game_path(game)
            if not gpath or not gpath.exists():
                continue
            dll_code, _ = check_dll_status(gpath, game)
            if dll_code in ("missing_dll", "outdated_dll", "missing_master", "conflict_dll"):
                ok, msg = install_or_update_plugin(gpath, game)
                if ok:
                    logger.info("Auto-synced %s plugin: %s", game, msg)
                    changed = True
        if changed:
            self.after(0, self.refresh_sidebar_status)

    def _startup_background_tasks(self) -> None:
        self._auto_sync_plugin_installations()
        fetched, _ = self.remote_service.fetch_remote()
        if fetched:
            self.after(0, self.refresh_remote_driven_tabs)
        if self.settings.data.get("auto_check_updates", True):
            self.after(1500, self._tabs["launcher"].check_updates_async)

    # ------------------------------------------------------------------ Tray & Lifecycle
    def _on_close_requested(self) -> None:
        if self.settings.data.get("minimize_to_tray", True):
            if self.tray._icon is None:
                self.tray.start()
            if self.tray._icon is not None:
                self.withdraw()
                return
        self.quit_app()

    def show_from_tray(self) -> None:
        self.deiconify()
        self.lift()
        self.focus_force()

    def quit_app(self) -> None:
        self.monitor.stop()
        self.tray.stop()
        close_live_control()
        try:
            self.destroy()
        except Exception:
            pass
