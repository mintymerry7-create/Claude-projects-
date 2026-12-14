# PenTrace

Desktop app. Tracks your pen with a webcam, rebuilds what you write,
recognizes the letters, and shows it three ways:

- **RAW**: exactly as tracked
- **SMOOTH**: your handwriting, cleaned up
- **CLEAN**: recognized text in a neat font, placed where you wrote it

Runs **fully offline**. Internet is only needed once, to install packages.

## How it works

| Part | Method |
|---|---|
| Pen tip | Colored tape on the pen, found by color (works when most of the hand is hidden) |
| Backup | MediaPipe hand landmarks (thumb + index grip); used when the tape is hidden |
| Any camera angle | Click the 4 paper corners; the trace is re-projected as if seen from above |
| Pen touching paper? | Microphone: pencil scratch noise (1.5–11 kHz) above the room's noise. Or SPACE by hand |
| Letters | `$P` point-cloud recognizer, Hershey stroke-font templates, plus your own samples |
| Words / lines | Strokes grouped by overlap/touch; slant removed; gaps split words |

## Setup

1. Install Python 3.10+ (python.org; on Windows tick "Add to PATH").
2. Put a strip of **bright colored tape** (pink, green or blue) on the pen, about 1–2 cm above the tip.
3. Start:
   - Windows: double-click `run.bat`
   - macOS/Linux: `./run.sh`
   - Or: `pip install -r requirements.txt` then `python -m pentrace`

Options: `--cam 1` (another camera), `--no-camera` (mouse only), `--video file.mp4`,
`--no-hand`, `--mic N`, `--mic-db 9`.

## First use (2 minutes)

1. **C**, then click the tape in the camera view.
2. **P**, then click the paper corners: top-left, top-right, bottom-right, bottom-left.
3. Pen-down mode:
   - **Audio** (default if a mic is found): write; the bar shows mic level. Too sensitive: `]`. Not triggering: `[`.
   - **Manual**: press **A**, then **SPACE** to toggle pen down/up.
4. Write in **separate printed letters**. Text appears at the bottom.
5. **V** switches RAW / SMOOTH / CLEAN. **F** changes the clean font.
6. **S** saves PNG + TXT to `~/PenTrace/`.

## Train it on your handwriting (recommended)

Press **W**. Write the shown character, **ENTER** to save, **TAB** to skip, **ESC** to stop.
Even one sample per letter improves accuracy. Samples: `~/.pentrace/user_templates.json`.
You can also train with the mouse on the page panel.

## Keys

| Key | Action |
|---|---|
| C | pick tape color (click it) |
| P / O | set / reset paper corners |
| SPACE | pen down/up (manual mode) |
| A | switch audio / manual pen detection |
| [ ] | mic sensitivity |
| N | re-measure room noise |
| V | view: RAW / SMOOTH / CLEAN |
| F | clean font |
| B | show letter boxes |
| U / X | undo stroke / clear page |
| W | training wizard |
| H | hand tracking on/off |
| S | save |
| Q | quit |

## Limits

- Print letters. Joined cursive is not split into letters.
- Built-in letter shapes are generic. Train with **W** for your own style.
- Keep tape and the paper corners visible. Very steep angles (under ~25° from the paper) lose accuracy.
- The tape sits above the tip: tilting the pen a lot while writing shifts the trace slightly.
- Audio mode needs a quiet room and a mic near the paper. Use manual mode otherwise.

## Tests

`python tests/test_all.py`: recognition, line splitting, an oblique-angle camera simulation, audio pen detection.

`models/hand_landmarker.task` is Google's MediaPipe hand model (Apache 2.0), bundled for offline use.
