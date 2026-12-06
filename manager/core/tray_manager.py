"""System tray icon (pystray + Pillow) and Windows bottom-right Toast notifications (winotify)."""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Callable

from manager.core.paths import get_assets_dir
from manager.version import APP_NAME

logger = logging.getLogger(__name__)


def show_windows_toast(title: str, message: str, enabled: bool = True) -> None:
    """Show a Windows bottom-right Toast notification via winotify."""
    if not enabled or os.name != "nt":
        return
    try:
        from winotify import Notification  # type: ignore

        icon_path = get_assets_dir() / "icon.png"
        toast = Notification(
            app_id=APP_NAME,
            title=title,
            msg=message,
            icon=str(icon_path) if icon_path.exists() else "",
            duration="short",
        )
        toast.show()
    except Exception as exc:
        logger.debug("Toast notification unavailable: %s", exc)


class SystemTrayManager:
    """Manages Windows system tray icon with context menu."""

    def __init__(
        self,
        on_open: Callable[[], None],
        on_toggle_mute: Callable[[], None],
        on_toggle_dim: Callable[[], None],
        on_exit: Callable[[], None],
        label_getter: Callable[[str], str],
    ) -> None:
        self._on_open = on_open
        self._on_toggle_mute = on_toggle_mute
        self._on_toggle_dim = on_toggle_dim
        self._on_exit = on_exit
        self._t = label_getter
        self._icon = None
        self._thread: threading.Thread | None = None

    def _load_image(self):
        from PIL import Image, ImageDraw  # type: ignore

        icon_png = get_assets_dir() / "icon.png"
        if icon_png.exists():
            return Image.open(icon_png)
        img = Image.new("RGBA", (64, 64), (28, 31, 36, 255))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle([8, 8, 56, 56], radius=12, outline=(168, 216, 240, 255), width=4)
        return img

    def start(self) -> None:
        if self._icon is not None:
            return
        try:
            import pystray  # type: ignore

            menu = pystray.Menu(
                pystray.MenuItem(lambda _: self._t("tray_open"), lambda icon, item: self._on_open(), default=True),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(lambda _: self._t("tray_mute"), lambda icon, item: self._on_toggle_mute()),
                pystray.MenuItem(lambda _: self._t("tray_dim"), lambda icon, item: self._on_toggle_dim()),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(lambda _: self._t("tray_exit"), lambda icon, item: self._on_exit()),
            )
            self._icon = pystray.Icon(APP_NAME, self._load_image(), APP_NAME, menu)
            self._thread = threading.Thread(target=self._icon.run, name="SystemTray", daemon=True)
            self._thread.start()
        except Exception as exc:
            logger.info("System tray unavailable on this platform: %s", exc)
            self._icon = None

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
            self._icon = None
