from fastapi import APIRouter, Depends, Query

from analytics_service import build_dashboard_payload
from database import get_db_connection
from dependencies import require_role

router = APIRouter(prefix="/analytics", tags=["P2 Data Science & Analytics"])


def _payload(exam_id: int | None, student_id: int | None = None):
    conn = get_db_connection()
    try:
        return build_dashboard_payload(conn, exam_id, student_id)
    finally:
        conn.close()


@router.get("/dashboard")
def analytics_dashboard(
    exam_id: int | None = Query(default=None, gt=0),
    student_id: int | None = Query(default=None, gt=0),
    current_user=Depends(require_role("examiner", "admin")),
):
    return _payload(exam_id, student_id)


@router.get("/overview")
def analytics_overview(
    exam_id: int | None = Query(default=None, gt=0),
    student_id: int | None = Query(default=None, gt=0),
    current_user=Depends(require_role("examiner", "admin")),
):
    data = _payload(exam_id, student_id)
    return {
        key: data[key]
        for key in (
            "data_available",
            "total_sessions",
            "scored_sessions",
            "score_distribution",
            "risk_distribution",
            "message",
        )
    }


@router.get("/score-distribution")
def score_distribution(
    exam_id: int | None = Query(default=None, gt=0),
    student_id: int | None = Query(default=None, gt=0),
    current_user=Depends(require_role("examiner", "admin")),
):
    return _payload(exam_id, student_id)["score_distribution"]


@router.get("/risk-distribution")
def risk_distribution(
    exam_id: int | None = Query(default=None, gt=0),
    student_id: int | None = Query(default=None, gt=0),
    current_user=Depends(require_role("examiner", "admin")),
):
    return _payload(exam_id, student_id)["risk_distribution"]


@router.get("/event-heatmap")
def event_heatmap(
    exam_id: int | None = Query(default=None, gt=0),
    student_id: int | None = Query(default=None, gt=0),
    current_user=Depends(require_role("examiner", "admin")),
):
    return _payload(exam_id, student_id)["event_heatmap"]


@router.get("/clusters")
def session_clusters(
    exam_id: int | None = Query(default=None, gt=0),
    student_id: int | None = Query(default=None, gt=0),
    current_user=Depends(require_role("examiner", "admin")),
):
    return _payload(exam_id, student_id)["clustering"]


@router.get("/cohort-risk")
def cohort_risk(
    exam_id: int | None = Query(default=None, gt=0),
    student_id: int | None = Query(default=None, gt=0),
    current_user=Depends(require_role("examiner", "admin")),
):
    return _payload(exam_id, student_id)["cohort_risk"]
