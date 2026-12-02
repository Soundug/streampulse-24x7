"""Per-frame visual + audio-style metrics."""
import cv2
import numpy as np

BLACK_THRESHOLD = 16.0   # mean luma below => black frame
SILENCE_DB = -50.0       # RMS dBFS below => silent
SCENE_THRESHOLD = 0.5    # histogram distance above => scene change


def to_gray(frame):
    if frame is None or not hasattr(frame, "ndim") or frame.size == 0:
        raise ValueError("empty/invalid frame")
    return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame


def histogram(gray):
    h = cv2.calcHist([gray], [0], None, [32], [0, 256])
    return cv2.normalize(h, h).flatten()


def scene_score(prev_hist, hist):
    if prev_hist is None:
        return 0.0
    return float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA))


def motion_score(prev_gray, gray):
    if prev_gray is None or prev_gray.shape != gray.shape:
        return 0.0
    return float(np.mean(cv2.absdiff(prev_gray, gray)) / 255.0)


def audio_rms_db(audio):
    if audio is None or len(audio) == 0:
        return None
    rms = float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))
    return round(20 * np.log10(max(rms, 1e-10)), 2)


class FrameAnalyzer:
    """Stateful analyzer (keeps previous frame for motion/scene metrics)."""

    def __init__(self):
        self.prev_gray = self.prev_hist = None

    def analyze(self, frame, audio=None):
        gray = to_gray(frame)
        hist = histogram(gray)
        sc = scene_score(self.prev_hist, hist)
        m = {
            "brightness": round(float(np.mean(gray)), 2),
            "motion": round(motion_score(self.prev_gray, gray), 4),
            "scene_score": round(sc, 4),
            "scene_change": bool(sc > SCENE_THRESHOLD),
            "audio_rms_db": audio_rms_db(audio),
        }
        m["black"] = bool(m["brightness"] < BLACK_THRESHOLD)
        m["silent"] = bool(m["audio_rms_db"] is not None and m["audio_rms_db"] < SILENCE_DB)
        self.prev_gray, self.prev_hist = gray, hist
        return m
