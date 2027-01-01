
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from database import get_db_connection
from dependencies import require_role

router = APIRouter(
    prefix="/exams",
    tags=["Examinations"]
)


class ExamCreateRequest(BaseModel):
    exam_name: str = Field(min_length=1)
    subject: str = Field(min_length=1)
    exam_date: str
    start_time: str
    duration: int = Field(gt=0)
    total_marks: int = Field(gt=0)
    total_questions: int = Field(gt=0)


@router.post("/")
def create_exam(
    request: ExamCreateRequest,
    current_user=Depends(require_role("examiner"))
):
    conn = get_db_connection()

    try:
        cursor = conn.execute(
            """
            INSERT INTO exams (
                exam_name,
                subject,
                exam_date,
                start_time,
                duration,
                total_marks,
                total_questions,
                created_by
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request.exam_name.strip(),
                request.subject.strip(),
                request.exam_date,
                request.start_time,
                request.duration,
                request.total_marks,
                request.total_questions,
                current_user["id"]
            )
        )

        conn.commit()

        return {
            "message": "Examination created successfully",
            "exam_id": cursor.lastrowid,
            "exam_name": request.exam_name,
            "subject": request.subject
        }

    except Exception:
        conn.rollback()
        raise HTTPException(
            status_code=500,
            detail="Could not create examination"
        )

    finally:
        conn.close()
