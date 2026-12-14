"""Offline letter recognizer.

Uses the $P point-cloud recognizer (Vatavu, Anthony, Wobbrock 2012):
stroke order and direction do not matter, which suits noisy pen tracking.

Built-in templates come from the public-domain Hershey stroke fonts.
Your own samples (training wizard) are stored as JSON and always used too.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass

import numpy as np

N_POINTS = 32
CHARSET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789?!"
# Hershey metrics (y up): baseline 25, x-height 75, cap 100, descender 0.
H_BASE, H_XH = 25.0, 50.0

USER_FILE = os.path.join(os.path.expanduser("~"), ".pentrace", "user_templates.json")

Strokes = list  # list of (k, 2) float arrays, y DOWN (image convention)


@dataclass
class Template:
    label: str
    cloud: np.ndarray  # (N_POINTS, 2) normalized
    zone: tuple[float, float]  # (top, bottom) in x-height units, y UP, baseline = 0
    user: bool = False


# ---------------------------------------------------------------- geometry
def _expand_dots(strokes: Strokes) -> Strokes:
    """Turn near-zero-length strokes (dots) into tiny circles so they keep weight."""
    allp = np.concatenate(strokes)
    diag = float(np.linalg.norm(allp.max(0) - allp.min(0))) or 1.0
    out = []
    for s in strokes:
        s = np.asarray(s, float)
        length = float(np.sum(np.linalg.norm(np.diff(s, axis=0), axis=1))) if len(s) > 1 else 0.0
        if length < 0.06 * diag:
            c = s.mean(0)
            r = 0.04 * diag
            t = np.linspace(0, 2 * np.pi, 9)
            s = np.stack([c[0] + r * np.cos(t), c[1] + r * np.sin(t)], 1)
        out.append(s)
    return out


def _resample(strokes: Strokes, n: int = N_POINTS) -> np.ndarray:
    """Resample all strokes to n points evenly spaced along the drawn path
    (pen-up jumps between strokes count as zero length)."""
    strokes = _expand_dots([np.asarray(s, float) for s in strokes if len(s)])
    P = np.concatenate(strokes)
    sid = np.concatenate([np.full(len(s), i) for i, s in enumerate(strokes)])
    if len(P) == 1:
        return np.repeat(P, n, 0)
    L = np.linalg.norm(np.diff(P, axis=0), axis=1)
    L[sid[1:] != sid[:-1]] = 0.0
    cum = np.concatenate([[0.0], np.cumsum(L)])
    if cum[-1] <= 1e-9:
        return np.repeat(P.mean(0)[None], n, 0)
    d = np.linspace(0.0, cum[-1], n)
    i = np.clip(np.searchsorted(cum, d, side="right") - 1, 0, len(P) - 2)
    seg = L[i]
    t = np.where(seg > 0, (d - cum[i]) / np.where(seg > 0, seg, 1.0), 0.0)
    return P[i] + t[:, None] * (P[i + 1] - P[i])


def normalize(strokes: Strokes) -> np.ndarray:
    p = _resample(strokes)
    mn, mx = p.min(0), p.max(0)
    scale = float(max(mx - mn)) or 1.0
    p = (p - mn) / scale
    return p - p.mean(0)


# ---------------------------------------------------------------- matching
def _batched_cloud_distance(cand: np.ndarray, clouds: np.ndarray) -> np.ndarray:
    """$P greedy cloud match of one candidate vs T templates, vectorized over T."""
    n = cand.shape[0]
    T = clouds.shape[0]
    step = max(1, int(n ** 0.5))
    weights = 1.0 - np.arange(n) / n
    # D1[t, i, j] = dist(cand_i, tmpl_j);   D2 = transpose (tmpl vs cand)
    D1 = np.linalg.norm(cand[None, :, None, :] - clouds[:, None, :, :], axis=-1)
    D2 = D1.transpose(0, 2, 1)
    best = np.full(T, np.inf)
    ar = np.arange(T)
    for D in (D1, D2):
        for start in range(0, n, step):
            matched = np.zeros((T, n), bool)
            total = np.zeros(T)
            for k in range(n):
                i = (start + k) % n
                row = np.where(matched, np.inf, D[:, i, :])
                j = row.argmin(1)
                total += weights[k] * row[ar, j]
                matched[ar, j] = True
            best = np.minimum(best, total)
    return best


class Recognizer:
    def __init__(self, user_file: str = USER_FILE, fonts=("futural", "rowmans")):
        self.user_file = user_file
        self.templates: list[Template] = []
        self._build_builtin(fonts)
        self.load_user()
        self._pack()

    # -- templates
    def _build_builtin(self, fonts):
        try:
            from HersheyFonts import HersheyFonts
        except ImportError:  # still works with user templates only
            return
        rng = np.random.default_rng(7)
        for font in fonts:
            hf = HersheyFonts()
            hf.load_default_font(font)
            hf.normalize_rendering(100)
            for ch in CHARSET:
                strokes = [np.asarray(s, float) for s in hf.strokes_for_text(ch)]
                if not strokes:
                    continue
                allp = np.concatenate(strokes)
                zone = ((allp[:, 1].max() - H_BASE) / H_XH, (allp[:, 1].min() - H_BASE) / H_XH)
                # y-flip to image convention, plus a few slant / width variants
                variants = [(0.0, 1.0)] if font != fonts[0] else [(0.0, 1.0), (0.25, 1.0), (-0.12, 1.0), (0.1, 0.8)]
                for shear, sx in variants:
                    vs = []
                    for s in strokes:
                        x = s[:, 0] * sx + shear * (s[:, 1] - H_BASE)
                        y = -s[:, 1]
                        vs.append(np.stack([x, y], 1))
                    self.templates.append(Template(ch, normalize(vs), zone))
        del rng

    def load_user(self):
        self.templates = [t for t in self.templates if not t.user]
        if not os.path.exists(self.user_file):
            return
        try:
            data = json.load(open(self.user_file))
        except (OSError, ValueError):
            return
        for item in data:
            strokes = [np.asarray(s, float) for s in item["strokes"]]
            self.templates.append(Template(item["label"], normalize(strokes), tuple(item["zone"]), True))

    def add_user_sample(self, label: str, strokes: Strokes, zone: tuple[float, float]):
        os.makedirs(os.path.dirname(self.user_file), exist_ok=True)
        data = []
        if os.path.exists(self.user_file):
            try:
                data = json.load(open(self.user_file))
            except (OSError, ValueError):
                data = []
        data.append({"label": label, "zone": [float(zone[0]), float(zone[1])],
                     "strokes": [np.asarray(s, float).round(2).tolist() for s in strokes]})
        json.dump(data, open(self.user_file, "w"))
        self.templates.append(Template(label, normalize(strokes), zone, True))
        self._pack()

    def _pack(self):
        self._cache = {}
        if not self.templates:
            self.clouds = np.zeros((0, N_POINTS, 2))
            return
        self.clouds = np.stack([t.cloud for t in self.templates])
        self.zones = np.array([t.zone for t in self.templates])
        self.labels = [t.label for t in self.templates]
        self.is_user = np.array([t.user for t in self.templates])

    # -- recognition
    def classify(self, strokes: Strokes, zone: tuple[float, float] | None = None, top: int = 3):
        """Return [(label, score)] best first. zone = (top, bottom) in x-height units, y up."""
        if not len(self.clouds):
            return [("?", 0.0)]
        cand = normalize(strokes)
        key = (cand.round(3).tobytes(), None if zone is None else (round(zone[0], 2), round(zone[1], 2)), top)
        if key in self._cache:
            return self._cache[key]
        d = _batched_cloud_distance(cand, self.clouds)
        if zone is not None:
            dz = (self.zones[:, 0] - zone[0]) ** 2 + (self.zones[:, 1] - zone[1]) ** 2
            d = d + 1.2 * np.minimum(dz, 2.0)
        d = d - 0.15 * self.is_user  # your own handwriting wins ties
        best: dict[str, float] = {}
        for lab, v in zip(self.labels, d):
            if v < best.get(lab, np.inf):
                best[lab] = float(v)
        res = sorted(best.items(), key=lambda kv: kv[1])[:top]
        if len(self._cache) > 2000:
            self._cache.clear()
        self._cache[key] = res
        return res

    def zone_of(self, label: str):
        """Typical (top, bottom) zone of a character, from the built-in fonts."""
        for t in self.templates:
            if t.label == label and not t.user:
                return t.zone
        return (1.0, 0.0)
