from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

from PIL import Image

import reports.evidence as evidence
from conftest import auth
from database import get_db_connection
from face_ws import validate_active_session
from monitoring_config import CONSENT_VERSION


def png_image():
    output = BytesIO()
    Image.new("RGB", (4, 4), color="blue").save(output, format="PNG")
    return output.getvalue()


def jpeg_image():
    output = BytesIO()
    Image.new("RGB", (4, 4), color="blue").save(output, format="JPEG")
    return output.getvalue()


def test_examiner_can_upload_list_and_retrieve_session_evidence(
    client, tokens, new_session, monkeypatch, tmp_path
):
    session_id = new_session()
    monkeypatch.setattr(evidence, "EVIDENCE_DIR", tmp_path)

    uploaded = client.post(
        "/evidence/upload",
        headers=auth(tokens["examiner"]),
        data={"session_id": str(session_id)},
        files={"file": ("capture.png", png_image(), "image/png")}
    )
    assert uploaded.status_code == 200
    evidence_id = uploaded.json()["evidence_id"]

    listed = client.get(
        f"/evidence/{session_id}",
        headers=auth(tokens["examiner"])
    )
    assert listed.status_code == 200
    assert listed.json()["evidence"][0]["id"] == evidence_id
    assert listed.json()["evidence"][0]["original_filename"] == "capture.png"

    retrieved = client.get(
        f"/evidence/file/{evidence_id}",
        headers=auth(tokens["admin"])
    )
    assert retrieved.status_code == 200
    assert retrieved.content == png_image()


def test_evidence_routes_reject_student_access(client, tokens, new_session):
    session_id = new_session()
    response = client.get(
        f"/evidence/{session_id}",
        headers=auth(tokens["student"])
    )
    assert response.status_code == 403


def test_student_auto_capture_is_saved_for_own_active_consented_session(
    client, tokens, new_session, monkeypatch, tmp_path
):
    session_id = new_session()
    monkeypatch.setattr(evidence, "EVIDENCE_DIR", tmp_path)

    uploaded = client.post(
        "/evidence/auto-capture",
        headers=auth(tokens["student"]),
        data={"session_id": str(session_id), "event_type": "looking_away"},
        files={"file": ("looking-away.jpg", jpeg_image(), "image/jpeg")}
    )
    assert uploaded.status_code == 201
    result = uploaded.json()
    assert result["event_type"] == "looking_away"
    assert result["expires_at"]

    listed = client.get(
        f"/evidence/{session_id}",
        headers=auth(tokens["examiner"])
    )
    assert listed.status_code == 200
    item = listed.json()["evidence"][0]
    assert item["id"] == result["evidence_id"]
    assert item["event_type"] == "looking_away"
    assert item["original_filename"].startswith("looking_away-")
    expiry = datetime.fromisoformat(item["expires_at"])
    remaining = expiry - datetime.now(timezone.utc)
    assert timedelta(days=6, hours=23) < remaining <= timedelta(days=7)


def test_student_cannot_auto_capture_for_another_or_inactive_session(
    client, tokens, new_session
):
    session_id = new_session(student="student2")
    payload = {
        "data": {"session_id": str(session_id), "event_type": "face_absent"},
        "files": {"file": ("face-absent.jpg", jpeg_image(), "image/jpeg")}
    }

    other_student = client.post(
        "/evidence/auto-capture",
        headers=auth(tokens["student"]),
        **payload
    )
    assert other_student.status_code == 403

    ended = client.post(
        f"/monitoring/sessions/{session_id}/end",
        headers=auth(tokens["student2"])
    )
    assert ended.status_code == 200
    inactive_session = client.post(
        "/evidence/auto-capture",
        headers=auth(tokens["student2"]),
        **payload
    )
    assert inactive_session.status_code == 403


