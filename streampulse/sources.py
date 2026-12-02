"""Simulated 24x7 media sources. Each source exposes read() -> (frame, audio|None) and reopen()."""
import cv2
import numpy as np


class StreamError(Exception):
    """Raised on a corrupt chunk / interrupted read."""


class SyntheticSource:
    """Endless synthetic 'broadcast': moving object, scene cuts every N frames, a 440 Hz tone
    with silent segments, periodic black slates, and optional injected corrupt chunks."""

    def __init__(self, w=320, h=240, fps=10, scene_every=50, fail_rate=0.0, seed=0, sr=8000):
        self.w, self.h, self.fps, self.scene_every = w, h, fps, scene_every
        self.fail_rate, self.sr = fail_rate, sr
        self.rng = np.random.default_rng(seed)
        self.i = 0

    def read(self):
        self.i += 1
        if self.fail_rate and self.rng.random() < self.fail_rate:
            raise StreamError(f"corrupt chunk at frame {self.i}")
        scene = self.i // self.scene_every
        if scene % 5 == 4:  # black slate / signal loss segment
            frame = np.zeros((self.h, self.w, 3), np.uint8)
        else:
            color = ((scene * 67) % 200 + 30, (scene * 113) % 200 + 30, (scene * 29) % 200 + 30)
            frame = np.full((self.h, self.w, 3), color, np.uint8)
            x = (self.i * 7) % (self.w - 40)
            cv2.rectangle(frame, (x, self.h // 2 - 20), (x + 40, self.h // 2 + 20), (255, 255, 255), -1)
        n = self.sr // self.fps
        t = (np.arange(n) + self.i * n) / self.sr
        amp = 0.0 if scene % 3 == 2 else 0.5  # silent every 3rd scene
        audio = amp * np.sin(2 * np.pi * 440 * t) + self.rng.normal(0, 1e-4, n)
        return frame, audio.astype(np.float32)

    def reopen(self):
        pass


class FileSource:
    """Loops a local video file forever (simulates a 24x7 channel). No audio track."""

    def __init__(self, path):
        self.path = path
        self.cap = None
        self.reopen()

    def reopen(self):
        if self.cap is not None:
            self.cap.release()
        self.cap = cv2.VideoCapture(self.path)

    def read(self):
        if not self.cap.isOpened():
            raise StreamError(f"cannot open {self.path}")
        ok, frame = self.cap.read()
        if not ok:  # end of file -> loop
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = self.cap.read()
            if not ok or frame is None:
                raise StreamError("read failed after rewind")
        return frame, None
