import json
from rule_engine import process_event
from monitoring_config import WARNING_RULES
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from database import get_db_connection
from dependencies import require_role
from monitoring_config import CONSENT_VERSION
from kyc import require_kyc_clearance


router = APIRouter(
    prefix="/monitoring",
    tags=["Monitoring"]
)


# Request format for student consent
class ConsentRequest(BaseModel):
    exam_id: int = Field(gt=0)
    consent_given: bool
    consent_version: str
# Request format for browser monitoring events
class BrowserEventRequest(BaseModel):
    session_id: int = Field(gt=0)
    event_type: str = Field(min_length=1)
    description: str | None = None
    duration_seconds: float | None = Field(default=None, ge=0)
    metadata: dict | None = None


# Health check: the frontend switches from local storage to this API
# when this returns 200.
@router.get("/health")
def monitoring_health():
    return {"status": "ok"}


# Student Consent API
@router.post("/consent")
def submit_consent(
    request: ConsentRequest,
    current_user=Depends(require_role("student"))
):

    if request.consent_version != CONSENT_VERSION:
        raise HTTPException(
            status_code=400,
            detail="Reload the consent page and accept the current monitoring notice"
        )

    student_id = current_user["id"]

    conn = get_db_connection()

    try:
        conn.execute(
            """
            INSERT INTO consent (
                student_id,
                exam_id,
                consent_given,
                consent_version
            )
            VALUES (?, ?, ?, ?)

            ON CONFLICT(student_id, exam_id)
            DO UPDATE SET
                consent_given = excluded.consent_given,
                consent_version = excluded.consent_version,
                consent_time = CURRENT_TIMESTAMP
            """,
            (
                student_id,
                request.exam_id,
                int(request.consent_given),
                request.consent_version
            )
        )

        conn.commit()

        return {
            "message": "Consent recorded successfully",
            "student_id": student_id,
            "exam_id": request.exam_id,
            "consent_given": request.consent_given,
            "consent_version": request.consent_version
        }

    finally:
        conn.close()


# Start Examination Session
@router.post("/sessions/start")
def start_exam_session(
    exam_id: int = Query(gt=0),
    # The exam's warning limit (0 = log only). Defaults to the configured value.
    max_warnings: int | None = Query(default=None, ge=0, le=50),
    current_user=Depends(require_role("student"))
):

    if max_warnings is None:
        max_warnings = WARNING_RULES["default_max_warnings"]

    student_id = current_user["id"]

    conn = get_db_connection()

    try:
        # Check whether the student has given consent
        consent = conn.execute(
            """
            SELECT consent_given, consent_version
            FROM consent
            WHERE student_id = ? AND exam_id = ?
            """,
            (student_id, exam_id)
        ).fetchone()

        if (
            consent is None
            or consent["consent_given"] != 1
            or consent["consent_version"] != CONSENT_VERSION
        ):
            raise HTTPException(
                status_code=403,
                detail="Current student consent is required to start the exam"
            )

        # Check for an existing active session
        existing_session = conn.execute(
            """
            SELECT id, warning_count, max_warnings
            FROM exam_sessions
            WHERE student_id = ?
            AND exam_id = ?
            AND status = 'active'
            """,
            (student_id, exam_id)
        ).fetchone()

        # Resume it (e.g. the browser was closed or refreshed mid-exam)
        # instead of locking the student out with no way to end it.
        if existing_session:
            return {
                "message": "Resumed the active examination session",
                "session_id": existing_session["id"],
                "student_id": student_id,
                "exam_id": exam_id,
                "status": "active",
                "resumed": True,
                # Warnings already counted carry over into the resumed session
                "warning_count": existing_session["warning_count"],
                "max_warnings": existing_session["max_warnings"]
            }

        # A new attempt needs approved KYC and a recent matching face check
        require_kyc_clearance(conn, student_id)

        # Create a new examination session
        cursor = conn.execute(
            """
            INSERT INTO exam_sessions (
                student_id,
                exam_id,
                status,
                max_warnings
            )
            VALUES (?, ?, 'active', ?)
            """,
            (student_id, exam_id, max_warnings)
        )

        conn.commit()

        return {
            "message": "Examination session started successfully",
            "session_id": cursor.lastrowid,
            "student_id": student_id,
            "exam_id": exam_id,
            "status": "active",
            "warning_count": 0,
            "max_warnings": max_warnings
        }

    finally:
        conn.close()
