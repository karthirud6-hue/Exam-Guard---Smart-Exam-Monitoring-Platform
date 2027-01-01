"""
Record labelled gaze data for training (about 2.5 minutes per person).

    venv\\Scripts\\python collect_gaze_data.py

A full-screen guide tells you where to look: follow a dot around the screen,
look away left / right / up / down (eyes only, then turning your head), close
your eyes. Every frame goes through exactly the same pipeline as a live exam
(320 px JPEG -> face detection -> iris landmarks) and is saved as a row of
numbers in training_data/. No images or video are saved.

Record several people, glasses and no glasses, different lighting and seats:
the more variety, the better the trained model works for everyone.
Then run:  venv\\Scripts\\python train_gaze_model.py

Keys: SPACE start / continue, ESC stop (what was recorded so far is kept).
"""

import csv
import math
import re
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from eye_landmarks import create_iris_gaze, unavailable_reason
from face_detection import process_frame_bytes
from gaze_model import RAW_KEYS, baseline_of

BACKEND_DIR = Path(__file__).resolve().parent
DATA_DIR = BACKEND_DIR / "training_data"

FRAME_WIDTH = 320          # same as the browser (monitoring.js)
JPEG_QUALITY = 60
CAPTURE_FPS = 6            # more samples than the live 2 fps; same per-frame pipeline
SETTLE_SECONDS = 1.0       # ignore the moment you are still moving your eyes
WINDOW = "ExamGuard - gaze recording"

# (label, instruction, seconds, dot)  dot: "centre", "move" or None
STEPS = [
    ("screen", "Look at the dot. Keep looking at it as it moves around the screen.", 16, "move"),
    ("left", "Without moving your head, look to your LEFT, off the screen.", 6, None),
    ("right", "Without moving your head, look to your RIGHT, off the screen.", 6, None),
    ("up", "Look UP, above the top of the screen.", 5, None),
    ("down", "Look DOWN at your desk or lap, below the screen (like at notes or a phone).", 6, None),
    ("left", "Turn your HEAD to your LEFT and look at something there.", 6, None),
    ("right", "Turn your HEAD to your RIGHT and look at something there.", 6, None),
    ("closed", "Close your eyes and slowly count to 5, then open them.", 4, None),
    ("screen", "Read the text at the BOTTOM of the screen, then the TOP, like an exam page.", 10, "read"),
]
ROUNDS = 2


def screen_size():
    try:
        import ctypes
        user32 = ctypes.windll.user32
        user32.SetProcessDPIAware()
        return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    except Exception:
        return 1280, 720


