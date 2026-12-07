"""Read-only Windows Shared Memory reader for live C++ plugin acoustics status (display-only)."""

from __future__ import annotations

import ctypes
import os
import struct
from typing import Any

SHARED_ACOUSTICS_NAME = b"Local\\TS_Sound_Studio_Acoustics_v1"
SHARED_ACOUSTICS_MAGIC = 0x54535331  # 'TSS1'
SHARED_ACOUSTICS_VERSION = 1
_STRUCT_FMT = "<IIIIfffffffIIIII"
_STRUCT_SIZE = struct.calcsize(_STRUCT_FMT)  # 64 bytes

assert _STRUCT_SIZE == 64


def unpack_shared_acoustics(raw: bytes) -> dict[str, Any] | None:
    """Unpack 64-byte shared_acoustics_t buffer into a dict for UI display."""
    if not raw or len(raw) < _STRUCT_SIZE:
        return None
    fields = struct.unpack(_STRUCT_FMT, raw[:_STRUCT_SIZE])
    magic, version, seq, connected = fields[0], fields[1], fields[2], fields[3]
    if magic != SHARED_ACOUSTICS_MAGIC or version != SHARED_ACOUSTICS_VERSION:
        return None

    (
        wnd_left,
        wnd_right,
        window_pos,
        effective_open,
        smooth_openness,
        cutoff_hz,
        head_offset_x,
        is_outside,
        head_outside,
        lpf_bypassed,
        mem_source_ok,
        _reserved,
    ) = fields[4:]

    return {
        "seq": int(seq),
        "connected": bool(connected),
        "wnd_left": float(wnd_left),
        "wnd_right": float(wnd_right),
        "window_pos": float(window_pos),
        "effective_open": float(effective_open),
        "smooth_openness": float(smooth_openness),
        "muffle_cutoff_hz": float(cutoff_hz),
        "head_offset_x": float(head_offset_x),
        "is_outside": bool(is_outside),
        "camera_outside": bool(is_outside and not head_outside),
        "head_outside": bool(head_outside),
        "lpf_bypassed": bool(lpf_bypassed),
        "mem_source_ok": bool(mem_source_ok),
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
            ptr = kernel32.MapViewOfFile(handle, FILE_MAP_READ, 0, 0, _STRUCT_SIZE)
            if not ptr:
                return None
            try:
                raw = ctypes.string_at(ptr, _STRUCT_SIZE)
                return unpack_shared_acoustics(raw)
            finally:
                kernel32.UnmapViewOfFile(ptr)
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return None
