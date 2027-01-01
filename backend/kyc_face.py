"""
Face engine for KYC (identity verification) and liveness.

* Face detection: OpenCV YuNet          (models/face_detection_yunet_2023mar.onnx)
* Face matching:  OpenCV SFace          (models/face_recognition_sface_2021dec.onnx)
  Two faces are the same person when the cosine similarity of their
  SFace features is at least MATCH_THRESHOLD (OpenCV's published value).
* Liveness: the student records a short burst of webcam frames and blinks.
  MediaPipe Face Landmarker measures how open the eyes are in every frame.
  A printed photo or a still picture on a phone cannot blink, so a burst
  with no blink fails. Every frame must also show the same, single person.

All OpenCV and MediaPipe objects are shared, so every call holds _lock.
"""
import atexit
import math
import threading
from pathlib import Path

import cv2
import numpy as np

BACKEND_DIR = Path(__file__).resolve().parent
MODEL_DIR = BACKEND_DIR / "models"
YUNET_MODEL = MODEL_DIR / "face_detection_yunet_2023mar.onnx"
SFACE_MODEL = MODEL_DIR / "face_recognition_sface_2021dec.onnx"
LANDMARK_MODEL = MODEL_DIR / "face_landmarker.task"

# Cosine similarity at or above this means "same person" (OpenCV SFace).
MATCH_THRESHOLD = 0.363

# Liveness: eye openness = lid gap / eye width (about 0.25-0.35 when open).
MIN_OPEN_EYES = 0.18        # the most-open frame must reach this
BLINK_DROP = 0.65           # a blink frame is at most 65% of the most-open one
MIN_FACE_FRAMES = 0.7       # share of frames that must show exactly one face
MIN_FRAMES = 5

# MediaPipe face mesh indices: (upper lid, lower lid), (corner, corner)
_EYES = (((159, 145), (33, 133)), ((386, 374), (362, 263)))

_lock = threading.Lock()
_engine = None


class FaceEngineUnavailable(RuntimeError):
    """A model file is missing or could not be loaded."""


class _Engine:
    def __init__(self):
        for path in (YUNET_MODEL, SFACE_MODEL, LANDMARK_MODEL):
            if not path.is_file():
                raise FaceEngineUnavailable(f"Model file missing: {path.name}")
        self.detector = cv2.FaceDetectorYN.create(
            str(YUNET_MODEL), "", (320, 320), 0.8, 0.3, 5000)
        self.recognizer = cv2.FaceRecognizerSF.create(str(SFACE_MODEL), "")

        import mediapipe as mp
        from mediapipe.tasks import python as mp_tasks
        from mediapipe.tasks.python import vision

        self.mp = mp
        self.landmarker = vision.FaceLandmarker.create_from_options(
            vision.FaceLandmarkerOptions(
                base_options=mp_tasks.BaseOptions(
                    model_asset_path=str(LANDMARK_MODEL)),
                running_mode=vision.RunningMode.IMAGE,
                num_faces=1,
                min_face_detection_confidence=0.5,
                min_face_presence_confidence=0.5,
            )
        )


def _close_engine():
    """Close MediaPipe before the interpreter shuts down (avoids noisy errors)."""
    global _engine
    if _engine is not None:
        try:
            _engine.landmarker.close()
        except Exception:
            pass
        _engine = None


atexit.register(_close_engine)


def _get_engine():
    global _engine
    if _engine is None:
        try:
            _engine = _Engine()
        except FaceEngineUnavailable:
            raise
        except Exception as error:
            raise FaceEngineUnavailable(f"{type(error).__name__}: {error}")
    return _engine


