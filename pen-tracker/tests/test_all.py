"""Headless tests: run with  python -m pytest tests  (or python tests/test_all.py)."""
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from pentrace.paper import Paper  # noqa: E402
from pentrace.pendown import AudioPenDetector  # noqa: E402
from pentrace.recognizer import Recognizer  # noqa: E402
from pentrace.segment import dehook, recognize, to_text  # noqa: E402
from pentrace.tracker import PenTracker  # noqa: E402
from synth import glyph_strokes  # noqa: E402

REC = Recognizer(user_file="/nonexistent")


def test_sentences():
    rng = np.random.default_rng(11)
    for txt in ["Are you Bet", "hello world", "write this down 2026"]:
        st = glyph_strokes(txt, rng=rng, slant=0.2, noise=1.0)
        assert to_text(recognize(st, REC)) == txt


def test_two_lines():
    rng = np.random.default_rng(2)
    st = glyph_strokes("first line", rng=rng) + [s + [0, 110] for s in glyph_strokes("second line", rng=rng)]
    assert to_text(recognize(st, REC)) == "first line\nsecond line"


def simulate_camera(text="Hi there", seed=4):
    """Render a magenta pen tape writing on a paper seen at an oblique angle;
    track it and return the recognized text."""
    rng = np.random.default_rng(seed)
    strokes = glyph_strokes(text, size=60, rng=rng, slant=0.1, noise=0.0, warp=0.03)
    allp = np.concatenate(strokes)
    off = np.array([120, 250]) - allp.min(0)
    strokes = [s + off for s in strokes]            # page coords (900x636 page)
    W, H = 900, 636
    page_c = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
    img_c = np.float32([[300, 180], [1000, 210], [1180, 640], [110, 600]])  # oblique view
    Hm = cv2.getPerspectiveTransform(page_c, img_c)
    bg = np.full((720, 1280, 3), (90, 100, 110), np.uint8)
    cv2.fillPoly(bg, [img_c.astype(np.int32)], (235, 235, 235))

    paper = Paper()
    for c in img_c:
        paper.add_corner(*c)
    trk = PenTracker(use_hand=False)
    got, cur, t = [], None, 0.0
    first = True
    for k, s in enumerate(strokes):
        pts = list(s[::2]) + [s[-1]]
        nxt = strokes[k + 1][0] if k + 1 < len(strokes) else s[-1] + [20, 0]
        # pen lifted: travels through the air to the next stroke over ~8 frames
        air = [s[-1] + (nxt - s[-1]) * f - [0, 12 * np.sin(np.pi * f)] for f in np.linspace(0.1, 0.9, 8)]
        for down, seq in ((True, pts), (False, air)):
            for p in seq:
                frame = bg.copy()
                pos = cv2.perspectiveTransform(np.float32([[p]]), Hm)[0, 0]
                jitter = rng.normal(0, 0.7, 2)
                cv2.circle(frame, tuple(np.int32(pos + jitter)), 7, (200, 40, 220), -1)
                cv2.circle(frame, tuple(np.int32(pos + [25, 35])), 14, (120, 160, 210), -1)  # "finger"
                if first:
                    trk.color.calibrate(frame, int(pos[0]), int(pos[1]))
                    first = False
                t += 1 / 30
                info = trk.update(frame, t)
                if down and info["point"] is not None:
                    q = paper.to_page(info["point"], frame.shape)
                    cur = (cur or []) + [q]
                elif not down and cur:
                    got.append(dehook(np.array(cur)))
                    cur = None
    return to_text(recognize(got, REC)), got


def test_camera_oblique_angle():
    text, _ = simulate_camera("Hi there")
    assert text == "Hi there", text


def test_audio_pen_down():
    det = AudioPenDetector(samplerate=32000)
    rng = np.random.default_rng(0)
    t = 0.0
    for _ in range(200):  # quiet room
        det.process(rng.normal(0, 0.001, 512).astype(np.float32), t)
        t += 0.016
    assert not det.down
    for _ in range(20):  # scratching
        det.process(rng.normal(0, 0.02, 512).astype(np.float32), t)
        t += 0.016
    assert det.down
    for _ in range(30):
        det.process(rng.normal(0, 0.001, 512).astype(np.float32), t)
        t += 0.016
    assert not det.down


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            t0 = time.time()
            fn()
            print(f"PASS {name}  ({time.time() - t0:.1f}s)")
