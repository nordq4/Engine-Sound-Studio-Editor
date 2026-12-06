"""Live multi-language localization manager."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Callable

from manager.core.paths import get_assets_dir

logger = logging.getLogger(__name__)


class I18nManager:
    def __init__(self, locales_path: Path | None = None, default_lang: str = "ru") -> None:
        self._path = locales_path or (get_assets_dir() / "locales.json")
        self._data: dict[str, dict[str, str]] = {}
        self._languages: dict[str, str] = {}
        self._lang = default_lang
        self._listeners: list[Callable[[str], None]] = []
        self._load()

    def _load(self) -> None:
        try:
            with self._path.open("r", encoding="utf-8") as f:
                raw = json.load(f)
            self._languages = raw.get("_languages", {"ru": "Русский", "en": "English"})
            self._data = {k: v for k, v in raw.items() if not k.startswith("_") and isinstance(v, dict)}
            if self._lang not in self._data:
                self._lang = "ru" if "ru" in self._data else next(iter(self._data), "en")
        except Exception as exc:
            logger.error("Failed to load locales.json: %s", exc)
            self._languages = {"ru": "Русский", "en": "English"}
            self._data = {"ru": {}, "en": {}}

    @property
    def language(self) -> str:
        return self._lang

    @property
    def available_languages(self) -> dict[str, str]:
        return dict(self._languages)

    def set_language(self, lang_code: str) -> None:
        if lang_code not in self._data:
            return
        if lang_code == self._lang:
            return
        self._lang = lang_code
        for cb in list(self._listeners):
            try:
                cb(lang_code)
            except Exception as exc:
                logger.warning("i18n listener error: %s", exc)

    def subscribe(self, callback: Callable[[str], None]) -> None:
        if callback not in self._listeners:
            self._listeners.append(callback)

    def t(self, key: str, **kwargs: object) -> str:
        text = self._data.get(self._lang, {}).get(key)
        if text is None:
            text = self._data.get("en", {}).get(key)
        if text is None:
            text = self._data.get("ru", {}).get(key, key)
        if kwargs:
            try:
                return text.format(**kwargs)
            except Exception:
                return text
        return text
