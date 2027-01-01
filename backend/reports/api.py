from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Literal

from dependencies import require_role
from reports.ai_report_agent import generate_integrity_report
from reports.report_storage import save_report, get_all_reports
from database import get_db_connection

router = APIRouter(
    prefix="/reports",
    tags=["AI Integrity Reports"]
)


class ReportRequest(BaseModel):
    session_id: str
    student: str
    integrity_score: int = Field(ge=0, le=100)
    risk_level: Literal["Low", "Medium", "High"]
    events: list[dict] = Field(default_factory=list)


# Generate and save AI integrity report
@router.post("/generate")
def generate_report(
    request: ReportRequest,
    current_user=Depends(require_role("examiner", "admin"))
):
    try:
        session_data = request.model_dump()

        report = generate_integrity_report(session_data)

        save_report(session_data, report)

        return {
            "message": "AI integrity report generated and saved successfully",
            "session_id": session_data["session_id"],
            "risk_level": session_data["risk_level"],
            "report": report
        }

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"Report generation failed: {str(error)}"
        )

# Generate AI report using actual P1 integrity score
@router.post("/generate-from-session/{session_id}")
def generate_report_from_session(
    session_id: int,
    current_user=Depends(require_role("examiner", "admin"))
):
    conn = get_db_connection()

    try:
        # Fetch session, student and P1 integrity score
        session = conn.execute("""
            SELECT
                es.id,
                es.student_id,
                es.exam_id,
                es.status,
                u.full_name,
                u.username,
                s.integrity_score,
                s.total_penalty,
                s.face_present,
                s.total_observations,
                s.face_presence_ratio,
                s.risk_level,
                s.calculated_at
            FROM exam_sessions es
            JOIN users u ON es.student_id = u.id
            JOIN integrity_scores s ON es.id = s.session_id
            WHERE es.id = ?
        """, (session_id,)).fetchone()

        if not session:
            raise HTTPException(
                status_code=404,
                detail="Session or calculated P1 integrity score not found"
            )

        face_observations_available = session["total_observations"] > 0

        # Fetch actual monitoring events
        event_rows = conn.execute("""
            SELECT event_type, description, occurred_at,
                   duration_seconds, metadata
            FROM events
            WHERE session_id = ?
            ORDER BY occurred_at, id
        """, (session_id,)).fetchall()

        session_data = {
            "session_id": str(session["id"]),
            "student": session["full_name"] or session["username"],
            "exam_id": session["exam_id"],
            "session_status": session["status"],
            "integrity_score": session["integrity_score"],
            "total_penalty": session["total_penalty"],
            "face_present": session["face_present"] if face_observations_available else None,
            "total_observations": session["total_observations"],
            "face_presence_ratio": (
                session["face_presence_ratio"] if face_observations_available else None
            ),
            "risk_level": session["risk_level"],
            "calculated_at": session["calculated_at"],
            "events": [dict(event) for event in event_rows]
        }

    finally:
        conn.close()

    try:
        # Generate report using LangGraph
        report = generate_integrity_report(session_data)

        # Save report in P3 report storage
        save_report(session_data, report)

        return {
            "message": "AI integrity report generated successfully using P1 score",
            "session_id": session_data["session_id"],
            "integrity_score": session_data["integrity_score"],
            "risk_level": session_data["risk_level"],
            "report": report
        }

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"Report generation failed: {str(error)}"
        )


# Retrieve  generated reports
@router.get("/")
def retrieve_reports(
    current_user=Depends(require_role("examiner", "admin"))
):
    reports = get_all_reports()

    return {
        "total_reports": len(reports),
        "reports": reports
    }


# Retrieve a report using session ID
@router.get("/{session_id}")
def retrieve_session_report(
    session_id: str,
    current_user=Depends(require_role("examiner", "admin"))
):
    reports = [
        report for report in get_all_reports()
        if report["session_id"] == session_id
    ]

    if not reports:
        raise HTTPException(
            status_code=404,
            detail="No report found for this session"
        )

    return reports