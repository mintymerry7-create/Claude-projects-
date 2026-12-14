"""Pen-tip tracking: colored tape on the pen (main) + MediaPipe hand (backup).

The tape works when the hand is mostly hidden. When the tape is lost, the
hand's pen grip (thumb + index tips) plus the last known tape offset stands in.
"""
from __future__ import annotations

import math
import os

import cv2
import numpy as np

MODEL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models", "hand_landmarker.task")


class OneEuro:
    """One Euro filter: smooth when slow, responsive when fast."""

    def __init__(self, min_cutoff=2.0, beta=0.05, d_cutoff=1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.x = self.dx = self.t = None

    @staticmethod
    def _a(cutoff, dt):
        r = 2 * math.pi * cutoff * dt
        return r / (r + 1)

    def reset(self):
        self.x = self.dx = self.t = None

    def __call__(self, x, t):
        x = np.asarray(x, float)
        if self.x is None:
            self.x, self.dx, self.t = x, np.zeros_like(x), t
            return x
        dt = max(t - self.t, 1e-3)
        dx = (x - self.x) / dt
        self.dx = self.dx + self._a(self.d_cutoff, dt) * (dx - self.dx)
        cutoff = self.min_cutoff + self.beta * float(np.linalg.norm(self.dx))
        self.x = self.x + self._a(cutoff, dt) * (x - self.x)
        self.t = t
        return self.x


class ColorTracker:
    def __init__(self):
        self.ranges = None  # list of (lo, hi) HSV
        self.hsv = None

    @property
    def ready(self):
        return self.ranges is not None

    def calibrate(self, frame, x, y, r=5):
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        patch = hsv[max(0, y - r):y + r + 1, max(0, x - r):x + r + 1].reshape(-1, 3)
        h, s, v = np.median(patch, 0).astype(int)
        self.hsv = (int(h), int(s), int(v))
        tol = 10
        smin, vmin = max(50, s - 80), max(40, v - 90)
        lo_h, hi_h = h - tol, h + tol
        if lo_h < 0:
            self.ranges = [((0, smin, vmin), (hi_h, 255, 255)), ((180 + lo_h, smin, vmin), (179, 255, 255))]
        elif hi_h > 179:
            self.ranges = [((lo_h, smin, vmin), (179, 255, 255)), ((0, smin, vmin), (hi_h - 180, 255, 255))]
        else:
            self.ranges = [((lo_h, smin, vmin), (hi_h, 255, 255))]
        return s >= 60  # low saturation = poor tape color

    def find(self, frame):
        if not self.ready:
            return None, None
        hsv = cv2.cvtColor(cv2.GaussianBlur(frame, (5, 5), 0), cv2.COLOR_BGR2HSV)
        mask = None
        for lo, hi in self.ranges:
            m = cv2.inRange(hsv, np.array(lo, np.uint8), np.array(hi, np.uint8))
            mask = m if mask is None else mask | m
        k = np.ones((3, 3), np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, k)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k, iterations=2)
        cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        min_area = 0.00004 * frame.shape[0] * frame.shape[1]
        cnts = [c for c in cnts if cv2.contourArea(c) > min_area]
        if not cnts:
            return None, None
        c = max(cnts, key=cv2.contourArea)
        m = cv2.moments(c)
        return np.array([m["m10"] / m["m00"], m["m01"] / m["m00"]]), c


class HandTracker:
    """MediaPipe hand landmarks (optional; app works without it)."""

    def __init__(self):
        self.ok = False
        self.err = ""
        try:
            import mediapipe as mp
            from mediapipe.tasks.python import BaseOptions, vision
            opts = vision.HandLandmarkerOptions(
                base_options=BaseOptions(model_asset_path=MODEL),
                running_mode=vision.RunningMode.VIDEO, num_hands=1,
                min_hand_detection_confidence=0.4, min_hand_presence_confidence=0.4,
                min_tracking_confidence=0.4)
            self._mp = mp
            self.det = vision.HandLandmarker.create_from_options(opts)
            self.ok = True
            self._last_ms = -1
        except Exception as e:  # missing package / model / GPU libs
            self.err = str(e)[:80]

    def find(self, frame, t):
        if not self.ok:
            return None
        ms = int(t * 1000)
        if ms <= self._last_ms:
            ms = self._last_ms + 1
        self._last_ms = ms
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        res = self.det.detect_for_video(self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb), ms)
        if not res.hand_landmarks:
            return None
        h, w = frame.shape[:2]
        return np.array([[p.x * w, p.y * h] for p in res.hand_landmarks[0]])

    def close(self):
        if self.ok:
            try:
                self.det.close()
            except Exception:
                pass


class PenTracker:
    def __init__(self, use_hand=True):
        self.color = ColorTracker()
        self.hand = HandTracker() if use_hand else None
        self.use_hand = bool(self.hand and self.hand.ok)
        self.offset = None  # tape - grip, learned while both are visible
        self.filt = OneEuro()
        self.last = None
        self.lost_frames = 0

    def update(self, frame, t):
        info = {"point": None, "source": None, "blob": None, "hand": None}
        tape, blob = self.color.find(frame)
        info["blob"] = blob
        hand = self.hand.find(frame, t) if self.use_hand else None
        info["hand"] = hand
        grip = (hand[4] + hand[8]) / 2 if hand is not None else None
        raw = None
        if tape is not None:
            raw, info["source"] = tape, "tape"
            if grip is not None:
                d = tape - grip
                self.offset = d if self.offset is None else 0.8 * self.offset + 0.2 * d
        elif grip is not None:
            raw = grip + (self.offset if self.offset is not None else 0)
            info["source"] = "hand"
        if raw is None:
            self.lost_frames += 1
            if self.lost_frames > 5:
                self.filt.reset()
                self.last = None
            return info
        # reject one-frame teleports (a different object with the same color)
        diag = math.hypot(*frame.shape[:2])
        if self.last is not None and np.linalg.norm(raw - self.last) > 0.25 * diag and self.lost_frames == 0:
            self.lost_frames += 1
            return info
        self.lost_frames = 0
        p = self.filt(raw, t)
        self.last = p
        info["point"] = p
        return info
