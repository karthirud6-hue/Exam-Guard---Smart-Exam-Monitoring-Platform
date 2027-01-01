"""
B1: examinations stored in the database (POST /exams/).
"""
from conftest import auth
from database import get_db_connection

EXAM = {
    "exam_name": "Data Structures Mid-term",
    "subject": "Computer Science",
    "exam_date": "2026-12-05",
    "start_time": "10:00",
    "duration": 45,
    "total_marks": 50,
    "total_questions": 12,
}


def test_examiner_creates_exam(client, tokens):
    r = client.post("/exams/", json=EXAM, headers=auth(tokens["examiner"]))
    assert r.status_code == 200, r.text
    exam_id = r.json()["exam_id"]

    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT e.exam_name, e.duration, u.username AS creator "
            "FROM exams e JOIN users u ON u.id = e.created_by WHERE e.id = ?",
            (exam_id,)
        ).fetchone()
    finally:
        conn.close()

    assert row["exam_name"] == EXAM["exam_name"]
    assert row["duration"] == 45
    assert row["creator"] == "test_examiner"


def test_only_examiners_create_exams(client, tokens):
    for role in ["student", "admin"]:
        assert client.post("/exams/", json=EXAM, headers=auth(tokens[role])).status_code == 403
    assert client.post("/exams/", json=EXAM).status_code == 401


def test_exam_input_is_validated(client, tokens):
    for bad in [{"duration": 0}, {"total_marks": -5}, {"exam_name": ""}]:
        r = client.post("/exams/", json={**EXAM, **bad}, headers=auth(tokens["examiner"]))
        assert r.status_code == 422, bad
