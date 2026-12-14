"""Synthetic 'handwriting' for tests: Hershey glyphs + slant, wobble, elastic warp, tracker noise."""
import numpy as np
from HersheyFonts import HersheyFonts


def glyph_strokes(text, font="futural", size=40.0, rng=None, slant=0.15, noise=0.8, warp=0.06):
    """Return list of strokes (y down, pixels) for text, written on one line."""
    rng = rng or np.random.default_rng(0)
    hf = HersheyFonts()
    hf.load_default_font(font)
    hf.normalize_rendering(size * 2)  # x-height ~ size
    out = []
    # elastic warp field: a few random sinusoids
    kx, ky = rng.normal(0, 1, 2) * 0.05
    ph = rng.uniform(0, 6.28, 2)
    for s in hf.strokes_for_text(text):
        s = np.asarray(s, float)
        if len(s) < 2:
            s = np.vstack([s, s + 0.01])
        # densify like a camera would sample
        dense = [s[0]]
        for a, b in zip(s[:-1], s[1:]):
            k = max(1, int(np.linalg.norm(b - a) / 3))
            for t in np.linspace(0, 1, k + 1)[1:]:
                dense.append(a + t * (b - a))
        s = np.array(dense)
        x = s[:, 0] + slant * s[:, 1]
        y = -s[:, 1]
        x = x + warp * size * np.sin(kx * y + ph[0])
        y = y + warp * size * np.sin(ky * x + ph[1])
        p = np.stack([x, y], 1) + rng.normal(0, noise, (len(s), 2))
        out.append(p)
    return out
