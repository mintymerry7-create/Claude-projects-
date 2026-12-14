"""Drawing the page: Raw (as tracked), Smooth (your handwriting, cleaned up),
Clean (recognized text in a neat font, placed where you wrote it)."""
import cv2
import numpy as np

INK = (110, 45, 20)       # dark blue ink (BGR)
PAPER = (238, 246, 250)   # warm paper
RULE = (235, 215, 190)    # faint blue lines
MARGIN = (170, 170, 235)  # red margin

FONTS = ["scripts", "futural", "timesr", "cursive"]
_font_cache = {}


def blank_page(size, ruled=True):
    W, H = size
    img = np.full((H, W, 3), PAPER, np.uint8)
    if ruled:
        for y in range(48, H, 40):
            cv2.line(img, (0, y), (W, y), RULE, 1, cv2.LINE_AA)
        cv2.line(img, (60, 0), (60, H), MARGIN, 1, cv2.LINE_AA)
    return img


def smooth_stroke(s, iters=2):
    s = np.asarray(s, float)
    if len(s) < 4:
        return s
    # drop tiny jitter, then moving average, then Chaikin corner cutting
    k = 3
    pad = np.vstack([np.repeat(s[:1], k // 2, 0), s, np.repeat(s[-1:], k // 2, 0)])
    s = np.stack([np.convolve(pad[:, i], np.ones(k) / k, "valid") for i in range(2)], 1)
    for _ in range(iters):
        q = 0.75 * s[:-1] + 0.25 * s[1:]
        r = 0.25 * s[:-1] + 0.75 * s[1:]
        mid = np.empty((2 * len(q), 2))
        mid[0::2], mid[1::2] = q, r
        s = np.vstack([s[:1], mid, s[-1:]])
    return s


def _poly(img, pts, color, th):
    pts = np.round(np.asarray(pts) * 8).astype(np.int32)  # sub-pixel precision
    if len(pts) == 1:
        cv2.circle(img, tuple(pts[0]), th * 8, color, -1, cv2.LINE_AA, shift=3)
    else:
        cv2.polylines(img, [pts], False, color, th, cv2.LINE_AA, shift=3)


def draw_strokes(img, strokes, smooth=False, color=INK, th=2):
    for s in strokes:
        if len(s):
            _poly(img, smooth_stroke(s) if smooth else s, color, th)


def _font(name):
    if name not in _font_cache:
        from HersheyFonts import HersheyFonts
        f = HersheyFonts()
        f.load_default_font(name)
        _font_cache[name] = f
    return _font_cache[name]


def draw_text_strokes(img, text, x, baseline, xheight, font="scripts", color=INK, th=2, width=None):
    f = _font(font)
    factor = 2.0 * xheight
    f.normalize_rendering(factor)
    strokes = [np.asarray(s, float) for s in f.strokes_for_text(text)]
    if not strokes:
        return
    sx = 1.0
    if width:  # stretch a little so the clean word fills the space you wrote in
        allx = np.concatenate([s[:, 0] for s in strokes])
        sx = float(np.clip(width / max(np.ptp(allx), 1.0), 0.8, 1.35))
        x -= allx.min() * sx
    for s in strokes:
        pts = np.stack([x + s[:, 0] * sx, baseline - (s[:, 1] - 0.25 * factor)], 1)
        _poly(img, pts, color, th)


def draw_clean(img, lines, font="scripts", color=INK):
    for line in lines:
        ymid = line.baseline - line.xheight / 2
        for word in line.words:
            x0 = min(L.box[0] for L in word) + line.slant * ymid
            x1 = max(L.box[2] for L in word) + line.slant * ymid
            draw_text_strokes(img, "".join(L.label for L in word), x0, line.baseline,
                              line.xheight, font, color, th=max(2, int(line.xheight / 12)), width=x1 - x0)


def draw_letter_boxes(img, lines, color=(160, 160, 160)):
    for line in lines:
        ymid = line.baseline - line.xheight / 2
        for L in line.letters:
            x0, y0, x1, y1 = L.box
            dx = line.slant * ymid
            cv2.rectangle(img, (int(x0 + dx), int(y0)), (int(x1 + dx), int(y1)), color, 1)
            cv2.putText(img, L.label, (int(x0 + dx), int(y0) - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.4, color, 1, cv2.LINE_AA)
