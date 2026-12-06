"""Audio output device enumeration (pycaw / FMOD runtime_status / sounddevice fallback)."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class AudioDevice:
    index: int
    name: str


def enumerate_output_devices(runtime_status: dict[str, Any] | None = None) -> list[AudioDevice]:
    """Return available audio output devices.

    Prefers live FMOD driver list when the plugin is connected (guaranteed 1:1 index match),
    otherwise queries Windows WASAPI via pycaw, then optional sounddevice fallback.
    """
    # 1. If the C++ DLL reported live FMOD output devices, use them directly!
    if runtime_status and isinstance(runtime_status.get("output_devices"), list):
        fmod_devs = [
            AudioDevice(index=int(d.get("index", i)), name=str(d.get("name", "")))
            for i, d in enumerate(runtime_status["output_devices"])
            if d.get("name")
        ]
        if fmod_devs:
            return fmod_devs

    # 2. Windows WASAPI output devices via pycaw
    if os.name == "nt":
        try:
            from pycaw.pycaw import AudioUtilities  # type: ignore
            from pycaw.constants import EDataFlow, DEVICE_STATE  # type: ignore

            raw_devices = AudioUtilities.GetAllDevices(
                data_flow=EDataFlow.eRender.value,
                device_state=DEVICE_STATE.ACTIVE.value,
            )
            devices: list[AudioDevice] = []
            for idx, dev in enumerate(raw_devices):
                name = getattr(dev, "FriendlyName", None)
                if name:
                    devices.append(AudioDevice(index=idx, name=str(name)))
            if devices:
                return devices
        except Exception as exc:
            logger.debug("pycaw enumeration unavailable: %s", exc)

    # 3. Optional sounddevice fallback
    try:
        import sounddevice as sd  # type: ignore

        devices = []
        for idx, info in enumerate(sd.query_devices()):
            if info.get("max_output_channels", 0) > 0:
                devices.append(AudioDevice(index=idx, name=str(info.get("name", f"Device {idx}"))))
        if devices:
            return devices
    except Exception:
        pass

    return [AudioDevice(index=-1, name="По умолчанию (Система)")]
