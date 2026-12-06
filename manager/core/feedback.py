"""Telegram Bot API feedback sender with sanitized diagnostics and 60s anti-spam cooldown."""

from __future__ import annotations

import datetime
import getpass
import logging
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from manager.core.paths import get_log_file, get_reports_dir
from manager.version import APP_VERSION

logger = logging.getLogger(__name__)

COOLDOWN_SECONDS = 60


def _load_telegram_secrets() -> tuple[str, str]:
    """Load TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from local telegram_secrets.py (gitignored)."""
    try:
        from manager import telegram_secrets  # type: ignore

        token = str(getattr(telegram_secrets, "TELEGRAM_BOT_TOKEN", "") or "").strip()
        chat_id = str(getattr(telegram_secrets, "TELEGRAM_CHAT_ID", "") or "").strip()
        return (token, chat_id)
    except ImportError:
        return (
            os.environ.get("TS_SOUND_STUDIO_TG_TOKEN", "").strip(),
            os.environ.get("TS_SOUND_STUDIO_TG_CHAT_ID", "").strip(),
        )


def sanitize_personal_data(text: str) -> str:
    """Strip Windows/Linux usernames and home directory paths from diagnostic text."""
    if not text:
        return ""
    out = text
    # Mask Windows Users path: C:\Users\<name>\... -> C:\Users\<USER>\...
    out = re.sub(r"([A-Za-z]:\\Users\\)[^\\/\s]+", r"\1<USER>", out, flags=re.IGNORECASE)
    # Mask Linux/macOS /home/<name> or /Users/<name>
    out = re.sub(r"(/(?:home|Users)/)[^/\s]+", r"\1<USER>", out)

    try:
        username = getpass.getuser()
        if username and len(username) >= 2:
            out = re.sub(re.escape(username), "<USER>", out, flags=re.IGNORECASE)
    except Exception:
        pass
    return out


def build_diagnostic_log(
    active_game: str,
    dll_status: str,
    enabled_banks: list[str],
    truck_profile: str,
    log_path: Path | None = None,
) -> str:
    """Build sanitized diagnostic report with last 30 lines of app.log."""
    lp = log_path or get_log_file()
    tail_lines: list[str] = []
    if lp.exists():
        try:
            all_lines = lp.read_text(encoding="utf-8", errors="ignore").splitlines()
            tail_lines = all_lines[-30:]
        except OSError:
            tail_lines = ["<could not read app.log>"]

    header = [
        f"App Version: {APP_VERSION}",
        f"Active Game: {active_game}",
        f"DLL Status: {dll_status}",
        f"Selected Profile: {truck_profile or 'default'}",
        f"Enabled Banks ({len(enabled_banks)}): {', '.join(enabled_banks) if enabled_banks else 'none'}",
        "--- Last 30 lines of app.log ---",
    ]
    raw = "\n".join(header + tail_lines)
    return sanitize_personal_data(raw)


@dataclass
class FeedbackResult:
    sent_online: bool
    cooldown_remaining: int = 0
    saved_local_path: Path | None = None
    error: str = ""


class FeedbackService:
    """Sends bug reports and feature ideas to developer Telegram bot with anti-spam protection."""

    def __init__(self, reports_dir: Path | None = None) -> None:
        self._last_sent_ts: float = 0.0
        self._reports_dir = reports_dir or get_reports_dir()

    def remaining_cooldown(self) -> int:
        elapsed = time.monotonic() - self._last_sent_ts
        if self._last_sent_ts <= 0 or elapsed >= COOLDOWN_SECONDS:
            return 0
        return max(1, int(COOLDOWN_SECONDS - elapsed))

    def _save_local(self, kind: str, description: str, contact: str, diag_log: str | None) -> Path:
        self._reports_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        path = self._reports_dir / f"report_{kind}_{stamp}.txt"
        parts = [
            f"Type: {kind}",
            f"Version: {APP_VERSION}",
            f"Contact: {contact or 'N/A'}",
            "",
            "Description:",
            description,
        ]
        if diag_log:
            parts.extend(["", "=== Diagnostics ===", diag_log])
        path.write_text("\n".join(parts), encoding="utf-8")
        return path

    def send_feedback(
        self,
        kind: str,
        description: str,
        contact: str,
        diag_log: str | None = None,
        timeout: float = 8.0,
    ) -> FeedbackResult:
        wait = self.remaining_cooldown()
        if wait > 0:
            return FeedbackResult(sent_online=False, cooldown_remaining=wait, error="cooldown")

        token, chat_id = _load_telegram_secrets()
        tag = "🐞 БАГ" if kind == "bug" else "💡 ИДЕЯ"
        safe_desc = sanitize_personal_data(description.strip())
        safe_contact = sanitize_personal_data(contact.strip())

        msg_text = (
            f"<b>{tag} | TS-Sound-Studio v{APP_VERSION}</b>\n"
            f"<b>Контакт:</b> {safe_contact or 'не указан'}\n\n"
            f"{safe_desc}"
        )

        if not token or not chat_id:
            saved = self._save_local(kind, safe_desc, safe_contact, diag_log)
            self._last_sent_ts = time.monotonic()
            return FeedbackResult(
                sent_online=False,
                saved_local_path=saved,
                error="Telegram secrets not configured",
            )

        try:
            import requests  # type: ignore

            base_api = f"https://api.telegram.org/bot{token}"
            r1 = requests.post(
                f"{base_api}/sendMessage",
                data={
                    "chat_id": chat_id,
                    "text": msg_text[:4000],
                    "parse_mode": "HTML",
                },
                timeout=timeout,
            )
            r1.raise_for_status()

            if diag_log:
                files = {"document": ("diagnostics.log", diag_log.encode("utf-8"), "text/plain")}
                r2 = requests.post(
                    f"{base_api}/sendDocument",
                    data={"chat_id": chat_id, "caption": f"Diagnostics ({kind}) v{APP_VERSION}"},
                    files=files,
                    timeout=timeout,
                )
                r2.raise_for_status()

            self._last_sent_ts = time.monotonic()
            return FeedbackResult(sent_online=True)
        except Exception as exc:
            logger.warning("Telegram feedback send failed: %s", exc)
            saved = self._save_local(kind, safe_desc, safe_contact, diag_log)
            self._last_sent_ts = time.monotonic()
            return FeedbackResult(sent_online=False, saved_local_path=saved, error=str(exc))
