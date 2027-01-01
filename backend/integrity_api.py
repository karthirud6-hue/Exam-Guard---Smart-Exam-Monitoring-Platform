from fastapi import APIRouter, Depends, HTTPException

from database import get_db_connection
from dependencies import require_role
from integrity_scoring import calculate_session_integrity


router = APIRouter(
    prefix="/integrity",
    tags=["Integrity Scoring"]
)


# --------------------------------------------------
# 1. CALCULATE AND STORE SESSION INTEGRITY SCORE
# --------------------------------------------------

@router.post("/sessions/{session_id}/calculate")
def calculate_and_store_score(
    session_id: int,
    current_user=Depends(require_role("examiner", "admin"))
):

    conn = get_db_connection()

    try:
        session = conn.execute(
            """
            SELECT id, student_id, exam_id, status
            FROM exam_sessions
            WHERE id = ?
            """,
            (session_id,)
        ).fetchone()

        if session is None:
            raise HTTPException(
                status_code=404,
                detail="Examination session not found"
            )

        events = conn.execute(
            """
            SELECT event_type
            FROM events
            WHERE session_id = ?
            ORDER BY occurred_at, id
            """,
            (session_id,)
        ).fetchall()

        events = [dict(row) for row in events]

        observations = conn.execute(
            """
            SELECT face_count
            FROM face_observations
            WHERE session_id = ?
            """,
            (session_id,)
        ).fetchall()

        total_observations = len(observations)

        face_present = sum(
            1 for row in observations
            if row["face_count"] == 1
        )

        result = calculate_session_integrity(
            events,
            face_present,
            total_observations
        )

        conn.execute(
            """
            INSERT INTO integrity_scores (
                session_id,
                integrity_score,
                total_penalty,
                face_present,
                total_observations,
                face_presence_ratio,
                risk_level,
                calculated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)

            ON CONFLICT(session_id)
            DO UPDATE SET
                integrity_score = excluded.integrity_score,
                total_penalty = excluded.total_penalty,
                face_present = excluded.face_present,
                total_observations = excluded.total_observations,
                face_presence_ratio = excluded.face_presence_ratio,
                risk_level = excluded.risk_level,
                calculated_at = CURRENT_TIMESTAMP
            """,
            (
                session_id,
                result["integrity_score"],
                result["total_penalty"],
                result["face_present"],
                result["total_observations"],
                result["face_presence_ratio"],
                result["risk_level"]
            )
        )

        conn.commit()
        response_result = dict(result)
        if total_observations == 0:
            response_result["face_present"] = None
            response_result["face_presence_ratio"] = None

        return {
            "message": "Integrity score calculated and stored successfully",
            "session_id": session_id,
            "student_id": session["student_id"],
            "exam_id": session["exam_id"],
            "session_status": session["status"],
            **response_result
        }

    finally:
        conn.close()


# --------------------------------------------------
# 2. RETRIEVE STORED SESSION INTEGRITY SCORE
# --------------------------------------------------

@router.get("/sessions/{session_id}/score")
def get_session_integrity_score(
    session_id: int,
    current_user=Depends(require_role("examiner", "admin"))
):

    conn = get_db_connection()

    try:
        score = conn.execute(
            """
            SELECT
                integrity_scores.*,
                exam_sessions.student_id,
                exam_sessions.exam_id,
                exam_sessions.status AS session_status
            FROM integrity_scores
            JOIN exam_sessions
                ON integrity_scores.session_id = exam_sessions.id
            WHERE integrity_scores.session_id = ?
            """,
            (session_id,)
        ).fetchone()

        if score is None:
            raise HTTPException(
                status_code=404,
                detail="Integrity score not found. Calculate the score first."
            )

        response_score = dict(score)
        if response_score["total_observations"] == 0:
            response_score["face_present"] = None
            response_score["face_presence_ratio"] = None
        return response_score

    finally:
        conn.close()


# --------------------------------------------------
# 3. VALIDATE ALL STORED SCORING DETAILS
# --------------------------------------------------

@router.get("/sessions/{session_id}/validate")
def validate_session_integrity(
    session_id: int,
    current_user=Depends(require_role("examiner", "admin"))
):

    conn = get_db_connection()

    try:
        stored_score = conn.execute(
            """
            SELECT
                integrity_score,
                total_penalty,
                face_present,
                total_observations,
                face_presence_ratio,
                risk_level
            FROM integrity_scores
            WHERE session_id = ?
            """,
            (session_id,)
        ).fetchone()

        if stored_score is None:
            raise HTTPException(
                status_code=404,
                detail="No stored score found. Calculate the score first."
            )

        events = conn.execute(
            """
            SELECT event_type
            FROM events
            WHERE session_id = ?
            ORDER BY occurred_at, id
            """,
            (session_id,)
        ).fetchall()

        observations = conn.execute(
            """
            SELECT face_count
            FROM face_observations
            WHERE session_id = ?
            """,
            (session_id,)
        ).fetchall()

        total_observations = len(observations)

        face_present = sum(
            1 for row in observations
            if row["face_count"] == 1
        )

        fresh_result = calculate_session_integrity(
            [dict(row) for row in events],
            face_present,
            total_observations
        )

        score_matches = (
            abs(
                stored_score["integrity_score"]
                - fresh_result["integrity_score"]
            ) < 0.01
        )

        penalty_matches = (
            stored_score["total_penalty"]
            == fresh_result["total_penalty"]
        )

        face_present_matches = (
            stored_score["face_present"]
            == fresh_result["face_present"]
        )

        observations_match = (
            stored_score["total_observations"]
            == fresh_result["total_observations"]
        )

        face_ratio_matches = (
            abs(
                stored_score["face_presence_ratio"]
                - fresh_result["face_presence_ratio"]
            ) < 0.0001
        )

        risk_matches = (
            stored_score["risk_level"]
            == fresh_result["risk_level"]
        )

        validation_passed = all([
            score_matches,
            penalty_matches,
            face_present_matches,
            observations_match,
            face_ratio_matches,
            risk_matches
        ])

        return {
            "session_id": session_id,
            "validation_passed": validation_passed,

            "stored_score": stored_score["integrity_score"],
            "recalculated_score": fresh_result["integrity_score"],
            "score_matches": score_matches,

            "stored_penalty": stored_score["total_penalty"],
            "recalculated_penalty": fresh_result["total_penalty"],
            "penalty_matches": penalty_matches,

            "stored_face_present": stored_score["face_present"],
            "recalculated_face_present": fresh_result["face_present"],
            "face_present_matches": face_present_matches,

            "stored_total_observations": stored_score["total_observations"],
            "recalculated_total_observations": fresh_result["total_observations"],
            "observations_match": observations_match,

            "stored_face_presence_ratio": stored_score["face_presence_ratio"],
            "recalculated_face_presence_ratio": fresh_result["face_presence_ratio"],
            "face_ratio_matches": face_ratio_matches,

            "stored_risk": stored_score["risk_level"],
            "recalculated_risk": fresh_result["risk_level"],
            "risk_matches": risk_matches
        }

    finally:
        conn.close()