"""MP-safe Global WinAPI Key Listener for ETS2/ATS window animation & camera perspective tracking.

Uses only standard Windows User32 GetAsyncKeyState + GetForegroundWindow (zero memory access, zero hooks).
Acts as a redundant companion to the C++ plugin's own 60 Hz input thread and mirrors live window/camera state
into live_input.json so cabin muffling reacts reliably in ETS2 & ATS.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

# Allowed target game executables (lowercase)
GAME_EXECUTABLES: dict[str, str] = {
    "eurotrucks2.exe": "ETS2",
    "amtrucks.exe": "ATS",
}

# Windows Virtual-Key name -> VK code mapping (matches plugin/src/common.h)
VK_NAME_TO_CODE: dict[str, int] = {
    "BACKSPACE": 0x08,
    "TAB": 0x09,
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "SPACE": 0x20,
    "PAGEUP": 0x21,
    "PGUP": 0x21,
    "PRIOR": 0x21,
    "PAGEDOWN": 0x22,
    "PGDN": 0x22,
    "NEXT": 0x22,
    "END": 0x23,
    "HOME": 0x24,
    "LEFT": 0x25,
    "UP": 0x26,
    "RIGHT": 0x27,
    "DOWN": 0x28,
    "PRINTSCREEN": 0x2C,
    "INSERT": 0x2D,
    "INS": 0x2D,
    "DELETE": 0x2E,
    "DEL": 0x2E,
    "MULTIPLY": 0x6A,
    "ADD": 0x6B,
    "SUBTRACT": 0x6D,
    "DECIMAL": 0x6E,
    "DIVIDE": 0x6F,
    "PAUSE": 0x13,
    "BREAK": 0x13,
    "SCROLLLOCK": 0x91,
    ";": 0xBA,
    "SEMICOLON": 0xBA,
    "=": 0xBB,
    "EQUAL": 0xBB,
    ",": 0xBC,
    "COMMA": 0xBC,
    "-": 0xBD,
    "MINUS": 0xBD,
    ".": 0xBE,
    "PERIOD": 0xBE,
    "/": 0xBF,
    "SLASH": 0xBF,
    "`": 0xC0,
    "GRAVE": 0xC0,
    "[": 0xDB,
    "BRACKETLEFT": 0xDB,
    "\\": 0xDC,
    "BACKSLASH": 0xDC,
    "]": 0xDD,
    "BRACKETRIGHT": 0xDD,
    "'": 0xDE,
    "APOSTROPHE": 0xDE,
    "MUTE": 0xAD,
    "VOLUMEMUTE": 0xAD,
}
for _i in range(10):
    VK_NAME_TO_CODE[str(_i)] = 0x30 + _i
    VK_NAME_TO_CODE[f"NUMPAD{_i}"] = 0x60 + _i
    VK_NAME_TO_CODE[f"KP_{_i}"] = 0x60 + _i
for _i in range(26):
    VK_NAME_TO_CODE[chr(ord("A") + _i)] = 0x41 + _i
for _i in range(1, 25):
    VK_NAME_TO_CODE[f"F{_i}"] = 0x6F + _i

VK_MENU = 0x12  # Alt key (ignored during Alt+Tab)


def parse_vk_code(key_str: str) -> int:
    """Convert a key name string (e.g. 'U', '/', 'NUMPAD1', 'F8') to a Windows VK code, or 0 if invalid."""
    k = str(key_str or "").strip().upper()
    if not k or k in ("NONE", "DISABLED", "??", "—"):
        return 0
    if k in VK_NAME_TO_CODE:
        return VK_NAME_TO_CODE[k]
    try:
        return int(k, 16) if k.startswith("0X") else int(k)
    except ValueError:
        return 0


def get_foreground_game_name() -> str | None:
    """Return 'ETS2' or 'ATS' if the currently focused Windows foreground window is that game, else None."""
    if os.name != "nt":
        return None
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return None
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not hproc:
            return None
        try:
            buf_len = ctypes.c_ulong(512)
            buf = ctypes.create_unicode_buffer(buf_len.value)
            ok = kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(buf_len))
            if not ok:
                return None
            exe = Path(buf.value).name.lower()
            return GAME_EXECUTABLES.get(exe)
        finally:
            kernel32.CloseHandle(hproc)
    except Exception:
        return None


def is_vk_down(vk: int) -> bool:
    """Return True if the Windows Virtual-Key is currently held down."""
    if os.name != "nt" or vk <= 0:
        return False
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
    except Exception:
        return False


@dataclass
class KeyBindings:
    enabled: bool = False
    camera_tracking: bool = False
    window_left_open_vk: int = 0
    window_left_close_vk: int = 0
    window_right_open_vk: int = 0
    window_right_close_vk: int = 0
    window_toggle_vk: int = 0
    # Maps camera mode int (0..8) -> VK code, plus key 9 -> camera cycle VK
    camera_vks: dict[int, int] = field(default_factory=dict)

    @classmethod
    def from_dsp_config(cls, dsp: dict[str, Any]) -> "KeyBindings":
        cam_vks: dict[int, int] = {}
        raw_cams = dsp.get("camera_keys") or {}
        if isinstance(raw_cams, dict):
            for slot_key, key_name in raw_cams.items():
                vk = parse_vk_code(str(key_name))
                if not vk:
                    continue
                sk = str(slot_key).strip().lower()
                if sk in ("cycle", "camcycle", "9"):
                    cam_vks[9] = vk
                elif sk.isdigit() and 0 <= int(sk) <= 8:
                    cam_vks[int(sk)] = vk

        return cls(
            enabled=bool(dsp.get("enabled", False)),
            camera_tracking=bool(dsp.get("camera_tracking", False)),
            window_left_open_vk=parse_vk_code(str(dsp.get("window_left_open_key", ""))),
            window_left_close_vk=parse_vk_code(str(dsp.get("window_left_close_key", ""))),
            window_right_open_vk=parse_vk_code(str(dsp.get("window_right_open_key", ""))),
            window_right_close_vk=parse_vk_code(str(dsp.get("window_right_close_key", ""))),
            window_toggle_vk=parse_vk_code(str(dsp.get("window_toggle_key", ""))),
            camera_vks=cam_vks,
        )


class AcousticsInputState:
    """Platform-independent state machine for smooth window travel (~1.67s) and exterior camera priority."""

    # Real ETS2/ATS electric window speed: ~1.67s full travel (0.0 -> 1.0)
    HOLD_SPEED_PER_SEC: float = 0.60
    # Smooth single-key toggle glide: ~1.33s full travel
    TOGGLE_SPEED_PER_SEC: float = 0.75

    def __init__(self) -> None:
        self.wnd_left: float = 0.0
        self.wnd_right: float = 0.0
        self.camera_mode: int = 1
        self._toggle_target: float | None = None
        self._prev_toggle_down: bool = False
        self._prev_cam_down: dict[int, bool] = {i: False for i in range(10)}

    @property
    def window_open_amount(self) -> float:
        return max(self.wnd_left, self.wnd_right)

    @property
    def camera_outside(self) -> bool:
        return self.camera_mode != 1

    @property
    def effective_openness(self) -> float:
        """Exterior cameras override cabin muffling (1.0); returning to cabin #1 restores exact window_open_amount."""
        return 1.0 if self.camera_outside else self.window_open_amount

    def reset_for_truck(self) -> None:
        self.camera_mode = 1

    def step(
        self,
        dt: float,
        bindings: KeyBindings,
        is_down: Callable[[int], bool],
    ) -> bool:
        """Advance input state by dt seconds. Returns True if window or camera state changed."""
        dt = max(0.001, min(0.15, dt))
        changed = False

        # Ignore keys while Alt is held (prevents Alt+Tab / Alt+1 shortcuts from triggering cameras)
        alt_held = is_down(VK_MENU)

        # 1. Camera tracking (custom controls.sii keys + default 0..8, 9 cycle, Numpad 0..9)
        if bindings.camera_tracking and not alt_held:
            for digit in range(9):
                custom_vk = bindings.camera_vks.get(digit, 0)
                down = (
                    (custom_vk > 0 and is_down(custom_vk))
                    or is_down(0x30 + digit)
                    or is_down(0x60 + digit)
                )
                if down and not self._prev_cam_down[digit]:
                    if self.camera_mode != digit:
                        self.camera_mode = digit
                        changed = True
                self._prev_cam_down[digit] = down

            cycle_vk = bindings.camera_vks.get(9, 0)
            cycle_down = (
                (cycle_vk > 0 and is_down(cycle_vk))
                or is_down(0x39)
                or is_down(0x69)
            )
            if cycle_down and not self._prev_cam_down[9]:
                self.camera_mode = (self.camera_mode + 1) if (1 <= self.camera_mode < 8) else 1
                changed = True
            self._prev_cam_down[9] = cycle_down

        # 2. Single-key smooth window toggle
        if bindings.window_toggle_vk > 0 and not alt_held:
            tog_down = is_down(bindings.window_toggle_vk)
            if tog_down and not self._prev_toggle_down:
                self._toggle_target = 0.0 if self.window_open_amount >= 0.5 else 1.0
                changed = True
            self._prev_toggle_down = tog_down
        else:
            self._prev_toggle_down = False

        # 3. Hold keys for smooth ~1.67s window open/close animation
        prev_l, prev_r = self.wnd_left, self.wnd_right
        hold_active = False
        if not alt_held:
            if bindings.window_left_open_vk > 0 and is_down(bindings.window_left_open_vk):
                self.wnd_left = min(1.0, self.wnd_left + self.HOLD_SPEED_PER_SEC * dt)
                hold_active = True
            if bindings.window_left_close_vk > 0 and is_down(bindings.window_left_close_vk):
                self.wnd_left = max(0.0, self.wnd_left - self.HOLD_SPEED_PER_SEC * dt)
                hold_active = True
            if bindings.window_right_open_vk > 0 and is_down(bindings.window_right_open_vk):
                self.wnd_right = min(1.0, self.wnd_right + self.HOLD_SPEED_PER_SEC * dt)
                hold_active = True
            if bindings.window_right_close_vk > 0 and is_down(bindings.window_right_close_vk):
                self.wnd_right = max(0.0, self.wnd_right - self.HOLD_SPEED_PER_SEC * dt)
                hold_active = True

        if hold_active:
            self._toggle_target = None
        elif self._toggle_target is not None:
            step_amt = self.TOGGLE_SPEED_PER_SEC * dt
            target = self._toggle_target
            if self.wnd_left < target:
                self.wnd_left = min(target, self.wnd_left + step_amt)
            elif self.wnd_left > target:
                self.wnd_left = max(target, self.wnd_left - step_amt)

            if self.wnd_right < target:
                self.wnd_right = min(target, self.wnd_right + step_amt)
            elif self.wnd_right > target:
                self.wnd_right = max(target, self.wnd_right - step_amt)

            if abs(self.wnd_left - target) < 0.001 and abs(self.wnd_right - target) < 0.001:
                self.wnd_left = target
                self.wnd_right = target
                self._toggle_target = None

        if abs(self.wnd_left - prev_l) > 0.0005 or abs(self.wnd_right - prev_r) > 0.0005:
            changed = True

        return changed


