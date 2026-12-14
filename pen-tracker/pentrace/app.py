"""PenTrace desktop app (OpenCV window). Fully offline.

Run:  python -m pentrace            (webcam 0)
      python -m pentrace --cam 1    (another camera)
      python -m pentrace --no-camera  (draw with the mouse only)
"""
from __future__ import annotations

import argparse
import os
import time

import cv2
import numpy as np

from . import render
from .paper import Paper
from .pendown import AudioPenDetector
from .recognizer import CHARSET, Recognizer
from .segment import dehook, deslant, recognize, to_text
from .tracker import PenTracker

PW, PH = 640, 480      # each panel
BAR = 130              # status bar height
WIN = "PenTrace"
VIEWS = ["RAW", "SMOOTH", "CLEAN"]

HELP = ("C tape color | P paper corners | O reset paper | SPACE pen (manual) | A audio/manual | [ ] mic sens | "
        "V view | F font | B boxes | U undo | X clear | W train | S save | H hand | Q quit")


class App:
    def __init__(self, args):
        self.args = args
        self.cap = None
        if not args.no_camera:
            src = args.video if args.video else args.cam
            self.cap = cv2.VideoCapture(src)
            if not args.video:
                self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
                self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            if not self.cap.isOpened():
                print("Camera not found - mouse-only mode.")
                self.cap = None
        self.tracker = PenTracker(use_hand=not args.no_hand) if self.cap else None
        self.paper = Paper()
        self.rec = Recognizer()
        self.audio = AudioPenDetector(threshold_db=args.mic_db, device=args.mic)
        self.mode = "audio" if (self.cap and not args.video and self.audio.start()) else "manual"
        self.manual_down = False

        self.strokes: list[np.ndarray] = []
        self.cur: list | None = None
        self.last_seen = 0.0
        self.last_end = 0.0
        self.dirty = False
        self.lines = []
        self.text = ""
        self.view = 2
        self.font_i = 0
        self.boxes = False
        self.click_mode = None  # "color" | "paper"
        self.wizard = None      # index into CHARSET while training
        self.msg, self.msg_t = "", 0.0
        self.frame = None
        self.info = {}
        self.trail = []
        self.mouse_drawing = False
        self.page_fit = (1.0, 0, 0)

    # ------------------------------------------------------------ helpers
    def say(self, m):
        self.msg, self.msg_t = m, time.time()
        print(m)

    def end_stroke(self):
        if self.cur:
            s = np.array(self.cur, float)
            if not self.mouse_drawing:
                s = dehook(s)
            self.strokes.append(s)
            self.dirty = True
            self.last_end = time.time()
        self.cur = None

    def add_point(self, p):
        if self.cur is None:
            self.cur = [p]
        elif np.linalg.norm(np.asarray(p) - self.cur[-1]) >= 0.8:
            self.cur.append(p)

    def cam_frame_to_panel(self):
        h, w = self.frame.shape[:2]
        s = min(PW / w, PH / h)
        return s, (PW - w * s) / 2, (PH - h * s) / 2

    # ------------------------------------------------------------ mouse
    def on_mouse(self, ev, x, y, flags, _):
        if y >= PH:
            return
        if x < PW:  # camera panel
            if self.frame is None or ev != cv2.EVENT_LBUTTONDOWN:
                return
            s, ox, oy = self.cam_frame_to_panel()
            fx, fy = (x - ox) / s, (y - oy) / s
            if self.click_mode == "color":
                good = self.tracker.color.calibrate(self.frame, int(fx), int(fy))
                self.say("Tape color set." + ("" if good else " Weak color - use bright tape (pink/green/blue)."))
                self.click_mode = None
            elif self.click_mode == "paper":
                n = self.paper.add_corner(fx, fy)
                if n == 4:
                    self.click_mode = None
                    self.strokes.clear()
                    self.dirty = True
                    self.say("Paper set. Trace is now viewed from straight above.")
            return
        # page panel: draw with mouse
        sc, ox, oy = self.page_fit
        p = ((x - PW - ox) / sc, (y - oy) / sc)
        if ev == cv2.EVENT_LBUTTONDOWN:
            self.mouse_drawing = True
            self.cur = [p]
        elif ev == cv2.EVENT_MOUSEMOVE and self.mouse_drawing:
            self.add_point(p)
        elif ev == cv2.EVENT_LBUTTONUP and self.mouse_drawing:
            self.mouse_drawing = False
            self.end_stroke()

    # ------------------------------------------------------------ per frame
    def step_camera(self):
        ok, frame = self.cap.read()
        if not ok:
            if self.args.video:
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            return
        self.frame = frame
        t = time.monotonic()
        self.info = self.tracker.update(frame, t)
        p = self.info["point"]
        down = self.audio.down if self.mode == "audio" else self.manual_down
        now = time.time()
        if p is not None:
            self.last_seen = now
            self.trail = (self.trail + [p])[-40:]
        if self.mouse_drawing:
            return
        if down and p is not None:
            self.add_point(self.paper.to_page(p, frame.shape))
        elif self.cur is not None and (not down or now - self.last_seen > 0.25):
            self.end_stroke()

    def maybe_recognize(self):
        if not self.dirty or self.cur is not None or time.time() - self.last_end < 0.3:
            return
        self.dirty = False
        if self.wizard is not None:
            return
        self.lines = recognize(self.strokes, self.rec) if self.strokes else []
        self.text = to_text(self.lines)

    # ------------------------------------------------------------ drawing
    def draw_camera(self):
        panel = np.full((PH, PW, 3), 30, np.uint8)
        if self.frame is None:
            msg = "No camera - draw on the page with the mouse" if self.cap is None else "Waiting for camera..."
            cv2.putText(panel, msg, (20, PH // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1, cv2.LINE_AA)
            return panel
        img = self.frame.copy()
        info = self.info
        if info.get("blob") is not None:
            cv2.drawContours(img, [info["blob"]], -1, (0, 255, 0), 2)
        if info.get("hand") is not None:
            for q in info["hand"]:
                cv2.circle(img, (int(q[0]), int(q[1])), 3, (255, 220, 0), -1)
        if len(self.trail) > 1:
            cv2.polylines(img, [np.int32(self.trail)], False, (0, 200, 255), 2, cv2.LINE_AA)
        p = info.get("point")
        down = self.audio.down if self.mode == "audio" else self.manual_down
        if p is not None:
            cv2.circle(img, (int(p[0]), int(p[1])), 9, (0, 0, 255) if down else (0, 255, 255), 2)
        self.paper.draw(img)
        s, ox, oy = self.cam_frame_to_panel()
        h, w = img.shape[:2]
        small = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
        panel[int(oy):int(oy) + small.shape[0], int(ox):int(ox) + small.shape[1]] = small
        tag = {"color": "CLICK THE PEN TAPE", "paper": f"CLICK PAPER CORNER {len(self.paper.corners) + 1}/4: TL TR BR BL"}
        if self.click_mode:
            cv2.rectangle(panel, (0, 0), (PW, 30), (0, 0, 0), -1)
            cv2.putText(panel, tag[self.click_mode], (10, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 220, 255), 1, cv2.LINE_AA)
        return panel

    def draw_page(self):
        W, H = self.paper.page_size
        page = render.blank_page((W, H))
        strokes = self.strokes + ([np.array(self.cur)] if self.cur else [])
        font = render.FONTS[self.font_i]
        if self.wizard is not None:
            ch = CHARSET[self.wizard]
            cv2.putText(page, f"TRAIN: write  {ch}   ({self.wizard + 1}/{len(CHARSET)})", (20, 36),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 200), 2, cv2.LINE_AA)
            cv2.putText(page, "ENTER save  BACKSPACE redo  TAB skip  ESC stop", (20, H - 16),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 160), 1, cv2.LINE_AA)
            render.draw_strokes(page, strokes, smooth=False)
        elif self.view == 0:
            render.draw_strokes(page, strokes, smooth=False)
        elif self.view == 1:
            render.draw_strokes(page, strokes, smooth=True, th=3)
        else:
            render.draw_strokes(page, strokes, smooth=True, color=(215, 205, 195), th=2)  # faint ghost
            render.draw_clean(page, self.lines, font)
            if self.cur:
                render.draw_strokes(page, [np.array(self.cur)], color=render.INK)
        if self.boxes and self.wizard is None:
            render.draw_letter_boxes(page, self.lines)
        sc = min(PW / W, PH / H)
        small = cv2.resize(page, (int(W * sc), int(H * sc)), interpolation=cv2.INTER_AREA)
        panel = np.full((PH, PW, 3), 45, np.uint8)
        ox, oy = (PW - small.shape[1]) // 2, (PH - small.shape[0]) // 2
        panel[oy:oy + small.shape[0], ox:ox + small.shape[1]] = small
        self.page_fit = (sc, ox, oy)
        cv2.putText(panel, VIEWS[self.view] + (f" ({font})" if self.view == 2 else ""), (ox + 8, oy + small.shape[0] - 8),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (120, 120, 120), 1, cv2.LINE_AA)
        return panel, page

    def draw_bar(self):
        bar = np.full((BAR, 2 * PW, 3), 22, np.uint8)
        f = cv2.FONT_HERSHEY_SIMPLEX
        txt = self.text.replace("\n", "  /  ") or "(write something)"
        cv2.putText(bar, "Text: " + txt[-90:], (10, 28), f, 0.7, (255, 255, 255), 1, cv2.LINE_AA)
        src = self.info.get("source") or "-"
        tape = "set" if (self.tracker and self.tracker.color.ready) else "NOT SET (press C)"
        hand = ("on" if self.tracker.use_hand else "off") if self.tracker else "-"
        paper = "set" if self.paper.ready else "not set (P)"
        down = self.audio.down if self.mode == "audio" else self.manual_down
        st = f"Pen: {'DOWN' if down else 'up'} [{self.mode}]   tracking: {src}   tape: {tape}   hand: {hand}   paper: {paper}"
        cv2.putText(bar, st, (10, 56), f, 0.5, (0, 220, 255) if down else (180, 180, 180), 1, cv2.LINE_AA)
        if self.mode == "audio":
            x0 = 10
            cv2.rectangle(bar, (x0, 66), (x0 + 200, 78), (70, 70, 70), -1)
            cv2.rectangle(bar, (x0, 66), (x0 + int(200 * self.audio.meter), 78), (0, 200, 0), -1)
            cv2.line(bar, (x0 + 100, 63), (x0 + 100, 81), (0, 0, 255), 1)
            cv2.putText(bar, f"mic  threshold {self.audio.threshold_db:.0f} dB", (x0 + 210, 77), f, 0.45, (180, 180, 180), 1, cv2.LINE_AA)
        if time.time() - self.msg_t < 4:
            cv2.putText(bar, self.msg, (700, 77), f, 0.5, (120, 255, 120), 1, cv2.LINE_AA)
        cv2.putText(bar, HELP, (10, 104), f, 0.38, (150, 150, 150), 1, cv2.LINE_AA)
        return bar

    # ------------------------------------------------------------ keys
    def on_key(self, k):
        if k in (ord("q"), ord("Q")) or (k == 27 and self.wizard is None):
            return False
        if self.wizard is not None:
            return self.wizard_key(k)
        if k == ord(" "):
            if self.mode == "manual":
                self.manual_down = not self.manual_down
            else:
                self.say("Audio mode: press A for manual SPACE control")
        elif k in (ord("c"), ord("C")) and self.tracker:
            self.click_mode = "color"
        elif k in (ord("p"), ord("P")) and self.cap:
            self.paper.reset()
            self.click_mode = "paper"
        elif k in (ord("o"), ord("O")):
            self.paper.reset()
            self.strokes.clear()
            self.dirty = True
            self.say("Paper reset")
        elif k in (ord("a"), ord("A")):
            if self.mode == "manual" and (self.audio.ok or self.audio.start()):
                self.mode = "audio"
            else:
                self.mode = "manual"
                if not self.audio.ok:
                    self.say("No microphone: " + self.audio.err)
        elif k == ord("["):
            self.audio.threshold_db = max(3.0, self.audio.threshold_db - 1)
        elif k == ord("]"):
            self.audio.threshold_db = min(30.0, self.audio.threshold_db + 1)
        elif k in (ord("n"), ord("N")):
            self.audio.reset_floor()
            self.say("Measuring room noise...")
        elif k in (ord("v"), ord("V")):
            self.view = (self.view + 1) % 3
        elif k in (ord("f"), ord("F")):
            self.font_i = (self.font_i + 1) % len(render.FONTS)
        elif k in (ord("b"), ord("B")):
            self.boxes = not self.boxes
        elif k in (ord("u"), ord("U")):
            if self.strokes:
                self.strokes.pop()
                self.dirty = True
        elif k in (ord("x"), ord("X")):
            self.strokes.clear()
            self.cur = None
            self.dirty = True
        elif k in (ord("h"), ord("H")) and self.tracker:
            if self.tracker.hand and self.tracker.hand.ok:
                self.tracker.use_hand = not self.tracker.use_hand
            else:
                self.say("Hand tracking unavailable: " + (self.tracker.hand.err if self.tracker.hand else "disabled"))
        elif k in (ord("w"), ord("W")):
            self.wizard = 0
            self.strokes.clear()
            self.say("Training: write each character, ENTER to save")
        elif k in (ord("s"), ord("S")):
            self.save()
        return True

    def wizard_key(self, k):
        if k == 27:
            self.wizard = None
            self.strokes.clear()
            self.dirty = True
            self.say("Training stopped. Your samples are saved and used.")
        elif k in (13, 10):
            if self.strokes:
                ch = CHARSET[self.wizard]
                self.rec.add_user_sample(ch, deslant(self.strokes), self.rec.zone_of(ch))
                self.say(f"Saved '{ch}'")
                self.strokes.clear()
                self.wizard += 1
        elif k in (8, 127):
            self.strokes.clear()
        elif k == 9:
            self.strokes.clear()
            self.wizard += 1
        elif k == ord(" ") and self.mode == "manual":
            self.manual_down = not self.manual_down
        if self.wizard is not None and self.wizard >= len(CHARSET):
            self.wizard = None
            self.say("Training complete!")
        return True

    def save(self):
        out = os.path.join(os.path.expanduser("~"), "PenTrace")
        os.makedirs(out, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        _, page = self.draw_page()
        cv2.imwrite(os.path.join(out, f"page_{stamp}_{VIEWS[self.view].lower()}.png"), page)
        with open(os.path.join(out, f"page_{stamp}.txt"), "w", encoding="utf-8") as fh:
            fh.write(self.text + "\n")
        self.say(f"Saved to {out}")

    # ------------------------------------------------------------ loop
    def run(self):
        cv2.namedWindow(WIN, cv2.WINDOW_AUTOSIZE)
        cv2.setMouseCallback(WIN, self.on_mouse)
        try:
            while True:
                if self.cap:
                    self.step_camera()
                self.maybe_recognize()
                cam = self.draw_camera()
                page, _ = self.draw_page()
                img = np.vstack([np.hstack([cam, page]), self.draw_bar()])
                cv2.imshow(WIN, img)
                k = cv2.waitKey(1 if self.cap else 15)
                if k != -1 and not self.on_key(k & 0xFF):
                    break
                if cv2.getWindowProperty(WIN, cv2.WND_PROP_VISIBLE) < 1:
                    break
        finally:
            self.audio.stop()
            if self.tracker and self.tracker.hand:
                self.tracker.hand.close()
            if self.cap:
                self.cap.release()
            cv2.destroyAllWindows()


def main():
    ap = argparse.ArgumentParser(description="PenTrace - track a pen, recognize handwriting, offline.")
    ap.add_argument("--cam", type=int, default=0, help="camera index (default 0)")
    ap.add_argument("--video", help="use a video file instead of a camera")
    ap.add_argument("--no-camera", action="store_true", help="mouse drawing only")
    ap.add_argument("--no-hand", action="store_true", help="disable MediaPipe hand tracking")
    ap.add_argument("--mic", type=int, default=None, help="microphone device index")
    ap.add_argument("--mic-db", type=float, default=9.0, help="pen-down loudness above room noise (dB)")
    args = ap.parse_args()
    App(args).run()


if __name__ == "__main__":
    main()
