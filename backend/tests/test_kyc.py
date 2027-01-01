"""
KYC: ID + live selfie submission, admin review, the pre-exam face check,
and the exam gate. Uses the real face models on the astronaut fixture;
a "blink" is made by painting closed eyelids over the eyes.
"""
from pathlib import Path

import cv2
import pytest

import kyc
import kyc_face
from conftest import auth
from monitoring_config import CONSENT_VERSION

FIXTURE = Path(__file__).parent / "fixtures" / "face_astronaut.jpg"


def _jpeg(image):
    ok, buf = cv2.imencode(".jpg", image)
    assert ok
    return buf.tobytes()


@pytest.fixture(scope="module")
def faces():
    image = cv2.imread(str(FIXTURE))
    assert image is not None
    image = kyc_face._fit(image, longest=960)
    engine = kyc_face._get_engine()
    face = kyc_face._largest(kyc_face._detect(engine, image))

    closed = image.copy()
    eye_w = int(face[2] * 0.13)
    for ex, ey in ((face[4], face[5]), (face[6], face[7])):
        cx, cy = int(ex), int(ey)
        skin = [int(v) for v in closed[cy + int(face[3] * 0.12), cx]]
        cv2.ellipse(closed, (cx, cy), (eye_w, int(eye_w * 0.6)), 0, 0, 360, skin, -1)
        cv2.line(closed, (cx - eye_w, cy), (cx + eye_w, cy), (40, 30, 30), 2)

    return {"open": _jpeg(image), "closed": _jpeg(closed), "id": _jpeg(image)}


def _blink_burst(faces):
    order = ["open"] * 3 + ["closed"] * 2 + ["open"] * 3
    return [("frames", (f"f{i}.jpg", faces[k], "image/jpeg")) for i, k in enumerate(order)]


def _still_burst(faces):
    return [("frames", (f"f{i}.jpg", faces["open"], "image/jpeg")) for i in range(8)]


def _submit(client, token, faces, frames=None):
    files = (frames or _blink_burst(faces)) + [
        ("id_document", ("id.jpg", faces["id"], "image/jpeg"))]
    return client.post("/kyc/submit", data={"full_name": "Test Astronaut", "id_number": "ID-42"},
                       files=files, headers=auth(token))


def _start_exam(client, token, exam_id):
    r = client.post("/monitoring/consent",
                    json={"exam_id": exam_id, "consent_given": True,
                          "consent_version": CONSENT_VERSION},
                    headers=auth(token))
    assert r.status_code == 200, r.text
    return client.post(f"/monitoring/sessions/start?exam_id={exam_id}", headers=auth(token))


@pytest.fixture
def kyc_student(client):
    from conftest import _token
    import uuid
    return _token("kyc_" + uuid.uuid4().hex[:8], "student")


@pytest.fixture
def gate_on(monkeypatch):
    monkeypatch.setenv("EXAMGUARD_KYC_REQUIRED", "1")


def _my_submission_id(client, token):
    return client.get("/kyc/status", headers=auth(token)).json()["submission"]["id"]


def _approve(client, tokens, kyc_student):
    sid = _my_submission_id(client, kyc_student)
    r = client.post(f"/kyc/submissions/{sid}/review", json={"decision": "approve"},
                    headers=auth(tokens["admin"]))
    assert r.status_code == 200, r.text
    return sid


def test_status_starts_not_submitted(client, kyc_student):
    r = client.get("/kyc/status", headers=auth(kyc_student))
    assert r.status_code == 200
    assert r.json()["status"] == "not_submitted"


def test_still_photo_fails_liveness(client, kyc_student, faces):
    r = _submit(client, kyc_student, faces, frames=_still_burst(faces))
    assert r.status_code == 422
    assert "blink" in r.json()["detail"].lower()


def test_submit_with_blink_is_pending_and_matches_id(client, kyc_student, faces):
    r = _submit(client, kyc_student, faces)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "pending"
    assert body["submission"]["id_photo_matches"] is True
    # A second submission while pending is refused
    assert _submit(client, kyc_student, faces).status_code == 409