# End Examination Session
@router.post("/sessions/{session_id}/end")
def end_exam_session(
    session_id: int,
    terminated: bool = Query(False),
    current_user=Depends(require_role("student"))
):

    student_id = current_user["id"]

    conn = get_db_connection()

    try:
        # Check whether the session exists and belongs to the student
        session = conn.execute(
            """
            SELECT id, status
            FROM exam_sessions
            WHERE id = ? AND student_id = ?
            """,
            (session_id, student_id)
        ).fetchone()

        if session is None:
            raise HTTPException(
                status_code=404,
                detail="Examination session not found"
            )

        if session["status"] != "active":
            raise HTTPException(
                status_code=400,
                detail="Examination session is not active"
            )

        # Update session status and ending time
        # ("terminated" when the warning limit auto-submitted the exam)
        new_status = "terminated" if terminated else "completed"

        conn.execute(
            """
            UPDATE exam_sessions
            SET status = ?,
                ended_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (new_status, session_id)
        )

        conn.commit()

        return {
            "message": "Examination session ended successfully",
            "session_id": session_id,
            "status": new_status
        }

    finally:
        conn.close()
# Browser Events API
@router.post("/events")
def record_browser_event(
    request: BrowserEventRequest,
    current_user=Depends(require_role("student"))
):

    student_id = current_user["id"]

    conn = get_db_connection()

    try:
        # Check whether the session belongs to the student
        session = conn.execute(
            """
            SELECT id, status
            FROM exam_sessions
            WHERE id = ? AND student_id = ?
            """,
            (request.session_id, student_id)
        ).fetchone()

        if session is None:
            raise HTTPException(
                status_code=404,
                detail="Examination session not found"
            )

        # Check whether the session is active
        if session["status"] != "active":
            raise HTTPException(
                status_code=400,
                detail="Cannot record events for an inactive session"
            )

        # Convert metadata into JSON text
        metadata_json = (
            json.dumps(request.metadata)
            if request.metadata is not None
            else None
        )

        # Store event in database
        cursor = conn.execute(
            """
            INSERT INTO events (
                session_id,
                event_type,
                description,
                duration_seconds,
                metadata
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                request.session_id,
                request.event_type,
                request.description,
                request.duration_seconds,
                metadata_json
            )
        )

        event_id = cursor.lastrowid

        # Evaluate event using the Rule Engine (alerts + warning limit)
        outcome = process_event(
            conn,
            request.session_id,
            event_id,
            request.event_type,
            request.duration_seconds
        )

        # Save event, generated alerts and the warning count
        conn.commit()

        return {
            "message": "Browser event recorded successfully",
            "event_id": event_id,
            "session_id": request.session_id,
            "event_type": request.event_type,
            "alerts_generated": outcome["alerts"],
            "warning_counted": outcome["warning_counted"],
            "warning_count": outcome["warning_count"],
            "max_warnings": outcome["max_warnings"],
            # True when this event reached the limit: the session is now
            # "terminated" and the exam page should submit the exam.
            "session_terminated": outcome["session_terminated"]
        }

    finally:
        conn.close()
# Examiner Alerts API
@router.get("/alerts")
def get_examiner_alerts(
    current_user=Depends(require_role("examiner", "admin"))
):

    conn = get_db_connection()

    try:
        # Retrieve alerts along with examination details
        alerts = conn.execute(
            """
            SELECT
                alerts.id AS alert_id,
                alerts.session_id,
                alerts.event_id,
                alerts.alert_type,
                alerts.severity,
                alerts.message,
                alerts.created_at,
                alerts.status,
                exam_sessions.student_id,
                exam_sessions.exam_id
            FROM alerts
            JOIN exam_sessions
                ON alerts.session_id = exam_sessions.id
            ORDER BY alerts.created_at DESC
            """
        ).fetchall()

        return {
            "total_alerts": len(alerts),
            "alerts": [dict(alert) for alert in alerts]
        }

    finally:
        conn.close()
# Update Alert Status API
class AlertStatusRequest(BaseModel):
    status: str = Field(pattern="^(new|reviewed|dismissed)$")


@router.patch("/alerts/{alert_id}/status")
def update_alert_status(
    alert_id: int,
    request: AlertStatusRequest,
    current_user=Depends(require_role("examiner", "admin"))
):

    conn = get_db_connection()

    try:
        # Check whether the alert exists
        alert = conn.execute(
            """
            SELECT id
            FROM alerts
            WHERE id = ?
            """,
            (alert_id,)
        ).fetchone()

        if alert is None:
            raise HTTPException(
                status_code=404,
                detail="Alert not found"
            )

        # Update alert status
        conn.execute(
            """
            UPDATE alerts
            SET status = ?
            WHERE id = ?
            """,
            (request.status, alert_id)
        )

        conn.commit()

        return {
            "message": "Alert status updated successfully",
            "alert_id": alert_id,
            "status": request.status
        }

    finally:
        conn.close()
