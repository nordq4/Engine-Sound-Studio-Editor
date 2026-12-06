"""Background process monitor for eurotrucks2.exe and amtrucks.exe using psutil."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

logger = logging.getLogger(__name__)

GAME_PROCESS_NAMES = {
    "eurotrucks2.exe": "ETS2",
    "eurotrucks2": "ETS2",
    "amtrucks.exe": "ATS",
    "amtrucks": "ATS",
}


def detect_running_game() -> str | None:
    """Return 'ETS2', 'ATS', or None depending on currently running processes."""
    try:
        import psutil  # type: ignore

        for proc in psutil.process_iter(["name"]):
            try:
                pname = (proc.info.get("name") or "").lower()
                if pname in GAME_PROCESS_NAMES:
                    return GAME_PROCESS_NAMES[pname]
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    except ImportError:
        pass
    except Exception as exc:
        logger.debug("psutil scan error: %s", exc)
    return None


class GameProcessMonitor:
    """Polls running game processes and invokes callbacks on launch/exit/tick."""

    def __init__(
        self,
        on_game_launched: Callable[[str], None],
        on_game_exited: Callable[[str], None],
        on_poll_tick: Callable[[str | None], None],
        interval_sec: float = 2.0,
    ) -> None:
        self._on_launched = on_game_launched
        self._on_exited = on_game_exited
        self._on_tick = on_poll_tick
        self._interval = interval_sec
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._active_game: str | None = None

    @property
    def running_game(self) -> str | None:
        return self._active_game

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="GameProcessMonitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            detected = detect_running_game()
            prev = self._active_game
            self._active_game = detected

            if detected and detected != prev:
                try:
                    self._on_launched(detected)
                except Exception as exc:
                    logger.warning("on_game_launched callback error: %s", exc)
            elif prev and not detected:
                try:
                    self._on_exited(prev)
                except Exception as exc:
                    logger.warning("on_game_exited callback error: %s", exc)

            try:
                self._on_tick(detected)
            except Exception as exc:
                logger.debug("on_poll_tick error: %s", exc)

            self._stop_event.wait(self._interval)
