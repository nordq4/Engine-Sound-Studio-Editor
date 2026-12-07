"""Bidirectional lock-free Windows Shared Memory bridge between Python UI and C++ plugin.

Channel 1 (C++ -> Python, 64 bytes): Local\\TS_Sound_Studio_Acoustics_v1
  Live wnd_left, wnd_right, effective_open, cutoff_hz, camera_mode, lpf_bypassed (display-only in UI).

Channel 2 (Python -> C++, 80 bytes): Local\\TS_Sound_Studio_Control_v1
  Zero-latency live DSP & volume sliders pushed directly to C++ on every slider/toggle change and applied
  on the very next telemetry_frame without restarting the game.
"""

from __future__ import annotations

import ctypes
import os
import struct
from typing import Any

# ---- Channel 1: C++ -> Python (Acoustics Status, 64 bytes) ----
SHARED_ACOUSTICS_NAME = b"Local\\TS_Sound_Studio_Acoustics_v1"
SHARED_ACOUSTICS_MAGIC = 0x54535331  # 'TSS1'
SHARED_ACOUSTICS_VERSION = 1
_ACOUSTICS_FMT = "<IIIIfffffffIIIII"
_ACOUSTICS_SIZE = struct.calcsize(_ACOUSTICS_FMT)
assert _ACOUSTICS_SIZE == 64

# ---- Channel 2: Python -> C++ (Live Control, 80 bytes) ----
SHARED_CONTROL_NAME = b"Local\\TS_Sound_Studio_Control_v1"
SHARED_CONTROL_MAGIC = 0x54534331  # 'TSC1'
SHARED_CONTROL_VERSION = 1
_CONTROL_FMT = "<IIIIIffffffffffffffI"
_CONTROL_SIZE = struct.calcsize(_CONTROL_FMT)
assert _CONTROL_SIZE == 80


def unpack_shared_acoustics(raw: bytes) -> dict[str, Any] | None:
    """Unpack 64-byte shared_acoustics_t buffer into a dict for UI display."""
    if not raw or len(raw) < _ACOUSTICS_SIZE:
        return None
    fields = struct.unpack(_ACOUSTICS_FMT, raw[:_ACOUSTICS_SIZE])
    magic, version, seq, connected = fields[0], fields[1], fields[2], fields[3]
    if magic != SHARED_ACOUSTICS_MAGIC or version != SHARED_ACOUSTICS_VERSION:
        return None

    (
        wnd_left,
        wnd_right,
        cabin_out,
        effective_open,
        smooth_openness,
        cutoff_hz,
        head_offset_x,
        is_outside,
        head_outside,
        lpf_bypassed,
        source_mode,
        camera_mode,
    ) = fields[4:]

    return {
        "seq": int(seq),
        "connected": bool(connected),
        "wnd_left": float(wnd_left),
        "wnd_right": float(wnd_right),
        "cabin_out": float(cabin_out),
        "window_pos": float(max(wnd_left, wnd_right)),
        "effective_open": float(effective_open),
        "smooth_openness": float(smooth_openness),
        "muffle_cutoff_hz": float(cutoff_hz),
        "head_offset_x": float(head_offset_x),
        "is_outside": bool(is_outside),
        "camera_outside": bool(camera_mode == 2 or (cabin_out > 0.5 and not head_outside)),
        "head_outside": bool(head_outside or camera_mode == 5),
        "lpf_bypassed": bool(lpf_bypassed),
        "mem_source_ok": bool(source_mode in (1, 2)),
        "source_mode": int(source_mode),
        "camera_mode": int(camera_mode) if camera_mode in (1, 2, 5) else (2 if is_outside else 1),
    }


def read_shared_acoustics() -> dict[str, Any] | None:
    """Read live C++ plugin acoustics state from Windows Shared Memory (returns None if inactive)."""
    if os.name != "nt":
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        FILE_MAP_READ = 0x0004
        kernel32.OpenFileMappingA.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_char_p]
        kernel32.OpenFileMappingA.restype = ctypes.c_void_p
        kernel32.MapViewOfFile.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_size_t]
        kernel32.MapViewOfFile.restype = ctypes.c_void_p
        kernel32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]

        handle = kernel32.OpenFileMappingA(FILE_MAP_READ, 0, SHARED_ACOUSTICS_NAME)
        if not handle:
            return None
        try:
            ptr = kernel32.MapViewOfFile(handle, FILE_MAP_READ, 0, 0, _ACOUSTICS_SIZE)
            if not ptr:
                return None
            try:
                raw = ctypes.string_at(ptr, _ACOUSTICS_SIZE)
                return unpack_shared_acoustics(raw)
            finally:
                kernel32.UnmapViewOfFile(ptr)
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return None


