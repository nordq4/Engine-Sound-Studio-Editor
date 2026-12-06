"""Tab 3: Sound Mod Recommendations Catalog (remote_data.json + brand filters + extract_guide)."""

from __future__ import annotations

import threading
import webbrowser

import customtkinter as ctk

from manager.ui import palette as P

BRAND_FILTERS = [
    "ALL",
    "DAF",
    "Scania",
    "Volvo",
    "MAN",
    "Mercedes",
    "Renault",
    "Iveco",
    "Американцы (ATS)",
    "Разное (Кабина/Навигация)",
]


class CatalogTab(ctk.CTkFrame):
    def __init__(self, master, app) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._active_brand = "ALL"
        self._brand_buttons: dict[str, ctk.CTkButton] = {}
        self._build_ui()

    def _t(self, key: str, **kwargs: object) -> str:
        return self.app.i18n.t(key, **kwargs)

    def _build_ui(self) -> None:
        header = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=10)
        header.pack(fill="x", pady=(0, 8))

        self._title_lbl = ctk.CTkLabel(
            header, text="", font=ctk.CTkFont(size=15, weight="bold"), text_color=P.ACCENT_BRIGHT
        )
        self._title_lbl.pack(side="left", padx=14, pady=10)

        self._btn_refresh = ctk.CTkButton(
            header,
            text="",
            width=145,
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_PRIMARY,
            command=self._on_refresh_remote,
        )
        self._btn_refresh.pack(side="right", padx=12, pady=10)

        self._search_var = ctk.StringVar(value="")
        self._search_var.trace_add("write", lambda *_: self.render_cards())
        self._search_entry = ctk.CTkEntry(header, textvariable=self._search_var, width=230)
        self._search_entry.pack(side="right", padx=(0, 6), pady=10)

        # Brand filter pills (2 clean rows if narrow, or wrap frame)
        filter_box = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=10)
        filter_box.pack(fill="x", pady=(0, 10))

        row1 = ctk.CTkFrame(filter_box, fg_color="transparent")
        row1.pack(fill="x", padx=10, pady=(8, 3))
        row2 = ctk.CTkFrame(filter_box, fg_color="transparent")
        row2.pack(fill="x", padx=10, pady=(2, 8))

        for idx, brand in enumerate(BRAND_FILTERS):
            parent = row1 if idx < 6 else row2
            btn = ctk.CTkButton(
                parent,
                text=brand,
                height=28,
                width=92 if len(brand) < 12 else 160,
                corner_radius=14,
                command=lambda b=brand: self._select_brand(b),
            )
            btn.pack(side="left", padx=3)
            self._brand_buttons[brand] = btn

        self._scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self._scroll.pack(fill="both", expand=True)

        self.refresh_texts()

    def _use_en_catalog(self) -> bool:
        return self.app.i18n.language not in ("ru", "uk", "be", "kk")

    def _brand_display(self, brand: str) -> str:
        if brand == "ALL":
            return self._t("catalog_all")
        if brand == "Американцы (ATS)":
            return self._t("brand_ats")
        if brand == "Разное (Кабина/Навигация)":
            return self._t("brand_misc")
        return brand

    def refresh_texts(self) -> None:
        self._title_lbl.configure(text=self._t("catalog_title"))
        self._btn_refresh.configure(text=f"↻ {self._t('catalog_refresh')}")
        self._search_entry.configure(placeholder_text=self._t("catalog_search"))
        for b, btn in self._brand_buttons.items():
            btn.configure(text=self._brand_display(b))
        self._update_filter_styles()
        self.render_cards()

    def _select_brand(self, brand: str) -> None:
        self._active_brand = brand
        self._update_filter_styles()
        self.render_cards()

    def _update_filter_styles(self) -> None:
        for b, btn in self._brand_buttons.items():
            if b == self._active_brand:
                btn.configure(fg_color=P.ACCENT, hover_color=P.ACCENT_HOVER, text_color=P.TEXT_ON_ACCENT)
            else:
                btn.configure(fg_color=P.BG_INPUT, hover_color=P.BG_HOVER, text_color=P.TEXT_PRIMARY)

    def _on_refresh_remote(self) -> None:
        self._btn_refresh.configure(state="disabled")

        def _worker():
            self.app.remote_service.fetch_remote()
            self.after(0, self._finish_refresh)

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_refresh(self) -> None:
        self._btn_refresh.configure(state="normal")
        self.app.refresh_remote_driven_tabs()

    def render_cards(self) -> None:
        for w in self._scroll.winfo_children():
            w.destroy()

        items = self.app.remote_service.data.get("catalog", [])
        query = self._search_var.get().strip().lower()
        use_en = self._use_en_catalog()

        filtered = []
        for item in items:
            if self._active_brand != "ALL" and item.get("brand") != self._active_brand:
                continue
            desc = (item.get("description_en") or item.get("description", "")) if use_en else item.get("description", "")
            tags = (item.get("tags_en") or item.get("tags", [])) if use_en else item.get("tags", [])
            if query:
                hay = " ".join([
                    str(item.get("title", "")),
                    str(item.get("author", "")),
                    str(item.get("source", "")),
                    str(item.get("brand", "")),
                    str(desc),
                    " ".join(tags),
                ]).lower()
                if query not in hay:
                    continue
            filtered.append(item)

        if not filtered:
            ctk.CTkLabel(
                self._scroll, text=self._t("catalog_empty"), text_color=P.TEXT_MUTED
            ).pack(pady=40)
            return

        for item in filtered:
            card = ctk.CTkFrame(
                self._scroll, fg_color=P.BG_CARD, border_width=1, border_color=P.BORDER, corner_radius=8
            )
            card.pack(fill="x", pady=5)

            top = ctk.CTkFrame(card, fg_color="transparent")
            top.pack(fill="x", padx=14, pady=(12, 4))

            ctk.CTkLabel(
                top,
                text=item.get("title", ""),
                font=ctk.CTkFont(size=14, weight="bold"),
                text_color=P.TEXT_PRIMARY,
            ).pack(side="left")

            ctk.CTkLabel(
                top,
                text=f"by {item.get('author', 'Community')}",
                font=ctk.CTkFont(size=12),
                text_color=P.TEXT_MUTED,
            ).pack(side="left", padx=(8, 0))

            ctk.CTkButton(
                top,
                text=f"⬇ {self._t('catalog_download')}",
                width=125,
                height=30,
                command=lambda url=item.get("download_url", ""): url and webbrowser.open(url),
            ).pack(side="right")

            # Tags + Brand + Source pills
            tags_row = ctk.CTkFrame(card, fg_color="transparent")
            tags_row.pack(fill="x", padx=14, pady=(0, 6))

            brand_pill = ctk.CTkLabel(
                tags_row,
                text=self._brand_display(item.get("brand", "")),
                font=ctk.CTkFont(size=10, weight="bold"),
                fg_color=P.ACCENT,
                text_color=P.TEXT_ON_ACCENT,
                corner_radius=6,
                padx=8,
                pady=1,
            )
            brand_pill.pack(side="left", padx=(0, 6))

            tags = (item.get("tags_en") or item.get("tags", [])) if use_en else item.get("tags", [])
            for tag in tags:
                ctk.CTkLabel(
                    tags_row,
                    text=tag,
                    font=ctk.CTkFont(size=10),
                    fg_color=P.BG_INPUT,
                    text_color=P.TEXT_PRIMARY,
                    corner_radius=6,
                    padx=7,
                    pady=1,
                ).pack(side="left", padx=(0, 5))

            desc = (item.get("description_en") or item.get("description", "")) if use_en else item.get("description", "")
            if desc:
                ctk.CTkLabel(
                    card,
                    text=desc,
                    wraplength=760,
                    justify="left",
                    anchor="w",
                    text_color=P.TEXT_PRIMARY,
                ).pack(fill="x", padx=14, pady=(0, 8))

            # Dedicated localized extract_guide box
            guide_raw = (item.get("extract_guide_en") or item.get("extract_guide", "")) if use_en else item.get("extract_guide", "")
            guide = str(guide_raw).strip()
            if guide:
                guide_box = ctk.CTkFrame(card, fg_color=P.BG_INPUT, corner_radius=8)
                guide_box.pack(fill="x", padx=14, pady=(0, 12))
                ctk.CTkLabel(
                    guide_box,
                    text=f"💡 {self._t('catalog_guide')} {guide}",
                    wraplength=730,
                    justify="left",
                    anchor="w",
                    font=ctk.CTkFont(size=11),
                    text_color=P.ACCENT_BRIGHT,
                ).pack(fill="x", padx=10, pady=7)