# Examiner Dashboard Summary API
@router.get("/dashboard/summary")
def get_dashboard_summary(
    current_user=Depends(require_role("examiner", "admin"))
):

    conn = get_db_connection()

    try:
        # Get examination session statistics
        # (COALESCE: SUM over zero rows is NULL; report 0 instead)
        session_stats = conn.execute(
            """
            SELECT
                COUNT(*) AS total_sessions,
                COALESCE(SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END), 0)
                    AS active_sessions,
                COALESCE(SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END), 0)
                    AS completed_sessions,
                COALESCE(SUM(CASE WHEN status = 'terminated' THEN 1 ELSE 0 END), 0)
                    AS terminated_sessions
            FROM exam_sessions
            """
        ).fetchone()

        # Get alert statistics
        alert_stats = conn.execute(
            """
            SELECT
                COUNT(*) AS total_alerts,
                COALESCE(SUM(CASE WHEN status = 'new' THEN 1 ELSE 0 END), 0)
                    AS new_alerts,
                COALESCE(SUM(CASE WHEN severity = 'high' THEN 1 ELSE 0 END), 0)
                    AS high_severity_alerts
            FROM alerts
            """
        ).fetchone()

        return {
            "total_sessions": session_stats["total_sessions"],
            "active_sessions": session_stats["active_sessions"],
            "completed_sessions": session_stats["completed_sessions"],
            "terminated_sessions": session_stats["terminated_sessions"],
            "total_alerts": alert_stats["total_alerts"],
            "new_alerts": alert_stats["new_alerts"],
            "high_severity_alerts": alert_stats["high_severity_alerts"]
        }

    finally:
        conn.close()

# ------------------------------------------------------------
# Examiner / admin views used by the frontend Monitoring Alerts page
# ------------------------------------------------------------

# List every examination session with the student's name,
# consent status and how many events and alerts it has.
@router.get("/sessions")
def list_exam_sessions(
    current_user=Depends(require_role("examiner", "admin"))
):

    conn = get_db_connection()

    try:
        sessions = conn.execute(
            """
            SELECT
                s.id AS session_id,
                s.student_id,
                COALESCE(u.username, u.full_name, u.email) AS student,
                s.exam_id,
                s.started_at,
                s.ended_at,
                s.status,
                s.warning_count,
                s.max_warnings,
                c.consent_given,
                (SELECT COUNT(*) FROM events e WHERE e.session_id = s.id)
                    AS event_count,
                (SELECT COUNT(*) FROM alerts a WHERE a.session_id = s.id)
                    AS alert_count
            FROM exam_sessions s
            LEFT JOIN users u
                ON u.id = s.student_id
            LEFT JOIN consent c
                ON c.student_id = s.student_id
                AND c.exam_id = s.exam_id
            ORDER BY s.started_at DESC
            """
        ).fetchall()

        return [dict(row) for row in sessions]

    finally:
        conn.close()


# Events and rule-engine alerts for one session, oldest first.
@router.get("/sessions/{session_id}/events")
def get_session_events(
    session_id: int,
    current_user=Depends(require_role("examiner", "admin"))
):

    conn = get_db_connection()

    try:
        session = conn.execute(
            "SELECT id FROM exam_sessions WHERE id = ?",
            (session_id,)
        ).fetchone()

        if session is None:
            raise HTTPException(
                status_code=404,
                detail="Examination session not found"
            )

        events = conn.execute(
            """
            SELECT id, event_type, description, occurred_at,
                   duration_seconds, metadata
            FROM events
            WHERE session_id = ?
            ORDER BY occurred_at, id
            """,
            (session_id,)
        ).fetchall()

        alerts = conn.execute(
            """
            SELECT id, event_id, alert_type, severity, message,
                   created_at, status
            FROM alerts
            WHERE session_id = ?
            ORDER BY created_at, id
            """,
            (session_id,)
        ).fetchall()

        result = []

        for row in events:
            item = dict(row)
            try:
                item["metadata"] = (
                    json.loads(item["metadata"]) if item["metadata"] else {}
                )
            except ValueError:
                item["metadata"] = {}
            result.append(item)

        return {
            "session_id": session_id,
            "events": result,
            "alerts": [dict(row) for row in alerts]
        }

    finally:
        conn.close()