def put_text(canvas, text, y, scale=1.0, color=(40, 40, 40), thickness=2):
    """Centred text, wrapped to the canvas width."""
    h, w = canvas.shape[:2]
    words, lines, line = text.split(), [], ""
    for word in words:
        trial = (line + " " + word).strip()
        if cv2.getTextSize(trial, cv2.FONT_HERSHEY_SIMPLEX, scale, thickness)[0][0] > w * 0.85:
            lines.append(line)
            line = word
        else:
            line = trial
    lines.append(line)
    for i, text_line in enumerate(lines):
        size = cv2.getTextSize(text_line, cv2.FONT_HERSHEY_SIMPLEX, scale, thickness)[0]
        cv2.putText(canvas, text_line, ((w - size[0]) // 2, int(y + i * size[1] * 1.8)),
                    cv2.FONT_HERSHEY_SIMPLEX, scale, color, thickness, cv2.LINE_AA)


def dot_position(kind, t, duration, w, h):
    if kind == "centre":
        return w // 2, h // 2
    if kind == "move":
        # Smooth path through the whole screen, corners included
        p = t / duration
        x = 0.5 + 0.45 * math.sin(2 * math.pi * 1.0 * p)
        y = 0.5 + 0.42 * math.sin(2 * math.pi * 1.5 * p + 0.6)
        return int(x * w), int(y * h)
    return None


def preview(canvas, frame, ok_face):
    """Small camera preview in the corner so you can see you are in view."""
    h, w = canvas.shape[:2]
    small = cv2.resize(frame, (240, int(frame.shape[0] * 240 / frame.shape[1])))
    ph, pw = small.shape[:2]
    canvas[h - ph - 20:h - 20, w - pw - 20:w - 20] = small
    cv2.rectangle(canvas, (w - pw - 20, h - ph - 20), (w - 20, h - 20),
                  (60, 170, 60) if ok_face else (40, 40, 220), 3)


def analyse(frame, iris):
    """Exactly what the server does with one browser frame."""
    height = int(frame.shape[0] * FRAME_WIDTH / frame.shape[1])
    small = cv2.resize(frame, (FRAME_WIDTH, height))
    ok, jpeg = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        return None, "no frame"
    d = process_frame_bytes(jpeg.tobytes(), iris)
    if d["status"] != "ONE_FACE":
        return None, d["status"]
    gaze = d.get("gaze") or {}
    if gaze.get("source") != "landmarks" or not gaze.get("features"):
        return None, "eyes not tracked"
    return gaze["features"], "ok"


def wait_key(canvas, cap, lines, iris=None):
    """Show a message until SPACE (True) or ESC (False)."""
    while True:
        ok, frame = cap.read()
        view = canvas.copy()
        for i, (text, scale) in enumerate(lines):
            put_text(view, text, view.shape[0] * 0.3 + i * 90, scale)
        if ok:
            status = analyse(frame, iris)[1] if iris else "ok"
            preview(view, frame, status == "ok")
        cv2.imshow(WINDOW, view)
        key = cv2.waitKey(30) & 0xFF
        if key == 32:
            return True
        if key == 27:
            return False


def record_step(cap, iris, canvas, label, instruction, seconds, dot, round_no, step_no, total):
    rows, skipped = [], 0
    h, w = canvas.shape[:2]
    started = time.monotonic()
    next_capture = started
    while True:
        t = time.monotonic() - started
        if t >= seconds:
            break
        ok, frame = cap.read()
        if not ok:
            continue
        view = canvas.copy()
        put_text(view, f"Step {step_no} of {total}  (round {round_no})", 60, 0.7, (120, 120, 120))
        put_text(view, instruction, h * 0.18, 1.1)
        if dot == "read":
            put_text(view, "The quick brown fox jumps over the lazy dog. Question 7: which of these is a stack?",
                     h * 0.9, 0.9, (60, 60, 60))
            put_text(view, "Exam Guard - Sample Examination - Time left 24:13", h * 0.08 + 60, 0.9, (60, 60, 60))
        pos = dot_position(dot, t, seconds, w, h)
        if pos:
            cv2.circle(view, pos, 18, (40, 40, 220), -1)
            cv2.circle(view, pos, 5, (255, 255, 255), -1)
        bar = int(w * t / seconds)
        cv2.rectangle(view, (0, h - 8), (bar, h), (60, 170, 60), -1)

        status = "waiting"
        now = time.monotonic()
        if now >= next_capture:
            next_capture = now + 1.0 / CAPTURE_FPS
            if t >= SETTLE_SECONDS:
                features, status = analyse(frame, iris)
                if features is not None:
                    rows.append({"label": label, "round": round_no, "step": step_no,
                                 "t": round(t, 2), **features})
                else:
                    skipped += 1
        preview(view, frame, status in ("ok", "waiting"))
        cv2.imshow(WINDOW, view)
        if (cv2.waitKey(1) & 0xFF) == 27:
            return rows, skipped, False
    return rows, skipped, True


def main():
    iris = create_iris_gaze()
    if iris is None:
        print("Iris landmarks are not available:", unavailable_reason())
        return

    person = input("Your initials (used only to group your recordings, e.g. RK): ").strip()
    person = re.sub(r"[^A-Za-z0-9_-]", "", person)[:12] or "anon"
    notes = input("Glasses? lighting? (optional, e.g. 'glasses, dim'): ").strip()[:60]

    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        print("ERROR: Could not open the webcam.")
        return

    w, h = screen_size()
    canvas = np.full((h, w, 3), 245, np.uint8)
    cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
    cv2.setWindowProperty(WINDOW, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)

    rows, skipped, finished = [], 0, False
    try:
        if not wait_key(canvas, cap, [
            ("Gaze recording for Exam Guard (about 2.5 minutes)", 1.2),
            ("Sit as you would in an exam. Make sure the frame in the corner is GREEN.", 0.9),
            ("Only numbers are saved - no pictures or video.", 0.8),
            ("Press SPACE to start, ESC to quit.", 0.9),
        ], iris):
            return

        # Calibration: same as the live exam's first ~5 s
        calib, _, ok = record_step(cap, iris, canvas, "screen",
                                   "Look at the dot in the centre of the screen.", 6, "centre", 0, 0, 0)
        if not ok or len(calib) < 5:
            print("Calibration failed: your face/eyes were not tracked. Check light and camera.")
            return
        baseline = baseline_of(calib)
        rows.extend(calib)

        total = len(STEPS)
        for round_no in range(1, ROUNDS + 1):
            for step_no, (label, instruction, seconds, dot) in enumerate(STEPS, start=1):
                got, missed, ok = record_step(cap, iris, canvas, label, instruction, seconds, dot,
                                              round_no, step_no, total)
                rows.extend(got)
                skipped += missed
                if not ok:
                    raise KeyboardInterrupt
            if round_no < ROUNDS and not wait_key(canvas, cap, [
                ("Round 1 done - nice!", 1.2),
                ("Move a little in your chair, then press SPACE for round 2.", 0.9),
            ], iris):
                raise KeyboardInterrupt
        finished = True
    except KeyboardInterrupt:
        print("Stopped early; keeping what was recorded.")
    finally:
        cap.release()
        cv2.destroyAllWindows()
        iris.close()

    if len(rows) < 20:
        print("Too little data recorded; nothing saved.")
        return

    DATA_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = DATA_DIR / f"{person}_{stamp}.csv"
    fields = ["person", "session", "notes", "label", "round", "step", "t"] + list(RAW_KEYS) \
        + ["b_" + k for k in RAW_KEYS]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({"person": person, "session": stamp, "notes": notes, **row,
                             **{"b_" + k: baseline[k] for k in RAW_KEYS}})

    counts = {}
    for row in rows:
        counts[row["label"]] = counts.get(row["label"], 0) + 1
    print(f"Saved {len(rows)} frames to {path}")
    print("Frames per label:", counts)
    if skipped:
        print(f"{skipped} frames skipped (face or eyes not tracked) - normal for head turns.")
    if not finished:
        print("Recording was incomplete; you can record again any time.")


if __name__ == "__main__":
    main()
