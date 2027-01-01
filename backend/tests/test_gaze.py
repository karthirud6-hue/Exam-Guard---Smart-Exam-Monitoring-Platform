"""
Eye / gaze estimation (B2): eye detection on a real face, pupil position,
classification, calibration, interval logging and the live stream.
"""
import json
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

import face_monitor
from conftest import auth
from database import get_db_connection
from face_detection import process_frame_bytes
from face_monitor import FaceMonitor
from face_tracking import GazeTracker
from gaze_detection import (
    EYES_NOT_VISIBLE, LOOKING_AT_SCREEN, LOOKING_AWAY, LEVEL, TILTED,
    GazeCalibration, classify_gaze, classify_tilt, find_eyes, pupil_ratio,
)
from monitoring_config import GAZE_SETTINGS

FIXTURE = Path(__file__).parent / "fixtures" / "face_astronaut.jpg"


@pytest.fixture(scope="module")
def face_jpeg():
    return FIXTURE.read_bytes()


def _gray(jpeg_bytes):
    image = cv2.imdecode(np.frombuffer(jpeg_bytes, np.uint8), cv2.IMREAD_COLOR)
    return image, cv2.equalizeHist(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))


# ---------------------------------------------------------------- real face

def test_real_face_eyes_and_gaze(face_jpeg):
    d = process_frame_bytes(face_jpeg)
    assert d["status"] == "ONE_FACE"
    assert d["gaze"]["eyes"] == 2
    assert classify_gaze(d["gaze"])[0] == LOOKING_AT_SCREEN


class _FakeCascade:
    """Haar face detector that also 'finds' a bigger background shape."""

    def __init__(self, real, extra):
        self.real, self.extra = real, extra

    def detectMultiScale(self, gray, **kwargs):
        boxes = list(self.real.detectMultiScale(gray, **kwargs))
        return np.array(boxes + [self.extra])


def test_background_false_face_is_filtered(face_jpeg, monkeypatch):
    import face_detection
    # A box over the space shuttle, bigger than the real face, with no eyes in it
    monkeypatch.setattr(face_detection, "face_cascade",
                        _FakeCascade(face_detection.face_cascade, (178, 78, 80, 80)))
    d = face_detection.process_frame_bytes(face_jpeg)
    assert d["raw_face_count"] == 2
    assert d["status"] == "ONE_FACE"
    assert d["faces"][0]["eyes"] == 2      # the real face was chosen, not the bigger box


