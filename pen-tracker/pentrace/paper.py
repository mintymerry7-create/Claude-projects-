"""Paper plane: 4 clicked corners -> homography -> flat top-down page.

This is what makes any camera angle work: the trace is re-projected as if
seen from straight above the paper.
"""
import cv2
import numpy as np


class Paper:
    def __init__(self, page_size=(900, 636)):
        self.page_size = page_size
        self.corners = []  # image points, order TL, TR, BR, BL
        self.H = None
        self.frame_size = None

    @property
    def ready(self):
        return self.H is not None

    def reset(self):
        self.corners, self.H = [], None

    def add_corner(self, x, y):
        self.corners.append((float(x), float(y)))
        if len(self.corners) == 4:
            c = np.array(self.corners, np.float32)
            w = (np.linalg.norm(c[1] - c[0]) + np.linalg.norm(c[2] - c[3])) / 2
            h = (np.linalg.norm(c[3] - c[0]) + np.linalg.norm(c[2] - c[1])) / 2
            self.page_size = (900, 636) if w >= h else (636, 900)
            W, H = self.page_size
            dst = np.array([[0, 0], [W, 0], [W, H], [0, H]], np.float32)
            self.H = cv2.getPerspectiveTransform(c, dst)
        return len(self.corners)

    def to_page(self, pt, frame_shape):
        if self.H is not None:
            p = cv2.perspectiveTransform(np.array([[pt]], np.float32), self.H)[0, 0]
            return np.array(p, float)
        h, w = frame_shape[:2]
        W, H = self.page_size
        s = min(W / w, H / h)
        return np.array([pt[0] * s, pt[1] * s], float)

    def draw(self, img):
        for i, (x, y) in enumerate(self.corners):
            cv2.circle(img, (int(x), int(y)), 6, (0, 200, 255), 2)
            cv2.putText(img, "TL TR BR BL".split()[i], (int(x) + 8, int(y) - 8),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 200, 255), 1, cv2.LINE_AA)
        if len(self.corners) >= 2:
            pts = np.array(self.corners, np.int32)
            cv2.polylines(img, [pts], len(self.corners) == 4, (0, 200, 255), 1, cv2.LINE_AA)
