"""`mickey voice-check`: a short microphone check anyone can run and paste into an issue.

    mickey voice-check                 # about 8 seconds: stay quiet, say "open the File menu", stay quiet
    mickey voice-check --seconds 12

It records from the default microphone and reports what a speech engine would be dealing with: how loud you are, how quiet the
room is, whether anything clipped, and when speech started and stopped. It is how someone with a real microphone, a noisy room
or a different accent can help tune voice (see docs/HARDWARE_TESTS.md). Audio stays in memory: it is never written to disk or
sent anywhere. It needs the voice extras (`pip install -e ".[voice]"`).

The analysis is a plain energy check on 30 ms frames. It is NOT the speech endpointer Mickey uses to decide you have stopped
talking; it only shows the numbers an endpointer would work from.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Optional

SAMPLE_RATE = 16000
FRAME = 480                       # 30 ms
FLOOR_DB = -90.0


@dataclass
class VoiceReport:
    seconds: float
    peak_db: float
    rms_db: float
    noise_floor_db: float
    speech_db: float
    snr_db: float
    clipped_pct: float
    speech_start_s: Optional[float]
    speech_end_s: Optional[float]
    speech_pct: float
    device: str = ""
    problems: tuple = ()

    @property
    def usable(self) -> bool:
        return not self.problems

    def lines(self) -> list[str]:
        out = [f"Microphone: {self.device or 'the default input'}",
               f"Recorded {self.seconds:.1f} s.  Peak {self.peak_db:.1f} dBFS,  average {self.rms_db:.1f} dBFS.",
               f"Room (quietest frames): {self.noise_floor_db:.1f} dBFS.  Your voice (loudest frames): {self.speech_db:.1f} dBFS.  "
               f"Gap: {self.snr_db:.1f} dB.",
               f"Clipping: {self.clipped_pct:.2f} % of samples."]
        if self.speech_start_s is None:
            out.append("Speech: none heard.")
        else:
            out.append(f"Speech: started at {self.speech_start_s:.2f} s and ended at {self.speech_end_s:.2f} s "
                       f"({self.speech_pct:.0f} % of the recording).")
        if self.problems:
            out += ["", "What to fix:"] + [f"  - {p}" for p in self.problems]
        else:
            out += ["", "This looks usable."]
        return out


def _frame_db(audio) -> list[float]:
    import numpy as np
    a = np.asarray(audio, dtype=np.float64).reshape(-1)
    n = len(a) // FRAME
    if n == 0:
        return []
    f = a[: n * FRAME].reshape(n, FRAME)
    rms = np.sqrt(np.mean(f * f, axis=1))
    return [max(FLOOR_DB, 20.0 * math.log10(r)) if r > 0 else FLOOR_DB for r in rms]


def analyse(audio, rate: int = SAMPLE_RATE, device: str = "") -> VoiceReport:
    """Numbers from one recording (a mono float array, -1..1)."""
    import numpy as np
    a = np.asarray(audio, dtype=np.float64).reshape(-1)
    secs = len(a) / float(rate) if rate else 0.0
    db = _frame_db(a)
    if not db:
        return VoiceReport(secs, FLOOR_DB, FLOOR_DB, FLOOR_DB, FLOOR_DB, 0.0, 0.0, None, None, 0.0, device,
                           ("Nothing was recorded. Check that a microphone is connected and allowed.",))
    peak = 20.0 * math.log10(max(1e-9, float(np.max(np.abs(a)))))
    srt = sorted(db)
    floor = srt[max(0, int(len(srt) * 0.10) - 1)]
    loud = srt[min(len(srt) - 1, int(len(srt) * 0.95))]
    rms = 20.0 * math.log10(max(1e-9, float(np.sqrt(np.mean(a * a)))))
    clipped = float(np.mean(np.abs(a) >= 0.999)) * 100.0
    thr = max(floor + 12.0, -52.0)                                 # speech: clearly above the room, and not just quiet noise
    voiced = [i for i, v in enumerate(db) if v > thr]
    # ignore a lone frame (a click): speech needs three frames in a row
    runs, run = [], []
    for i in voiced:
        if run and i == run[-1] + 1:
            run.append(i)
        else:
            if len(run) >= 3: runs.append(run)
            run = [i]
    if len(run) >= 3: runs.append(run)
    if runs:
        s, e = runs[0][0] * FRAME / rate, (runs[-1][-1] + 1) * FRAME / rate
        pct = 100.0 * sum(len(r) for r in runs) / len(db)
    else:
        s = e = None; pct = 0.0
    problems = []
    if peak < -60 or loud < -62:
        problems.append("Almost no sound reached the recording. The microphone may be muted, blocked by a privacy setting, or the wrong one.")
    elif loud < -36:
        problems.append("Your voice is very quiet. Move closer, or raise the microphone level in the system sound settings.")
    if clipped > 0.5:
        problems.append("The sound is clipping (too loud). Lower the microphone level or move back a little.")
    if floor > -40:
        problems.append("The room is noisy. Speech recognition will struggle; try a quieter place or a headset microphone.")
    if loud - floor < 15 and not problems:
        problems.append("There is little gap between your voice and the room. Move closer to the microphone.")
    if runs is not None and not runs and not problems:
        problems.append("No speech was heard. Say the sentence a little louder, after the first two seconds of quiet.")
    return VoiceReport(secs, peak, rms, floor, loud, loud - floor, clipped, s, e, pct, device, tuple(problems))


def default_device_name() -> str:
    try:
        import sounddevice as sd
        info = sd.query_devices(kind="input")
        return str(info.get("name", ""))
    except Exception:  # noqa: BLE001 -- the device name is a nicety
        return ""


def run(seconds: float = 8.0, record: Optional[Callable[[float], object]] = None, say: Callable[[str], None] = print,
        device: Optional[str] = None) -> VoiceReport:
    """Records and reports. `record(seconds)` is injectable for tests; the default is the microphone."""
    if record is None:
        from .voice import record_seconds
        record = record_seconds
    say(f"Recording for {seconds:g} seconds. Stay quiet for about 2 seconds, then say:  \"open the File menu\"  "
        f"then stay quiet again.")
    audio = record(seconds)
    rep = analyse(audio, SAMPLE_RATE, device if device is not None else default_device_name())
    say("")
    for ln in rep.lines():
        say(ln)
    return rep
