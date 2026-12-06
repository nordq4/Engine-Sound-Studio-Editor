"""Tab 2: Sound Settings, Coarser Stepped Sliders (0.5 dB / 5% / 100 Hz), Window Binds, Full 9-Language Localization & Pro Mode."""

from __future__ import annotations

import copy

import customtkinter as ctk

from manager.core.config_sync import DEFAULT_PLUGIN_CONFIG
from manager.core.game_sound_replacer import detect_window_keys_from_profiles
from manager.ui import palette as P

TK_KEYSYM_TO_VK_NAME = {
    "Prior": "PAGEUP",
    "Next": "PAGEDOWN",
    "Return": "ENTER",
    "Escape": "ESC",
    "bracketleft": "[",
    "bracketright": "]",
    "semicolon": ";",
    "apostrophe": "'",
    "comma": ",",
    "period": ".",
    "slash": "/",
    "backslash": "\\",
    "minus": "-",
    "equal": "=",
    "grave": "`",
}


class TuningTab(ctk.CTkScrollableFrame):
    def __init__(self, master, app) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._capturing_hotkey: str | None = None
        self._save_job = None

        self._sliders: dict[str, tuple[ctk.CTkSlider, ctk.CTkLabel, ctk.CTkLabel]] = {}
        self._build_ui()

    def _t(self, key: str, **kwargs: object) -> str:
        return self.app.i18n.t(key, **kwargs)

    def _add_slider_row(
        self,
        parent,
        key: str,
        from_: float,
        to: float,
        unit: str,
        is_percent: bool = True,
        step_digits: int = 0,
        step: float | None = None,
    ) -> None:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=4)

        lbl = ctk.CTkLabel(row, text="", width=275, anchor="w")
        lbl.pack(side="left")

        val_lbl = ctk.CTkLabel(row, text="", width=78, anchor="e", text_color=P.ACCENT_BRIGHT)
        val_lbl.pack(side="right")

        num_steps = int(round((to - from_) / step)) if (step and step > 0) else None

        def _on_move(val: float, k=key, vl=val_lbl, u=unit, pct=is_percent, digs=step_digits, st=step, f0=from_):
            snapped = round((val - f0) / st) * st + f0 if (st and st > 0) else val
            snapped = max(f0, min(to, snapped))
            if pct:
                vl.configure(text=f"{int(round(snapped * 100))}%")
            elif digs == 0:
                vl.configure(text=f"{int(round(snapped))} {u}")
            else:
                vl.configure(text=f"{snapped:+.1f} {u}" if u == "dB" else f"{snapped:.1f} {u}")
            self._on_value_changed(k, float(snapped))

        slider_kwargs: dict = {"from_": from_, "to": to, "command": _on_move}
        if num_steps and num_steps > 0:
            slider_kwargs["number_of_steps"] = num_steps
        slider = ctk.CTkSlider(row, **slider_kwargs)
        slider.pack(side="right", fill="x", expand=True, padx=(10, 10))
        self._sliders[key] = (slider, lbl, val_lbl)

    def _build_ui(self) -> None:
        # Top Mode Bar (Pro Mode Toggle)
        top_mode = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=8, border_width=1, border_color=P.BORDER)
        top_mode.pack(fill="x", pady=(0, 8))

        self._lbl_top_title = ctk.CTkLabel(
            top_mode,
            text="",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=P.TEXT_PRIMARY,
        )
        self._lbl_top_title.pack(side="left", padx=14, pady=8)

        self._pro_var = ctk.BooleanVar(value=self.app.is_pro_mode())
        self._sw_pro = ctk.CTkSwitch(
            top_mode,
            text="",
            variable=self._pro_var,
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=P.TEXT_MUTED,
            command=lambda: self.app.set_pro_mode(bool(self._pro_var.get())),
        )
        self._sw_pro.pack(side="right", padx=14, pady=8)

        # 1. Essential Volumes (clean 5% steps)
        c_basic = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=8, border_width=1, border_color=P.BORDER)
        c_basic.pack(fill="x", pady=(0, 10))
        self._hdr_basic = ctk.CTkLabel(c_basic, text="", font=ctk.CTkFont(size=14, weight="bold"), text_color=P.ACCENT_BRIGHT)
        self._hdr_basic.pack(anchor="w", padx=14, pady=(12, 6))

        for k in ("vol_master", "vol_engine", "vol_exhaust", "vol_turbo", "vol_interior", "vol_environment"):
            self._add_slider_row(c_basic, k, 0.0, 1.5, "%", is_percent=True, step=0.05)
        ctk.CTkFrame(c_basic, height=6, fg_color="transparent").pack()

        # 2. Hotkeys & Quiet Mode
        c_hot = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=8, border_width=1, border_color=P.BORDER)
        c_hot.pack(fill="x", pady=(0, 10))
        self._hdr_hotkeys = ctk.CTkLabel(c_hot, text="", font=ctk.CTkFont(size=14, weight="bold"), text_color=P.ACCENT_BRIGHT)
        self._hdr_hotkeys.pack(anchor="w", padx=14, pady=(12, 6))

        hk_row = ctk.CTkFrame(c_hot, fg_color="transparent")
        hk_row.pack(fill="x", padx=14, pady=6)

        self._lbl_hk_mute = ctk.CTkLabel(hk_row, text="")
        self._lbl_hk_mute.pack(side="left")
        self._btn_hk_mute = ctk.CTkButton(hk_row, text="F8", width=95, command=lambda: self._begin_capture("mute_hotkey"))
        self._btn_hk_mute.pack(side="left", padx=(8, 24))

        self._lbl_hk_dim = ctk.CTkLabel(hk_row, text="")
        self._lbl_hk_dim.pack(side="left")
        self._btn_hk_dim = ctk.CTkButton(hk_row, text="F9", width=95, command=lambda: self._begin_capture("dim_hotkey"))
        self._btn_hk_dim.pack(side="left", padx=8)

        self._add_slider_row(c_hot, "dim_percent", 20.0, 80.0, "%", is_percent=False, step_digits=0, step=5.0)
        ctk.CTkFrame(c_hot, height=6, fg_color="transparent").pack()

        # 3. Cabin Acoustics, Window Muffling & Bass EQ (BOTH switches OFF by default; coarse clean steps!)
        self._c_dsp = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=8, border_width=1, border_color=P.BORDER)
        self._c_dsp.pack(fill="x", pady=(0, 10))
        self._hdr_dsp = ctk.CTkLabel(self._c_dsp, text="", font=ctk.CTkFont(size=14, weight="bold"), text_color=P.ACCENT_BRIGHT)
        self._hdr_dsp.pack(anchor="w", padx=14, pady=(12, 6))

        # Prominent, immediately eye-catching Window Open/Close Keybinds sub-card
        win_box = ctk.CTkFrame(
            self._c_dsp,
            fg_color="#1E2B38",
            border_width=1,
            border_color=P.ACCENT,
            corner_radius=8,
        )
        win_box.pack(fill="x", padx=14, pady=(2, 10))

        whdr = ctk.CTkFrame(win_box, fg_color="transparent")
        whdr.pack(fill="x", padx=12, pady=(8, 4))

        self._lbl_win_title = ctk.CTkLabel(
            whdr,
            text="",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=P.ACCENT_BRIGHT,
        )
        self._lbl_win_title.pack(side="left")

        self._btn_detect_win_keys = ctk.CTkButton(
            whdr,
            text="",
            width=155,
            height=28,
            command=self._on_detect_window_keys,
        )
        self._btn_detect_win_keys.pack(side="right")

        wrow = ctk.CTkFrame(win_box, fg_color="transparent")
        wrow.pack(fill="x", padx=12, pady=(2, 4))

        self._lbl_win_open = ctk.CTkLabel(wrow, text="", font=ctk.CTkFont(size=12, weight="bold"))
        self._lbl_win_open.pack(side="left")
        self._btn_win_open = ctk.CTkButton(
            wrow,
            text="—",
            width=84,
            height=30,
            fg_color="#2A3A4C",
            hover_color="#354A60",
            border_width=1,
            border_color=P.ACCENT,
            text_color=P.ACCENT_BRIGHT,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=lambda: self._begin_capture("dsp.window_left_open_key"),
        )
        self._btn_win_open.pack(side="left", padx=(6, 16))

        self._lbl_win_close = ctk.CTkLabel(wrow, text="", font=ctk.CTkFont(size=12, weight="bold"))
        self._lbl_win_close.pack(side="left")
        self._btn_win_close = ctk.CTkButton(
            wrow,
            text="—",
            width=84,
            height=30,
            fg_color="#2A3A4C",
            hover_color="#354A60",
            border_width=1,
            border_color=P.ACCENT,
            text_color=P.ACCENT_BRIGHT,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=lambda: self._begin_capture("dsp.window_left_close_key"),
        )
        self._btn_win_close.pack(side="left", padx=(6, 16))

        self._lbl_win_toggle = ctk.CTkLabel(wrow, text="", font=ctk.CTkFont(size=12))
        self._lbl_win_toggle.pack(side="left")
        self._btn_win_toggle = ctk.CTkButton(
            wrow,
            text="—",
            width=84,
            height=30,
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            border_width=1,
            border_color="#49596B",
            text_color=P.TEXT_PRIMARY,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=lambda: self._begin_capture("dsp.window_toggle_key"),
        )
        self._btn_win_toggle.pack(side="left", padx=(6, 0))

        self._win_keys_hint = ctk.CTkLabel(
            win_box,
            text="",
            font=ctk.CTkFont(size=11),
            text_color="#A8B8C8",
            anchor="w",
        )
        self._win_keys_hint.pack(fill="x", padx=12, pady=(2, 2))

        self._lbl_live_acoustics = ctk.CTkLabel(
            win_box,
            text="",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=P.TEXT_MUTED,
            anchor="w",
        )
        self._lbl_live_acoustics.pack(fill="x", padx=12, pady=(0, 8))

        # Both switches OFF by default
        self._dsp_enable_var = ctk.BooleanVar(value=False)
        self._sw_dsp_enable = ctk.CTkSwitch(
            self._c_dsp, text="", variable=self._dsp_enable_var, command=self._on_dsp_toggle
        )
        self._sw_dsp_enable.pack(anchor="w", padx=14, pady=(2, 6))

        self._cam_track_var = ctk.BooleanVar(value=False)
        self._sw_cam_track = ctk.CTkSwitch(
            self._c_dsp,
            text="",
            variable=self._cam_track_var,
            command=self._on_cam_track_toggle,
        )
        self._sw_cam_track.pack(anchor="w", padx=14, pady=(0, 8))

        # Coarse, crisp stepped sliders (5% muffle, 50 Hz closed, 500 Hz open, 0.5 dB bass!)
        self._add_slider_row(self._c_dsp, "dsp_muffle_strength", 0.0, 1.0, "%", is_percent=True, step=0.05)
        self._add_slider_row(self._c_dsp, "dsp_cabin_muffle_hz", 250.0, 4000.0, "Hz", is_percent=False, step_digits=0, step=50.0)
        self._add_slider_row(self._c_dsp, "dsp_open_window_hz", 3000.0, 20000.0, "Hz", is_percent=False, step_digits=0, step=500.0)
        self._add_slider_row(self._c_dsp, "dsp_bass_gain", -6.0, 12.0, "dB", is_percent=False, step_digits=1, step=0.5)

        # Pro-only DSP extras inside the same card
        self._pro_dsp_frame = ctk.CTkFrame(self._c_dsp, fg_color="transparent")
        self._add_slider_row(self._pro_dsp_frame, "dsp_crossover", 80.0, 400.0, "Hz", is_percent=False, step_digits=0, step=10.0)
        self._add_slider_row(self._pro_dsp_frame, "dsp_window_preview", -0.1, 1.0, "", is_percent=False, step_digits=1, step=0.1)

        ctk.CTkFrame(self._c_dsp, height=6, fg_color="transparent").pack()

        # 4. Pro-only Additional Channels (Brakes, Warnings, Navigation)
        self._c_cab = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=8, border_width=1, border_color=P.BORDER)
        self._hdr_cabin = ctk.CTkLabel(self._c_cab, text="", font=ctk.CTkFont(size=14, weight="bold"), text_color=P.ACCENT_BRIGHT)
        self._hdr_cabin.pack(anchor="w", padx=14, pady=(12, 6))

        for k in ("vol_brakes", "vol_warnings", "vol_navigation"):
            self._add_slider_row(self._c_cab, k, 0.0, 1.5, "%", is_percent=True, step=0.05)
        ctk.CTkFrame(self._c_cab, height=6, fg_color="transparent").pack()

        # 5. Pro-only User Presets & Reset Defaults
        self._c_pre = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=8, border_width=1, border_color=P.BORDER)
        self._hdr_presets = ctk.CTkLabel(self._c_pre, text="", font=ctk.CTkFont(size=14, weight="bold"), text_color=P.ACCENT_BRIGHT)
        self._hdr_presets.pack(anchor="w", padx=14, pady=(12, 6))

        prow = ctk.CTkFrame(self._c_pre, fg_color="transparent")
        prow.pack(fill="x", padx=14, pady=(0, 12))

        self._preset_var = ctk.StringVar(value="")
        self._preset_menu = ctk.CTkOptionMenu(
            prow, variable=self._preset_var, values=["—"], width=190, command=self._on_apply_preset
        )
        self._preset_menu.pack(side="left", padx=(0, 8))

        self._preset_name_entry = ctk.CTkEntry(prow, placeholder_text="Preset...", width=160)
        self._preset_name_entry.pack(side="left", padx=(0, 8))

        self._btn_save_preset = ctk.CTkButton(prow, text="", width=125, command=self._on_save_preset)
        self._btn_save_preset.pack(side="left", padx=4)

        self._btn_del_preset = ctk.CTkButton(
            prow,
            text="",
            width=115,
            fg_color=P.BG_INPUT,
            hover_color=P.DANGER,
            text_color=P.TEXT_PRIMARY,
            command=self._on_delete_preset,
        )
        self._btn_del_preset.pack(side="left", padx=4)

        self._btn_reset = ctk.CTkButton(
            prow,
            text="",
            width=165,
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_PRIMARY,
            command=self._on_reset_defaults,
        )
        self._btn_reset.pack(side="right")

        self.refresh_pro_mode()
        self.refresh_texts()
        self.load_from_config()

    def refresh_pro_mode(self) -> None:
        pro = self.app.is_pro_mode()
        self._pro_var.set(pro)
        if pro:
            self._pro_dsp_frame.pack(fill="x")
            self._c_cab.pack(fill="x", pady=(0, 10))
            self._c_pre.pack(fill="x", pady=(0, 10))
        else:
            self._pro_dsp_frame.pack_forget()
            self._c_cab.pack_forget()
            self._c_pre.pack_forget()

    def refresh_texts(self) -> None:
        self._lbl_top_title.configure(text=self._t("tuning_header"))
        self._sw_pro.configure(text=self._t("pro_mode"))
        self._hdr_basic.configure(text=self._t("tuning_basic"))
        self._hdr_hotkeys.configure(text=self._t("tuning_hotkeys"))
        self._hdr_dsp.configure(text=self._t("tuning_dsp"))
        self._hdr_cabin.configure(text=f"{self._t('tuning_cabin')} ({self._t('pro_mode')})")
        self._hdr_presets.configure(text=self._t("presets_title"))

        self._lbl_hk_mute.configure(text=self._t("hotkey_mute"))
        self._lbl_hk_dim.configure(text=self._t("hotkey_dim"))

        self._lbl_win_title.configure(text=self._t("win_keys_title"))
        self._btn_detect_win_keys.configure(text=self._t("win_keys_detect"))
        self._lbl_win_open.configure(text=self._t("win_key_open"))
        self._lbl_win_close.configure(text=self._t("win_key_close"))
        self._lbl_win_toggle.configure(text=self._t("win_key_toggle"))
        self._win_keys_hint.configure(text=self._t("win_keys_hint"))

        self._sw_dsp_enable.configure(text=self._t("dsp_enable"))
        self._sw_cam_track.configure(text=self._t("dsp_cam_track"))

        label_keys = {
            "vol_master": "vol_master",
            "vol_engine": "vol_engine",
            "vol_exhaust": "vol_exhaust",
            "vol_turbo": "vol_turbo",
            "dim_percent": "dim_amount",
            "dsp_muffle_strength": "dsp_muffle_strength",
            "dsp_cabin_muffle_hz": "dsp_closed_hz",
            "dsp_open_window_hz": "dsp_open_hz",
            "dsp_bass_gain": "dsp_bass_gain",
            "dsp_crossover": "dsp_crossover",
            "dsp_window_preview": "dsp_window_preview",
            "vol_brakes": "vol_brakes",
            "vol_interior": "vol_interior",
            "vol_warnings": "vol_warnings",
            "vol_navigation": "vol_navigation",
            "vol_environment": "vol_environment",
        }
        for k, lk in label_keys.items():
            if k in self._sliders:
                self._sliders[k][1].configure(text=self._t(lk))

        self._btn_save_preset.configure(text=self._t("btn_save_preset"))
        self._btn_del_preset.configure(text=self._t("btn_delete_preset"))
        self._btn_reset.configure(text=self._t("btn_reset_defaults"))

        # Refresh "Auto" value label on preview slider
        wo = float(self.app.plugin_config.get("dsp", {}).get("window_open_override", -1.0))
        if wo < 0 and "dsp_window_preview" in self._sliders:
            self._sliders["dsp_window_preview"][2].configure(text=self._t("dsp_auto"))

    def load_from_config(self) -> None:
        cfg = self.app.plugin_config
        vols = cfg.get("volumes", {})
        dsp = cfg.get("dsp", {})

        def _set(key: str, value: float, text: str) -> None:
            slider, _, vlbl = self._sliders[key]
            slider.set(value)
            vlbl.configure(text=text)

        for vkey in ("master", "engine", "exhaust", "turbo", "brakes", "interior", "warnings", "navigation", "environment"):
            val = float(vols.get(vkey, 0.45 if vkey == "environment" else 0.75))
            _set(f"vol_{vkey}", val, f"{int(round(val * 100))}%")

        dim_pct = float(cfg.get("dim_percent", 60.0))
        _set("dim_percent", dim_pct, f"{int(round(dim_pct))} %")

        self._btn_hk_mute.configure(text=str(cfg.get("mute_hotkey", "F8")))
        self._btn_hk_dim.configure(text=str(cfg.get("dim_hotkey", "F9")))

        self._dsp_enable_var.set(bool(dsp.get("enabled", False)))
        self._cam_track_var.set(bool(dsp.get("camera_tracking", False)))

        ms = float(dsp.get("muffle_strength", 0.80))
        _set("dsp_muffle_strength", ms, f"{int(round(ms * 100))}%")
        cm = float(dsp.get("cabin_muffle_hz", 750.0))
        cm = max(250.0, min(4000.0, cm))
        _set("dsp_cabin_muffle_hz", cm, f"{int(round(cm))} Hz")
        ow = float(dsp.get("open_window_hz", 18000.0))
        _set("dsp_open_window_hz", ow, f"{int(round(ow))} Hz")
        bg = float(dsp.get("bass_gain_db", 0.0))
        _set("dsp_bass_gain", bg, f"{bg:+.1f} dB")
        cx = float(dsp.get("low_crossover_hz", 180.0))
        _set("dsp_crossover", cx, f"{int(round(cx))} Hz")
        wo = float(dsp.get("window_open_override", -1.0))
        _set("dsp_window_preview", -0.1 if wo < 0 else wo, self._t("dsp_auto") if wo < 0 else f"{int(round(wo * 100))}%")

        self._btn_win_open.configure(text=str(dsp.get("window_left_open_key") or "—"))
        self._btn_win_close.configure(text=str(dsp.get("window_left_close_key") or "—"))
        self._btn_win_toggle.configure(text=str(dsp.get("window_toggle_key") or "—"))

        self._refresh_presets_menu()
        self.update_live_acoustics(getattr(self.app, "runtime_status", {}))

    def update_live_acoustics(self, rt: dict | None) -> None:
        """Display live camera mode, window openness, and active Butterworth cutoff from runtime_status.json."""
        dsp = self.app.plugin_config.get("dsp", {})
        acoustics_on = bool(dsp.get("enabled", False)) or bool(dsp.get("camera_tracking", False))
        if not acoustics_on:
            self._lbl_live_acoustics.configure(
                text="● Акустика выкл. — включите переключатели ниже для муфлинга окон и камер",
                text_color=P.STATUS_ORANGE,
            )
            return

        if not rt or not rt.get("connected"):
            self._lbl_live_acoustics.configure(
                text="● Акустика готова (ожидание игры...)",
                text_color=P.TEXT_MUTED,
            )
            return

        cam_mode = int(rt.get("camera_mode", 2 if rt.get("camera_outside") else 1))
        cam_names = {
            0: "#0 Свободная",
            1: "#1 Кабина",
            2: "#2 Преследование",
            3: "#3 Сверху",
            4: "#4 Крыша",
            5: "#5 Выглянуть",
            6: "#6 Бампер",
            7: "#7 Колесо",
            8: "#8 Кино",
        }
        cam_label = cam_names.get(cam_mode, f"#{cam_mode}")
        win_pct = int(round(max(float(rt.get("wnd_left", 0.0)), float(rt.get("wnd_right", 0.0))) * 100))
        cutoff = int(round(float(rt.get("muffle_cutoff_hz", dsp.get("cabin_muffle_hz", 750.0)))))
        self._lbl_live_acoustics.configure(
            text=f"● LIVE: {cam_label}  |  Окно: {win_pct}%  |  Срез: {cutoff} Hz",
            text_color=P.STATUS_GREEN if cam_mode != 1 or win_pct > 5 else P.ACCENT_BRIGHT,
        )

    def _on_value_changed(self, key: str, value: float) -> None:
        cfg = self.app.plugin_config
        if key.startswith("vol_"):
            cfg.setdefault("volumes", {})[key[4:]] = round(value, 2)
        elif key == "dim_percent":
            cfg["dim_percent"] = round(value, 0)
        elif key == "dsp_muffle_strength":
            cfg.setdefault("dsp", {})["muffle_strength"] = round(value, 2)
        elif key == "dsp_cabin_muffle_hz":
            cfg.setdefault("dsp", {})["cabin_muffle_hz"] = round(value, 0)
        elif key == "dsp_open_window_hz":
            cfg.setdefault("dsp", {})["open_window_hz"] = round(value, 0)
        elif key == "dsp_bass_gain":
            cfg.setdefault("dsp", {})["bass_gain_db"] = round(value * 2.0) / 2.0
        elif key == "dsp_crossover":
            cfg.setdefault("dsp", {})["low_crossover_hz"] = round(value, 0)
        elif key == "dsp_window_preview":
            ov = -1.0 if value < 0.0 else round(value, 1)
            cfg.setdefault("dsp", {})["window_open_override"] = ov
            self._sliders[key][2].configure(text=self._t("dsp_auto") if ov < 0 else f"{int(round(ov * 100))}%")

        self._schedule_save()

    def _on_dsp_toggle(self) -> None:
        self.app.plugin_config.setdefault("dsp", {})["enabled"] = bool(self._dsp_enable_var.get())
        self.update_live_acoustics(getattr(self.app, "runtime_status", {}))
        self._schedule_save()

    def _on_cam_track_toggle(self) -> None:
        self.app.plugin_config.setdefault("dsp", {})["camera_tracking"] = bool(self._cam_track_var.get())
        self.update_live_acoustics(getattr(self.app, "runtime_status", {}))
        self._schedule_save()

    def _on_detect_window_keys(self) -> None:
        found = detect_window_keys_from_profiles(self.app.active_game)
        if not found:
            self._win_keys_hint.configure(
                text=f"controls.sii ({self.app.active_game}): not found — bind manually above.",
                text_color=P.STATUS_ORANGE,
            )
            return
        dsp = self.app.plugin_config.setdefault("dsp", {})
        dsp.update(found)
        self.app.save_plugin_config_now()
        self.load_from_config()
        summary = ", ".join(f"{v}" for v in found.values())
        self._win_keys_hint.configure(
            text=f"✓ {self.app.active_game} controls.sii: {summary}",
            text_color=P.STATUS_GREEN,
        )

    def _schedule_save(self) -> None:
        if self._save_job is not None:
            self.after_cancel(self._save_job)
        self._save_job = self.after(220, self._commit_save)

    def _commit_save(self) -> None:
        self._save_job = None
        self.app.save_plugin_config_now()

    def _get_hotkey_button(self, config_key: str):
        return {
            "mute_hotkey": self._btn_hk_mute,
            "dim_hotkey": self._btn_hk_dim,
            "dsp.window_left_open_key": self._btn_win_open,
            "dsp.window_left_close_key": self._btn_win_close,
            "dsp.window_toggle_key": self._btn_win_toggle,
        }.get(config_key)

    def _begin_capture(self, config_key: str) -> None:
        self._capturing_hotkey = config_key
        btn = self._get_hotkey_button(config_key)
        if btn is not None:
            btn.configure(text=self._t("hotkey_press"))
        self.app.bind("<KeyPress>", self._on_hotkey_captured, add="+")

    def _on_hotkey_captured(self, event) -> None:
        if not self._capturing_hotkey:
            return
        keysym = str(event.keysym)
        if keysym in ("Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R"):
            return
        vk_name = TK_KEYSYM_TO_VK_NAME.get(keysym, keysym.upper())
        target = self._capturing_hotkey
        self._capturing_hotkey = None

        if target.startswith("dsp."):
            subkey = target[4:]
            self.app.plugin_config.setdefault("dsp", {})[subkey] = "" if vk_name == "ESC" else vk_name
        else:
            if vk_name != "ESC":
                self.app.plugin_config[target] = vk_name

        self.app.save_plugin_config_now()
        self.load_from_config()
        self.app.refresh_top_controls()

    def _refresh_presets_menu(self) -> None:
        names = sorted(self.app.settings.presets.keys())
        if not names:
            self._preset_menu.configure(values=["—"])
            self._preset_var.set("—")
        else:
            self._preset_menu.configure(values=names)
            if self._preset_var.get() not in names:
                self._preset_var.set(names[0])

    def _on_save_preset(self) -> None:
        name = self._preset_name_entry.get().strip()
        if not name:
            return
        self.app.settings.presets[name] = {
            "volumes": copy.deepcopy(self.app.plugin_config.get("volumes", {})),
            "dsp": copy.deepcopy(self.app.plugin_config.get("dsp", {})),
            "dim_percent": self.app.plugin_config.get("dim_percent", 60.0),
        }
        self.app.settings.save_presets()
        self._preset_name_entry.delete(0, "end")
        self._refresh_presets_menu()
        self._preset_var.set(name)

    def _on_apply_preset(self, name: str) -> None:
        preset = self.app.settings.presets.get(name)
        if not preset:
            return
        self.app.plugin_config["volumes"] = copy.deepcopy(preset["volumes"])
        self.app.plugin_config["dsp"] = copy.deepcopy(preset["dsp"])
        self.app.plugin_config["dim_percent"] = preset.get("dim_percent", 60.0)
        self.app.save_plugin_config_now()
        self.load_from_config()

    def _on_delete_preset(self) -> None:
        name = self._preset_var.get()
        if name in self.app.settings.presets:
            del self.app.settings.presets[name]
            self.app.settings.save_presets()
            self._refresh_presets_menu()

    def _on_reset_defaults(self) -> None:
        self.app.plugin_config["volumes"] = copy.deepcopy(DEFAULT_PLUGIN_CONFIG["volumes"])
        self.app.plugin_config["dsp"] = copy.deepcopy(DEFAULT_PLUGIN_CONFIG["dsp"])
        self.app.plugin_config["dim_percent"] = DEFAULT_PLUGIN_CONFIG["dim_percent"]
        self.app.plugin_config["mute_hotkey"] = DEFAULT_PLUGIN_CONFIG["mute_hotkey"]
        self.app.plugin_config["dim_hotkey"] = DEFAULT_PLUGIN_CONFIG["dim_hotkey"]
        self.app.save_plugin_config_now()
        self.load_from_config()
        self.app.refresh_top_controls()
