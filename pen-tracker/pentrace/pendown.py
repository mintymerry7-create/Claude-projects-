"""Pen-down detection from the microphone: pencil on paper makes broadband
scratch noise (about 1.5-11 kHz). Louder than the room's noise floor = touching."""
from __future__ import annotations

import collections
import threading
import time

import numpy as np


class AudioPenDetector:
    def __init__(self, threshold_db=9.0, band=(1500, 11000), samplerate=32000, device=None):
        self.threshold_db = threshold_db
        self.band = band
        self.sr = samplerate
        self.device = device
        self.level = -120.0
        self.floor = None
        self.history = collections.deque(maxlen=int(6 * samplerate / 512))
        self._down = False
        self._last_loud = 0.0
        self._lock = threading.Lock()
        self.ok = False
        self.err = ""
        self.stream = None

    def start(self):
        try:
            import sounddevice as sd
            self.stream = sd.InputStream(samplerate=self.sr, blocksize=512, channels=1,
                                         device=self.device, callback=self._cb)
            self.stream.start()
            self.ok = True
        except Exception as e:
            self.err = str(e)[:80]
            self.ok = False
        return self.ok

    def stop(self):
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass

    def reset_floor(self):
        with self._lock:
            self.history.clear()
            self.floor = None

    def process(self, block: np.ndarray, now: float | None = None):
        """Feed one mono block (float32). Public so it can be tested without a mic."""
        now = time.monotonic() if now is None else now
        x = block.astype(np.float32) * np.hanning(len(block)).astype(np.float32)
        spec = np.abs(np.fft.rfft(x)) ** 2
        f = np.fft.rfftfreq(len(block), 1 / self.sr)
        m = (f >= self.band[0]) & (f <= self.band[1])
        lvl = 10 * np.log10(spec[m].sum() + 1e-12)
        with self._lock:
            self.level = float(lvl)
            self.history.append(lvl)
            if len(self.history) > 20:
                # quiet moments define the floor (writing is only part of the time)
                self.floor = float(np.percentile(self.history, 25))
            if self.floor is None:
                return
            above = lvl - self.floor
            if above > self.threshold_db:
                self._last_loud = now
                self._down = True
            elif self._down and (above < self.threshold_db - 3) and now - self._last_loud > 0.12:
                self._down = False

    def _cb(self, indata, frames, t, status):
        self.process(indata[:, 0])

    @property
    def down(self):
        return self._down

    @property
    def meter(self):
        """0..1 level above floor, for the UI bar."""
        if self.floor is None:
            return 0.0
        return float(np.clip((self.level - self.floor) / (2 * self.threshold_db), 0, 1))
