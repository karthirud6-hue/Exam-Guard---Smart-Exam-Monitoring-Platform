"""
Eye and gaze estimation with OpenCV (Milestone 2, B2).

For one detected face:
  1. find the eyes with Haar eye cascades (plain, then the eyeglasses variant),
  2. find the pupil in each eye as the darkest blob,
  3. measure where the pupil sits across the eye (0 = left edge, 1 = right edge),
  4. classify against the student's calibrated centre.

This is approximate gaze estimation: it reliably catches eyes that are not
visible (looking down, eyes closed, head turned) and eyes turned clearly to
one side, not small glances.
"""

import math
from pathlib import Path
from statistics import median

import cv2
import numpy as np

from monitoring_config import GAZE_SETTINGS


def _load(name):
    cascade = cv2.CascadeClassifier(str(Path(cv2.data.haarcascades) / name))
    if cascade.empty():
        raise RuntimeError(f"Could not load Haar Cascade model {name}")
    return cascade


EYE_CASCADE = _load("haarcascade_eye.xml")
GLASSES_CASCADE = _load("haarcascade_eye_tree_eyeglasses.xml")


# Gaze states
LOOKING_AT_SCREEN = "LOOKING_AT_SCREEN"
LOOKING_AWAY = "LOOKING_AWAY"
EYES_NOT_VISIBLE = "EYES_NOT_VISIBLE"


def find_eyes(gray, face):
    """
    Up to two eye boxes (absolute x, y, w, h) inside a face box.
    Only the upper 60% of the face is searched, so mouths and nostrils
    are not mistaken for eyes.
    """
    x, y, w, h = face
    roi = gray[y:y + int(h * 0.6), x:x + w]
    if roi.size == 0:
        return []

    min_eye = max(8, int(w * 0.12))

    for cascade in (EYE_CASCADE, GLASSES_CASCADE):
        found = cascade.detectMultiScale(
            roi,
            scaleFactor=1.1,
            minNeighbors=5,
            minSize=(min_eye, min_eye)
        )
        if len(found):
            # Keep the two largest, left to right
            eyes = sorted(found, key=lambda e: e[2] * e[3], reverse=True)[:2]
            eyes = sorted(eyes, key=lambda e: e[0])
            return [(x + int(ex), y + int(ey), int(ew), int(eh)) for ex, ey, ew, eh in eyes]

    return []


def pupil_center(eye_gray):
    """
    Pupil position inside one eye image, as (x, y) in that image's pixels,
    plus the width of the searched band. None when no pupil can be found.
    """
    h, w = eye_gray.shape[:2]
    if h < 6 or w < 6:
        return None

    # Skip the eyebrow (top) and the lower lid / shadow (bottom)
    top, left = int(h * 0.3), int(w * 0.1)
    inner = eye_gray[top:int(h * 0.85), left:int(w * 0.9)]
    if inner.size == 0:
        return None

    blur = cv2.GaussianBlur(inner, (5, 5), 0)

    # The pupil and iris are the darkest part of the eye
    threshold = np.percentile(blur, 12)
    mask = (blur <= threshold).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None

    moments = cv2.moments(max(contours, key=cv2.contourArea))
    if not moments["m00"]:
        return None

    cx = float(moments["m10"] / moments["m00"])
    cy = float(moments["m01"] / moments["m00"])
    return left + cx, top + cy, cx / inner.shape[1]


def pupil_ratio(eye_gray):
    """
    Horizontal pupil position inside one eye image: 0.0 left edge,
    0.5 centre, 1.0 right edge. None when no pupil can be found.
    """
    found = pupil_center(eye_gray)
    return found[2] if found else None


def estimate_gaze(gray, face):
    """
    Eyes found, the average pupil position, and the head tilt: the angle
    (degrees) of the line through both pupils. Tilt is None unless both
    pupils are found.
    """
    eyes = find_eyes(gray, face)

    ratios = []
    pupils = []
    for ex, ey, ew, eh in eyes:
        found = pupil_center(gray[ey:ey + eh, ex:ex + ew])
        if found is not None:
            ratios.append(found[2])
            pupils.append((ex + found[0], ey + found[1]))

    tilt = None
    if len(pupils) == 2:
        (x1, y1), (x2, y2) = sorted(pupils)
        tilt = round(math.degrees(math.atan2(y2 - y1, x2 - x1)), 1)

    return {
        "eyes": len(eyes),
        "eye_boxes": eyes,
        "ratio": round(sum(ratios) / len(ratios), 3) if ratios else None,
        "tilt": tilt
    }


