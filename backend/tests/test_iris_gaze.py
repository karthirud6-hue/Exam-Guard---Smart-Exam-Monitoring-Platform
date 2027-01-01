"""
B2's iris-landmark gaze (eye_landmarks.py, MediaPipe Face Landmarker):
real face, head tilt, up/down classification, calibration, the Haar
fallback, and the live stream using it.
"""
import json
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

import eye_landmarks
import face_monitor
from conftest import auth  # noqa: F401  (fixtures come from conftest)
from face_detection import process_frame_bytes
from face_monitor import FaceMonitor
from gaze_detection import (
    LOOKING_AT_SCREEN, LOOKING_AWAY, TILTED, GazeCalibration,
    classify_gaze, classify_tilt,
)
from monitoring_config import GAZE_SETTINGS

FIXTURE = Path(__file__).parent / "fixtures" / "face_astronaut.jpg"


@pytest.fixture(scope="module")
def face_jpeg():
    return FIXTURE.read_bytes()


@pytest.fixture
def iris(monkeypatch):
    monkeypatch.setenv("EXAMGUARD_GAZE_LANDMARKS", "1")
    tracker = eye_landmarks.create_iris_gaze()
    if tracker is None:
        pytest.fail("Iris landmarks unavailable: " + str(eye_landmarks.unavailable_reason()))
    yield tracker
    tracker.close()


def _rotated(face_jpeg, degrees):
    image = cv2.imdecode(np.frombuffer(face_jpeg, np.uint8), cv2.IMREAD_COLOR)
    matrix = cv2.getRotationMatrix2D((140, 71), degrees, 1.0)   # around the face
    rotated = cv2.warpAffine(image, matrix, (image.shape[1], image.shape[0]),
                             borderMode=cv2.BORDER_REPLICATE)
    return cv2.imencode(".jpg", rotated)[1].tobytes()


# ---------------------------------------------------------------- real face

def test_real_face_iris_gaze_is_centred(face_jpeg, iris):
    d = process_frame_bytes(face_jpeg, iris)
    gaze = d["gaze"]
    assert d["status"] == "ONE_FACE"
    assert gaze["source"] == "landmarks" and gaze["eyes"] == 2
    assert 0.4 < gaze["ratio"] < 0.6, gaze          # looking at the camera
    assert 0.3 < gaze["v_ratio"] < 0.7, gaze
    assert classify_gaze(gaze) == (LOOKING_AT_SCREEN, None)


@pytest.mark.parametrize("degrees, expected", [
    (5, None),
    (-5, None),
    (15, "right"),
    (-15, "left"),     # Haar loses the pupils here; the landmarks don't
])
def test_iris_tilt_on_rotated_real_face(face_jpeg, iris, degrees, expected):
    level = process_frame_bytes(face_jpeg, iris)["gaze"]["tilt"]
    gaze = process_frame_bytes(_rotated(face_jpeg, degrees), iris)["gaze"]
    assert gaze["source"] == "landmarks"
    state, direction, angle = classify_tilt(gaze, level)
    assert direction == expected, angle
    assert (state == TILTED) == (expected is not None)
    assert abs(abs(angle) - abs(degrees)) <= 2      # within ~2 degrees


def test_iris_frame_takes_milliseconds(face_jpeg, iris):
    process_frame_bytes(face_jpeg, iris)            # warm-up
    started = time.perf_counter()
    for _ in range(5):
        process_frame_bytes(face_jpeg, iris)
    per_frame = (time.perf_counter() - started) / 5
    assert per_frame < 0.25, per_frame              # 2 frames/s needs < 0.5 s


# ---------------------------------------------------------------- classification

def test_classify_up_down_and_thresholds():
    lm = {"eyes": 2, "source": "landmarks"}
    assert classify_gaze({**lm, "ratio": 0.5, "v_ratio": 0.5}) == (LOOKING_AT_SCREEN, None)
    assert classify_gaze({**lm, "ratio": 0.5, "v_ratio": 0.8}) == (LOOKING_AWAY, "down")
    assert classify_gaze({**lm, "ratio": 0.5, "v_ratio": 0.2}) == (LOOKING_AWAY, "up")
    # Iris landmarks use B2's tighter 0.15 limit; Haar keeps 0.2
    assert classify_gaze({**lm, "ratio": 0.68, "v_ratio": 0.5}) == (LOOKING_AWAY, "left")
    assert classify_gaze({"eyes": 2, "ratio": 0.68, "source": "haar"})[0] == LOOKING_AT_SCREEN
    # Haar has no vertical reading, so a v_ratio there is ignored
    assert classify_gaze({"eyes": 2, "ratio": 0.5, "v_ratio": 0.9})[0] == LOOKING_AT_SCREEN
    # Relative to the student's calibrated vertical centre
    assert classify_gaze({**lm, "ratio": 0.5, "v_ratio": 0.66}, v_center=0.6)[0] == LOOKING_AT_SCREEN


