"""Tab 2: Clean, Strict Sound Tuning — Simple Window Muffling + Bass in Standard Mode; Full Mixer & Keybinds in Pro Mode."""

from __future__ import annotations

import copy
import os

import customtkinter as ctk

from manager.core.config_sync import apply_remote_default_tuning_if_needed
from manager.core.paths import has_admin_key
from manager.core.shared_acoustics import push_live_control
from manager.ui import palette as P

# Hardware Windows Virtual-Key code mapping (works on Russian, English, or ANY keyboard layout — never produces '??'!)
WIN_VK_TO_NAME: dict[int, str] = {
    0x08: "BACKSPACE",
    0x09: "TAB",
    0x0D: "ENTER",
    0x1B: "ESC",
    0x20: "SPACE",
    0x21: "PAGEUP",
    0x22: "PAGEDOWN",
    0x23: "END",
    0x24: "HOME",
    0x25: "LEFT",
    0x26: "UP",
    0x27: "RIGHT",
    0x28: "DOWN",
    0x2D: "INSERT",
    0x2E: "DELETE",
    0x6A: "MULTIPLY",
    0x6B: "ADD",
    0x6D: "SUBTRACT",
    0x6E: "DECIMAL",
    0x6F: "DIVIDE",
    0xBA: ";",
    0xBB: "=",
    0xBC: ",",
    0xBD: "-",
    0xBE: ".",
    0xBF: "/",
    0xC0: "`",
    0xDB: "[",
    0xDC: "\\",
    0xDD: "]",
    0xDE: "'",
}
for _i in range(10):
    WIN_VK_TO_NAME[0x30 + _i] = str(_i)
    WIN_VK_TO_NAME[0x60 + _i] = f"NUMPAD{_i}"
for _i in range(26):
    WIN_VK_TO_NAME[0x41 + _i] = chr(ord("A") + _i)