def test_student_auto_capture_requires_current_consent(
    client, tokens, new_session
):
    session_id = new_session()
    conn = get_db_connection()
    try:
        exam_id = conn.execute(
            "SELECT exam_id FROM exam_sessions WHERE id = ?", (session_id,)
        ).fetchone()["exam_id"]
        conn.execute(
            "UPDATE consent SET consent_given = 0 WHERE exam_id = ?",
            (exam_id,)
        )
        conn.commit()
    finally:
        conn.close()

    response = client.post(
        "/evidence/auto-capture",
        headers=auth(tokens["student"]),
        data={"session_id": str(session_id), "event_type": "face_absent"},
        files={"file": ("face-absent.jpg", jpeg_image(), "image/jpeg")}
    )
    assert response.status_code == 403


def test_legacy_consent_must_be_reaccepted_before_exam_or_capture(
    client, tokens, new_session
):
    session_id = new_session()
    conn = get_db_connection()
    try:
        exam_id = conn.execute(
            "SELECT exam_id FROM exam_sessions WHERE id = ?", (session_id,)
        ).fetchone()["exam_id"]
        conn.execute(
            "UPDATE consent SET consent_version = '2026-11-v1' "
            "WHERE exam_id = ?",
            (exam_id,)
        )
        conn.commit()
    finally:
        conn.close()

    start = client.post(
        f"/monitoring/sessions/start?exam_id={exam_id}",
        headers=auth(tokens["student"])
    )
    assert start.status_code == 403

    upload = client.post(
        "/evidence/auto-capture",
        headers=auth(tokens["student"]),
        data={"session_id": str(session_id), "event_type": "face_absent"},
        files={"file": ("face-absent.jpg", jpeg_image(), "image/jpeg")}
    )
    assert upload.status_code == 403

    reconsent = client.post(
        "/monitoring/consent",
        headers=auth(tokens["student"]),
        json={
            "exam_id": exam_id,
            "consent_given": True,
            "consent_version": CONSENT_VERSION
        }
    )
    assert reconsent.status_code == 200


def test_live_webcam_stream_rejects_legacy_consent(
    new_session
):
    session_id = new_session()
    conn = get_db_connection()
    try:
        student_id = conn.execute(
            "SELECT student_id FROM exam_sessions WHERE id = ?", (session_id,)
        ).fetchone()["student_id"]
        allowed, _ = validate_active_session(student_id, session_id)
        assert allowed

        conn.execute(
            "UPDATE consent SET consent_version = '2026-11-v1' "
            "WHERE student_id = ? AND exam_id = ("
            "SELECT exam_id FROM exam_sessions WHERE id = ?)",
            (student_id, session_id)
        )
        conn.commit()
        allowed, reason = validate_active_session(student_id, session_id)
        assert not allowed
        assert reason == "Updated monitoring consent is required"
    finally:
        conn.close()


def test_expired_evidence_is_removed_from_disk_and_listing(
    client, tokens, new_session, monkeypatch, tmp_path
):
    session_id = new_session()
    monkeypatch.setattr(evidence, "EVIDENCE_DIR", tmp_path)
    uploaded = client.post(
        "/evidence/upload",
        headers=auth(tokens["examiner"]),
        data={"session_id": str(session_id)},
        files={"file": ("expired.png", png_image(), "image/png")}
    )
    assert uploaded.status_code == 200
    evidence_id = uploaded.json()["evidence_id"]

    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT file_path FROM evidence WHERE id = ?", (evidence_id,)
        ).fetchone()
        stored_file = Path(row["file_path"])
        conn.execute(
            "UPDATE evidence SET expires_at = ? WHERE id = ?",
            ("2000-01-01T00:00:00+00:00", evidence_id)
        )
        conn.commit()
    finally:
        conn.close()

    listed = client.get(
        f"/evidence/{session_id}",
        headers=auth(tokens["examiner"])
    )
    assert listed.status_code == 200
    assert listed.json()["evidence"] == []
    assert not stored_file.exists()
