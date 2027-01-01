"""
Rule-based monitoring: API, rule engine, warning limit and live face stream.
"""
import json
import time

import cv2
import numpy as np
import pytest

import face_monitor
from conftest import auth
from database import get_db_connection
from face_detection import detect_faces
from face_tracking import FaceAbsenceTracker
from monitoring_config import WARNING_RULES


def alerts_for(client, tokens, session_id):
    r = client.get(f"/monitoring/sessions/{session_id}/events", headers=auth(tokens["examiner"]))
    assert r.status_code == 200
    return r.json()["alerts"]


def session_row(session_id):
    conn = get_db_connection()
    try:
        return dict(conn.execute("SELECT * FROM exam_sessions WHERE id = ?", (session_id,)).fetchone())
    finally:
        conn.close()


# ---------------------------------------------------------------- sessions

def test_health(client):
    assert client.get("/monitoring/health").status_code == 200


def test_session_needs_consent(client, tokens):
    r = client.post("/monitoring/sessions/start?exam_id=999999", headers=auth(tokens["student"]))
    assert r.status_code == 403


def test_restart_resumes_same_session_with_its_warnings(client, tokens, new_session, post_event, no_merge):
    sid = new_session(max_warnings=5)
    post_event(sid, "copy")
    exam_id = session_row(sid)["exam_id"]

    r = client.post(f"/monitoring/sessions/start?exam_id={exam_id}", headers=auth(tokens["student"]))
    body = r.json()
    assert body["session_id"] == sid
    assert body["resumed"] is True
    assert body["warning_count"] == 1 and body["max_warnings"] == 5


def test_students_cannot_use_examiner_views(client, tokens):
    for path in ["/monitoring/sessions", "/monitoring/alerts", "/monitoring/dashboard/summary"]:
        assert client.get(path, headers=auth(tokens["student"])).status_code == 403


def test_student_cannot_post_to_another_students_session(new_session, post_event):
    sid = new_session(student="student")
    assert post_event(sid, "copy", student="student2").status_code == 404


# ---------------------------------------------------------------- rules

def test_rule_face_absent_over_5s(client, tokens, new_session, post_event):
    sid = new_session()
    assert post_event(sid, "face_absent", 4.0).json()["alerts_generated"] == []
    alerts = post_event(sid, "face_absent", 6.0).json()["alerts_generated"]
    assert [(a["alert_type"], a["severity"]) for a in alerts] == [("face_absent", "high")]


def test_rule_multiple_faces_over_2s(new_session, post_event):
    sid = new_session()
    assert post_event(sid, "multiple_faces", 1.5).json()["alerts_generated"] == []
    alerts = post_event(sid, "multiple_faces", 3.0).json()["alerts_generated"]
    assert [(a["alert_type"], a["severity"]) for a in alerts] == [("multiple_faces", "high")]


def test_rule_looking_away_third_time(new_session, post_event):
    sid = new_session(max_warnings=0)
    post_event(sid, "looking_away", 1.0)  # too short to count
    results = [post_event(sid, "looking_away", 4.0).json()["alerts_generated"] for _ in range(3)]
    assert results[0] == [] and results[1] == []
    assert results[2][0]["alert_type"] == "looking_away"


@pytest.mark.parametrize("event_type, nth, alert_type, severity", [
    ("tab_switch", 3, "tab_switch", "high"),
    ("window_blur", 3, "window_blur", "medium"),
    ("fullscreen_exit", 3, "fullscreen_exit", "medium"),
    ("copy", 2, "clipboard", "medium"),
    ("camera_off", 1, "camera_off", "high"),
])
def test_count_rules(new_session, post_event, event_type, nth, alert_type, severity):
    sid = new_session(max_warnings=0)  # log only, so the session stays open
    for i in range(1, nth + 1):
        alerts = post_event(sid, event_type).json()["alerts_generated"]
        if i < nth:
            assert alerts == [], f"alert too early on #{i}"
    assert [(a["alert_type"], a["severity"]) for a in alerts] == [(alert_type, severity)]


def test_clipboard_rule_combines_copy_cut_paste(new_session, post_event):
    sid = new_session(max_warnings=0)
    assert post_event(sid, "copy").json()["alerts_generated"] == []
    assert post_event(sid, "paste").json()["alerts_generated"][0]["alert_type"] == "clipboard"


# ---------------------------------------------------------------- warning limit

def test_counted_and_uncounted_events(new_session, post_event, no_merge):
    sid = new_session(max_warnings=10)
    assert post_event(sid, "right_click").json()["warning_counted"] is False
    assert post_event(sid, "inactive", 130).json()["warning_counted"] is False
    assert post_event(sid, "looking_away", 2.0).json()["warning_counted"] is False   # under 4 s
    assert post_event(sid, "looking_away", 4.5).json()["warning_counted"] is True
    assert post_event(sid, "tab_switch").json()["warning_counted"] is True
    assert session_row(sid)["warning_count"] == 2


def test_events_close_together_count_once(new_session, post_event, monkeypatch):
    monkeypatch.setitem(WARNING_RULES, "merge_window_seconds", 2)
    sid = new_session(max_warnings=10)
    first = post_event(sid, "window_blur").json()
    second = post_event(sid, "fullscreen_exit").json()   # same Alt+Tab
    assert first["warning_counted"] is True
    assert second["warning_counted"] is False
    assert second["warning_count"] == 1


