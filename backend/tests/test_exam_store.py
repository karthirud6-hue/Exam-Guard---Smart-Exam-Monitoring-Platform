"""Per-user exam catalogue and results (exam_store.py)."""
import pytest

from database import get_db_connection
from tests.conftest import auth


def exam(exam_id, assigned, questions=1):
    return {
        "id": exam_id,
        "examName": f"Exam {exam_id}",
        "subject": "Maths",
        "assignedStudents": assigned,
        "questions": [{"question": f"Q{i}"} for i in range(questions)],
    }


@pytest.fixture
def catalog(client, tokens):
    """Save a catalogue, and empty it again after the test."""
    def save(exams, role="examiner"):
        response = client.put("/store/exams", json=exams, headers=auth(tokens[role]))
        assert response.status_code == 200, response.text
        return response

    yield save
    client.put("/store/exams", json=[], headers=auth(tokens["examiner"]))


def student_exam_ids(client, token):
    response = client.get("/store/exams", headers=auth(token))
    assert response.status_code == 200
    return [item["id"] for item in response.json()]


def test_each_student_sees_only_their_assigned_exams(client, tokens, catalog):
    catalog([
        exam(101, ["test_student"]),
        exam(102, ["test_student2"]),
        exam(103, ["TEST_STUDENT", "test_student2"]),
        exam(104, []),
    ])

    assert student_exam_ids(client, tokens["student"]) == [101, 103]
    assert student_exam_ids(client, tokens["student2"]) == [102, 103]


def test_examiner_and_admin_see_every_exam_with_assignments(client, tokens, catalog):
    catalog([exam(201, ["test_student"]), exam(202, [])])

    for role in ("examiner", "admin"):
        response = client.get("/store/exams", headers=auth(tokens[role]))
        assert [item["id"] for item in response.json()] == [201, 202]
        assert response.json()[0]["assignedStudents"] == ["test_student"]


def test_students_do_not_see_who_else_is_assigned(client, tokens, catalog):
    catalog([exam(301, ["test_student", "test_student2"])])

    response = client.get("/store/exams", headers=auth(tokens["student"]))
    assert "assignedStudents" not in response.json()[0]


def test_assignment_matches_the_student_email(client, tokens, catalog):
    conn = get_db_connection()
    try:
        conn.execute(
            "UPDATE users SET email = 'Student.One@example.test' WHERE username = 'test_student'"
        )
        conn.commit()
        catalog([exam(401, ["student.one@example.test"])])
        assert student_exam_ids(client, tokens["student"]) == [401]
    finally:
        conn.execute("UPDATE users SET email = NULL WHERE username = 'test_student'")
        conn.commit()
        conn.close()


def test_students_cannot_change_the_catalogue(client, tokens):
    response = client.put("/store/exams", json=[exam(501, [])], headers=auth(tokens["student"]))
    assert response.status_code == 403


def test_catalogue_requires_login(client):
    assert client.get("/store/exams").status_code == 401


def test_catalogue_rejects_missing_or_duplicate_ids(client, tokens):
    headers = auth(tokens["examiner"])
    no_id = {"examName": "No id"}
    assert client.put("/store/exams", json=[no_id], headers=headers).status_code == 422
    duplicate = [exam(601, []), exam(601, [])]
    assert client.put("/store/exams", json=duplicate, headers=headers).status_code == 422


def test_catalogue_keeps_order_and_replaces_old_exams(client, tokens, catalog):
    catalog([exam(703, []), exam(701, []), exam(702, [])])
    catalog([exam(702, []), exam(701, [])])

    response = client.get("/store/exams", headers=auth(tokens["examiner"]))
    assert [item["id"] for item in response.json()] == [702, 701]


def test_results_are_saved_per_student(client, tokens):
    client.post(
        "/store/results",
        json={"examId": 901, "score": 4, "percentage": 80, "student": "someone else"},
        headers=auth(tokens["student"]),
    )
    client.post(
        "/store/results",
        json={"examId": 901, "score": 2, "percentage": 40},
        headers=auth(tokens["student2"]),
    )

    own = client.get("/store/results", headers=auth(tokens["student"])).json()
    other = client.get("/store/results", headers=auth(tokens["student2"])).json()
    everyone = client.get("/store/results", headers=auth(tokens["examiner"])).json()

    assert [r["percentage"] for r in own if r["examId"] == 901] == [80]
    assert [r["percentage"] for r in other if r["examId"] == 901] == [40]
    # The server names the student; the browser cannot claim to be someone else.
    assert all(r["student"] == "test_student" for r in own)
    assert len([r for r in everyone if r["examId"] == 901]) == 2


def test_only_students_submit_results(client, tokens):
    response = client.post("/store/results", json={"score": 1}, headers=auth(tokens["examiner"]))
    assert response.status_code == 403


def test_examiners_get_registered_students_for_assignment(client, tokens):
    response = client.get("/store/students", headers=auth(tokens["examiner"]))
    assert response.status_code == 200
    emails = {student["email"] for student in response.json()}
    assert {"test_student", "test_student2"} <= emails

    assert client.get("/store/students", headers=auth(tokens["student"])).status_code == 403