def test_calibration_learns_vertical_centre():
    cal = GazeCalibration()
    for v in [0.58] * (GAZE_SETTINGS["calibration_frames"] - 1) + [0.95]:
        cal.add({"eyes": 2, "ratio": 0.5, "v_ratio": v, "tilt": 0.0})
    assert cal.v_center == pytest.approx(0.58)

    low = GazeCalibration()
    for _ in range(GAZE_SETTINGS["calibration_frames"]):
        low.add({"eyes": 2, "ratio": 0.5, "v_ratio": 0.05})
    assert low.v_center == GAZE_SETTINGS["vertical_center_limits"][0]


# ---------------------------------------------------------------- fallback

def test_missing_model_falls_back_to_haar(monkeypatch, face_jpeg):
    monkeypatch.setenv("EXAMGUARD_GAZE_LANDMARKS", "1")
    monkeypatch.setitem(GAZE_SETTINGS, "landmark_model", "models/does-not-exist.task")
    monitor = FaceMonitor()
    assert monitor.iris is None and monitor.gaze_source == "haar"
    assert "missing" in eye_landmarks.unavailable_reason()
    assert monitor.process_frame(face_jpeg)["gaze_source"] == "haar"


def test_switch_off_with_env(monkeypatch):
    monkeypatch.setenv("EXAMGUARD_GAZE_LANDMARKS", "0")
    assert eye_landmarks.create_iris_gaze() is None


def test_frame_missed_by_landmarks_uses_haar(face_jpeg):
    class Misses:
        def estimate(self, frame, box):
            return None

    gaze = process_frame_bytes(face_jpeg, Misses())["gaze"]
    assert gaze["source"] == "haar" and gaze["eyes"] == 2


# ---------------------------------------------------------------- monitor + stream

def _scripted(monkeypatch, frames):
    seq = iter(frames)

    def fake(frame_bytes, iris=None):
        status, gaze = next(seq)
        return {"face_count": 1, "status": status, "faces": [], "gaze": gaze}

    monkeypatch.setattr(face_monitor, "process_frame_bytes", fake)


def test_monitor_logs_looked_down(monkeypatch):
    def frame(v):
        return ("ONE_FACE", {"eyes": 2, "ratio": 0.5, "v_ratio": v, "tilt": 0.0,
                             "source": "landmarks"})

    _scripted(monkeypatch, [frame(0.85), frame(0.85), frame(0.5)])
    monitor = FaceMonitor(use_landmarks=False)
    first = monitor.process_frame(b"x")
    assert (first["gaze_status"], first["gaze_direction"]) == (LOOKING_AWAY, "down")
    time.sleep(1.1)
    monitor.process_frame(b"x")
    (event,) = monitor.process_frame(b"x")["events"]
    assert event["event"] == "looking_away" and event["reason"] == "looked_down"


def test_each_source_calibrates_separately(monkeypatch):
    n = GAZE_SETTINGS["calibration_frames"]
    frames = [("ONE_FACE", {"eyes": 2, "ratio": 0.62, "source": "haar"})] * n
    frames.append(("ONE_FACE", {"eyes": 2, "ratio": 0.5, "v_ratio": 0.5, "source": "landmarks"}))
    _scripted(monkeypatch, frames)
    monitor = FaceMonitor(use_landmarks=False)
    for _ in range(n):
        monitor.process_frame(b"x")
    assert monitor.calibrations["haar"].center == pytest.approx(0.62)
    assert not monitor.calibrations["landmarks"].calibrated
    # The landmark frame is judged against its own default centre, not Haar's
    assert monitor.process_frame(b"x")["gaze_status"] == LOOKING_AT_SCREEN


def test_stream_uses_iris_landmarks(client, tokens, new_session, face_jpeg, monkeypatch):
    monkeypatch.setenv("EXAMGUARD_GAZE_LANDMARKS", "1")
    sid = new_session(max_warnings=0)

    with client.websocket_connect("/ws/face-monitor") as ws:
        ws.send_text(json.dumps({"token": tokens["student"]}))
        ws.send_text(json.dumps({"session_id": sid}))
        hello = ws.receive_json()
        assert hello["authenticated"] is True and hello["gaze_source"] == "landmarks"

        ws.send_bytes(face_jpeg)
        reply = ws.receive_json()

    assert reply["face_status"] == "ONE_FACE"
    assert reply["gaze_source"] == "landmarks"
    assert reply["gaze_status"] == LOOKING_AT_SCREEN
    assert reply["tilt_status"] == "LEVEL"