class GlobalKeyListener:
    """Background 30 Hz WinAPI key listener active only while ETS2/ATS is the foreground window."""

    def __init__(
        self,
        on_state_changed: Callable[[dict[str, Any]], None] | None = None,
        poll_interval_sec: float = 1.0 / 30.0,
    ) -> None:
        self._on_state_changed = on_state_changed
        self._poll_interval = poll_interval_sec
        self._lock = threading.Lock()
        self._bindings = KeyBindings()
        self._plugin_data_dir: Path | None = None
        self._state = AcousticsInputState()
        self._seq: int = 0
        self._last_write_time: float = 0.0
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def update_config(self, dsp_config: dict[str, Any], plugin_data_dir: Path | None) -> None:
        with self._lock:
            self._bindings = KeyBindings.from_dsp_config(dsp_config)
            self._plugin_data_dir = plugin_data_dir

    def sync_from_runtime(self, rt: dict[str, Any]) -> None:
        """Keep camera_mode aligned if the game changed truck (which resets camera to Cabin #1)."""
        if not rt or not rt.get("connected"):
            return
        # Only sync if no key write happened in the last 0.4s so we don't clobber active drags
        if (time.monotonic() - self._last_write_time) < 0.4:
            return
        with self._lock:
            if "camera_mode" in rt:
                try:
                    self._state.camera_mode = int(rt["camera_mode"])
                except (TypeError, ValueError):
                    pass

    def start(self) -> None:
        if os.name != "nt":
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="GlobalKeyListener", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None

    def _write_live_input(self, plugin_dir: Path, payload: dict[str, Any]) -> None:
        try:
            if not plugin_dir.exists():
                return
            tmp = plugin_dir / "live_input.json.tmp"
            dst = plugin_dir / "live_input.json"
            tmp.write_text(json.dumps(payload), encoding="utf-8")
            tmp.replace(dst)
        except OSError as exc:
            logger.debug("live_input.json write skipped: %s", exc)

    def _run(self) -> None:
        last_t = time.monotonic()
        pending_flush = False

        while not self._stop_event.is_set():
            now = time.monotonic()
            dt = now - last_t
            last_t = now

            fg_game = get_foreground_game_name()
            if fg_game is not None:
                with self._lock:
                    bindings = self._bindings
                    plugin_dir = self._plugin_data_dir
                    if bindings.enabled or bindings.camera_tracking:
                        changed = self._state.step(dt, bindings, is_vk_down)
                        if changed:
                            pending_flush = True

                        if pending_flush and (now - self._last_write_time) >= 0.045:
                            self._seq += 1
                            self._last_write_time = now
                            pending_flush = False
                            payload = {
                                "seq": self._seq,
                                "timestamp": time.time(),
                                "game": fg_game,
                                "wnd_left": round(self._state.wnd_left, 4),
                                "wnd_right": round(self._state.wnd_right, 4),
                                "camera_mode": self._state.camera_mode,
                                "camera_outside": self._state.camera_outside,
                            }
                            if plugin_dir is not None:
                                self._write_live_input(plugin_dir, payload)
                            if self._on_state_changed is not None:
                                try:
                                    self._on_state_changed(payload)
                                except Exception:
                                    pass

            self._stop_event.wait(self._poll_interval)