def pack_shared_control(plugin_config: dict[str, Any], seq: int) -> bytes:
    """Pack Python UI DSP & volume settings into the exact 80-byte C++ shared_control_t struct."""
    dsp = plugin_config.get("dsp", {}) or {}
    vols = plugin_config.get("volumes", {}) or {}

    return struct.pack(
        _CONTROL_FMT,
        SHARED_CONTROL_MAGIC,
        SHARED_CONTROL_VERSION,
        int(seq) & 0xFFFFFFFF,
        1 if bool(dsp.get("enabled", False)) else 0,
        1 if bool(dsp.get("camera_tracking", False)) else 0,
        float(dsp.get("cabin_muffle_hz", 2000.0)),
        float(dsp.get("open_window_hz", 22000.0)),
        float(dsp.get("muffle_strength", 1.0)),
        float(dsp.get("bass_gain_db", 0.0)),
        float(dsp.get("low_crossover_hz", 180.0)),
        float(vols.get("environment", 0.60)),
        float(vols.get("master", 0.75)),
        float(vols.get("engine", 0.65)),
        float(vols.get("exhaust", 0.65)),
        float(vols.get("turbo", 0.55)),
        float(vols.get("brakes", 0.75)),
        float(vols.get("interior", 0.80)),
        float(vols.get("warnings", 0.80)),
        float(vols.get("navigation", 0.80)),
        0,
    )


def unpack_shared_control(raw: bytes) -> dict[str, Any] | None:
    """Unpack 80-byte shared_control_t buffer (used for verification & unit tests)."""
    if not raw or len(raw) < _CONTROL_SIZE:
        return None
    fields = struct.unpack(_CONTROL_FMT, raw[:_CONTROL_SIZE])
    magic, version, seq, dsp_en, cam_tr = fields[:5]
    if magic != SHARED_CONTROL_MAGIC or version != SHARED_CONTROL_VERSION:
        return None
    (
        cabin_hz,
        open_hz,
        strength,
        bass_db,
        crossover,
        v_env,
        v_master,
        v_eng,
        v_exh,
        v_trb,
        v_brk,
        v_int,
        v_wrn,
        v_nav,
        _res,
    ) = fields[5:]
    return {
        "seq": int(seq),
        "dsp_enabled": bool(dsp_en),
        "camera_tracking": bool(cam_tr),
        "cabin_muffle_hz": float(cabin_hz),
        "open_window_hz": float(open_hz),
        "muffle_strength": float(strength),
        "bass_gain_db": float(bass_db),
        "low_crossover_hz": float(crossover),
        "vol_environment": float(v_env),
        "vol_master": float(v_master),
        "vol_engine": float(v_eng),
        "vol_exhaust": float(v_exh),
        "vol_turbo": float(v_trb),
        "vol_brakes": float(v_brk),
        "vol_interior": float(v_int),
        "vol_warnings": float(v_wrn),
        "vol_navigation": float(v_nav),
    }


class SharedControlWriter:
    """Persistent Windows Shared Memory writer so C++ plugin reads live UI slider edits every frame."""

    def __init__(self) -> None:
        self._handle: int | None = None
        self._view: int | None = None
        self._seq: int = 0

    def _ensure_open(self) -> bool:
        if os.name != "nt":
            return False
        if self._view:
            return True
        try:
            kernel32 = ctypes.windll.kernel32
            INVALID_HANDLE_VALUE = ctypes.c_void_p(-1)
            PAGE_READWRITE = 0x04
            FILE_MAP_ALL_ACCESS = 0xF001F
            kernel32.CreateFileMappingA.argtypes = [
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_char_p,
            ]
            kernel32.CreateFileMappingA.restype = ctypes.c_void_p
            kernel32.MapViewOfFile.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_size_t,
            ]
            kernel32.MapViewOfFile.restype = ctypes.c_void_p

            handle = kernel32.CreateFileMappingA(
                INVALID_HANDLE_VALUE,
                None,
                PAGE_READWRITE,
                0,
                _CONTROL_SIZE,
                SHARED_CONTROL_NAME,
            )
            if not handle:
                return False
            view = kernel32.MapViewOfFile(handle, FILE_MAP_ALL_ACCESS, 0, 0, _CONTROL_SIZE)
            if not view:
                kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
                kernel32.CloseHandle(handle)
                return False
            self._handle = handle
            self._view = view
            return True
        except Exception:
            return False

    def push(self, plugin_config: dict[str, Any]) -> bool:
        if not self._ensure_open():
            return False
        try:
            self._seq = (self._seq + 1) & 0xFFFFFFFF
            if self._seq == 0:
                self._seq = 1
            payload = pack_shared_control(plugin_config, self._seq)
            ctypes.memmove(self._view, payload, _CONTROL_SIZE)
            return True
        except Exception:
            return False

    def close(self) -> None:
        if os.name != "nt":
            return
        try:
            kernel32 = ctypes.windll.kernel32
            if self._view:
                kernel32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
                kernel32.UnmapViewOfFile(self._view)
                self._view = None
            if self._handle:
                kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
                kernel32.CloseHandle(self._handle)
                self._handle = None
        except Exception:
            pass


_CONTROL_WRITER = SharedControlWriter()


def push_live_control(plugin_config: dict[str, Any]) -> bool:
    """Immediately push UI slider & toggle values to C++ plugin via Windows Shared Memory (0 ms latency)."""
    return _CONTROL_WRITER.push(plugin_config)


def close_live_control() -> None:
    """Release persistent Shared Memory handle on application exit."""
    _CONTROL_WRITER.close()
