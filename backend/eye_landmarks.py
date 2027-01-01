"""
Iris-based eye gaze with MediaPipe Face Landmarker (Milestone 2, B2).

B2's method (EyeGaze_monitoring.py) ported to the MediaPipe "tasks" API,
because the old mp.solutions.face_mesh API no longer exists in the MediaPipe
versions that install on current Python.

For the student's face (the Haar face box chosen by face_detection.py):
  * horizontal ratio: where each iris sits between the eye's two corners
    (0 = image-left corner, 1 = image-right corner), averaged over both eyes;
  * vertical ratio: where each iris sits between the upper and lower eyelid
    (0 = upper lid, 1 = lower lid);
  * tilt: angle of the line through the two outer eye corners.

The result has the same shape as gaze_detection.estimate_gaze(), plus
"v_ratio" and "source": "landmarks", so the rest of the pipeline
(calibration, classification, interval logging, rules) is unchanged.

If MediaPipe or the model file is missing, create_iris_gaze() returns None
and the OpenCV Haar estimator is used instead.
"""

import math
import os
from pathlib import Path

import cv2
import numpy as np

from monitoring_config import GAZE_SETTINGS

BACKEND_DIR = Path(__file__).resolve().parent

# MediaPipe face mesh landmark indices (B2's choice)
RIGHT_IRIS = (468, 469, 470, 471, 472)   # eye on the image's left
LEFT_IRIS = (473, 474, 475, 476, 477)    # eye on the image's right
RIGHT_EYE_CORNERS = (33, 133)            # image-left corner, image-right corner
LEFT_EYE_CORNERS = (362, 263)
RIGHT_EYE_LIDS = (159, 145)              # upper lid, lower lid
LEFT_EYE_LIDS = (386, 374)

_unavailable_reason = None


def landmarks_enabled():
    """Off when GAZE_SETTINGS says so or EXAMGUARD_GAZE_LANDMARKS=0."""
    env = os.getenv("EXAMGUARD_GAZE_LANDMARKS")
    if env is not None:
        return env.strip().lower() not in ("0", "false", "off", "no")
    return bool(GAZE_SETTINGS.get("use_landmarks", True))


def create_iris_gaze():
    """
    A new IrisGaze for one connection, or None when landmarks are switched
    off or MediaPipe / the model is not available (Haar is used then).
    """
    global _unavailable_reason

    if not landmarks_enabled():
        return None

    model = BACKEND_DIR / GAZE_SETTINGS["landmark_model"]
    if not model.is_file():
        _unavailable_reason = f"model file missing: {model}"
        return None

    try:
        return IrisGaze(model)
    except Exception as error:  # ImportError or MediaPipe start-up error
        _unavailable_reason = f"{type(error).__name__}: {error}"
        return None


def unavailable_reason():
    return _unavailable_reason


class IrisGaze:
    """One Face Landmarker. Not shared between threads: one per connection."""

    def __init__(self, model_path):
        import mediapipe as mp
        from mediapipe.tasks import python as mp_tasks
        from mediapipe.tasks.python import vision

        self._mp = mp
        options = vision.FaceLandmarkerOptions(
            base_options=mp_tasks.BaseOptions(model_asset_path=str(model_path)),
            running_mode=vision.RunningMode.IMAGE,
            num_faces=2,
            min_face_detection_confidence=0.5,
            min_face_presence_confidence=0.5,
        )
        self._landmarker = vision.FaceLandmarker.create_from_options(options)

    def close(self):
        if self._landmarker is not None:
            self._landmarker.close()
            self._landmarker = None

    def estimate(self, frame_bgr, face_box):
        """
        Gaze for the face inside face_box (x, y, w, h), or None when the
        landmarker finds no face there (the caller then falls back to Haar).
        """
        if self._landmarker is None:
            return None

        height, width = frame_bgr.shape[:2]
        rgb = np.ascontiguousarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB))
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
        result = self._landmarker.detect(image)

        # Use the landmark face whose centre lies inside the student's box
        # (B2: associate with B1's face, never just "the largest").
        x, y, w, h = face_box
        match = None
        for face in result.face_landmarks:
            xs = [p.x * width for p in face]
            ys = [p.y * height for p in face]
            cx = (min(xs) + max(xs)) / 2
            cy = (min(ys) + max(ys)) / 2
            if x <= cx <= x + w and y <= cy <= y + h:
                match = face
                break

        if match is None or len(match) < 478:
            return None

        def point(index):
            return np.array([match[index].x * width, match[index].y * height])

        def iris(indexes):
            return np.mean([point(i) for i in indexes], axis=0)

        def along(p, a, b):
            # Position of p projected on the segment a -> b (0 at a, 1 at b)
            d = b - a
            length2 = float(np.dot(d, d))
            if length2 < 1:
                return None
            return float(np.dot(p - a, d) / length2)

        right_iris, left_iris = iris(RIGHT_IRIS), iris(LEFT_IRIS)

        horizontal = [
            along(right_iris, point(RIGHT_EYE_CORNERS[0]), point(RIGHT_EYE_CORNERS[1])),
            along(left_iris, point(LEFT_EYE_CORNERS[0]), point(LEFT_EYE_CORNERS[1])),
        ]
        vertical = [
            along(right_iris, point(RIGHT_EYE_LIDS[0]), point(RIGHT_EYE_LIDS[1])),
            along(left_iris, point(LEFT_EYE_LIDS[0]), point(LEFT_EYE_LIDS[1])),
        ]
        horizontal = [v for v in horizontal if v is not None]
        vertical = [v for v in vertical if v is not None]

        if not horizontal:
            return None

        # Tilt: line through the two outer eye corners, left to right in the
        # image (same sign convention as the Haar pupil line).
        (x1, y1), (x2, y2) = sorted(
            [tuple(point(RIGHT_EYE_CORNERS[0])), tuple(point(LEFT_EYE_CORNERS[1]))]
        )
        tilt = round(math.degrees(math.atan2(y2 - y1, x2 - x1)), 1)

        return {
            "eyes": 2,
            "eye_boxes": [],
            "ratio": round(float(np.mean(horizontal)), 3),
            "v_ratio": round(float(np.mean(vertical)), 3) if vertical else None,
            "tilt": tilt,
            "source": "landmarks",
        }
