import sys, time, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from pentrace.recognizer import Recognizer
from pentrace.segment import recognize, to_text
from synth import glyph_strokes

r = Recognizer(user_file="/nonexistent")
rng = np.random.default_rng(5)
tot = ok = 0
for txt in ["Are you Bet", "hello world", "The quick brown fox jumps", "Pen tracker 2026",
            "zoo maxim cows", "Over the lazy dog", "write this down"]:
    st = glyph_strokes(txt, "futural", rng=rng, slant=rng.uniform(0, 0.25), noise=1.0)
    out = to_text(recognize(st, r))
    tot += len(txt); ok += sum(a == b for a, b in zip(txt, out)) if len(out) == len(txt) else 0
    print(f"{txt!r:30} -> {out!r}")
print("char acc (len-matched):", ok, "/", tot)
