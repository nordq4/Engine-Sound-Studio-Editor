"""Modal dialogs: Non-Standard GUID Wizard, Steam Workshop Scanner, and Hidden Admin Menu."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Callable

import customtkinter as ctk

from manager.core.config_sync import extract_tuning_snapshot, get_effective_default_tuning
from manager.core.guid_parser import BankGuidInfo
from manager.core.steam_finder import WorkshopMod
from manager.ui import palette as P


class GuidWizardModal(ctk.CTkToplevel):
    """Interactive popup for assigning non-standard GUID events (e.g. Max2712 DC13/DC16/V8)."""

    def __init__(
        self,
        master,
        bank_info: BankGuidInfo,
        current_mapping: dict[str, str],
        t: Callable[..., str],
        on_save: Callable[[str, dict[str, str]], None],
    ) -> None:
        super().__init__(master)
        self._bank_info = bank_info
        self._on_save = on_save
        self._t = t

        self.title(t("guid_wizard_title", bank=bank_info.bank_name))
        self.geometry("560x410")
        self.configure(fg_color=P.BG_MAIN)
        self.transient(master)
        self.grab_set()
        P.apply_frost_window_effects(self, alpha=0.98)

        container = ctk.CTkFrame(self, fg_color=P.BG_CARD, corner_radius=12)
        container.pack(fill="both", expand=True, padx=16, pady=16)

        ctk.CTkLabel(
            container,
            text=t("guid_wizard_title", bank=bank_info.bank_name),
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=P.ACCENT_BRIGHT,
        ).pack(anchor="w", padx=18, pady=(16, 6))

        ctk.CTkLabel(
            container,
            text=t("guid_wizard_prompt"),
            wraplength=500,
            justify="left",
            text_color=P.TEXT_MUTED,
        ).pack(anchor="w", padx=18, pady=(0, 14))

        unset_lbl = t("guid_auto_unset")
        self._unset_lbl = unset_lbl
        all_events = [unset_lbl] + bank_info.events

        def _build_choices(preferred: list[str]) -> list[str]:
            ordered = [unset_lbl]
            for ev in preferred + bank_info.events:
                if ev not in ordered:
                    ordered.append(ev)
            return ordered

        self._vars: dict[str, ctk.StringVar] = {}
        slots = [
            ("engine", t("vol_engine"), _build_choices(bank_info.engine_candidates)),
            ("exhaust", t("vol_exhaust"), _build_choices(bank_info.exhaust_candidates)),
            ("turbo", t("vol_turbo"), _build_choices(bank_info.turbo_candidates)),
            ("start_bad", t("guid_start_bad"), all_events),
        ]

        for slot_key, label_text, choices in slots:
            row = ctk.CTkFrame(container, fg_color="transparent")
            row.pack(fill="x", padx=18, pady=6)
            ctk.CTkLabel(row, text=label_text, width=210, anchor="w").pack(side="left")

            initial = current_mapping.get(slot_key, "")
            if not initial:
                if slot_key == "engine" and bank_info.engine_candidates:
                    initial = bank_info.engine_candidates[0]
                elif slot_key == "exhaust" and bank_info.exhaust_candidates:
                    initial = bank_info.exhaust_candidates[0]
                elif slot_key == "turbo" and bank_info.turbo_candidates:
                    initial = bank_info.turbo_candidates[0]
                else:
                    initial = unset_lbl

            var = ctk.StringVar(value=initial if initial in choices else unset_lbl)
            self._vars[slot_key] = var
            ctk.CTkOptionMenu(row, values=choices, variable=var, width=280).pack(side="right", fill="x", expand=True)

        btn_row = ctk.CTkFrame(container, fg_color="transparent")
        btn_row.pack(fill="x", side="bottom", padx=18, pady=16)

        ctk.CTkButton(
            btn_row,
            text=t("btn_cancel"),
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_PRIMARY,
            width=120,
            command=self.destroy,
        ).pack(side="right", padx=(8, 0))

        ctk.CTkButton(
            btn_row,
            text=t("btn_save"),
            width=140,
            command=self._save,
        ).pack(side="right")

    def _save(self) -> None:
        mapping: dict[str, str] = {}
        for slot, var in self._vars.items():
            val = var.get()
            if val and val != self._unset_lbl:
                mapping[slot] = val
        self._on_save(self._bank_info.bank_name, mapping)
        self.destroy()


class WorkshopScannerModal(ctk.CTkToplevel):
    """Modal showing discovered Steam Workshop sound mods with real manifest.sii names."""

    def __init__(
        self,
        master,
        game: str,
        mods: list[WorkshopMod],
        t: Callable[..., str],
        on_import: Callable[[list[Path]], None],
    ) -> None:
        super().__init__(master)
        self._mods = mods
        self._on_import = on_import
        self._vars: list[tuple[ctk.BooleanVar, WorkshopMod]] = []

        self.title(f"{t('workshop_title')} ({game})")
        self.geometry("680x500")
        self.configure(fg_color=P.BG_MAIN)
        self.transient(master)
        self.grab_set()
        P.apply_frost_window_effects(self, alpha=0.98)

        ctk.CTkLabel(
            self,
            text=f"{t('workshop_title')} — {game} ({len(mods)})",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=P.ACCENT_BRIGHT,
        ).pack(anchor="w", padx=18, pady=(16, 8))

        scroll = ctk.CTkScrollableFrame(self, fg_color=P.BG_CARD, corner_radius=10)
        scroll.pack(fill="both", expand=True, padx=16, pady=(0, 12))

        if not mods:
            ctk.CTkLabel(scroll, text=t("workshop_empty"), text_color=P.TEXT_MUTED).pack(pady=40)
        else:
            for mod in mods:
                row = ctk.CTkFrame(scroll, fg_color=P.BG_CARD_ALT, corner_radius=8)
                row.pack(fill="x", padx=8, pady=5)
                var = ctk.BooleanVar(value=False)
                self._vars.append((var, mod))

                cb = ctk.CTkCheckBox(row, text="", variable=var, width=28)
                cb.pack(side="left", padx=(12, 6), pady=10)

                info_col = ctk.CTkFrame(row, fg_color="transparent")
                info_col.pack(side="left", fill="x", expand=True, pady=8)

                title_txt = f"{mod.display_name}"
                if mod.version:
                    title_txt += f" (v{mod.version})"
                ctk.CTkLabel(
                    info_col, text=title_txt, font=ctk.CTkFont(size=13, weight="bold"), anchor="w"
                ).pack(anchor="w")

                banks_preview = ", ".join(mod.bank_names[:5])
                if len(mod.bank_names) > 5:
                    banks_preview += f" (+{len(mod.bank_names) - 5})"
                ctk.CTkLabel(
                    info_col,
                    text=f"Автор: {mod.author}  •  ID: {mod.mod_id}  •  Банки: {banks_preview}",
                    font=ctk.CTkFont(size=11),
                    text_color=P.TEXT_MUTED,
                    anchor="w",
                ).pack(anchor="w")

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=16, pady=(0, 14))

        ctk.CTkButton(
            footer,
            text=t("btn_cancel"),
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_PRIMARY,
            width=120,
            command=self.destroy,
        ).pack(side="right", padx=(8, 0))

        ctk.CTkButton(
            footer,
            text=t("workshop_import"),
            width=190,
            command=self._do_import,
            state="normal" if mods else "disabled",
        ).pack(side="right")

    def _do_import(self) -> None:
        files: list[Path] = []
        for var, mod in self._vars:
            if var.get():
                files.extend(mod.sound_sources)
        if files:
            self._on_import(files)
        self.destroy()


class AdminMenuModal(ctk.CTkToplevel):
    """Hidden Admin Menu (Ctrl+Shift+A or admin.key) to visually edit remote_data.json."""

    BRANDS = [
        "DAF", "Scania", "Volvo", "MAN", "Mercedes", "Renault",
        "Iveco", "Американцы (ATS)", "Разное (Кабина/Навигация)",
    ]

    def __init__(
        self,
        master,
        remote_data: dict[str, Any],
        t: Callable[..., str],
        on_save: Callable[[dict[str, Any]], None],
        current_plugin_config: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(master)
        self._data = copy.deepcopy(remote_data)
        self._current_plugin_config = copy.deepcopy(current_plugin_config) if current_plugin_config else None
        self._on_save = on_save
        self._t = t

        self.title(t("admin_title"))
        self.geometry("880x650")
        self.configure(fg_color=P.BG_MAIN)
        self.transient(master)
        self.grab_set()
        P.apply_frost_window_effects(self, alpha=0.98)

        tabs = ctk.CTkTabview(self, fg_color=P.BG_CARD, segmented_button_selected_color=P.ACCENT)
        tabs.pack(fill="both", expand=True, padx=16, pady=(12, 8))

        self._tab_tuning = tabs.add("Тюнинг по умолчанию")
        self._tab_cat = tabs.add("Каталог модов")
        self._tab_launcher = tabs.add("ЛММП / Лаунчер и ссылки")
        self._tab_donate = tabs.add("Поддержка / Донат")

        self._build_tuning_defaults_editor()
        self._build_catalog_editor()
        self._build_launcher_editor()
        self._build_donate_editor()

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=16, pady=(0, 14))

        self._status_lbl = ctk.CTkLabel(footer, text="", text_color=P.STATUS_GREEN)
        self._status_lbl.pack(side="left")

        ctk.CTkButton(
            footer,
            text=t("btn_cancel"),
            fg_color=P.BG_INPUT,
            hover_color=P.BG_HOVER,
            text_color=P.TEXT_PRIMARY,
            width=110,
            command=self.destroy,
        ).pack(side="right", padx=(8, 0))

        ctk.CTkButton(
            footer,
            text="Сохранить remote_data.json",
            width=210,
            command=self._save_all,
        ).pack(side="right")

    # ---- Subtab 1: Catalog ----
    def _build_catalog_editor(self) -> None:
        left = ctk.CTkScrollableFrame(self._tab_cat, fg_color=P.BG_MAIN, width=280)
        left.pack(side="left", fill="y", padx=(8, 8), pady=8)
        self._cat_list_frame = left

        right = ctk.CTkScrollableFrame(self._tab_cat, fg_color=P.BG_MAIN)
        right.pack(side="right", fill="both", expand=True, padx=(0, 8), pady=8)

        self._cat_title = ctk.CTkEntry(right, placeholder_text="Название мода")
        self._cat_author = ctk.CTkEntry(right, placeholder_text="Автор (например, Max2712)")
        self._cat_brand = ctk.CTkOptionMenu(right, values=self.BRANDS)
        self._cat_tags = ctk.CTkEntry(right, placeholder_text="Теги через запятую: Двигатель, Выхлоп, V8")
        self._cat_url = ctk.CTkEntry(right, placeholder_text="https://...")
        self._cat_desc = ctk.CTkTextbox(right, height=70)
        self._cat_guide = ctk.CTkTextbox(right, height=70)

        for lbl, widget in [
            ("Название:", self._cat_title),
            ("Автор:", self._cat_author),
            ("Марка / Категория:", self._cat_brand),
            ("Теги (через запятую):", self._cat_tags),
            ("Ссылка на скачивание:", self._cat_url),
            ("Описание:", self._cat_desc),
            ("Как установить / достать .bank (extract_guide):", self._cat_guide),
        ]:
            ctk.CTkLabel(right, text=lbl, anchor="w", font=ctk.CTkFont(size=12)).pack(anchor="w", padx=10, pady=(6, 2))
            widget.pack(fill="x", padx=10, pady=(0, 4))

        ctk.CTkButton(right, text="+ Добавить карточку в каталог", command=self._add_catalog_item).pack(
            anchor="e", padx=10, pady=10
        )
        self._render_catalog_list()

    def _render_catalog_list(self) -> None:
        for w in self._cat_list_frame.winfo_children():
            w.destroy()
        for idx, item in enumerate(self._data.get("catalog", [])):
            card = ctk.CTkFrame(self._cat_list_frame, fg_color=P.BG_CARD, corner_radius=8)
            card.pack(fill="x", pady=4, padx=4)
            ctk.CTkLabel(
                card,
                text=f"[{item.get('brand', '')}] {item.get('title', '')}",
                wraplength=200,
                justify="left",
                anchor="w",
                font=ctk.CTkFont(size=12, weight="bold"),
            ).pack(side="left", fill="x", expand=True, padx=8, pady=6)
            ctk.CTkButton(
                card,
                text="✕",
                width=28,
                height=26,
                fg_color=P.DANGER,
                hover_color=P.DANGER_HOVER,
                text_color="#FFFFFF",
                command=lambda i=idx: self._delete_catalog_item(i),
            ).pack(side="right", padx=6)

    def _add_catalog_item(self) -> None:
        title = self._cat_title.get().strip()
        if not title:
            return
        tags = [x.strip() for x in self._cat_tags.get().split(",") if x.strip()]
        item = {
            "id": title.lower().replace(" ", "_")[:40],
            "title": title,
            "author": self._cat_author.get().strip() or "Community",
            "brand": self._cat_brand.get(),
            "tags": tags or ["Двигатель"],
            "description": self._cat_desc.get("1.0", "end").strip(),
            "download_url": self._cat_url.get().strip(),
            "extract_guide": self._cat_guide.get("1.0", "end").strip()
            or "Скачайте архив и перетащите .scs/.zip прямо в окно утилиты.",
        }
        self._data.setdefault("catalog", []).append(item)
        self._cat_title.delete(0, "end")
        self._cat_url.delete(0, "end")
        self._cat_desc.delete("1.0", "end")
        self._cat_guide.delete("1.0", "end")
        self._render_catalog_list()

    def _delete_catalog_item(self, idx: int) -> None:
        items = self._data.get("catalog", [])
        if 0 <= idx < len(items):
            items.pop(idx)
            self._render_catalog_list()

    # ---- Subtab 2: LMMP / Launcher & Custom Links ----
    def _build_launcher_editor(self) -> None:
        scroll = ctk.CTkScrollableFrame(self._tab_launcher, fg_color=P.BG_MAIN)
        scroll.pack(fill="both", expand=True, padx=8, pady=8)
        ld = self._data.get("launcher", {})

        ctk.CTkLabel(
            scroll,
            text=(
                "Настройка вкладки «ЛММП / Лаунчер»: вставьте свои ссылки вручную (пустые URL автоматически скрывают кнопку/блок)."
            ),
            text_color=P.TEXT_MUTED,
            anchor="w",
            wraplength=760,
            justify="left",
        ).pack(fill="x", padx=10, pady=(6, 4))

        self._l_title = ctk.CTkEntry(scroll, placeholder_text="LMMP и мультиплеер")
        self._l_title.insert(0, ld.get("title", ""))
        self._l_title_en = ctk.CTkEntry(scroll, placeholder_text="LMMP & Multiplayer (EN)")
        self._l_title_en.insert(0, ld.get("title_en", ""))
        self._l_sub = ctk.CTkEntry(scroll, placeholder_text="Подзаголовок (RU)")
        self._l_sub.insert(0, ld.get("subtitle", ""))
        self._l_sub_en = ctk.CTkEntry(scroll, placeholder_text="Subtitle (EN)")
        self._l_sub_en.insert(0, ld.get("subtitle_en", ""))
        self._l_badges = ctk.CTkEntry(scroll, placeholder_text="LMMP Ready, SCS Convoy, ETS2 + ATS")
        self._l_badges.insert(0, ", ".join(str(b) for b in ld.get("badges", [])))
        self._l_btn = ctk.CTkEntry(scroll, placeholder_text="Например: Скачать лаунчер LMMP")
        self._l_btn.insert(0, ld.get("download_label", ""))
        self._l_btn_en = ctk.CTkEntry(scroll, placeholder_text="Download Launcher (EN)")
        self._l_btn_en.insert(0, ld.get("download_label_en", ""))
        self._l_url = ctk.CTkEntry(scroll, placeholder_text="Вставьте свою ссылку (пусто = кнопка скрыта)")
        self._l_url.insert(0, ld.get("download_url", ""))
        self._l_desc = ctk.CTkTextbox(scroll, height=70)
        self._l_desc.insert("1.0", ld.get("description", ""))
        self._l_desc_en = ctk.CTkTextbox(scroll, height=60)
        self._l_desc_en.insert("1.0", ld.get("description_en", ""))
        self._l_links = ctk.CTkTextbox(scroll, height=110)
        links_lines = [f"{x.get('label', '')} | {x.get('url', '')}" for x in ld.get("links", []) if x.get("url")]
        self._l_links.insert("1.0", "\n".join(links_lines))

        for lbl, w in [
            ("Заголовок блока (RU):", self._l_title),
            ("Заголовок блока (EN):", self._l_title_en),
            ("Подзаголовок (RU):", self._l_sub),
            ("Подзаголовок (EN):", self._l_sub_en),
            ("Бейджи (через запятую):", self._l_badges),
            ("Текст главной кнопки (RU):", self._l_btn),
            ("Текст главной кнопки (EN):", self._l_btn_en),
            ("URL главной кнопки (вставьте свою ссылку):", self._l_url),
            ("Описание (RU):", self._l_desc),
            ("Описание (EN):", self._l_desc_en),
            ("Ваши ссылки (по одной на строку: Название | https://..., пусто = блок скрыт):", self._l_links),
        ]:
            ctk.CTkLabel(scroll, text=lbl, anchor="w").pack(anchor="w", padx=10, pady=(6, 2))
            w.pack(fill="x", padx=10, pady=(0, 4))

    # ---- Subtab 3: Donate ----
    def _build_donate_editor(self) -> None:
        scroll = ctk.CTkScrollableFrame(self._tab_donate, fg_color=P.BG_MAIN)
        scroll.pack(fill="both", expand=True, padx=8, pady=8)
        dd = self._data.get("donate", {})

        ctk.CTkLabel(
            scroll,
            text=(
                "Добавьте свои ссылки на площадки и реквизиты (пустые списки автоматически скрываются на вкладке)."
            ),
            text_color=P.TEXT_MUTED,
            anchor="w",
            wraplength=760,
            justify="left",
        ).pack(fill="x", padx=10, pady=(6, 4))

        self._d_title = ctk.CTkEntry(scroll, placeholder_text="Заголовок (RU)")
        self._d_title.insert(0, dd.get("title", ""))
        self._d_title_en = ctk.CTkEntry(scroll, placeholder_text="Title (EN)")
        self._d_title_en.insert(0, dd.get("title_en", ""))
        self._d_desc = ctk.CTkTextbox(scroll, height=75)
        self._d_desc.insert("1.0", dd.get("description", ""))
        self._d_desc_en = ctk.CTkTextbox(scroll, height=65)
        self._d_desc_en.insert("1.0", dd.get("description_en", ""))
        self._d_platforms = ctk.CTkTextbox(scroll, height=100)
        self._d_platforms.insert(
            "1.0", "\n".join(f"{x.get('label', '')} | {x.get('url', '')}" for x in dd.get("platforms", []) if x.get("url"))
        )
        self._d_reqs = ctk.CTkTextbox(scroll, height=90)
        self._d_reqs.insert(
            "1.0", "\n".join(f"{x.get('label', '')} | {x.get('value', '')}" for x in dd.get("requisites", []) if x.get("value"))
        )

        for lbl, w in [
            ("Заголовок благодарности (RU):", self._d_title),
            ("Заголовок благодарности (EN):", self._d_title_en),
            ("Текст страницы (RU):", self._d_desc),
            ("Текст страницы (EN):", self._d_desc_en),
            ("Площадки поддержки (по одной на строку: Название | https://...):", self._d_platforms),
            ("Реквизиты для копирования (по одной на строку: Название | Значение):", self._d_reqs),
        ]:
            ctk.CTkLabel(scroll, text=lbl, anchor="w").pack(anchor="w", padx=10, pady=(6, 2))
            w.pack(fill="x", padx=10, pady=(0, 4))

    # ---- Subtab 0: Global Default Tuning for All Users ----
    def _build_tuning_defaults_editor(self) -> None:
        container = ctk.CTkFrame(self._tab_tuning, fg_color=P.BG_MAIN)
        container.pack(fill="both", expand=True, padx=8, pady=8)

        ctk.CTkLabel(
            container,
            text=(
                "Настройки тюнинга по умолчанию для ВСЕХ пользователей (хранятся в remote_data.json → default_tuning).\n"
                "Новые пользователи и нажатие «Сбросить по умолчанию» применят эти значения автоматически "
                "(увеличьте revision, чтобы обновить значения у пользователей, которые не меняли ползунки вручную)."
            ),
            text_color=P.TEXT_MUTED,
            justify="left",
            wraplength=780,
            anchor="w",
        ).pack(fill="x", padx=10, pady=(8, 8))

        btn_row = ctk.CTkFrame(container, fg_color="transparent")
        btn_row.pack(fill="x", padx=10, pady=(0, 8))

        ctk.CTkButton(
            btn_row,
            text="⬇ Взять из текущего тюнинга (+1 revision)",
            width=290,
            command=self._import_current_tuning,
            state="normal" if self._current_plugin_config else "disabled",
        ).pack(side="left")

        self._tuning_json_box = ctk.CTkTextbox(container, font=ctk.CTkFont(family="Consolas", size=12))
        self._tuning_json_box.pack(fill="both", expand=True, padx=10, pady=(0, 8))

        eff = get_effective_default_tuning(self._data)
        self._tuning_json_box.insert("1.0", json.dumps(eff, indent=2, ensure_ascii=False))

    def _import_current_tuning(self) -> None:
        if not self._current_plugin_config:
            return
        try:
            existing = json.loads(self._tuning_json_box.get("1.0", "end"))
            next_rev = int(existing.get("revision", 1) or 1) + 1
        except Exception:
            next_rev = int(self._data.get("default_tuning", {}).get("revision", 1) or 1) + 1
        snap = extract_tuning_snapshot(self._current_plugin_config, revision=next_rev)
        self._tuning_json_box.delete("1.0", "end")
        self._tuning_json_box.insert("1.0", json.dumps(snap, indent=2, ensure_ascii=False))
        self._status_lbl.configure(text=f"Загружены текущие настройки тюнинга (revision {next_rev})", text_color=P.ACCENT_BRIGHT)

    @staticmethod
    def _parse_pipe_lines(raw: str, key2: str) -> list[dict[str, str]]:
        out = []
        for line in raw.splitlines():
            if "|" not in line:
                continue
            left, right = line.split("|", 1)
            if left.strip() and right.strip():
                out.append({"label": left.strip(), key2: right.strip()})
        return out

    def _save_all(self) -> None:
        try:
            parsed_tuning = json.loads(self._tuning_json_box.get("1.0", "end"))
            if isinstance(parsed_tuning, dict):
                self._data["default_tuning"] = parsed_tuning
        except json.JSONDecodeError as exc:
            self._status_lbl.configure(text=f"Ошибка JSON в «Тюнинг по умолчанию»: {exc}", text_color=P.STATUS_ORANGE)
            return

        badges = [b.strip() for b in self._l_badges.get().split(",") if b.strip()]
        self._data["launcher"] = {
            "title": self._l_title.get().strip(),
            "title_en": self._l_title_en.get().strip(),
            "subtitle": self._l_sub.get().strip(),
            "subtitle_en": self._l_sub_en.get().strip(),
            "description": self._l_desc.get("1.0", "end").strip(),
            "description_en": self._l_desc_en.get("1.0", "end").strip(),
            "download_label": self._l_btn.get().strip(),
            "download_label_en": self._l_btn_en.get().strip(),
            "download_url": self._l_url.get().strip(),
            "badges": badges,
            "links": self._parse_pipe_lines(self._l_links.get("1.0", "end"), "url"),
        }
        self._data["donate"] = {
            "title": self._d_title.get().strip(),
            "title_en": self._d_title_en.get().strip(),
            "description": self._d_desc.get("1.0", "end").strip(),
            "description_en": self._d_desc_en.get("1.0", "end").strip(),
            "platforms": self._parse_pipe_lines(self._d_platforms.get("1.0", "end"), "url"),
            "requisites": self._parse_pipe_lines(self._d_reqs.get("1.0", "end"), "value"),
        }
        self._on_save(self._data)
        self._status_lbl.configure(text="remote_data.json успешно сохранён!", text_color=P.STATUS_GREEN)
        self.after(700, self.destroy)
