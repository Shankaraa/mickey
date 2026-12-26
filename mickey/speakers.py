"""Is the computer itself making sound right now?

Why: in always-listen mode the microphone hears the room, and the room includes the computer's own speakers. A video
or a call that says "Hey Mickey, send it" must never be able to wake Mickey or approve a Send. So an utterance that
overlaps with sound coming out of the speakers is thrown away before it is even transcribed.

This reads the system output level (the same number as the volume meter), not the audio itself. Nothing is recorded.
  Windows: the default output device's peak meter (Core Audio, through comtypes).
  Linux:   `pactl` (PulseAudio / PipeWire): a running sink input means something is playing.
If the level can't be read, `playing()` returns None, which means "I can't tell", and the caller says so honestly.
"""
from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
from typing import Callable, Optional

log = logging.getLogger("mickey.speakers")

LOUD = 0.004          # peak level (0..1) that counts as sound; system silence reads 0.0
SAMPLE_HZ = 10.0
HISTORY_S = 30.0


def _windows_meter() -> Optional[Callable[[], float]]:
    try:
        import ctypes
        from ctypes import POINTER, c_float, c_void_p, byref
        import comtypes
        from comtypes import COMMETHOD, GUID, HRESULT, IUnknown, CLSCTX_ALL

        class IAudioMeterInformation(IUnknown):
            _iid_ = GUID("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
            _methods_ = (COMMETHOD([], HRESULT, "GetPeakValue", (["out"], POINTER(c_float), "pfPeak")),)

        class IMMDevice(IUnknown):
            _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
            _methods_ = (COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], ctypes.c_ulong, "ctx"),
                                   (["in"], c_void_p, "params"), (["out"], POINTER(c_void_p), "iface")),)

        class IMMDeviceEnumerator(IUnknown):
            _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
            _methods_ = (COMMETHOD([], HRESULT, "EnumAudioEndpoints"),
                         COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], ctypes.c_ulong, "flow"),
                                   (["in"], ctypes.c_ulong, "role"), (["out"], POINTER(POINTER(IMMDevice)), "dev")))

        comtypes.CoInitialize()
        enum = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), IMMDeviceEnumerator, CLSCTX_ALL)
        dev = enum.GetDefaultAudioEndpoint(0, 1)                       # eRender, eMultimedia
        raw = dev.Activate(byref(IAudioMeterInformation._iid_), CLSCTX_ALL, None)
        meter = ctypes.cast(raw, POINTER(IAudioMeterInformation))
        return lambda: float(meter.GetPeakValue())
    except Exception as e:  # noqa: BLE001
        log.info("no output level meter on this system: %r", e)
        return None


def _linux_meter() -> Optional[Callable[[], float]]:
    def probe() -> float:
        out = subprocess.run(["pactl", "list", "sink-inputs"], capture_output=True, text=True, timeout=2).stdout
        playing = [b for b in out.split("Sink Input #")[1:] if "Corked: no" in b and "Mute: yes" not in b]
        return 1.0 if playing else 0.0
    try:
        probe()
    except Exception as e:  # noqa: BLE001
        log.info("no pactl on this system: %r", e)
        return None
    return probe


class SpeakerWatch:
    """Samples the output level ten times a second into a short history."""

    def __init__(self, level: Optional[Callable[[], float]] = None, clock: Callable[[], float] = time.monotonic):
        self._level = level if level is not None else (_windows_meter() if sys.platform == "win32" else _linux_meter())
        self._clock = clock
        self._loud: list[float] = []                   # times at which the speakers were audible
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @property
    def available(self) -> bool:
        return self._level is not None

    def start(self) -> "SpeakerWatch":
        if self._level is not None and self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True, name="speaker-watch")
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        if sys.platform == "win32":
            try:
                import comtypes
                comtypes.CoInitialize()
                self._level = _windows_meter() or self._level     # COM objects must live in the thread that uses them
            except Exception:  # noqa: BLE001
                pass
        while not self._stop.wait(1.0 / SAMPLE_HZ):
            self.sample()

    def sample(self) -> None:
        try:
            v = self._level()
        except Exception as e:  # noqa: BLE001
            log.debug("output level: %r", e)
            return
        now = self._clock()
        if v >= LOUD:
            self._loud.append(now)
        cut = now - HISTORY_S
        while self._loud and self._loud[0] < cut:
            self._loud.pop(0)

    def playing(self, within_s: float = 0.0) -> Optional[bool]:
        """True if the speakers made sound in the last `within_s` seconds (and now). None: can't tell."""
        if self._level is None:
            return None
        cut = self._clock() - max(within_s, 0.3)
        return any(t >= cut for t in self._loud)


_watch: Optional[SpeakerWatch] = None


def watch() -> SpeakerWatch:
    global _watch
    if _watch is None:
        _watch = SpeakerWatch().start()
    return _watch
