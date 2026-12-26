"""The third eye: where on the screen you are looking.

Off by default. It only runs after you drag the mic left in the Mickey bar, and it stops when you do it again. While it runs the
bar says so, the pick's rim glows teal, and a faint dot shows where Mickey thinks you are looking.

How: your webcam picture goes through MediaPipe's face landmark model (it finds the irises), a short calibration (look at nine dots)
teaches a small regression from eye position to screen position. Everything stays on this computer. No picture is saved or sent:
only the numbers of the calibration (eye geometry and the dots' places) are kept, in `eye-calibration.json` in Mickey's data folder.

What it is good for, honestly: a plain laptop webcam tells you roughly where on the screen (measured on one laptop: about 235 px
mean error on a 1920 px wide screen, about 12 % of its width, head still). That is enough to tell which part of the screen or which large
control, not which small button. Mickey therefore uses it only as a hint ("the user is looking near: ..."), never as a click target.

Optional extra: `pip install -e ".[eye]"` (mediapipe and opencv). The 3.7 MB landmark model is downloaded once, checked against a
pinned SHA-256, and kept in the data folder.
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from .core.log import data_dir, get_logger

log = get_logger("eye")

MODEL_URL = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"
MODEL_SHA256 = "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"
FPS = 15
GRID = (0.1, 0.5, 0.9)                     # the nine calibration dots: 10 %, 50 %, 90 % across and down
DOT_SECONDS = 1.6
MAX_SAMPLES = 160                          # the nine dots are always kept; this many of the newest click samples join them
CLICK_NEAR_PX = 450                        # a click farther than this from the gaze estimate: the eyes were elsewhere, not learned


class EyeUnavailable(RuntimeError):
    """The third eye can't run here; the message says why in plain words."""


def installed() -> bool:
    import importlib.util as u
    return all(u.find_spec(m) is not None for m in ("mediapipe", "cv2", "numpy"))


def model_path() -> Path:
    d = data_dir() / "eye"
    d.mkdir(parents=True, exist_ok=True)
    return d / "face_landmarker.task"


def ensure_model(download: Optional[Callable[[str, Path], None]] = None) -> Path:
    """The face landmark model, downloaded once. A file that doesn't match the pinned hash is thrown away."""
    return ensure_file(model_path(), MODEL_URL, MODEL_SHA256, "eye", download)


def ensure_file(p: Path, url: str, sha256: str, what: str = "eye", download: Optional[Callable[[str, Path], None]] = None) -> Path:
    if p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == sha256:
        return p
    tmp = p.with_suffix(".part")
    try:
        if download is not None:
            download(url, tmp)
        else:
            import urllib.request
            with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:     # no identifying headers or data
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    f.write(chunk)
        if hashlib.sha256(tmp.read_bytes()).hexdigest() != sha256:
            raise EyeUnavailable(f"The {what} model I downloaded didn't match its checksum, so I threw it away.")
        tmp.replace(p)
    except EyeUnavailable:
        tmp.unlink(missing_ok=True)
        raise
    except Exception as e:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        raise EyeUnavailable(f"I couldn't download the {what} model ({type(e).__name__}).") from e
    return p


# ---------------------------------------------------------------------------------------------------------------- the maths
def features_from_landmarks(p, matrix) -> list[float]:
    """Eye position inside each eye (iris against the eye corners and lids), plus head turn, tilt and place in the picture."""
    import numpy as np

    def P(i):
        return np.array([p[i].x, p[i].y])
    out: list[float] = []
    for iris, a, b, up, lo in ((468, 33, 133, 159, 145), (473, 362, 263, 386, 374)):
        ax = P(b) - P(a)
        w = float(np.linalg.norm(ax)) or 1e-6
        ax = ax / w
        c = P(iris) - (P(a) + P(b)) / 2
        out += [float(c @ ax) / w, float(c @ np.array([-ax[1], ax[0]])) / w,
                (P(iris)[1] - (P(up)[1] + P(lo)[1]) / 2) / max(1e-6, abs(P(up)[1] - P(lo)[1]))]
    m = np.array(matrix).reshape(4, 4)
    yaw = math.atan2(m[0, 2], m[2, 2])
    pitch = math.asin(max(-1.0, min(1.0, -m[1, 2])))
    nose = P(1)
    return out + [yaw, pitch, float(nose[0] - 0.5), float(nose[1] - 0.5)]


def expand(f) -> list[float]:
    """Constant, the features, and the squares of the six eye features (the mapping bends a little at the screen edges)."""
    return [1.0] + list(f) + [v * v for v in list(f)[:6]]


