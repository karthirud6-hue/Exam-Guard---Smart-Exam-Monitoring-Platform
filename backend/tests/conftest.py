"""
Test setup: every test run uses a fresh temporary SQLite database,
never the real examguard.db.

Run from the backend folder:
    venv\\Scripts\\python -m pytest
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

# Must be set before database.py is imported (it creates tables on import).
_tmp_dir = tempfile.mkdtemp(prefix="examguard-tests-")
os.environ["EXAMGUARD_DB_PATH"] = str(Path(_tmp_dir) / "test.db")
os.environ.setdefault("SECRET_KEY", "test-only-secret-key")
# The general tests check the OpenCV Haar gaze path; test_iris_gaze.py
# switches B2's iris landmarks on explicitly.
os.environ["EXAMGUARD_GAZE_LANDMARKS"] = "0"
# The exam gate is tested in test_kyc.py; other tests start sessions freely.
os.environ["EXAMGUARD_KYC_REQUIRED"] = "0"
# KYC test images go to the temp folder, never the real uploads/kyc
os.environ["EXAMGUARD_KYC_DIR"] = str(Path(_tmp_dir) / "kyc")

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402  (creates the tables in the temp database)
from database import get_db_connection  # noqa: E402
from security import create_access_token  # noqa: E402
from monitoring_config import CONSENT_VERSION, WARNING_RULES  # noqa: E402


def _make_user(username, role):
    conn = get_db_connection()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO users (username, password, role, is_verified) "
            "VALUES (?, 'not-used-in-tests', ?, 1)",
            (username, role)
        )
        conn.commit()
        row = conn.execute(
            "SELECT id FROM users WHERE username = ?", (username,)
        ).fetchone()
        return row["id"]
    finally:
        conn.close()


def _token(username, role):
    user_id = _make_user(username, role)
    return create_access_token({"sub": str(user_id), "username": username, "role": role})


@pytest.fixture(scope="session")
def client():
    return TestClient(main.app)


@pytest.fixture(scope="session")
def tokens():
    return {
        "student": _token("test_student", "student"),
        "student2": _token("test_student2", "student"),
        "examiner": _token("test_examiner", "examiner"),
        "admin": _token("test_admin", "admin"),
    }


def auth(token):
    return {"Authorization": "Bearer " + token}


@pytest.fixture
def no_merge(monkeypatch):
    """Events in tests arrive milliseconds apart; don't merge them into one warning."""
    monkeypatch.setitem(WARNING_RULES, "merge_window_seconds", 0)


_exam_counter = [1000]


@pytest.fixture
def new_session(client, tokens):
    """Factory: consent + start a session on a fresh exam id. Returns the session id."""

    def start(max_warnings=None, student="student"):
        _exam_counter[0] += 1
        exam_id = _exam_counter[0]
        token = tokens[student]
        r = client.post("/monitoring/consent",
                        json={
                            "exam_id": exam_id,
                            "consent_given": True,
                            "consent_version": CONSENT_VERSION
                        },
                        headers=auth(token))
        assert r.status_code == 200, r.text
        url = f"/monitoring/sessions/start?exam_id={exam_id}"
        if max_warnings is not None:
            url += f"&max_warnings={max_warnings}"
        r = client.post(url, headers=auth(token))
        assert r.status_code == 200, r.text
        return r.json()["session_id"]

    return start


@pytest.fixture
def post_event(client, tokens):
    """Factory: POST /monitoring/events as the student; returns the response."""

    def send(session_id, event_type, duration=None, student="student"):
        return client.post(
            "/monitoring/events",
            json={"session_id": session_id, "event_type": event_type,
                  "duration_seconds": duration, "metadata": {}},
            headers=auth(tokens[student]),
        )

    return send