def test_only_students_submit_and_only_admins_review(client, tokens, faces):
    assert _submit(client, tokens["examiner"], faces).status_code == 403
    assert client.get("/kyc/submissions", headers=auth(tokens["examiner"])).status_code == 403
    assert client.get("/kyc/submissions", headers=auth(tokens["student"])).status_code == 403


def test_admin_sees_images_and_rejection_needs_reason(client, tokens, kyc_student, faces):
    assert _submit(client, kyc_student, faces).status_code == 201
    sid = _my_submission_id(client, kyc_student)
    pending = client.get("/kyc/submissions", headers=auth(tokens["admin"])).json()["submissions"]
    assert sid in [s["id"] for s in pending]

    for kind in ("id", "selfie"):
        img = client.get(f"/kyc/submissions/{sid}/image/{kind}", headers=auth(tokens["admin"]))
        assert img.status_code == 200 and img.content.startswith(b"\xff\xd8")
    assert client.get(f"/kyc/submissions/{sid}/image/id",
                      headers=auth(kyc_student)).status_code == 403

    r = client.post(f"/kyc/submissions/{sid}/review", json={"decision": "reject"},
                    headers=auth(tokens["admin"]))
    assert r.status_code == 400
    r = client.post(f"/kyc/submissions/{sid}/review",
                    json={"decision": "reject", "note": "ID photo is blurry"},
                    headers=auth(tokens["admin"]))
    assert r.status_code == 200
    status = client.get("/kyc/status", headers=auth(kyc_student)).json()
    assert status["status"] == "rejected"
    assert status["submission"]["review_note"] == "ID photo is blurry"
    # After a rejection the student may submit again
    assert _submit(client, kyc_student, faces).status_code == 201


def test_exam_gate_needs_approval_then_face_check(client, tokens, kyc_student, faces, gate_on):
    exam_id = 880001
    r = _start_exam(client, kyc_student, exam_id)
    assert r.status_code == 403 and "KYC" in r.json()["detail"]

    # Face check is refused before approval
    assert client.post("/kyc/face-check", files=_blink_burst(faces),
                       headers=auth(kyc_student)).status_code == 403

    assert _submit(client, kyc_student, faces).status_code == 201
    _approve(client, tokens, kyc_student)

    r = _start_exam(client, kyc_student, exam_id)
    assert r.status_code == 403 and "face check" in r.json()["detail"]

    # A still photo held to the camera does not pass the face check
    r = client.post("/kyc/face-check", files=_still_burst(faces), headers=auth(kyc_student))
    assert r.status_code == 200 and r.json()["matched"] is False
    assert _start_exam(client, kyc_student, exam_id).status_code == 403

    r = client.post("/kyc/face-check", files=_blink_burst(faces),
                    data={"exam_id": str(exam_id)}, headers=auth(kyc_student))
    assert r.status_code == 200, r.text
    assert r.json()["matched"] is True

    r = _start_exam(client, kyc_student, exam_id)
    assert r.status_code == 200, r.text


def test_face_check_rejects_a_different_person(client, tokens, kyc_student, faces, monkeypatch):
    assert _submit(client, kyc_student, faces).status_code == 201
    _approve(client, tokens, kyc_student)
    # Simulate someone else at the camera: live, but a low similarity score
    monkeypatch.setattr(kyc_face, "similarity", lambda a, b: 0.05)
    r = client.post("/kyc/face-check", files=_blink_burst(faces), headers=auth(kyc_student))
    assert r.status_code == 200
    assert r.json()["matched"] is False
    assert "does not match" in r.json()["reason"]


def test_bad_uploads_are_rejected(client, kyc_student, faces):
    too_few = _blink_burst(faces)[:2]
    assert _submit(client, kyc_student, faces, frames=too_few).status_code == 400
    bad_type = [("frames", (f"f{i}.txt", b"hello", "text/plain")) for i in range(6)]
    assert _submit(client, kyc_student, faces, frames=bad_type).status_code == 400


def test_gate_off_when_disabled(client, kyc_student, monkeypatch):
    monkeypatch.setenv("EXAMGUARD_KYC_REQUIRED", "0")
    assert kyc.kyc_required() is False
    assert _start_exam(client, kyc_student, 880002).status_code == 200