class GazeModel:
    """Ridge regression from eye features to a screen point. Fitted from the calibration dots, and refitted as more known
    points arrive (the newest `MAX_SAMPLES` are kept)."""

    def __init__(self, screen: tuple[int, int]):
        self.screen = (int(screen[0]), int(screen[1]))
        self.samples: list[tuple[list[float], tuple[float, float]]] = []     # the calibration dots (never dropped)
        self.learned: list[tuple[list[float], tuple[float, float]]] = []     # learned quietly from the person's own clicks
        self.W = None

    def add(self, feats, point, learned: bool = False) -> None:
        (self.learned if learned else self.samples).append((list(feats), (float(point[0]), float(point[1]))))
        del self.learned[:-MAX_SAMPLES]

    def fit(self, lam: float = 1e-3) -> bool:
        import numpy as np
        both = self.samples + self.learned
        if len(self.samples) < 6:
            return False
        X = np.array([expand(f) for f, _ in both])
        Y = np.array([p for _, p in both])
        self.W = np.linalg.solve(X.T @ X + lam * np.eye(X.shape[1]), X.T @ Y)
        return True

    @property
    def ready(self) -> bool:
        return self.W is not None

    def predict(self, feats) -> tuple[float, float]:
        import numpy as np
        x, y = np.array(expand(feats)) @ self.W
        return (min(max(0.0, float(x)), self.screen[0] - 1.0), min(max(0.0, float(y)), self.screen[1] - 1.0))

    # -- the only thing kept on disk: numbers
    def save(self, path: Path) -> None:
        path.write_text(json.dumps({"screen": self.screen, "samples": self.samples, "learned": self.learned}), encoding="utf-8")

    @classmethod
    def load(cls, path: Path, screen: tuple[int, int]) -> Optional["GazeModel"]:
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            if tuple(d["screen"]) != (int(screen[0]), int(screen[1])):
                return None                                   # another screen size: calibrate again
            m = cls(screen)
            m.samples = [(list(f), tuple(p)) for f, p in d["samples"]]
            m.learned = [(list(f), tuple(p)) for f, p in d.get("learned", [])][-MAX_SAMPLES:]
            return m if m.fit() else None
        except Exception:  # noqa: BLE001
            return None


def calibration_path() -> Path:
    return data_dir() / "eye-calibration.json"


def calibration_dots(screen: tuple[int, int]) -> list[tuple[int, int]]:
    return [(int(a * screen[0]), int(b * screen[1])) for b in GRID for a in GRID]


