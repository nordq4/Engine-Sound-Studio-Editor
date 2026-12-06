"""Remote catalog, launcher/partner links, donate config, and GitHub Releases update checker."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from manager.core.paths import get_bundle_root, get_executable_dir, get_remote_cache_file
from manager.version import APP_VERSION, GITHUB_RELEASES_API, REMOTE_DATA_URL

logger = logging.getLogger(__name__)


def _parse_version_tuple(v: str) -> tuple[int, ...]:
    cleaned = v.strip().lstrip("vV")
    parts = []
    for tok in cleaned.split("."):
        num = "".join(ch for ch in tok if ch.isdigit())
        parts.append(int(num) if num else 0)
    return tuple(parts) if parts else (0,)


class RemoteDataService:
    """Loads remote_data.json from GitHub with offline local cache & bundled fallback."""

    def __init__(self, remote_url: str = REMOTE_DATA_URL) -> None:
        self._url = remote_url
        self._cache_file = get_remote_cache_file()
        self._bundled_file = get_bundle_root() / "remote_data.json"
        self._local_override_file = get_executable_dir() / "remote_data.json"
        self.data: dict[str, Any] = self.load_local_or_cached()

    def load_local_or_cached(self) -> dict[str, Any]:
        for candidate in (self._local_override_file, self._cache_file, self._bundled_file):
            if candidate.exists():
                try:
                    parsed = json.loads(candidate.read_text(encoding="utf-8"))
                    if isinstance(parsed, dict) and "catalog" in parsed:
                        self.data = parsed
                        return parsed
                except Exception as exc:
                    logger.warning("Could not load %s: %s", candidate, exc)
        self.data = {"catalog": [], "launcher": {}, "donate": {}}
        return self.data

    def fetch_remote(self, timeout: float = 6.0) -> tuple[bool, dict[str, Any]]:
        try:
            import requests  # type: ignore

            resp = requests.get(self._url, timeout=timeout)
            resp.raise_for_status()
            parsed = resp.json()
            if isinstance(parsed, dict) and "catalog" in parsed:
                self.data = parsed
                try:
                    self._cache_file.write_text(
                        json.dumps(parsed, indent=2, ensure_ascii=False), encoding="utf-8"
                    )
                except OSError:
                    pass
                return (True, parsed)
        except Exception as exc:
            logger.info("Remote data fetch skipped/failed (using cache): %s", exc)
        return (False, self.data)

    def save_remote_data(self, updated: dict[str, Any], target_path: Path | None = None) -> Path:
        """Persist edited remote_data.json from the Hidden Admin Menu."""
        self.data = updated
        out_path = target_path or (get_executable_dir() / "remote_data.json")
        text = json.dumps(updated, indent=2, ensure_ascii=False) + "\n"
        out_path.write_text(text, encoding="utf-8")
        try:
            self._cache_file.write_text(text, encoding="utf-8")
        except OSError:
            pass
        return out_path


def check_github_updates(timeout: float = 6.0) -> dict[str, Any]:
    """Query GitHub Releases API for newer versions of TS-Sound-Studio."""
    result: dict[str, Any] = {
        "ok": False,
        "has_update": False,
        "current_version": APP_VERSION,
        "latest_version": APP_VERSION,
        "download_url": f"https://github.com/nordq4/TS-Sound-Studio/releases",
        "release_notes": "",
        "error": "",
    }
    try:
        import requests  # type: ignore

        resp = requests.get(
            GITHUB_RELEASES_API,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "TS-Sound-Studio"},
            timeout=timeout,
        )
        if resp.status_code == 404:
            result["ok"] = True
            return result
        resp.raise_for_status()
        payload = resp.json()
        latest_tag = str(payload.get("tag_name") or APP_VERSION)
        result["ok"] = True
        result["latest_version"] = latest_tag.lstrip("vV")
        result["download_url"] = str(payload.get("html_url") or result["download_url"])
        for asset in payload.get("assets", []):
            aname = str(asset.get("name") or "")
            aurl = str(asset.get("browser_download_url") or "")
            if aname.lower().endswith("setup.exe") and aurl:
                result["download_url"] = aurl
                break
        result["release_notes"] = str(payload.get("body") or "")
        result["has_update"] = _parse_version_tuple(latest_tag) > _parse_version_tuple(APP_VERSION)
    except Exception as exc:
        result["error"] = str(exc)
    return result