def decode_image(data: bytes):
    """Bytes of a JPG/PNG/WEBP image -> BGR array, or None if unreadable."""
    array = np.frombuffer(data, dtype=np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None or image.size == 0:
        return None
    return image


def encode_jpeg(image) -> bytes:
    """Re-encode as JPEG. This also drops any metadata (EXIF, GPS) the file had."""
    ok, buffer = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        raise ValueError("Could not encode image")
    return buffer.tobytes()


def _fit(image, longest=1280, shortest_face_side=640):
    """Scale big images down for speed; scale small ones (ID photos) up."""
    h, w = image.shape[:2]
    scale = 1.0
    if max(h, w) > longest:
        scale = longest / max(h, w)
    elif max(h, w) < shortest_face_side:
        scale = shortest_face_side / max(h, w)
    if scale != 1.0:
        image = cv2.resize(image, (round(w * scale), round(h * scale)))
    return image


def _detect(engine, image):
    h, w = image.shape[:2]
    engine.detector.setInputSize((w, h))
    _, faces = engine.detector.detect(image)
    return [] if faces is None else list(faces)


def _largest(faces):
    return max(faces, key=lambda f: f[2] * f[3])


def _feature(engine, image, face):
    return engine.recognizer.feature(engine.recognizer.alignCrop(image, face))


def similarity(feature_a, feature_b) -> float:
    with _lock:
        engine = _get_engine()
        return float(engine.recognizer.match(
            np.asarray(feature_a, dtype=np.float32).reshape(1, -1),
            np.asarray(feature_b, dtype=np.float32).reshape(1, -1),
            cv2.FaceRecognizerSF_FR_COSINE))


def face_feature(image, require_single=True):
    """
    SFace feature (list of floats) for the face in the image.
    Returns (feature, face_count). feature is None when no usable face
    is found, or when require_single and there is more than one face.
    """
    with _lock:
        engine = _get_engine()
        image = _fit(image)
        faces = _detect(engine, image)
        if not faces or (require_single and len(faces) > 1):
            return None, len(faces)
        feature = _feature(engine, image, _largest(faces))
        return feature.flatten().tolist(), len(faces)


def _eye_openness(engine, image):
    rgb = np.ascontiguousarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    result = engine.landmarker.detect(
        engine.mp.Image(image_format=engine.mp.ImageFormat.SRGB, data=rgb))
    if not result.face_landmarks:
        return None
    points = result.face_landmarks[0]
    h, w = image.shape[:2]

    def dist(a, b):
        return math.hypot((points[a].x - points[b].x) * w,
                          (points[a].y - points[b].y) * h)

    values = []
    for (upper, lower), (corner_a, corner_b) in _EYES:
        width = dist(corner_a, corner_b)
        if width > 0:
            values.append(dist(upper, lower) / width)
    return sum(values) / len(values) if values else None


def check_liveness(frames):
    """
    frames: list of decoded BGR images from one short webcam burst.

    Returns a dict:
      live        - True when a blink was seen and one same person was
                    visible throughout
      reason      - why it failed (None when live)
      best_index  - index of the frame with the most open eyes (the selfie)
      feature     - SFace feature of that frame (list), or None
      openness    - per-frame eye openness (None where no face was found)
    """
    if len(frames) < MIN_FRAMES:
        return _fail(f"At least {MIN_FRAMES} frames are needed")

    with _lock:
        engine = _get_engine()
        openness, singles, multiple = [], [], False
        for frame in frames:
            frame = _fit(frame, longest=960)
            faces = _detect(engine, frame)
            multiple = multiple or len(faces) > 1
            single = faces[0] if len(faces) == 1 else None
            singles.append((frame, single))
            openness.append(_eye_openness(engine, frame) if single is not None else None)

        if multiple:
            return _fail("More than one face was visible", openness)

        face_frames = [i for i, (_, single) in enumerate(singles) if single is not None]
        if len(face_frames) < MIN_FACE_FRAMES * len(frames):
            return _fail("Keep your face in view of the camera", openness)

        measured = [i for i in face_frames if openness[i] is not None]
        if not measured:
            return _fail("Could not see your eyes clearly", openness)

        best = max(measured, key=lambda i: openness[i])
        top = openness[best]
        if top < MIN_OPEN_EYES:
            return _fail("Could not see your eyes clearly; look straight at the camera", openness)

        blinked = any(openness[i] <= BLINK_DROP * top for i in measured)
        if not blinked:
            return _fail("No blink detected. Please blink while recording", openness)

        # The same person must be in every frame (no swapping a photo in).
        best_frame, best_face = singles[best]
        reference = _feature(engine, best_frame, best_face)
        for i in face_frames:
            frame, face = singles[i]
            score = engine.recognizer.match(
                reference, _feature(engine, frame, face),
                cv2.FaceRecognizerSF_FR_COSINE)
            if score < MATCH_THRESHOLD:
                return _fail("A different face appeared during recording", openness)

        return {
            "live": True,
            "reason": None,
            "best_index": best,
            "feature": reference.flatten().tolist(),
            "openness": openness,
        }


def _fail(reason, openness=None):
    return {"live": False, "reason": reason, "best_index": None,
            "feature": None, "openness": openness}