def test_hidden_eyes_are_not_visible(face_jpeg):
    image, gray = _gray(face_jpeg)
    d0 = process_frame_bytes(face_jpeg)
    f = d0["faces"][0]
    # Paint closed eyelids (skin colour + lash line) over both eyes
    for ex, ey, ew, eh in find_eyes(gray, (f["x"], f["y"], f["width"], f["height"])):
        top, bottom = ey + eh // 4, ey + eh * 3 // 4
        skin = image[top - 2:top, ex:ex + ew].reshape(-1, 3).mean(axis=0)
        image[top:bottom, ex:ex + ew] = skin.astype(np.uint8)
        cv2.line(image, (ex + 2, ey + eh // 2), (ex + ew - 2, ey + eh // 2), (60, 50, 50), 1)
    d = process_frame_bytes(cv2.imencode(".jpg", image)[1].tobytes())
    assert d["status"] == "ONE_FACE"
    assert classify_gaze(d["gaze"])[0] == EYES_NOT_VISIBLE


@pytest.mark.parametrize("shift, expected", [
    (-0.2, (LOOKING_AWAY, "left")),
    (-0.1, (LOOKING_AT_SCREEN, None)),
    (0.0, (LOOKING_AT_SCREEN, None)),
    (0.1, (LOOKING_AT_SCREEN, None)),
    (0.2, (LOOKING_AWAY, "right")),
])
def test_pupil_position_classification(face_jpeg, shift, expected):
    """Moving the eye window sideways moves the pupil inside it, as when the
    eyes turn. The centre is this student's own straight-ahead position."""
    d = process_frame_bytes(face_jpeg)
    _, gray = _gray(face_jpeg)
    f = d["faces"][0]
    eyes = find_eyes(gray, (f["x"], f["y"], f["width"], f["height"]))
    ratios = []
    for ex, ey, ew, eh in eyes:
        dx = int(round(shift * ew))
        ratios.append(pupil_ratio(gray[ey:ey + eh, ex + dx:ex + dx + ew]))
    gaze = {"eyes": 2, "ratio": sum(ratios) / len(ratios)}
    assert classify_gaze(gaze, center=d["gaze"]["ratio"]) == expected


# ---------------------------------------------------------------- logic

def test_classify_rules():
    assert classify_gaze(None)[0] == EYES_NOT_VISIBLE
    assert classify_gaze({"eyes": 0, "ratio": None})[0] == EYES_NOT_VISIBLE
    assert classify_gaze({"eyes": 2, "ratio": None})[0] == LOOKING_AT_SCREEN   # detection gap
    assert classify_gaze({"eyes": 2, "ratio": 0.5}) == (LOOKING_AT_SCREEN, None)
    assert classify_gaze({"eyes": 1, "ratio": 0.9}) == (LOOKING_AWAY, "left")
    assert classify_gaze({"eyes": 2, "ratio": 0.1}) == (LOOKING_AWAY, "right")
    # Relative to a calibrated centre
    assert classify_gaze({"eyes": 2, "ratio": 0.62}, center=0.62)[0] == LOOKING_AT_SCREEN
    assert classify_gaze({"eyes": 2, "ratio": 0.62}, center=0.35)[0] == LOOKING_AWAY


def test_calibration_uses_median_and_limits():
    cal = GazeCalibration()
    cal.add({"eyes": 1, "ratio": 0.9})          # one eye: not used
    for r in [0.6] * (GAZE_SETTINGS["calibration_frames"] - 1) + [0.95]:
        cal.add({"eyes": 2, "ratio": r})
    assert cal.calibrated and cal.center == pytest.approx(0.6)

    extreme = GazeCalibration()
    for _ in range(GAZE_SETTINGS["calibration_frames"]):
        extreme.add({"eyes": 2, "ratio": 0.9})  # looked away the whole time
    assert extreme.center == GAZE_SETTINGS["center_limits"][1]


def test_gaze_tracker_interval_with_reason():
    tracker = GazeTracker(min_seconds=0)
    assert tracker.update("AWAY", "looked_left") is None
    event = tracker.update(None)
    assert event["event"] == "looking_away" and event["reason"] == "looked_left"


def test_synthetic_pupil_positions():
    """A drawn eye: white sclera with a dark pupil at known positions."""
    for x, expected in [(12, "low"), (30, "mid"), (48, "high")]:
        eye = np.full((40, 60), 120, np.uint8)
        cv2.ellipse(eye, (30, 22), (26, 10), 0, 0, 360, 235, -1)
        cv2.circle(eye, (x, 22), 6, 20, -1)
        r = pupil_ratio(eye)
        assert {"low": r < 0.35, "mid": 0.4 < r < 0.6, "high": r > 0.65}[expected], r


# ---------------------------------------------------------------- monitor + stream

def _scripted(monkeypatch, frames):
    """Replace the camera analysis with a fixed sequence of (status, gaze)."""
    seq = iter(frames)

    def fake(frame_bytes, iris=None):
        status, gaze = next(seq)
        return {"face_count": 1 if status == "ONE_FACE" else 0, "status": status,
                "faces": [], "gaze": gaze}

    monkeypatch.setattr(face_monitor, "process_frame_bytes", fake)


def test_monitor_logs_looking_away(monkeypatch):
    centred = {"eyes": 2, "ratio": 0.5}
    hidden = {"eyes": 0, "ratio": None}
    _scripted(monkeypatch, [("ONE_FACE", centred), ("ONE_FACE", hidden),
                            ("ONE_FACE", hidden), ("ONE_FACE", centred)])
    monitor = FaceMonitor()
    assert monitor.process_frame(b"x")["gaze_status"] == LOOKING_AT_SCREEN
    assert monitor.process_frame(b"x")["gaze_status"] == EYES_NOT_VISIBLE
    time.sleep(1.1)
    monitor.process_frame(b"x")
    result = monitor.process_frame(b"x")
    assert [e["event"] for e in result["events"]] == ["looking_away"]
    assert result["events"][0]["reason"] == "eyes_not_visible"
    assert result["events"][0]["duration_seconds"] >= 1.0


def test_no_gaze_event_when_face_missing(monkeypatch):
    _scripted(monkeypatch, [("NO_FACE", None), ("NO_FACE", None)])
    monitor = FaceMonitor()
    assert monitor.process_frame(b"x")["gaze_status"] is None
    assert monitor.finish() == []          # face interval under 1 s: dropped


def test_stream_saves_looking_away_with_reason(client, tokens, new_session, monkeypatch):
    turned = {"eyes": 2, "ratio": 0.95}
    centred = {"eyes": 2, "ratio": 0.5}
    _scripted(monkeypatch, [("ONE_FACE", turned), ("ONE_FACE", turned), ("ONE_FACE", centred)])
    sid = new_session(max_warnings=0)

    with client.websocket_connect("/ws/face-monitor") as ws:
        ws.send_text(json.dumps({"token": tokens["student"]}))
        ws.send_text(json.dumps({"session_id": sid}))
        assert ws.receive_json()["authenticated"] is True

        ws.send_bytes(b"frame")
        first = ws.receive_json()
        assert first["gaze_status"] == LOOKING_AWAY and first["gaze_direction"] == "left"
        time.sleep(1.1)
        ws.send_bytes(b"frame")
        ws.receive_json()
        ws.send_bytes(b"frame")
        reply = ws.receive_json()
        assert reply["gaze_status"] == LOOKING_AT_SCREEN
        assert reply["database_result"]["event_id"]

    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT event_type, duration_seconds, metadata FROM events "
            "WHERE session_id = ? AND event_type = 'looking_away'", (sid,)
        ).fetchone()
    finally:
        conn.close()
    assert row["duration_seconds"] >= 1.0
    assert json.loads(row["metadata"])["reason"] == "looked_left"


# ---------------------------------------------------------------- head tilt (eye-line angle)

def _rotated(face_jpeg, degrees):
    image, _ = _gray(face_jpeg)
    matrix = cv2.getRotationMatrix2D((140, 71), degrees, 1.0)   # around the face
    rotated = cv2.warpAffine(image, matrix, (image.shape[1], image.shape[0]),
                             borderMode=cv2.BORDER_REPLICATE)
    return cv2.imencode(".jpg", rotated)[1].tobytes()


@pytest.mark.parametrize("degrees, expected", [
    (0, (LEVEL, None)),
    (5, (LEVEL, None)),
    (-5, (LEVEL, None)),
    (15, (TILTED, "right")),
    (20, (TILTED, "right")),
])
def test_tilt_on_rotated_real_face(face_jpeg, degrees, expected):
    """Rotating the photo anticlockwise = the student leaning to their right."""
    level = process_frame_bytes(face_jpeg)["gaze"]["tilt"]     # this face's own level
    gaze = process_frame_bytes(_rotated(face_jpeg, degrees))["gaze"]
    state, direction, angle = classify_tilt(gaze, level)
    assert (state, direction) == expected, angle
    assert abs(abs(angle) - abs(degrees)) <= 3                  # measured within ~3 degrees


def test_classify_tilt_rules():
    assert classify_tilt(None) == (None, None, None)
    assert classify_tilt({"eyes": 2, "tilt": None}) == (None, None, None)   # one pupil missed
    assert classify_tilt({"tilt": 4.0}) == (LEVEL, None, 4.0)
    assert classify_tilt({"tilt": 12.5}) == (TILTED, "left", 12.5)
    assert classify_tilt({"tilt": -12.5}) == (TILTED, "right", -12.5)
    # Relative to the student's own level
    assert classify_tilt({"tilt": 12.5}, level=6.0)[0] == LEVEL
    assert classify_tilt({"tilt": -6.0}, level=6.0) == (TILTED, "right", -12.0)


def test_calibration_learns_tilt_level():
    cal = GazeCalibration()
    for t in [3.0] * (GAZE_SETTINGS["calibration_frames"] - 1) + [25.0]:
        cal.add({"eyes": 2, "ratio": 0.5, "tilt": t})
    assert cal.tilt_level == pytest.approx(3.0)

    leaning = GazeCalibration()
    for _ in range(GAZE_SETTINGS["calibration_frames"]):
        leaning.add({"eyes": 2, "ratio": 0.5, "tilt": 30.0})   # tilted the whole time
    assert leaning.tilt_level == GAZE_SETTINGS["tilt_center_limits"][1]


def test_monitor_logs_head_tilt_with_peak(monkeypatch):
    def frame(tilt):
        return ("ONE_FACE", {"eyes": 2, "ratio": 0.5, "tilt": tilt})

    # Tilted, one frame where a pupil is missed (kept open), more tilted, then level
    _scripted(monkeypatch, [frame(15.0), frame(None), frame(18.5), frame(1.0)])
    monitor = FaceMonitor()
    first = monitor.process_frame(b"x")
    assert (first["tilt_status"], first["tilt_direction"]) == (TILTED, "left")
    assert monitor.process_frame(b"x")["events"] == []
    time.sleep(1.1)
    monitor.process_frame(b"x")
    result = monitor.process_frame(b"x")

    assert result["tilt_status"] == LEVEL
    (event,) = result["events"]
    assert event["event"] == "head_tilt" and event["reason"] == "tilted_left"
    assert event["peak_value"] == 18.5 and event["duration_seconds"] >= 1.0


def test_tilt_interval_closes_when_face_disappears(monkeypatch):
    _scripted(monkeypatch, [("ONE_FACE", {"eyes": 2, "ratio": 0.5, "tilt": 15.0}),
                            ("NO_FACE", None)])
    monitor = FaceMonitor()
    monitor.process_frame(b"x")
    time.sleep(1.05)
    events = monitor.process_frame(b"x")["events"]
    assert [e["event"] for e in events] == ["head_tilt"]


def test_head_tilt_rule_and_warning(new_session, post_event, no_merge):
    sid = new_session(max_warnings=10)
    short = post_event(sid, "head_tilt", 2.0).json()
    assert short["alerts_generated"] == [] and short["warning_counted"] is False

    long = post_event(sid, "head_tilt", 4.5).json()
    assert [(a["alert_type"], a["severity"]) for a in long["alerts_generated"]] == [("head_tilt", "medium")]
    assert long["warning_counted"] is True


def test_tilt_reported_alone_not_also_as_looking_away(monkeypatch):
    """A tilted head shifts the pupils inside the eye boxes; that must not
    also be flagged as looking away."""
    _scripted(monkeypatch, [("ONE_FACE", {"eyes": 2, "ratio": 0.95, "tilt": 18.0})])
    result = FaceMonitor().process_frame(b"x")
    assert result["tilt_status"] == TILTED
    assert result["gaze_status"] is None