for _i in range(1, 25):
    WIN_VK_TO_NAME[0x6F + _i] = f"F{_i}"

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

    def _forward_scroll_from_slider(self, event) -> str:
        """Redirect mouse-wheel over sliders to scroll the page — sliders NEVER move on accidental wheel scroll!"""
        canvas = getattr(self, "_parent_canvas", None)
        if canvas is not None:
            if getattr(event, "num", None) == 4:
                canvas.yview_scroll(-3, "units")
            elif getattr(event, "num", None) == 5:
                canvas.yview_scroll(3, "units")
            elif getattr(event, "delta", 0):
                steps = -1 if event.delta > 0 else 1
                canvas.yview_scroll(steps * 3, "units")
        return "break"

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

        lbl = ctk.CTkLabel(row, text="", width=275, anchor="w", text_color=P.TEXT_PRIMARY)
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

        slider_kwargs: dict = {
            "from_": from_,
            "to": to,
            "height": 14,
            "command": _on_move,
        }
        if num_steps and num_steps > 0:
            slider_kwargs["number_of_steps"] = num_steps
        slider = ctk.CTkSlider(row, **slider_kwargs)
        slider.pack(side="right", fill="x", expand=True, padx=(10, 10))

        # Completely block mouse-wheel from accidentally altering sliders!
        for widget in (slider, getattr(slider, "_canvas", None)):
            if widget is not None:
                widget.bind("<MouseWheel>", self._forward_scroll_from_slider)
                widget.bind("<Button-4>", self._forward_scroll_from_slider)
                widget.bind("<Button-5>", self._forward_scroll_from_slider)

        self._sliders[key] = (slider, lbl, val_lbl)

    def _build_ui(self) -> None:
        # Top Mode Bar (Clean title + subtle Pro Mode note + Pro Mode switch)
        top_mode = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=6, border_width=1, border_color=P.BORDER)
        top_mode.pack(fill="x", pady=(0, 8))

        self._lbl_top_title = ctk.CTkLabel(
            top_mode,
            text="",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=P.TEXT_PRIMARY,
        )
        self._lbl_top_title.pack(side="left", padx=(14, 10), pady=8)

        self._lbl_pro_note = ctk.CTkLabel(
            top_mode,
            text="Полный микшер и тонкие настройки — в «Режим профи»",
            font=ctk.CTkFont(size=11),
            text_color=P.TEXT_MUTED,
        )
        self._lbl_pro_note.pack(side="left", pady=8)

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

        # Admin-only quick button to publish current Tuning tab settings as defaults for ALL users
        self._btn_save_global_defaults = None
        if has_admin_key():
            self._btn_save_global_defaults = ctk.CTkButton(
                top_mode,
                text="★ По умолчанию для всех",
                height=28,
                width=190,
                fg_color=P.BG_INPUT,
                hover_color=P.ACCENT,
                border_width=1,
                border_color=P.STATUS_ORANGE,
                text_color=P.STATUS_ORANGE,
                font=ctk.CTkFont(size=11, weight="bold"),
                command=self._on_save_global_defaults,
            )
            self._btn_save_global_defaults.pack(side="right", padx=(6, 4), pady=8)

        # ======================================================================
        # CARD 1 (ALWAYS VISIBLE): Clean Window & Camera Muffling (Simple ON/OFF)
        # ======================================================================
        self._c_dsp = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=6, border_width=1, border_color=P.BORDER)
        self._c_dsp.pack(fill="x", pady=(0, 10))

        self._hdr_dsp = ctk.CTkLabel(
            self._c_dsp, text="Муфлинг окон и камер", font=ctk.CTkFont(size=14, weight="bold"), text_color=P.ACCENT_BRIGHT
        )
        self._hdr_dsp.pack(anchor="w", padx=14, pady=(12, 6))

        # Single clean master switch (OFF by default)
        self._dsp_enable_var = ctk.BooleanVar(value=False)
        self._sw_dsp_enable = ctk.CTkSwitch(
            self._c_dsp,
            text="Включить реалистичный муфлинг окон и камер",
            variable=self._dsp_enable_var,
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self._on_dsp_toggle,
        )
        self._sw_dsp_enable.pack(anchor="w", padx=14, pady=(2, 4))

        # Helpful concise hint explaining direct ETS2/ATS memory tracking + bass-preserving Butterworth LPF
        self._lbl_muffle_tip = ctk.CTkLabel(
            self._c_dsp,
            text=(
                "Положение стёкол (Л/П 0–100%), выглядывание и камеры читаются C++ плагином напрямую из памяти игры "
                "(работает с клавиатурой, рулём, геймпадом и мышкой без биндов). "
                "Внутренние FMOD-параметры зафиксированы на чистый сырой звук (без «жестянки»); "
                "в закрытой кабине работает мягкий Butterworth LPF (Q=0.707) + басовая полка 105 Hz, при открытии — Bypass 22000 Hz."
            ),
            font=ctk.CTkFont(size=11),
            text_color=P.TEXT_MUTED,
            wraplength=760,
            justify="left",
            anchor="w",
        )
        self._lbl_muffle_tip.pack(fill="x", padx=14, pady=(0, 8))

        # Compact, strict graphite LIVE status strip (display-only readout via Shared Memory)
        status_strip = ctk.CTkFrame(
            self._c_dsp, fg_color=P.BG_SIDEBAR, corner_radius=5, border_width=1, border_color=P.BORDER
        )
        status_strip.pack(fill="x", padx=14, pady=(0, 10))

        self._lbl_live_acoustics = ctk.CTkLabel(
            status_strip,
            text="",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=P.TEXT_MUTED,
            anchor="w",
        )
        self._lbl_live_acoustics.pack(fill="x", padx=10, pady=6)

        # Core 4 real-time window-acoustics sliders (applied every telemetry_frame via Shared Memory + config.json)
        self._add_slider_row(self._c_dsp, "vol_environment", 0.25, 1.00, "%", is_percent=True, step=0.05)
        self._add_slider_row(self._c_dsp, "dsp_cabin_muffle_hz", 400.0, 6000.0, "Hz", is_percent=False, step_digits=0, step=50.0)
        self._add_slider_row(self._c_dsp, "dsp_open_window_hz", 8000.0, 22000.0, "Hz", is_percent=False, step_digits=0, step=500.0)
        self._add_slider_row(self._c_dsp, "dsp_muffle_strength", 0.0, 1.0, "%", is_percent=True, step=0.05)

        # Pro-only fine camera switch (hidden in Standard Mode!)
        self._pro_dsp_frame = ctk.CTkFrame(self._c_dsp, fg_color="transparent")

        self._cam_track_var = ctk.BooleanVar(value=False)
        self._sw_cam_track = ctk.CTkSwitch(
            self._pro_dsp_frame,
            text="",
            variable=self._cam_track_var,
            command=self._on_cam_track_toggle,
        )
        self._sw_cam_track.pack(anchor="w", padx=14, pady=(8, 4))

        ctk.CTkFrame(self._c_dsp, height=8, fg_color="transparent").pack()

        # ======================================================================
        # CARD 2 (ALWAYS VISIBLE): Optional Bass Boost (0.0 dB = bypassed)
        # ======================================================================
        self._c_bass = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=6, border_width=1, border_color=P.BORDER)
        self._c_bass.pack(fill="x", pady=(0, 10))

        self._hdr_bass = ctk.CTkLabel(
            self._c_bass, text="Усиление баса (опционально)", font=ctk.CTkFont(size=14, weight="bold"), text_color=P.ACCENT_BRIGHT
        )
        self._hdr_bass.pack(anchor="w", padx=14, pady=(12, 4))

        self._add_slider_row(self._c_bass, "dsp_bass_gain", -6.0, 12.0, "dB", is_percent=False, step_digits=1, step=0.5)

        self._pro_bass_frame = ctk.CTkFrame(self._c_bass, fg_color="transparent")
        self._add_slider_row(self._pro_bass_frame, "dsp_crossover", 80.0, 400.0, "Hz", is_percent=False, step_digits=0, step=10.0)

        ctk.CTkFrame(self._c_bass, height=8, fg_color="transparent").pack()

        # ======================================================================
        # PRO-ONLY CARDS: Full Channel Volume Mixer, Hotkeys, Presets
        # ======================================================================
        self._c_basic = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=6, border_width=1, border_color=P.BORDER)
        self._hdr_basic = ctk.CTkLabel(self._c_basic, text="", font=ctk.CTkFont(size=14, weight="bold"), text_color=P.ACCENT_BRIGHT)
        self._hdr_basic.pack(anchor="w", padx=14, pady=(12, 6))

        for k in ("vol_master", "vol_engine", "vol_exhaust", "vol_turbo", "vol_interior", "vol_brakes", "vol_warnings", "vol_navigation"):
            self._add_slider_row(self._c_basic, k, 0.0, 1.5, "%", is_percent=True, step=0.05)
        ctk.CTkFrame(self._c_basic, height=6, fg_color="transparent").pack()

        self._c_hot = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=6, border_width=1, border_color=P.BORDER)
        self._hdr_hotkeys = ctk.CTkLabel(self._c_hot, text="", font=ctk.CTkFont(size=14, weight="bold"), text_color=P.ACCENT_BRIGHT)
        self._hdr_hotkeys.pack(anchor="w", padx=14, pady=(12, 6))

        hk_row = ctk.CTkFrame(self._c_hot, fg_color="transparent")
        hk_row.pack(fill="x", padx=14, pady=6)

        self._lbl_hk_mute = ctk.CTkLabel(hk_row, text="")
        self._lbl_hk_mute.pack(side="left")
        self._btn_hk_mute = ctk.CTkButton(
            hk_row, text="F8", width=90, fg_color=P.BG_INPUT, hover_color=P.BG_HOVER, text_color=P.TEXT_PRIMARY,
            command=lambda: self._begin_capture("mute_hotkey"),
        )
        self._btn_hk_mute.pack(side="left", padx=(8, 22))

        self._lbl_hk_dim = ctk.CTkLabel(hk_row, text="")
        self._lbl_hk_dim.pack(side="left")
        self._btn_hk_dim = ctk.CTkButton(
            hk_row, text="F9", width=90, fg_color=P.BG_INPUT, hover_color=P.BG_HOVER, text_color=P.TEXT_PRIMARY,
            command=lambda: self._begin_capture("dim_hotkey"),
        )
        self._btn_hk_dim.pack(side="left", padx=8)

        self._add_slider_row(self._c_hot, "dim_percent", 20.0, 80.0, "%", is_percent=False, step_digits=0, step=5.0)
        ctk.CTkFrame(self._c_hot, height=6, fg_color="transparent").pack()

        self._c_pre = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=6, border_width=1, border_color=P.BORDER)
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

        self._btn_save_preset = ctk.CTkButton(prow, text="", width=120, command=self._on_save_preset)
        self._btn_save_preset.pack(side="left", padx=4)

        self._btn_del_preset = ctk.CTkButton(
            prow,
            text="",
            width=110,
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
            self._pro_bass_frame.pack(fill="x")
            self._c_basic.pack(fill="x", pady=(0, 10))
            self._c_hot.pack(fill="x", pady=(0, 10))
            self._c_pre.pack(fill="x", pady=(0, 10))
        else:
            self._pro_dsp_frame.pack_forget()
            self._pro_bass_frame.pack_forget()
            self._c_basic.pack_forget()
            self._c_hot.pack_forget()
            self._c_pre.pack_forget()

    def refresh_texts(self) -> None:
        self._lbl_top_title.configure(text=self._t("tuning_header"))
        self._sw_pro.configure(text=self._t("pro_mode"))
        self._hdr_basic.configure(text=f"{self._t('tuning_basic')} ({self._t('pro_mode')})")
        self._hdr_hotkeys.configure(text=f"{self._t('tuning_hotkeys')} ({self._t('pro_mode')})")
        self._hdr_presets.configure(text=self._t("presets_title"))

        self._lbl_hk_mute.configure(text=self._t("hotkey_mute"))
        self._lbl_hk_dim.configure(text=self._t("hotkey_dim"))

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
            "vol_brakes": "vol_brakes",
            "vol_interior": "vol_interior",
            "vol_warnings": "vol_warnings",
            "vol_navigation": "vol_navigation",
            "vol_environment": "vol_environment",
        }
        for k, lk in label_keys.items():
            if k in self._sliders:
                self._sliders[k][1].configure(text=self._t(lk))

        # Make the primary window-volume label crystal clear in Russian
        if self.app.i18n.language == "ru":
            self._sliders["vol_environment"][1].configure(text="Громкость в закрытой кабине")
            self._lbl_pro_note.configure(text="Полный микшер и тонкие настройки — в «Режим профи»")
        else:
            self._lbl_pro_note.configure(text=f"Full mixer & presets → {self._t('pro_mode')}")

        self._btn_save_preset.configure(text=self._t("btn_save_preset"))
        self._btn_del_preset.configure(text=self._t("btn_delete_preset"))
        self._btn_reset.configure(text=self._t("btn_reset_defaults"))

    def load_from_config(self) -> None:
        cfg = self.app.plugin_config
        vols = cfg.get("volumes", {})
        dsp = cfg.get("dsp", {})

        def _set(key: str, value: float, text: str) -> None:
            if key not in self._sliders:
                return
            slider, _, vlbl = self._sliders[key]
            slider.set(value)
            vlbl.configure(text=text)

        for vkey in ("master", "engine", "exhaust", "turbo", "brakes", "interior", "warnings", "navigation"):
            val = float(vols.get(vkey, 0.75))
            _set(f"vol_{vkey}", max(0.0, min(1.5, val)), f"{int(round(val * 100))}%")

        env_val = max(0.25, min(1.00, float(vols.get("environment", 0.60))))
        _set("vol_environment", env_val, f"{int(round(env_val * 100))}%")

        dim_pct = float(cfg.get("dim_percent", 60.0))
        _set("dim_percent", max(20.0, min(80.0, dim_pct)), f"{int(round(dim_pct))} %")

        self._btn_hk_mute.configure(text=str(cfg.get("mute_hotkey", "F8")))
        self._btn_hk_dim.configure(text=str(cfg.get("dim_hotkey", "F9")))

        self._dsp_enable_var.set(bool(dsp.get("enabled", False)))
        self._cam_track_var.set(bool(dsp.get("camera_tracking", False)))

        ms = max(0.0, min(1.0, float(dsp.get("muffle_strength", 1.00))))
        _set("dsp_muffle_strength", ms, f"{int(round(ms * 100))}%")
        cm = max(400.0, min(6000.0, float(dsp.get("cabin_muffle_hz", 2000.0))))
        _set("dsp_cabin_muffle_hz", cm, f"{int(round(cm))} Hz")
        ow = max(8000.0, min(22000.0, float(dsp.get("open_window_hz", 22000.0))))
        _set("dsp_open_window_hz", ow, f"{int(round(ow))} Hz")
        bg = max(-6.0, min(12.0, float(dsp.get("bass_gain_db", 0.0))))
        _set("dsp_bass_gain", bg, f"{bg:+.1f} dB")
        cx = max(80.0, min(400.0, float(dsp.get("low_crossover_hz", 180.0))))
        _set("dsp_crossover", cx, f"{int(round(cx))} Hz")

        self._refresh_presets_menu()
        self.update_live_acoustics(getattr(self.app, "runtime_status", {}))

    def update_live_acoustics(self, rt: dict | None) -> None:
        """Display live C++ acoustics state (via Shared Memory / runtime_status) — display-only."""
        dsp = self.app.plugin_config.get("dsp", {})
        acoustics_on = bool(dsp.get("enabled", False)) or bool(dsp.get("camera_tracking", False))

        if not rt or not rt.get("connected"):
            if not acoustics_on:
                self._lbl_live_acoustics.configure(
                    text="● Муфлинг выключен (Bypass — чистый звук)  |  Окна: Л 0% | П 0% | Камера: —",
                    text_color=P.TEXT_MUTED,
                )
            else:
                self._lbl_live_acoustics.configure(
                    text="● Включено (ожидание подключения к ETS2 / ATS...)",
                    text_color=P.ACCENT_BRIGHT,
                )
            return

        wl = max(0.0, min(1.0, float(rt.get("wnd_left", 0.0))))
        wr = max(0.0, min(1.0, float(rt.get("wnd_right", 0.0))))
        cab_out = max(0.0, min(1.0, float(rt.get("cabin_out", 1.0 if rt.get("is_outside", False) else 0.0))))
        wl_pct = int(round(wl * 100))
        wr_pct = int(round(wr * 100))
        src_mode = int(rt.get("source_mode", 0))
        cam_mode = int(rt.get("camera_mode", 1))
        is_outside = bool(rt.get("is_outside", cab_out > 0.5))
        head_out = bool(rt.get("head_outside", False))
        lpf_bypassed = bool(rt.get("lpf_bypassed", False))
        cutoff = int(round(float(rt.get("muffle_cutoff_hz", dsp.get("cabin_muffle_hz", 2000.0)))))

        if cam_mode == 5 or (head_out and not bool(rt.get("camera_outside", False))):
            cam_label = "Выглянул"
        elif cam_mode == 2 or cab_out > 0.5 or is_outside:
            cam_label = "Внешняя"
        else:
            cam_label = "Кабина"

        src_tag = "[FMOD]" if src_mode == 1 else ("[MEM]" if src_mode == 2 else "[SDK]")

        if not acoustics_on:
            filter_label = "Муфлинг выкл (Bypass)"
            color = P.TEXT_MUTED
        elif lpf_bypassed:
            filter_label = "Bypass (22000 Hz, чистый)"
            color = P.STATUS_GREEN
        else:
            filter_label = f"Срез: {cutoff} Hz (Q=0.707)"
            color = P.STATUS_GREEN if (wl_pct > 5 or wr_pct > 5 or cab_out > 0.5 or is_outside) else P.ACCENT_BRIGHT

        self._lbl_live_acoustics.configure(
            text=(
                f"● LIVE {src_tag}: Окна: Л {wl_pct}% ({wl:.2f}) | П {wr_pct}% ({wr:.2f})  |  "
                f"cabin_out: {cab_out:.2f} ({cam_label})  |  {filter_label}"
            ),
            text_color=color,
        )

    def _mark_user_customized(self) -> None:
        if not self.app.settings.data.get("user_customized_tuning", False):
            self.app.settings.data["user_customized_tuning"] = True
            self.app.settings.save()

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

        # 0ms real-time update to C++ DSP via Shared Memory on every slider tick!
        push_live_control(cfg)
        self._mark_user_customized()
        self._schedule_save()

    def _on_dsp_toggle(self) -> None:
        enabled = bool(self._dsp_enable_var.get())
        dsp = self.app.plugin_config.setdefault("dsp", {})
        dsp["enabled"] = enabled
        dsp["camera_tracking"] = enabled
        if enabled and float(dsp.get("muffle_strength", 0.0)) < 0.1:
            dsp["muffle_strength"] = 1.00
        self._cam_track_var.set(enabled)
        push_live_control(self.app.plugin_config)
        self._mark_user_customized()
        self.update_live_acoustics(getattr(self.app, "runtime_status", {}))
        self._schedule_save()

    def _on_cam_track_toggle(self) -> None:
        self.app.plugin_config.setdefault("dsp", {})["camera_tracking"] = bool(self._cam_track_var.get())
        push_live_control(self.app.plugin_config)
        self._mark_user_customized()
        self.update_live_acoustics(getattr(self.app, "runtime_status", {}))
        self._schedule_save()

    def _on_save_global_defaults(self) -> None:
        rev = self.app.publish_current_tuning_as_global_defaults()
        if self._btn_save_global_defaults is not None:
            self._btn_save_global_defaults.configure(
                text=f"✓ Сохранено (rev {rev})",
                border_color=P.STATUS_GREEN,
                text_color=P.STATUS_GREEN,
            )
            self.after(
                3500,
                lambda: self._btn_save_global_defaults.configure(
                    text="★ По умолчанию для всех",
                    border_color=P.STATUS_ORANGE,
                    text_color=P.STATUS_ORANGE,
                ),
            )

    def _schedule_save(self) -> None:
        # Fast 80ms debounce -> instant live updates in ETS2/ATS (C++ polls every 150ms!)
        if self._save_job is not None:
            self.after_cancel(self._save_job)
        self._save_job = self.after(80, self._commit_save)

    def _commit_save(self) -> None:
        self._save_job = None
        self.app.save_plugin_config_now()

    def _get_hotkey_button(self, config_key: str):
        return {
            "mute_hotkey": self._btn_hk_mute,
            "dim_hotkey": self._btn_hk_dim,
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
        keysym = str(getattr(event, "keysym", ""))
        keycode = int(getattr(event, "keycode", 0) or 0)
        if keysym in ("Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R") or keycode in (16, 17, 18):
            return

        # On Windows, ALWAYS resolve physical hardware VK keycode first so Russian/non-Latin layouts NEVER produce '??'!
        vk_name = ""
        if os.name == "nt" and keycode in WIN_VK_TO_NAME:
            vk_name = WIN_VK_TO_NAME[keycode]
        elif keysym and keysym != "??":
            vk_name = TK_KEYSYM_TO_VK_NAME.get(keysym, keysym.upper())

        if not vk_name or vk_name == "??":
            return

        target = self._capturing_hotkey
        self._capturing_hotkey = None

        if vk_name != "ESC":
            self.app.plugin_config[target] = vk_name

        self.app.save_plugin_config_now()
        self.load_from_config()
        self.app.refresh_top_controls()

    # ------------------------------------------------------------------ Presets
    def _refresh_presets_menu(self) -> None:
        names = sorted(self.app.settings.presets.keys())
        if names:
            self._preset_menu.configure(values=names)
            if self._preset_var.get() not in names:
                self._preset_var.set(names[0])
        else:
            self._preset_menu.configure(values=["—"])
            self._preset_var.set("—")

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
        self.app.plugin_config["volumes"] = copy.deepcopy(preset.get("volumes", {}))
        self.app.plugin_config["dsp"] = copy.deepcopy(preset.get("dsp", {}))
        self.app.plugin_config["dim_percent"] = preset.get("dim_percent", 60.0)
        self._mark_user_customized()
        self.app.save_plugin_config_now()
        self.load_from_config()

    def _on_delete_preset(self) -> None:
        name = self._preset_var.get()
        if name in self.app.settings.presets:
            del self.app.settings.presets[name]
            self.app.settings.save_presets()
            self._refresh_presets_menu()

    def _on_reset_defaults(self) -> None:
        apply_remote_default_tuning_if_needed(
            self.app.plugin_config,
            self.app.settings.data,
            self.app.remote_service.data,
            force=True,
        )
        self.app.settings.save()
        self.app.save_plugin_config_now()
        self.load_from_config()
