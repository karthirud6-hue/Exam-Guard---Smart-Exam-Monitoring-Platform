"""
Trained gaze classifier (Milestone 2, B2 + training).

Each frame from the iris tracker (eye_landmarks.py) gives "features":
  * iris position (h_ratio, v_ratio) and eye-line tilt,
  * head pose (yaw = turning, pitch = nodding, roll),
  * Google's trained eye-direction and blink scores (eyeLook*, eyeBlink*).

A student's own baseline (the median while they look at the exam during the
first ~5 s) is subtracted, so the model learns "how far from this student's
normal", not absolute values that differ between faces and cameras.

The model is trained on the team's recordings (collect_gaze_data.py,
train_gaze_model.py) and stored as plain numbers in models/gaze_model.json,
so the server needs only numpy to run it.

Labels: screen, left, right, up, down, closed  (directions from the student's view)
"""

import json
from pathlib import Path
from statistics import median

import numpy as np

from monitoring_config import GAZE_SETTINGS

BACKEND_DIR = Path(__file__).resolve().parent

GEOMETRY = ("h_ratio", "v_ratio", "tilt", "yaw", "pitch", "roll")
EYE_SCORES = (
    "eyeLookInLeft", "eyeLookInRight", "eyeLookOutLeft", "eyeLookOutRight",
    "eyeLookUpLeft", "eyeLookUpRight", "eyeLookDownLeft", "eyeLookDownRight",
    "eyeBlinkLeft", "eyeBlinkRight",
)
RAW_KEYS = GEOMETRY + EYE_SCORES

# Model input: change from the student's baseline for everything, plus the
# raw eye scores (a blink or a strong "look down" means something on its own).
FEATURE_NAMES = tuple("d_" + k for k in RAW_KEYS) + EYE_SCORES

LABELS = ("screen", "left", "right", "up", "down", "closed")


def baseline_of(samples):
    """Median of each feature over the calibration frames."""
    if not samples:
        return None
    return {k: float(median(s[k] for s in samples)) for k in RAW_KEYS}


def feature_vector(features, baseline):
    deltas = [float(features[k]) - float(baseline[k]) for k in RAW_KEYS]
    raw = [float(features[k]) for k in EYE_SCORES]
    return np.array(deltas + raw, dtype=np.float64)


def rules_label(features, baseline):
    """
    The hand-set threshold rules (gaze_detection.classify_gaze), expressed as
    a label, so training can report how much the trained model improves on them.
    """
    s = GAZE_SETTINGS
    h = features["h_ratio"] - baseline["h_ratio"]
    v = features["v_ratio"] - baseline["v_ratio"]
    if abs(h) > s["landmark_away_threshold"]:
        return "right" if h < 0 else "left"
    if abs(v) > s["landmark_vertical_threshold"]:
        return "down" if v > 0 else "up"
    return "screen"


class GazeModel:
    """A small neural network (or logistic regression) stored as numbers."""

    def __init__(self, data):
        self.data = data
        self.classes = list(data["classes"])
        self.features = list(data["features"])
        if tuple(self.features) != FEATURE_NAMES:
            raise ValueError("Model was trained on different features; retrain it")
        self.mean = np.array(data["mean"])
        self.scale = np.array(data["scale"])
        self.layers = [(np.array(l["W"]), np.array(l["b"])) for l in data["layers"]]
        self.min_confidence = float(data.get("min_confidence", 0.6))

    @classmethod
    def load(cls, path=None):
        path = Path(path) if path else BACKEND_DIR / GAZE_SETTINGS["gaze_model"]
        with open(path, encoding="utf-8") as f:
            return cls(json.load(f))

    def probabilities(self, vector):
        a = (np.asarray(vector, dtype=np.float64) - self.mean) / self.scale
        for i, (W, b) in enumerate(self.layers):
            a = a @ W + b
            if i < len(self.layers) - 1:
                a = np.maximum(a, 0.0)                    # ReLU
        if a.shape[-1] == 1:                              # two classes
            p = 1.0 / (1.0 + np.exp(-a[0]))
            return np.array([1.0 - p, p])
        e = np.exp(a - a.max())
        return e / e.sum()

    def predict(self, features, baseline):
        """(label, confidence). An "away" label below min_confidence counts as screen."""
        probs = self.probabilities(feature_vector(features, baseline))
        best = int(np.argmax(probs))
        label, confidence = self.classes[best], float(probs[best])
        if label != "screen" and confidence < self.min_confidence:
            return "screen", float(probs[self.classes.index("screen")]) if "screen" in self.classes else 0.0
        return label, confidence


_cached = {"path": None, "model": None, "error": None}


def load_default_model():
    """The trained model if models/gaze_model.json exists and is valid, else None."""
    if not GAZE_SETTINGS.get("use_trained_model", True):
        return None
    path = BACKEND_DIR / GAZE_SETTINGS["gaze_model"]
    if _cached["path"] == str(path):
        return _cached["model"]
    model, error = None, None
    if path.is_file():
        try:
            model = GazeModel.load(path)
        except Exception as e:  # a broken file must never stop monitoring
            error = f"{type(e).__name__}: {e}"
            print("Trained gaze model not used:", error)
    _cached.update(path=str(path), model=model, error=error)
    return model