# ---------------------------------------------------------------------------------------------------------------- the tracker
class GazeTracker:
    """Runs the camera on its own thread while the third eye is on. `point()` is where you are looking now (smoothed), or None
    when no face is seen or the calibration is missing."""

    def __init__(self, screen: tuple[int, int], source: Optional[Callable[[], object]] = None, smooth: float = 0.35,
                 on_gesture: Optional[Callable[[str], None]] = None):
        self.screen = screen
        self.on_gesture = on_gesture                  # set: hand gestures are read from the same camera too
        self.hands_error = ""
        self.model = GazeModel.load(calibration_path(), screen) or GazeModel(screen)
        self.smooth = smooth
        self._source = source                         # tests give a function returning feature lists instead of a camera
        self._lock = threading.Lock()
        self._feats: Optional[list[float]] = None
        self._xy: Optional[tuple[float, float]] = None
        self._at = 0.0
        self._recent: list[tuple[float, list[float]]] = []   # the last half second of eye features, for learning from a click
        self._last_learn = 0.0
        self._since_fit = 0
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.error = ""

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def calibrated(self) -> bool:
        return self.model.ready

    def start(self) -> None:
        if self.running:
            return
        if self._source is None and not installed():
            raise EyeUnavailable('The third eye needs an extra: pip install -e ".[eye]"')
        self._stop.clear()
        self.error = ""
        self._thread = threading.Thread(target=self._run, daemon=True, name="third-eye")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=2.0)
        self._thread = None
        with self._lock:
            self._feats, self._xy = None, None

    def _frames(self):
        """Yields feature lists (None where no face is seen) until stopped."""
        if self._source is not None:
            while not self._stop.is_set():
                yield self._source()
                time.sleep(1.0 / FPS)
            return
        import cv2
        import mediapipe as mp
        from mediapipe.tasks.python import vision
        from mediapipe.tasks.python.core.base_options import BaseOptions
        opts = vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(ensure_model())),
                                            running_mode=vision.RunningMode.VIDEO, num_faces=1,
                                            output_facial_transformation_matrixes=True)
        lm = vision.FaceLandmarker.create_from_options(opts)
        hl = engine = None
        if self.on_gesture is not None:
            try:
                from . import hands
                hopts = vision.HandLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(hands.ensure_model())),
                                                     running_mode=vision.RunningMode.VIDEO, num_hands=1)
                hl, engine = vision.HandLandmarker.create_from_options(hopts), hands.GestureEngine()
            except Exception as e:  # noqa: BLE001 -- the eye still works without the hands
                self.hands_error = str(e) if isinstance(e, EyeUnavailable) else "Hand gestures couldn't start."
                log.warning("hand gestures off: %r", e)
        cap = cv2.VideoCapture(0, cv2.CAP_DSHOW) if sys.platform == "win32" else cv2.VideoCapture(0)
        if not cap.isOpened():
            raise EyeUnavailable("I can't open the camera. Another program may be using it.")
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        try:
            t0 = time.monotonic()
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok:
                    yield None
                    continue
                img = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                ts = int((time.monotonic() - t0) * 1000)
                res = lm.detect_for_video(img, ts)
                if hl is not None:
                    hres = hl.detect_for_video(img, ts)
                    for ev in engine.feed(hres.hand_landmarks[0] if hres.hand_landmarks else None, time.monotonic()):
                        try:
                            self.on_gesture(ev)
                        except Exception as e:  # noqa: BLE001
                            log.debug("gesture handler: %s", e)
                del frame, img                                  # the picture is never kept
                if res.face_landmarks and res.facial_transformation_matrixes:
                    yield features_from_landmarks(res.face_landmarks[0], res.facial_transformation_matrixes[0])
                else:
                    yield None
        finally:
            cap.release()

    def _run(self) -> None:
        try:
            for f in self._frames():
                if self._stop.is_set():
                    break
                with self._lock:
                    self._feats = f
                    now = time.monotonic()
                    if f is not None:
                        self._recent.append((now, f))
                    del self._recent[:max(0, len(self._recent) - 12)]
                    if f is not None and self.model.ready:
                        x, y = self.model.predict(f)
                        self._xy = self._follow(self._xy, (x, y), time.monotonic() - self._at > 1.0)
                        self._at = time.monotonic()
        except EyeUnavailable as e:
            self.error = str(e)
            log.warning("third eye: %s", e)
        except Exception as e:  # noqa: BLE001
            self.error = "The third eye stopped on an error."
            log.warning("third eye stopped: %r", e, exc_info=True)

    DEAD_PX = 30.0                                  # eye-tracker jitter below this is not a movement of the gaze

    def _follow(self, cur, new, fresh: bool):
        """Smooths the raw estimate: small wobbles are ignored, slow drifts are followed gently, and a real jump (the eyes went
        somewhere else) is followed quickly, like the One Euro filter used for pointing devices."""
        if cur is None or fresh:
            return new
        d = math.hypot(new[0] - cur[0], new[1] - cur[1])
        if d < self.DEAD_PX:
            return cur
        a = min(0.5, 0.05 + (d - self.DEAD_PX) / 700.0)
        return (cur[0] + a * (new[0] - cur[0]), cur[1] + a * (new[1] - cur[1]))

    def point(self, max_age: float = 0.6) -> Optional[tuple[int, int]]:
        with self._lock:
            if self._xy is None or time.monotonic() - self._at > max_age:
                return None
            return int(self._xy[0]), int(self._xy[1])

    # -- calibration: the dot is on screen, the person looks at it
    def look_at(self, x: float, y: float, secs: float = DOT_SECONDS, skip: float = 0.6) -> bool:
        """Collects the eye position while the person looks at (x, y). True if a face was seen long enough."""
        import numpy as np
        t0, got = time.monotonic(), []
        while time.monotonic() - t0 < secs and not self._stop.is_set():
            time.sleep(1.0 / FPS)
            with self._lock:
                f = self._feats
            if f is not None and time.monotonic() - t0 > skip:
                got.append(f)
        if len(got) < 5:
            return False
        self.model.add(list(np.median(np.array(got), axis=0)), (x, y))
        return True

    def learn_click(self, x: float, y: float) -> bool:
        """The person clicked at (x, y) with their own hand, and people look at what they click. So that is a free calibration
        point. It is only used when the current estimate was already near (otherwise the eyes were somewhere else), and
        never for clicks Mickey makes itself (the caller checks)."""
        import numpy as np
        now = time.monotonic()
        with self._lock:
            got = [f for t, f in self._recent if 0.05 < now - t < 0.6]
            cur = self._xy
        if len(got) < 3 or cur is None or not self.model.ready or now - self._last_learn < 0.4:
            return False
        if math.hypot(cur[0] - x, cur[1] - y) > CLICK_NEAR_PX:
            return False
        self._last_learn = now
        self.model.add(list(np.median(np.array(got), axis=0)), (x, y), learned=True)
        self._since_fit += 1
        if self._since_fit >= 5:                      # refit every few clicks, not on every one
            self._since_fit = 0
            with self._lock:
                self.model.fit()
            self.model.save(calibration_path())
        return True

    def finish_calibration(self) -> bool:
        ok = self.model.fit()
        if ok:
            self.model.save(calibration_path())
        return ok

    def reset_calibration(self) -> None:
        self.model = GazeModel(self.screen)
