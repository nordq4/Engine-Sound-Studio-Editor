"""Tab 5: Official Launcher, Partners & GitHub Releases Update Checker."""

from __future__ import annotations

import threading
import webbrowser

import customtkinter as ctk

from manager.core.remote_data import check_github_updates
from manager.ui import palette as P
from manager.version import APP_VERSION, GITHUB_REPO


class LauncherTab(ctk.CTkScrollableFrame):
    def __init__(self, master, app) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._latest_url = f"https://github.com/{GITHUB_REPO}/releases/latest"
        self._build_ui()

    def _t(self, key: str, **kwargs: object) -> str:
        return self.app.i18n.t(key, **kwargs)

    def _build_ui(self) -> None:
        # 1. Hero Partner / Launcher Card
        self._hero = ctk.CTkFrame(
            self, fg_color=P.BG_CARD, border_width=1, border_color=P.BORDER, corner_radius=12
        )
        self._hero.pack(fill="x", pady=(0, 12))

        self._hero_title = ctk.CTkLabel(
            self._hero, text="", font=ctk.CTkFont(size=20, weight="bold"), text_color=P.ACCENT_BRIGHT
        )
        self._hero_title.pack(anchor="w", padx=20, pady=(18, 4))

        self._hero_sub = ctk.CTkLabel(
            self._hero, text="", font=ctk.CTkFont(size=13, weight="bold"), text_color=P.TEXT_PRIMARY
        )
        self._hero_sub.pack(anchor="w", padx=20, pady=(0, 8))

        self._badges_row = ctk.CTkFrame(self._hero, fg_color="transparent")
        self._badges_row.pack(fill="x", padx=20, pady=(0, 10))

        self._hero_desc = ctk.CTkLabel(
            self._hero, text="", wraplength=740, justify="left", anchor="w", text_color=P.TEXT_MUTED
        )
        self._hero_desc.pack(fill="x", padx=20, pady=(0, 16))

        self._btn_download_launcher = ctk.CTkButton(
            self._hero,
            text="",
            height=44,
            font=ctk.CTkFont(size=15, weight="bold"),
            command=self._open_launcher_url,
        )
        self._btn_download_launcher.pack(anchor="w", padx=20, pady=(0, 20))

        # 2. Additional Links Card
        self._links_card = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=10)
        self._links_card.pack(fill="x", pady=(0, 12))

        self._hdr_links = ctk.CTkLabel(
            self._links_card, text="", font=ctk.CTkFont(size=14, weight="bold"), text_color=P.ACCENT_BRIGHT
        )
        self._hdr_links.pack(anchor="w", padx=16, pady=(12, 8))

        self._links_box = ctk.CTkFrame(self._links_card, fg_color="transparent")
        self._links_box.pack(fill="x", padx=16, pady=(0, 14))

        # 3. Version & GitHub Releases Update Checker
        ver_card = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=10)
        ver_card.pack(fill="x")

        vrow = ctk.CTkFrame(ver_card, fg_color="transparent")
        vrow.pack(fill="x", padx=16, pady=14)

        self._ver_lbl = ctk.CTkLabel(vrow, text="", font=ctk.CTkFont(size=13, weight="bold"))
        self._ver_lbl.pack(side="left")

        self._btn_check_upd = ctk.CTkButton(
            vrow,
            text="",
            width=180,
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_PRIMARY,
            command=self.check_updates_async,
        )
        self._btn_check_upd.pack(side="right")

        self._upd_row = ctk.CTkFrame(ver_card, fg_color="transparent")
        self._upd_row.pack(fill="x", padx=16, pady=(0, 12))

        self._upd_status = ctk.CTkLabel(
            self._upd_row, text="", font=ctk.CTkFont(size=12), text_color=P.TEXT_MUTED, anchor="w"
        )
        self._upd_status.pack(side="left", fill="x", expand=True)

        self._latest_ver = ""
        self._btn_download_update = ctk.CTkButton(
            self._upd_row,
            text="⬇ Скачать обновление",
            width=190,
            height=30,
            command=lambda: self._latest_url and self.app.start_self_update(self._latest_url, self._latest_ver),
        )

        self.refresh_texts()
        self.render_remote_data()

    def refresh_texts(self) -> None:
        self._hdr_links.configure(text=self._t("launcher_links"))
        self._ver_lbl.configure(text=self._t("launcher_version", version=APP_VERSION))
        self._btn_check_upd.configure(text=f"↻ {self._t('launcher_check_updates')}")

    def render_remote_data(self) -> None:
        ld = self.app.remote_service.data.get("launcher", {})
        use_en = self.app.i18n.language not in ("ru", "uk", "be", "kk")
        title = (ld.get("title_en") or ld.get("title", "LMMP & Multiplayer")) if use_en else ld.get("title", "LMMP и мультиплеер")
        sub = (ld.get("subtitle_en") or ld.get("subtitle", "")) if use_en else ld.get("subtitle", "")
        desc = (ld.get("description_en") or ld.get("description", "")) if use_en else ld.get("description", "")
        dl_lbl = (ld.get("download_label_en") or ld.get("download_label", "")) if use_en else ld.get("download_label", "")
        dl_url = str(ld.get("download_url", "") or "").strip()

        self._hero_title.configure(text=title)
        self._hero_sub.configure(text=sub)
        self._hero_desc.configure(text=desc)
        self._launcher_url = dl_url

        if dl_url:
            btn_text = dl_lbl or ("Download" if use_en else "Перейти / Скачать")
            self._btn_download_launcher.configure(text=f"⬇  {btn_text}")
            if not self._btn_download_launcher.winfo_manager():
                self._btn_download_launcher.pack(anchor="w", padx=20, pady=(0, 20))
        else:
            self._btn_download_launcher.pack_forget()

        for w in self._badges_row.winfo_children():
            w.destroy()
        for badge in ld.get("badges", []):
            if not str(badge).strip():
                continue
            ctk.CTkLabel(
                self._badges_row,
                text=str(badge).strip(),
                font=ctk.CTkFont(size=11, weight="bold"),
                fg_color=P.BG_INPUT,
                text_color=P.ACCENT_BRIGHT,
                corner_radius=8,
                padx=10,
                pady=3,
            ).pack(side="left", padx=(0, 6))

        for w in self._links_box.winfo_children():
            w.destroy()
        valid_links = [
            link for link in ld.get("links", [])
            if isinstance(link, dict) and str(link.get("url", "")).strip()
        ]
        if valid_links:
            if not self._links_card.winfo_manager():
                self._links_card.pack(fill="x", pady=(0, 12), after=self._hero)
            for link in valid_links:
                url = str(link.get("url", "")).strip()
                lbl = str(link.get("label", "")).strip() or url
                ctk.CTkButton(
                    self._links_box,
                    text=f"🔗  {lbl}",
                    fg_color=P.BG_INPUT,
                    hover_color=P.BG_HOVER,
                    text_color=P.TEXT_PRIMARY,
                    height=34,
                    command=lambda u=url: u and webbrowser.open(u),
                ).pack(side="left", padx=(0, 8), pady=4)
        else:
            self._links_card.pack_forget()

    def _open_launcher_url(self) -> None:
        if getattr(self, "_launcher_url", ""):
            webbrowser.open(self._launcher_url)

    def check_updates_async(self) -> None:
        self._btn_check_upd.configure(state="disabled")
        self._upd_status.configure(text="Проверка обновлений на GitHub...", text_color=P.TEXT_MUTED)

        def _worker():
            res = check_github_updates()
            self.after(0, lambda: self._apply_update_result(res))

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_update_result(self, res: dict) -> None:
        self._btn_check_upd.configure(state="normal")
        if hasattr(self.app, "apply_update_status"):
            self.app.apply_update_status(res)
        if not res.get("ok"):
            self._btn_download_update.pack_forget()
            self._upd_status.configure(
                text=f"Не удалось проверить обновления: {res.get('error', '')}", text_color=P.STATUS_ORANGE
            )
            return
        if res.get("has_update"):
            self._latest_url = res.get("download_url", self._latest_url)
            latest_ver = str(res.get("latest_version") or "")
            self._latest_ver = latest_ver
            self._upd_status.configure(
                text=self._t("launcher_new_version", latest=latest_ver),
                text_color=P.STATUS_GREEN,
            )
            self._btn_download_update.configure(text=f"⬇ Установить v{latest_ver}")
            self._btn_download_update.pack(side="right")
        else:
            self._btn_download_update.pack_forget()
            self._upd_status.configure(
                text=self._t("launcher_up_to_date", version=APP_VERSION),
                text_color=P.ACCENT_BRIGHT,
            )
