"""Tab 6: Bug Report & Feature Idea Feedback directly to Developer Telegram Bot."""

from __future__ import annotations

import threading

import customtkinter as ctk

from manager.core.config_sync import check_dll_status
from manager.core.feedback import FeedbackService, build_diagnostic_log
from manager.ui import palette as P


class FeedbackTab(ctk.CTkScrollableFrame):
    def __init__(self, master, app) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._service = FeedbackService()
        self._build_ui()

    def _t(self, key: str, **kwargs: object) -> str:
        return self.app.i18n.t(key, **kwargs)

    def _build_ui(self) -> None:
        card = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=12)
        card.pack(fill="both", expand=True)

        self._hdr = ctk.CTkLabel(
            card, text="", font=ctk.CTkFont(size=16, weight="bold"), text_color=P.ACCENT_BRIGHT
        )
        self._hdr.pack(anchor="w", padx=18, pady=(16, 12))

        # Type selector: Bug vs Idea
        self._kind_var = ctk.StringVar(value="bug")
        type_row = ctk.CTkFrame(card, fg_color="transparent")
        type_row.pack(fill="x", padx=18, pady=(0, 12))

        self._rb_bug = ctk.CTkRadioButton(
            type_row,
            text="",
            variable=self._kind_var,
            value="bug",
            command=self._on_kind_changed,
        )
        self._rb_bug.pack(side="left", padx=(0, 24))

        self._rb_idea = ctk.CTkRadioButton(
            type_row,
            text="",
            variable=self._kind_var,
            value="idea",
            command=self._on_kind_changed,
        )
        self._rb_idea.pack(side="left")

        self._lbl_desc = ctk.CTkLabel(card, text="", anchor="w")
        self._lbl_desc.pack(fill="x", padx=18, pady=(4, 4))

        self._desc_box = ctk.CTkTextbox(card, height=170)
        self._desc_box.pack(fill="x", padx=18, pady=(0, 12))

        self._lbl_contact = ctk.CTkLabel(card, text="", anchor="w")
        self._lbl_contact.pack(fill="x", padx=18, pady=(0, 4))

        self._contact_entry = ctk.CTkEntry(card, placeholder_text="@username / Discord#0000")
        self._contact_entry.pack(fill="x", padx=18, pady=(0, 12))

        self._attach_var = ctk.BooleanVar(value=True)
        self._cb_attach = ctk.CTkCheckBox(card, text="", variable=self._attach_var)
        self._cb_attach.pack(anchor="w", padx=18, pady=(0, 14))

        footer = ctk.CTkFrame(card, fg_color="transparent")
        footer.pack(fill="x", padx=18, pady=(0, 16))

        self._btn_send = ctk.CTkButton(
            footer, text="", width=220, height=38, font=ctk.CTkFont(size=14, weight="bold"), command=self._on_send
        )
        self._btn_send.pack(side="left")

        self._status_lbl = ctk.CTkLabel(
            footer, text="", wraplength=460, justify="left", font=ctk.CTkFont(size=12)
        )
        self._status_lbl.pack(side="left", padx=(14, 0))

        self.refresh_texts()

    def refresh_texts(self) -> None:
        self._hdr.configure(text=self._t("feedback_title"))
        self._rb_bug.configure(text=f"🐞 {self._t('feedback_type_bug')}")
        self._rb_idea.configure(text=f"💡 {self._t('feedback_type_idea')}")
        self._lbl_desc.configure(text=self._t("feedback_desc_label"))
        self._lbl_contact.configure(text=self._t("feedback_contact_label"))
        self._cb_attach.configure(text=self._t("feedback_attach_log"))
        self._btn_send.configure(text=f"✈  {self._t('feedback_send')}")

    def _on_kind_changed(self) -> None:
        # Diagnostic log checked by default for bugs, optional for ideas
        self._attach_var.set(self._kind_var.get() == "bug")

    def _on_send(self) -> None:
        desc = self._desc_box.get("1.0", "end").strip()
        if len(desc) < 5:
            self._status_lbl.configure(text="Опишите обращение подробнее (минимум 5 символов).", text_color=P.STATUS_ORANGE)
            return

        wait = self._service.remaining_cooldown()
        if wait > 0:
            self._status_lbl.configure(
                text=self._t("feedback_cooldown", sec=wait), text_color=P.STATUS_ORANGE
            )
            return

        kind = self._kind_var.get()
        contact = self._contact_entry.get().strip()
        diag_log = None
        if self._attach_var.get():
            game = self.app.active_game
            gpath = self.app.settings.get_game_path(game)
            dll_code, dll_detail = check_dll_status(gpath, game)
            enabled_banks = self.app.plugin_config.get("default_banks", [])
            rt_profile = self.app.runtime_status.get("active_profile", "default")
            diag_log = build_diagnostic_log(
                active_game=game,
                dll_status=f"{dll_code} ({dll_detail})",
                enabled_banks=enabled_banks,
                truck_profile=str(rt_profile),
            )

        self._btn_send.configure(state="disabled")
        self._status_lbl.configure(text="Отправка...", text_color=P.TEXT_MUTED)

        def _worker():
            res = self._service.send_feedback(kind=kind, description=desc, contact=contact, diag_log=diag_log)
            self.after(0, lambda: self._on_sent_done(res))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_sent_done(self, res) -> None:
        self._btn_send.configure(state="normal")
        if res.cooldown_remaining > 0:
            self._status_lbl.configure(
                text=self._t("feedback_cooldown", sec=res.cooldown_remaining), text_color=P.STATUS_ORANGE
            )
            return
        if res.sent_online:
            self._desc_box.delete("1.0", "end")
            self._status_lbl.configure(text=f"✓ {self._t('feedback_sent')}", text_color=P.STATUS_GREEN)
        else:
            p_str = str(res.saved_local_path) if res.saved_local_path else ""
            self._status_lbl.configure(
                text=self._t("feedback_saved_local", path=p_str), text_color=P.STATUS_ORANGE
            )
