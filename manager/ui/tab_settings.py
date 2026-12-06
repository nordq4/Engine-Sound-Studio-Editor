"""Tab 4: Application Settings, 9-Language Live Localization, ETS2/ATS Paths & Behavior."""

from __future__ import annotations

from tkinter import filedialog

import customtkinter as ctk

from manager.core.autostart import set_windows_autostart
from manager.core.config_sync import install_or_update_plugin
from manager.core.steam_finder import detect_game_paths
from manager.ui import palette as P


class SettingsTab(ctk.CTkScrollableFrame):
    def __init__(self, master, app) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._lang_name_to_code: dict[str, str] = {}
        self._build_ui()

    def _t(self, key: str, **kwargs: object) -> str:
        return self.app.i18n.t(key, **kwargs)

    def _build_ui(self) -> None:
        # 1. Localization Card + Pro Mode switch
        c_lang = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=8, border_width=1, border_color=P.BORDER)
        c_lang.pack(fill="x", pady=(0, 10))

        lhdr = ctk.CTkFrame(c_lang, fg_color="transparent")
        lhdr.pack(fill="x", padx=14, pady=(12, 8))

        self._hdr_main = ctk.CTkLabel(
            lhdr, text="", font=ctk.CTkFont(size=15, weight="bold"), text_color=P.ACCENT_BRIGHT
        )
        self._hdr_main.pack(side="left")

        self._pro_var = ctk.BooleanVar(value=self.app.is_pro_mode())
        self._sw_pro = ctk.CTkSwitch(
            lhdr,
            text="Режим профи",
            variable=self._pro_var,
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=P.TEXT_MUTED,
            command=lambda: self.app.set_pro_mode(bool(self._pro_var.get())),
        )
        self._sw_pro.pack(side="right")

        lrow = ctk.CTkFrame(c_lang, fg_color="transparent")
        lrow.pack(fill="x", padx=14, pady=(0, 14))

        self._lbl_lang = ctk.CTkLabel(lrow, text="", width=200, anchor="w")
        self._lbl_lang.pack(side="left")

        langs = self.app.i18n.available_languages
        self._lang_name_to_code = {name: code for code, name in langs.items()}
        current_name = langs.get(self.app.i18n.language, "Русский")
        self._lang_var = ctk.StringVar(value=current_name)
        ctk.CTkOptionMenu(
            lrow,
            values=list(langs.values()),
            variable=self._lang_var,
            width=240,
            command=self._on_lang_changed,
        ).pack(side="left")

        # 2. Game Paths Card (ETS2 + ATS)
        c_paths = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=8, border_width=1, border_color=P.BORDER)
        c_paths.pack(fill="x", pady=(0, 10))

        phdr = ctk.CTkFrame(c_paths, fg_color="transparent")
        phdr.pack(fill="x", padx=14, pady=(12, 8))

        self._hdr_paths = ctk.CTkLabel(
            phdr, text="", font=ctk.CTkFont(size=14, weight="bold"), text_color=P.ACCENT_BRIGHT
        )
        self._hdr_paths.pack(side="left")

        self._btn_autodetect = ctk.CTkButton(phdr, text="", width=155, command=self._on_auto_detect)
        self._btn_autodetect.pack(side="right")

        self._path_entries: dict[str, ctk.CTkEntry] = {}
        self._browse_btns: dict[str, ctk.CTkButton] = {}
        self._install_btns: dict[str, ctk.CTkButton] = {}

        for game, title in (("ETS2", "Euro Truck Simulator 2:"), ("ATS", "American Truck Simulator:")):
            row = ctk.CTkFrame(c_paths, fg_color="transparent")
            row.pack(fill="x", padx=14, pady=5)

            ctk.CTkLabel(row, text=title, width=185, anchor="w").pack(side="left")
            entry = ctk.CTkEntry(row, placeholder_text=f"Путь к папке {game}...")
            entry.insert(0, self.app.settings.data.get("game_paths", {}).get(game, ""))
            entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
            entry.bind("<FocusOut>", lambda _e, g=game: self._save_path_entry(g))
            self._path_entries[game] = entry

            b_btn = ctk.CTkButton(
                row,
                text="",
                width=90,
                fg_color=P.BG_INPUT,
                hover_color=P.BG_HOVER,
                text_color=P.TEXT_PRIMARY,
                command=lambda g=game: self._on_browse_game(g),
            )
            b_btn.pack(side="left", padx=(0, 6))
            self._browse_btns[game] = b_btn

            inst_btn = ctk.CTkButton(
                row,
                text="DLL",
                width=70,
                command=lambda g=game: self._on_install_dll(g),
            )
            inst_btn.pack(side="left")
            self._install_btns[game] = inst_btn

        self._path_status_lbl = ctk.CTkLabel(c_paths, text="", font=ctk.CTkFont(size=11), text_color=P.TEXT_MUTED)
        self._path_status_lbl.pack(anchor="w", padx=14, pady=(4, 12))

        # 3. Behavior & Integration Toggles (core visible, extras in Pro Mode)
        c_beh = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=8, border_width=1, border_color=P.BORDER)
        c_beh.pack(fill="x", pady=(0, 10))

        self._hdr_beh = ctk.CTkLabel(
            c_beh, text="", font=ctk.CTkFont(size=14, weight="bold"), text_color=P.ACCENT_BRIGHT
        )
        self._hdr_beh.pack(anchor="w", padx=14, pady=(12, 8))

        sdata = self.app.settings.data
        self._var_autostart = ctk.BooleanVar(value=bool(sdata.get("autostart", False)))
        self._var_tray = ctk.BooleanVar(value=bool(sdata.get("minimize_to_tray", True)))
        self._var_autoupdate = ctk.BooleanVar(value=bool(sdata.get("auto_check_updates", True)))
        self._var_automute = ctk.BooleanVar(
            value=bool(self.app.plugin_config.get("auto_mute_pause_alttab", sdata.get("auto_mute_pause_alttab", True)))
        )
        self._var_toasts = ctk.BooleanVar(value=bool(sdata.get("notifications_enabled", True)))

        self._sw_automute = ctk.CTkSwitch(c_beh, text="", variable=self._var_automute, command=self._save_behavior)
        self._sw_automute.pack(anchor="w", padx=16, pady=6)

        # Always visible: keep running in background when window is closed (minimize to tray)
        self._sw_tray = ctk.CTkSwitch(c_beh, text="", variable=self._var_tray, command=self._save_behavior)
        self._sw_tray.pack(anchor="w", padx=16, pady=6)

        self._pro_beh_frame = ctk.CTkFrame(c_beh, fg_color="transparent")
        self._sw_toasts = ctk.CTkSwitch(self._pro_beh_frame, text="", variable=self._var_toasts, command=self._save_behavior)
        self._sw_autostart = ctk.CTkSwitch(self._pro_beh_frame, text="", variable=self._var_autostart, command=self._save_behavior)
        self._sw_autoupdate = ctk.CTkSwitch(self._pro_beh_frame, text="", variable=self._var_autoupdate, command=self._save_behavior)

        for sw in (self._sw_toasts, self._sw_autostart, self._sw_autoupdate):
            sw.pack(anchor="w", padx=16, pady=6)

        mrow = ctk.CTkFrame(self._pro_beh_frame, fg_color="transparent")
        mrow.pack(fill="x", padx=16, pady=(6, 4))
        self._btn_update_master = ctk.CTkButton(
            mrow,
            text="",
            width=410,
            height=30,
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.ACCENT_BRIGHT,
            command=self._on_replace_master_bank,
        )
        self._btn_update_master.pack(side="left")

        ctk.CTkFrame(c_beh, height=8, fg_color="transparent").pack()

        self.refresh_pro_mode()
        self.refresh_texts()

    def refresh_pro_mode(self) -> None:
        pro = self.app.is_pro_mode()
        self._pro_var.set(pro)
        if pro:
            self._pro_beh_frame.pack(fill="x")
        else:
            self._pro_beh_frame.pack_forget()

    def refresh_texts(self) -> None:
        self._sw_pro.configure(text=self._t("pro_mode"))
        self._hdr_main.configure(text=self._t("settings_title"))
        self._lbl_lang.configure(text=self._t("settings_lang"))
        self._hdr_paths.configure(text=self._t("settings_paths"))
        self._btn_autodetect.configure(text=f"🔍 {self._t('settings_auto_detect')}")
        for btn in self._browse_btns.values():
            btn.configure(text=self._t("settings_browse"))
        self._hdr_beh.configure(text=self._t("settings_behavior"))
        self._sw_autostart.configure(text=self._t("settings_autostart"))
        self._sw_tray.configure(text=self._t("settings_bg_tray"))
        self._sw_autoupdate.configure(text=self._t("settings_autoupdate"))
        self._sw_automute.configure(text=self._t("settings_automute"))
        self._sw_toasts.configure(text=self._t("settings_toasts"))
        self._btn_update_master.configure(text=self._t("btn_update_master_bank"))

    def _on_lang_changed(self, display_name: str) -> None:
        code = self._lang_name_to_code.get(display_name, "ru")
        self.app.settings.data["language"] = code
        self.app.settings.save()
        self.app.i18n.set_language(code)

    def _on_auto_detect(self) -> None:
        found = detect_game_paths()
        summary = []
        for game in ("ETS2", "ATS"):
            if found.get(game):
                p = str(found[game])
                self._path_entries[game].delete(0, "end")
                self._path_entries[game].insert(0, p)
                self.app.settings.set_game_path(game, p)
                summary.append(f"{game}: найдено")
            else:
                summary.append(f"{game}: не найдено")
        self._path_status_lbl.configure(text="  |  ".join(summary), text_color=P.ACCENT_BRIGHT)
        self.app.reload_active_game_state()

    def _on_browse_game(self, game: str) -> None:
        chosen = filedialog.askdirectory(title=f"Выберите корневую папку {game}")
        if chosen:
            self._path_entries[game].delete(0, "end")
            self._path_entries[game].insert(0, chosen)
            self.app.settings.set_game_path(game, chosen)
            self.app.reload_active_game_state()

    def _save_path_entry(self, game: str) -> None:
        val = self._path_entries[game].get().strip()
        self.app.settings.set_game_path(game, val)
        self.app.reload_active_game_state()

    def _on_install_dll(self, game: str) -> None:
        self._save_path_entry(game)
        gpath = self.app.settings.get_game_path(game)
        if not gpath:
            self._path_status_lbl.configure(text=f"Сначала укажите папку {game}.", text_color=P.STATUS_ORANGE)
            return
        ok, msg = install_or_update_plugin(gpath, game)
        self._path_status_lbl.configure(text=f"[{game}] {msg}", text_color=P.STATUS_GREEN if ok else P.DANGER)
        self.app.refresh_sidebar_status()

    def _save_behavior(self) -> None:
        sdata = self.app.settings.data
        autostart_val = bool(self._var_autostart.get())
        sdata["autostart"] = autostart_val
        sdata["minimize_to_tray"] = bool(self._var_tray.get())
        sdata["auto_check_updates"] = bool(self._var_autoupdate.get())
        sdata["auto_mute_pause_alttab"] = bool(self._var_automute.get())
        sdata["notifications_enabled"] = bool(self._var_toasts.get())
        self.app.settings.save()

        set_windows_autostart(autostart_val)

        # Sync auto-mute flag into plugin config.json so C++ DLL reacts within 1s
        self.app.plugin_config["auto_mute_pause_alttab"] = bool(self._var_automute.get())
        self.app.save_plugin_config_now()

    def _on_replace_master_bank(self) -> None:
        import shutil
        from pathlib import Path

        plugin_dir = self.app.get_active_plugin_data_dir()
        if not plugin_dir:
            self._path_status_lbl.configure(
                text=f"Сначала укажите путь к папке {self.app.active_game}.", text_color=P.STATUS_ORANGE
            )
            return
        chosen = filedialog.askopenfilename(
            title=f"Выберите новый master.bank для {self.app.active_game}",
            filetypes=[("FMOD Master Bank", "master.bank *.bank"), ("All Files", "*.*")],
        )
        if not chosen:
            return
        try:
            plugin_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(chosen), plugin_dir / "master.bank")
            self._path_status_lbl.configure(
                text=f"✓ [{self.app.active_game}] master.bank успешно обновлён!", text_color=P.STATUS_GREEN
            )
            self.app.refresh_sidebar_status()
        except OSError as exc:
            self._path_status_lbl.configure(text=f"Ошибка копирования master.bank: {exc}", text_color=P.DANGER)

