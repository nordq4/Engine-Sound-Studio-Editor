"""Tab 7: Clean, Unobtrusive Voluntary Support / Donate Page loaded from remote_data.json."""

from __future__ import annotations

import webbrowser

import customtkinter as ctk

from manager.ui import palette as P


class DonateTab(ctk.CTkScrollableFrame):
    def __init__(self, master, app) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._build_ui()

    def _t(self, key: str, **kwargs: object) -> str:
        return self.app.i18n.t(key, **kwargs)

    def _build_ui(self) -> None:
        self._card = ctk.CTkFrame(
            self, fg_color=P.BG_CARD, border_width=1, border_color=P.BORDER, corner_radius=12
        )
        self._card.pack(fill="x", pady=(0, 12))

        self._title = ctk.CTkLabel(
            self._card, text="", font=ctk.CTkFont(size=19, weight="bold"), text_color=P.ACCENT_BRIGHT
        )
        self._title.pack(anchor="w", padx=20, pady=(18, 8))

        self._desc = ctk.CTkLabel(
            self._card, text="", wraplength=740, justify="left", anchor="w", text_color=P.TEXT_PRIMARY
        )
        self._desc.pack(fill="x", padx=20, pady=(0, 16))

        self._platforms_box = ctk.CTkFrame(self._card, fg_color="transparent")
        self._platforms_box.pack(fill="x", padx=20, pady=(0, 16))

        self._reqs_card = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=12)
        self._reqs_card.pack(fill="x")

        self._reqs_box = ctk.CTkFrame(self._reqs_card, fg_color="transparent")
        self._reqs_box.pack(fill="x", padx=16, pady=12)

        self._copy_feedback = ctk.CTkLabel(
            self._reqs_card, text="", font=ctk.CTkFont(size=11), text_color=P.STATUS_GREEN
        )
        self._copy_feedback.pack(anchor="w", padx=16, pady=(0, 10))

        self.render_remote_data()

    def refresh_texts(self) -> None:
        self.render_remote_data()

    def render_remote_data(self) -> None:
        dd = self.app.remote_service.data.get("donate", {})
        use_en = self.app.i18n.language not in ("ru", "uk", "be", "kk")
        title = (dd.get("title_en") or dd.get("title", self._t("nav_donate"))) if use_en else dd.get("title", self._t("nav_donate"))
        desc = (dd.get("description_en") or dd.get("description", "")) if use_en else dd.get("description", "")
        self._title.configure(text=f"❄  {title}")
        self._desc.configure(text=desc)

        for w in self._platforms_box.winfo_children():
            w.destroy()
        valid_platforms = [
            p for p in dd.get("platforms", [])
            if isinstance(p, dict) and str(p.get("url", "")).strip()
        ]
        if valid_platforms:
            if not self._platforms_box.winfo_manager():
                self._platforms_box.pack(fill="x", padx=20, pady=(0, 16))
            for plat in valid_platforms:
                url = str(plat.get("url", "")).strip()
                lbl = str(plat.get("label", "")).strip() or "Support"
                ctk.CTkButton(
                    self._platforms_box,
                    text=f"💙  {lbl}",
                    height=38,
                    width=165,
                    font=ctk.CTkFont(size=13, weight="bold"),
                    command=lambda u=url: u and webbrowser.open(u),
                ).pack(side="left", padx=(0, 10), pady=4)
        else:
            self._platforms_box.pack_forget()

        for w in self._reqs_box.winfo_children():
            w.destroy()
        reqs = [
            r for r in dd.get("requisites", [])
            if isinstance(r, dict) and str(r.get("value", "")).strip()
        ]
        if not reqs:
            self._reqs_card.pack_forget()
            return
        self._reqs_card.pack(fill="x")
        for req in reqs:
            row = ctk.CTkFrame(self._reqs_box, fg_color=P.BG_INPUT, corner_radius=8)
            row.pack(fill="x", pady=4)
            ctk.CTkLabel(
                row, text=f"{req.get('label', '')}:", font=ctk.CTkFont(size=12, weight="bold"), width=150, anchor="w"
            ).pack(side="left", padx=(12, 6), pady=8)
            val = str(req.get("value", ""))
            ctk.CTkLabel(row, text=val, text_color=P.ACCENT_BRIGHT, anchor="w").pack(
                side="left", fill="x", expand=True, pady=8
            )
            ctk.CTkButton(
                row,
                text=self._t("donate_copy"),
                width=110,
                height=28,
                fg_color=P.BG_CARD,
                hover_color=P.BG_HOVER,
                text_color=P.TEXT_PRIMARY,
                command=lambda v=val: self._copy_value(v),
            ).pack(side="right", padx=10, pady=6)

    def _copy_value(self, value: str) -> None:
        try:
            self.app.clipboard_clear()
            self.app.clipboard_append(value)
            self._copy_feedback.configure(text=f"✓ {self._t('donate_copied')}")
            self.after(2000, lambda: self._copy_feedback.configure(text=""))
        except Exception:
            pass