def test_limit_terminates_session(client, tokens, new_session, post_event, no_merge):
    sid = new_session(max_warnings=3)
    replies = [post_event(sid, "copy").json() for _ in range(3)]

    assert [r["warning_count"] for r in replies] == [1, 2, 3]
    assert [r["session_terminated"] for r in replies] == [False, False, True]

    row = session_row(sid)
    assert row["status"] == "terminated" and row["ended_at"]
    assert any(a["alert_type"] == "warning_limit" for a in replies[2]["alerts_generated"])

    # The session is closed: no more events, and the student's own "end" is refused.
    assert post_event(sid, "copy").status_code == 400
    assert client.post(f"/monitoring/sessions/{sid}/end", headers=auth(tokens["student"])).status_code == 400


def test_zero_limit_never_terminates(new_session, post_event, no_merge):
    sid = new_session(max_warnings=0)
    for _ in range(8):
        assert post_event(sid, "tab_switch").json()["session_terminated"] is False
    assert session_row(sid)["status"] == "active"


def test_default_limit_is_used_when_not_given(new_session):
    sid = new_session()
    assert session_row(sid)["max_warnings"] == WARNING_RULES["default_max_warnings"]


def test_student_can_end_as_terminated(client, tokens, new_session):
    sid = new_session()
    r = client.post(f"/monitoring/sessions/{sid}/end?terminated=true", headers=auth(tokens["student"]))
    assert r.json()["status"] == "terminated"


# ---------------------------------------------------------------- examiner views

def test_sessions_list_includes_warnings(client, tokens, new_session, post_event, no_merge):
    sid = new_session(max_warnings=4)
    post_event(sid, "paste")
    rows = client.get("/monitoring/sessions", headers=auth(tokens["admin"])).json()
    mine = next(r for r in rows if r["session_id"] == sid)
    assert mine["student"] == "test_student"
    assert mine["warning_count"] == 1 and mine["max_warnings"] == 4


def test_dashboard_summary_numbers_and_admin_access(client, tokens):
    for role in ["examiner", "admin"]:
        r = client.get("/monitoring/dashboard/summary", headers=auth(tokens[role]))
        assert r.status_code == 200
        body = r.json()
        assert all(isinstance(v, int) for v in body.values()), body   # never null
        assert "terminated_sessions" in body


def test_alert_review_cycle(client, tokens, new_session, post_event):
    sid = new_session(max_warnings=0)
    post_event(sid, "camera_off")
    alert_id = alerts_for(client, tokens, sid)[0]["id"]

    for role, status in [("examiner", "reviewed"), ("admin", "dismissed"), ("examiner", "new")]:
        r = client.patch(f"/monitoring/alerts/{alert_id}/status",
                         json={"status": status}, headers=auth(tokens[role]))
        assert r.status_code == 200
        assert alerts_for(client, tokens, sid)[0]["status"] == status

    bad = client.patch(f"/monitoring/alerts/{alert_id}/status",
                       json={"status": "deleted"}, headers=auth(tokens["examiner"]))
    assert bad.status_code == 422


# ---------------------------------------------------------------- face tracking

def test_tracker_logs_absent_and_multiple_faces():
    tracker = FaceAbsenceTracker(min_absence_seconds=0)
    assert tracker.update("NO_FACE") is None
    event = tracker.update("MULTIPLE_FACES")
    assert event["event"] == "face_absent" and event["start_time"] and event["end_time"]
    event = tracker.update("ONE_FACE")
    assert event["event"] == "multiple_faces"
    assert tracker.update("ONE_FACE") is None


def test_tracker_drops_single_frame_flicker():
    tracker = FaceAbsenceTracker()  # default: ignore intervals under 1 s
    tracker.update("NO_FACE")
    assert tracker.update("ONE_FACE") is None


def test_haar_cascade_on_blank_frame():
    assert detect_faces(np.zeros((240, 320, 3), np.uint8))["status"] == "NO_FACE"


# ---------------------------------------------------------------- live stream

def _blank_jpeg():
    return cv2.imencode(".jpg", np.full((240, 320, 3), 40, np.uint8))[1].tobytes()


def test_websocket_requires_student(client, tokens):
    with client.websocket_connect("/ws/face-monitor") as ws:
        ws.send_text(json.dumps({"token": tokens["examiner"]}))
        assert ws.receive_json()["authenticated"] is False


def test_websocket_ends_exam_at_warning_limit(client, tokens, new_session, monkeypatch, no_merge):
    """No face for over 1 s with a limit of 1: the server saves the interval,
    counts the warning, ends the session and tells the page to submit."""
    monkeypatch.setitem(WARNING_RULES, "face_warning_seconds", 1)

    statuses = iter(["NO_FACE", "NO_FACE", "ONE_FACE"])

    def scripted_detection(frame_bytes, iris=None):
        status = next(statuses)
        return {"face_count": 0 if status == "NO_FACE" else 1, "status": status, "faces": []}

    monkeypatch.setattr(face_monitor, "process_frame_bytes", scripted_detection)

    sid = new_session(max_warnings=1)

    with client.websocket_connect("/ws/face-monitor") as ws:
        ws.send_text(json.dumps({"token": tokens["student"]}))
        ws.send_text(json.dumps({"session_id": sid}))
        assert ws.receive_json()["authenticated"] is True

        ws.send_bytes(_blank_jpeg())
        assert ws.receive_json()["face_status"] == "NO_FACE"
        time.sleep(1.2)
        ws.send_bytes(_blank_jpeg())
        ws.receive_json()
        ws.send_bytes(_blank_jpeg())                 # face is back: interval closes
        reply = ws.receive_json()

        saved = reply["database_result"]
        assert reply["event"]["event"] == "face_absent"
        assert saved["warning_counted"] is True and saved["session_terminated"] is True

        assert ws.receive_json()["type"] == "terminate"

    assert session_row(sid)["status"] == "terminated"
