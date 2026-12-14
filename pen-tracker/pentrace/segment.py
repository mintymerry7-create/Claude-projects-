"""Group raw strokes into lines -> letters -> words, then recognize."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

AMBIG_CASE = set("cosuvwxzCOSUVWXZ")


@dataclass
class Letter:
    strokes: list
    label: str = "?"
    alts: list = field(default_factory=list)

    @property
    def box(self):
        p = np.concatenate(self.strokes)
        return (*p.min(0), *p.max(0))  # x0, y0, x1, y1  (y down)


@dataclass
class Line:
    letters: list
    baseline: float = 0.0
    xheight: float = 1.0
    slant: float = 0.0  # boxes are in de-slanted coords: x_orig = x + slant * y
    words: list = field(default_factory=list)  # list of list[Letter]

    @property
    def text(self):
        return " ".join("".join(l.label for l in w) for w in self.words)


def dehook(s, frac=0.15, angle=100):
    """Remove small hooks at stroke start/end (tracker lag, pen landing)."""
    s = np.asarray(s, float)
    if len(s) < 8:
        return s
    seg = np.linalg.norm(np.diff(s, axis=0), axis=1)
    total = seg.sum()
    if total <= 0:
        return s
    cum = np.concatenate([[0], np.cumsum(seg)])

    def turn(i):
        a, b = s[i] - s[max(i - 2, 0)], s[min(i + 2, len(s) - 1)] - s[i]
        na, nb = np.linalg.norm(a), np.linalg.norm(b)
        if na == 0 or nb == 0:
            return 0.0
        return np.degrees(np.arccos(np.clip(a @ b / (na * nb), -1, 1)))

    lo, hi = 0, len(s)
    for i in range(2, len(s) - 2):
        if cum[i] > frac * total:
            break
        if turn(i) > angle:
            lo = i
    for i in range(len(s) - 3, 1, -1):
        if total - cum[i] > frac * total:
            break
        if turn(i) > angle:
            hi = i + 1
    return s[lo:hi] if hi - lo >= 2 else s


def _touch(s, pts):
    return float(np.min(np.linalg.norm(s[::2, None, :] - pts[None], axis=-1)))


def _xoverlap(s, g, pad):
    a, b = _xr(s, pad)
    ga = min(_xr(q, pad)[0] for q in g)
    gb = max(_xr(q, pad)[1] for q in g)
    return min(b, gb) - max(a, ga)


def _xr(s, pad=0.0):
    return float(s[:, 0].min()) - pad, float(s[:, 0].max()) + pad


def _yr(s):
    return float(s[:, 1].min()), float(s[:, 1].max())


def estimate_slant(strokes) -> float:
    """Median dx/dy of near-vertical segments (handwriting slant)."""
    ks, ws = [], []
    for s in strokes:
        if len(s) < 2:
            continue
        step = max(1, len(s) // 12)
        d = np.diff(s[::step], axis=0)
        m = np.abs(d[:, 1]) > 1.5 * np.abs(d[:, 0])
        if m.any():
            ks.append(d[m, 0] / d[m, 1])
            ws.append(np.abs(d[m, 1]))
    if not ks:
        return 0.0
    k, w = np.concatenate(ks), np.concatenate(ws)
    o = np.argsort(k)
    c = np.cumsum(w[o])
    return float(np.clip(k[o][np.searchsorted(c, c[-1] / 2)], -0.6, 0.6))


def deslant(strokes):
    k = estimate_slant(strokes)
    return [np.stack([s[:, 0] - k * s[:, 1], s[:, 1]], 1) for s in strokes]


def group_strokes(strokes) -> list[Line]:
    strokes = [np.asarray(s, float) for s in strokes if len(s)]
    if not strokes:
        return []
    slant = estimate_slant(strokes)
    strokes = [np.stack([s[:, 0] - slant * s[:, 1], s[:, 1]], 1) for s in strokes]
    heights = [np.ptp(s[:, 1]) for s in strokes]
    unit = max(float(np.median(heights)), 1.0)

    # 1) lines: a stroke joins the line whose vertical band contains its centre
    lines: list[list] = []
    for s in strokes:
        cy = float(s[:, 1].mean())
        best, bd = None, np.inf
        for ln in lines:
            ys = np.concatenate([q[:, 1] for q in ln])
            lo, hi = np.percentile(ys, 10), np.percentile(ys, 90)
            pad = 0.6 * unit
            if lo - pad <= cy <= hi + pad:
                d = abs(cy - (lo + hi) / 2)
                if d < bd:
                    best, bd = ln, d
        (best.append(s) if best is not None else lines.append([s]))

    out = []
    for ln in lines:
        # 2) letters: strokes that overlap horizontally belong together (t-bar, i-dot, A, E...)
        groups: list[list] = []
        pad = 0.08 * unit
        line_cy = float(np.median([q[:, 1].mean() for q in ln]))

        def is_dot(q):
            ext = max(np.ptp(q[:, 0]), np.ptp(q[:, 1]))
            return ext < 0.3 * unit and q[:, 1].mean() < line_cy - 0.3 * unit

        dots = [q for q in ln if is_dot(q)]
        for s in [q for q in ln if not is_dot(q)]:
            a, b = _xr(s, pad)
            best, bo = None, 0.0
            for g in groups:
                ga = min(_xr(q, pad)[0] for q in g)
                gb = max(_xr(q, pad)[1] for q in g)
                ov = min(b, gb) - max(a, ga)
                ratio = ov / max(min(b - a, gb - ga), 0.15 * unit)
                if ratio > bo:
                    best, bo = g, ratio
            if best is None or bo <= 0.35:
                # strokes that touch an existing letter (n = stem + arch, A = two legs)
                for g in groups[-3:]:
                    gp = np.concatenate(g)[::2]
                    d = np.min(np.linalg.norm(s[::2, None, :] - gp[None], axis=-1))
                    if d < 0.12 * unit:
                        best, bo = g, 1.0
                        break
            if best is not None and bo > 0.35:
                best.append(s)
                # a stroke that also touches another letter joins them (H crossbar, k arms)
                for g in [g for g in groups if g is not best]:
                    gp = np.concatenate(g)[::2]
                    if _touch(s, gp) < 0.1 * unit and _xoverlap(s, g, pad) > 0:
                        best.extend(g)
                        groups.remove(g)
            else:
                groups.append([s])
        # raised dots (i, j) go to the nearest letter below them, preferring thin ones
        for d in dots:
            cx = d[:, 0].mean()
            cands = [(abs(np.concatenate(g)[:, 0].mean() - cx) + 0.3 * np.ptp(np.concatenate(g)[:, 0]), g)
                     for g in groups]
            cands = [c for c in cands if c[0] < 0.8 * unit]
            if cands:
                min(cands, key=lambda c: c[0])[1].append(d)
            else:
                groups.append([d])
        letters = sorted((Letter(g) for g in groups), key=lambda L: L.box[0])
        line = Line(letters, slant=slant)
        _estimate_metrics(line)
        out.append(line)
    out.sort(key=lambda L: L.baseline)
    return out


def _estimate_metrics(line: Line):
    boxes = np.array([L.box for L in line.letters])
    h = boxes[:, 3] - boxes[:, 1]
    big = h > 0.3 * np.median(h) if len(h) > 1 else np.ones(len(h), bool)
    bottoms, tops = boxes[big, 3], boxes[big, 1]
    line.baseline = float(np.percentile(bottoms, 40)) if len(bottoms) else float(boxes[:, 3].max())
    if len(tops) >= 3:
        # most letters top out at x-height; ascenders/capitals are the higher (smaller y) ones
        line.xheight = max(float(line.baseline - np.percentile(tops, 65)), 1.0)
    else:
        line.xheight = max(float(np.median(h)) / 1.25, 1.0)


def _split_words(line: Line):
    if not line.letters:
        line.words = []
        return
    boxes = [L.box for L in line.letters]
    gaps = [boxes[i + 1][0] - boxes[i][2] for i in range(len(boxes) - 1)]
    thr = 0.55 * line.xheight
    if len(gaps) >= 4:  # adapt to the writer's own letter spacing
        g = np.sort(gaps)
        thr = max(thr, float(np.median(g)) + 0.35 * line.xheight)
    words, cur = [], [line.letters[0]]
    for gap, L in zip(gaps, line.letters[1:]):
        if gap > thr:
            words.append(cur)
            cur = []
        cur.append(L)
    words.append(cur)
    line.words = words


def recognize(strokes, recognizer) -> list[Line]:
    lines = group_strokes(strokes)
    for line in lines:
        for L in line.letters:
            x0, y0, x1, y1 = L.box
            w, h = x1 - x0, y1 - y0
            if max(w, h) < 0.28 * line.xheight:
                L.label = "." if (line.baseline - y1) < 0.35 * line.xheight else "'"
                continue
            zone = ((line.baseline - y0) / line.xheight, (line.baseline - y1) / line.xheight)
            res = recognizer.classify(L.strokes, zone)
            L.label, L.alts = res[0][0], res
            if len(L.strokes) >= 2 and L.label in "lI1|!i":
                # a stem plus a small mark: dot on top = i, dot below = !
                main = max(L.strokes, key=lambda q: np.ptp(q[:, 1]))
                small = [q for q in L.strokes if q is not main and max(np.ptp(q, 0)) < 0.35 * line.xheight]
                if small:
                    L.label = "i" if small[0][:, 1].mean() < main[:, 1].mean() else "!"
            if L.label in AMBIG_CASE:  # same shape both cases: decide by size
                L.label = L.label.upper() if zone[0] > 1.3 else L.label.lower()
        _split_words(line)
        for w in line.words:
            _fix_digits(w)
            _fix_case(w)
    return lines


TO_DIGIT = {"O": "0", "o": "0", "l": "1", "I": "1", "i": "1", "S": "5", "s": "5", "Z": "2", "z": "2",
            "B": "8", "g": "9", "q": "9", "G": "6", "b": "6"}
TO_ALPHA = {"0": "o", "1": "l", "5": "s", "2": "z", "8": "B", "9": "g", "6": "b"}


def _fix_case(word):
    """ALL-CAPS words: same-shape letters (O, S, W...) follow the rest of the word."""
    sure = [L.label for L in word if L.label.isalpha() and L.label not in AMBIG_CASE]
    if sure and sum(c.isupper() for c in sure) > len(sure) / 2:
        for L in word:
            if L.label in AMBIG_CASE:
                L.label = L.label.upper()


def _fix_digits(word):
    """Mostly-digit words get digit lookalikes, letter words get letter lookalikes."""
    labels = [L.label for L in word]
    n_dig = sum(c.isdigit() for c in labels)
    n_alpha = sum(c.isalpha() for c in labels)
    if n_dig > n_alpha:
        for L in word:
            L.label = TO_DIGIT.get(L.label, L.label)
    elif n_alpha > n_dig:
        for L in word:
            L.label = TO_ALPHA.get(L.label, L.label)


def to_text(lines) -> str:
    return "\n".join(l.text for l in lines)
