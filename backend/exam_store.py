"""
Server-side storage for the exam catalogue and exam results.

The frontend pages keep working with their familiar browser-storage keys
("examinations", "examResults", ...), but data-sync.js now fills those keys
from this API for whoever is logged in. That makes the data per user:

- Examiners and admins see and edit every examination.
- A student only receives the examinations assigned to them, and only
  their own results.
"""
import json
import sqlite3

from fastapi import APIRouter, Body, Depends, HTTPException

from database import get_db_connection
from dependencies import require_role


router = APIRouter(prefix="/store", tags=["Exam Store"])

MAX_EXAMS = 500
MAX_PAYLOAD_CHARS = 5_000_000


def create_exam_store_tables():
    conn = get_db_connection()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS exam_catalog (
                id INTEGER PRIMARY KEY,
                position INTEGER NOT NULL,
                data TEXT NOT NULL,
                updated_by INTEGER,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS exam_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                exam_id INTEGER,
                session_id INTEGER,
                data TEXT NOT NULL,
                submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)
        conn.commit()
    finally:
        conn.close()


create_exam_store_tables()


def student_identifiers(user: dict) -> set[str]:
    """The values an examiner may have used to assign this student."""
    return {
        str(value).strip().lower()
        for value in (user.get("email"), user.get("username"))
        if value and str(value).strip()
    }


def is_assigned(exam: dict, user: dict) -> bool:
    assigned = exam.get("assignedStudents") or []
    if not isinstance(assigned, list):
        return False
    wanted = student_identifiers(user)
    return any(str(item).strip().lower() in wanted for item in assigned)


def load_exams(conn) -> list[dict]:
    rows = conn.execute(
        "SELECT data FROM exam_catalog ORDER BY position, id"
    ).fetchall()
    return [json.loads(row["data"]) for row in rows]


@router.get("/exams")
def list_exams(
    current_user=Depends(require_role("student", "examiner", "admin"))
):
    conn = get_db_connection()
    try:
        exams = load_exams(conn)
    finally:
        conn.close()

    if current_user["role"] != "student":
        return exams

    visible = []
    for exam in exams:
        if is_assigned(exam, current_user):
            student_copy = dict(exam)
            # Other students' identities are not the student's business.
            student_copy.pop("assignedStudents", None)
            visible.append(student_copy)
    return visible


@router.put("/exams")
def replace_exams(
    exams: list[dict] = Body(...),
    current_user=Depends(require_role("examiner", "admin"))
):
    if len(exams) > MAX_EXAMS:
        raise HTTPException(status_code=413, detail="Too many examinations")

    rows = []
    seen_ids = set()
    for position, exam in enumerate(exams):
        exam_id = exam.get("id")
        if isinstance(exam_id, bool) or not isinstance(exam_id, (int, float)) or exam_id <= 0:
            raise HTTPException(
                status_code=422,
                detail=f"Examination at position {position} has no valid numeric id"
            )
        exam_id = int(exam_id)
        if exam_id in seen_ids:
            raise HTTPException(
                status_code=422, detail=f"Duplicate examination id {exam_id}"
            )
        seen_ids.add(exam_id)
        rows.append((exam_id, position, json.dumps(exam), current_user["id"]))

    if sum(len(row[2]) for row in rows) > MAX_PAYLOAD_CHARS:
        raise HTTPException(status_code=413, detail="Examination data is too large")

    conn = get_db_connection()
    try:
        conn.execute("DELETE FROM exam_catalog")
        conn.executemany(
            "INSERT INTO exam_catalog (id, position, data, updated_by) VALUES (?, ?, ?, ?)",
            rows
        )
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise HTTPException(status_code=500, detail="Could not save examinations")
    finally:
        conn.close()

    return {"message": "Examinations saved", "count": len(rows)}


@router.get("/students")
def list_students(
    current_user=Depends(require_role("examiner", "admin"))
):
    """Registered student accounts, in the shape the assignment page uses."""
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT username, full_name, email
            FROM users
            WHERE role = 'student'
            ORDER BY COALESCE(full_name, username, email)
            """
        ).fetchall()
    finally:
        conn.close()

    students = []
    for row in rows:
        identifier = row["email"] or row["username"]
        if not identifier:
            continue
        students.append({
            "name": row["full_name"] or row["username"] or identifier,
            "email": identifier,
            "registered": True
        })
    return students


@router.post("/results")
def save_result(
    result: dict = Body(...),
    current_user=Depends(require_role("student"))
):
    data = dict(result)
    # The server, not the browser, decides who the result belongs to.
    data["student"] = (
        current_user.get("full_name")
        or current_user.get("username")
        or current_user.get("email")
    )
    data["studentEmail"] = current_user.get("email")

    encoded = json.dumps(data)
    if len(encoded) > MAX_PAYLOAD_CHARS:
        raise HTTPException(status_code=413, detail="Result is too large")

    def as_int(value):
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    conn = get_db_connection()
    try:
        cursor = conn.execute(
            """
            INSERT INTO exam_results (student_id, exam_id, session_id, data)
            VALUES (?, ?, ?, ?)
            """,
            (
                current_user["id"],
                as_int(data.get("examId")),
                as_int(data.get("sessionId")),
                encoded
            )
        )
        conn.commit()
    finally:
        conn.close()

    return {"message": "Result saved", "result_id": cursor.lastrowid}


@router.get("/results")
def list_results(
    current_user=Depends(require_role("student", "examiner", "admin"))
):
    conn = get_db_connection()
    try:
        if current_user["role"] == "student":
            rows = conn.execute(
                "SELECT data FROM exam_results WHERE student_id = ? ORDER BY id",
                (current_user["id"],)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT data FROM exam_results ORDER BY id"
            ).fetchall()
    finally:
        conn.close()

    return [json.loads(row["data"]) for row in rows]
