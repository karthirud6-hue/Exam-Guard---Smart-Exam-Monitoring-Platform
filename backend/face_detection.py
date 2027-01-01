
import cv2
import numpy as np
from pathlib import Path

from gaze_detection import find_eyes, estimate_gaze
from monitoring_config import GAZE_SETTINGS


# Load OpenCV Haar Cascade face detection model
CASCADE_PATH = (
    Path(cv2.data.haarcascades)
    / "haarcascade_frontalface_default.xml"
)

face_cascade = cv2.CascadeClassifier(str(CASCADE_PATH))

if face_cascade.empty():
    raise RuntimeError("Could not load Haar Cascade model")


def detect_faces(frame, iris=None):
    """
    Detect faces in a single webcam frame.

    iris: an eye_landmarks.IrisGaze. When given, the student's gaze comes
    from iris landmarks (B2), with the Haar pupil estimate as fallback.

    Returns:
        face_count: Number of detected faces
        status: Face presence classification
        faces: Coordinates of detected faces
    """

    if frame is None or not isinstance(frame, np.ndarray):
        raise ValueError("Invalid image frame")

    if frame.size == 0:
        raise ValueError("Empty image frame")

    # Convert image to grayscale
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

    # Improve contrast
    gray = cv2.equalizeHist(gray)

    # Detect faces
    detected_faces = face_cascade.detectMultiScale(
        gray,
        scaleFactor=1.1,
        minNeighbors=5,
        minSize=(40, 40)
    )

    # Haar sometimes mistakes background shapes for faces, and they can be
    # bigger than the real face. The student is the largest face in which
    # eyes are found (or simply the largest when no face shows eyes). Any
    # other "face" only counts as another person when eyes are found in it
    # and it is not tiny compared with the student's.
    candidates = []
    for f in detected_faces:
        face = tuple(int(v) for v in f)
        candidates.append((face, find_eyes(gray, face)))

    candidates.sort(key=lambda c: (bool(c[1]), c[0][2] * c[0][3]), reverse=True)

    faces_kept = []
    for index, (face, eyes) in enumerate(candidates):
        if index > 0:
            main_width = candidates[0][0][2]
            too_small = face[2] < main_width * GAZE_SETTINGS["second_face_min_size"]
            if not eyes or too_small:
                continue
        faces_kept.append((face, eyes))

    face_count = len(faces_kept)

    # Classify face presence
    if face_count == 0:
        status = "NO_FACE"
    elif face_count == 1:
        status = "ONE_FACE"
    else:
        status = "MULTIPLE_FACES"

    # Eye / gaze estimate for the student's face
    gaze = None
    if face_count == 1:
        if iris is not None:
            try:
                gaze = iris.estimate(frame, faces_kept[0][0])
            except Exception as error:
                print("Iris landmarks failed, using Haar:", error)
                gaze = None
        if gaze is None:
            gaze = estimate_gaze(gray, faces_kept[0][0])
            gaze["source"] = "haar"

    # Convert coordinates into JSON-friendly format
    faces = [
        {
            "x": x,
            "y": y,
            "width": w,
            "height": h,
            "eyes": len(eyes)
        }
        for ((x, y, w, h), eyes) in faces_kept
    ]

    return {
        "face_count": face_count,
        "status": status,
        "faces": faces,
        "raw_face_count": len(candidates),
        "gaze": gaze
    }


def process_frame_bytes(frame_bytes, iris=None):
    """
    Decode webcam frame bytes and perform face detection.
    """

    image_array = np.frombuffer(
        frame_bytes,
        dtype=np.uint8
    )

    frame = cv2.imdecode(
        image_array,
        cv2.IMREAD_COLOR
    )

    if frame is None:
        raise ValueError("Unable to decode webcam frame")

    return detect_faces(frame, iris)