def classify_gaze(gaze, center=None, v_center=None):
    """
    Returns (state, direction).
      state:     LOOKING_AT_SCREEN | LOOKING_AWAY | EYES_NOT_VISIBLE
      direction: "left" / "right" (from the student's point of view),
                 "up" / "down" (iris landmarks only) or None

    In the raw camera image the student's right is on the image's left, so a
    pupil sitting towards the image's left means they look to their right.
    """
    s = GAZE_SETTINGS
    if center is None:
        center = s["default_center"]
    if v_center is None:
        v_center = s["default_center"]

    landmarks = bool(gaze) and gaze.get("source") == "landmarks"
    away = s["landmark_away_threshold"] if landmarks else s["away_threshold"]

    if not gaze or gaze["eyes"] == 0:
        return EYES_NOT_VISIBLE, None

    ratio = gaze.get("ratio")
    if ratio is None:
        # Eyes found but no pupil: treat as looking at the screen rather than
        # raising a warning on a detection gap.
        return LOOKING_AT_SCREEN, None

    offset = ratio - center
    if abs(offset) > away:
        return LOOKING_AWAY, ("right" if offset < 0 else "left")

    # Up / down: only the iris landmarks measure the vertical position
    # (0 = upper lid, 1 = lower lid).
    v_ratio = gaze.get("v_ratio")
    if landmarks and v_ratio is not None:
        v_offset = v_ratio - v_center
        if abs(v_offset) > s["landmark_vertical_threshold"]:
            return LOOKING_AWAY, ("down" if v_offset > 0 else "up")

    return LOOKING_AT_SCREEN, None


LEVEL = "LEVEL"
TILTED = "TILTED"


def classify_tilt(gaze, level=0.0):
    """
    Returns (state, direction, angle).
      state:     LEVEL | TILTED, or None when the tilt can't be measured
      direction: "left" / "right" (from the student's point of view) or None
      angle:     tilt in degrees relative to the student's own level

    In the raw camera image a head leaning to the student's right turns the
    eye line anticlockwise, which gives a negative angle.
    """
    if not gaze or gaze.get("tilt") is None:
        return None, None, None

    relative = round(gaze["tilt"] - (level or 0.0), 1)

    if abs(relative) > GAZE_SETTINGS["tilt_threshold_degrees"]:
        return TILTED, ("right" if relative < 0 else "left"), relative

    return LEVEL, None, relative


class GazeCalibration:
    """
    Learns one student's straight-ahead pupil position and natural head
    tilt from their first frames.
    """

    def __init__(self):
        self.samples = []
        self.v_samples = []
        self.tilt_samples = []
        self.center = None
        self.v_center = None
        self.tilt_level = None

    def add(self, gaze):
        if self.center is not None or not gaze:
            return
        if gaze.get("eyes", 0) >= 2 and gaze.get("ratio") is not None:
            self.samples.append(gaze["ratio"])
            if gaze.get("v_ratio") is not None:
                self.v_samples.append(gaze["v_ratio"])
            if gaze.get("tilt") is not None:
                self.tilt_samples.append(gaze["tilt"])

            if len(self.samples) >= GAZE_SETTINGS["calibration_frames"]:
                low, high = GAZE_SETTINGS["center_limits"]
                self.center = min(high, max(low, median(self.samples)))

                if self.v_samples:
                    v_low, v_high = GAZE_SETTINGS["vertical_center_limits"]
                    self.v_center = min(v_high, max(v_low, median(self.v_samples)))

                if self.tilt_samples:
                    t_low, t_high = GAZE_SETTINGS["tilt_center_limits"]
                    self.tilt_level = min(t_high, max(t_low, median(self.tilt_samples)))
                else:
                    self.tilt_level = 0.0

    @property
    def calibrated(self):
        return self.center is not None
