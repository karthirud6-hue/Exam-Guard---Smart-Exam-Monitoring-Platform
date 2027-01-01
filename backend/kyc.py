"""
KYC: identity verification for students.

1. The student submits a photo of their ID card and a live selfie burst
   (POST /kyc/submit). The server checks liveness (a blink, one person
   throughout), compares the ID photo with the selfie, and stores the
   submission as "pending".
2. An admin compares the two pictures and approves or rejects it
   (POST /kyc/submissions/{id}/review).
3. Before every new exam session the student records another short burst
   (POST /kyc/face-check). It must be live and match the approved selfie.
   POST /monitoring/sessions/start refuses to start an exam without an
   approved KYC and a recent matching face check (see require_kyc_clearance).

Set EXAMGUARD_KYC_REQUIRED=0 to switch the exam gate off.
Images are stored under uploads/kyc/ by file name only, re-encoded as JPEG
(which drops metadata), and served to admins only.
"""
import asyncio
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from fastapi import (APIRouter, Depends, File, Form, HTTPException, Query,
                     Request, UploadFile)
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import kyc_face
from database import get_db_connection
from dependencies import require_role
from rate_limiter import limiter

router = APIRouter(prefix="/kyc", tags=["KYC"])

BACKEND_DIR = Path(__file__).resolve().parent
# EXAMGUARD_KYC_DIR lets the tests use a temporary folder
KYC_DIR = Path(os.getenv("EXAMGUARD_KYC_DIR") or BACKEND_DIR / "uploads" / "kyc")
KYC_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_ID_IMAGE_BYTES = 5 * 1024 * 1024
MAX_FRAME_BYTES = 1 * 1024 * 1024
MAX_FRAMES = 30
FACE_CHECK_VALID_MINUTES = 15


def kyc_required() -> bool:
    value = os.getenv("EXAMGUARD_KYC_REQUIRED", "1").strip().lower()
    return value not in ("0", "false", "off", "no")


def create_kyc_tables():
    conn = get_db_connection()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS kyc_submissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                full_name TEXT NOT NULL,
                id_number TEXT,
                id_image TEXT NOT NULL,
                selfie_image TEXT NOT NULL,
                selfie_feature TEXT NOT NULL,
                id_match_score REAL,
                submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                reviewed_by INTEGER,
                reviewed_at TEXT,
                review_note TEXT,
                FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_kyc_student
            ON kyc_submissions(student_id, id)
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS kyc_face_checks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                exam_id INTEGER,
                live INTEGER NOT NULL,
                score REAL,
                matched INTEGER NOT NULL,
                reason TEXT,
                checked_at TEXT NOT NULL,
                FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)
        conn.commit()
    finally:
        conn.close()


create_kyc_tables()


# ---------- helpers ----------

def _now():
    return datetime.now(timezone.utc)


def latest_submission(conn, student_id):
    return conn.execute(
        "SELECT * FROM kyc_submissions WHERE student_id = ? "
        "ORDER BY id DESC LIMIT 1",
        (student_id,)
    ).fetchone()


def _public(row, include_student=False):
    if row is None:
        return None
    data = {
        "id": row["id"],
        "status": row["status"],
        "full_name": row["full_name"],
        "id_number": row["id_number"],
        "id_match_score": row["id_match_score"],
        "id_photo_matches": (
            row["id_match_score"] is not None
            and row["id_match_score"] >= kyc_face.MATCH_THRESHOLD
        ),
        "submitted_at": row["submitted_at"],
        "reviewed_at": row["reviewed_at"],
        "review_note": row["review_note"],
    }
    if include_student:
        data["student_id"] = row["student_id"]
        keys = row.keys()
        data["student_username"] = row["username"] if "username" in keys else None
        data["student_email"] = row["email"] if "email" in keys else None
    return data


async def _read_image(file: UploadFile, limit: int, label: str) -> bytes:
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(400, f"{label} must be a JPG, PNG or WEBP image")
    content = await file.read(limit + 1)
    if not content:
        raise HTTPException(400, f"{label} is empty")
    if len(content) > limit:
        raise HTTPException(413, f"{label} is too large (max {limit // (1024 * 1024)} MB)")
    return content


async def _read_frames(frames: list[UploadFile]):
    if not frames or len(frames) < kyc_face.MIN_FRAMES:
        raise HTTPException(400, f"Send at least {kyc_face.MIN_FRAMES} camera frames")
    if len(frames) > MAX_FRAMES:
        raise HTTPException(400, f"Send at most {MAX_FRAMES} camera frames")
    images = []
    for frame in frames:
        content = await _read_image(frame, MAX_FRAME_BYTES, "A camera frame")
        image = kyc_face.decode_image(content)
        if image is None:
            raise HTTPException(400, "A camera frame could not be read")
        images.append(image)
    return images


def _save(image) -> str:
    name = f"{uuid.uuid4().hex}.jpg"
    (KYC_DIR / name).write_bytes(kyc_face.encode_jpeg(image))
    return name


def _file_path(name: str) -> Path:
    path = (KYC_DIR / name).resolve()
    if path.parent != KYC_DIR.resolve() or not path.is_file():
        raise HTTPException(404, "Image not found")
    return path


async def _run_engine(function, *args):
    try:
        return await asyncio.to_thread(function, *args)
    except kyc_face.FaceEngineUnavailable as error:
        raise HTTPException(503, f"Face verification is unavailable: {error}")


# ---------- student ----------

@router.get("/status")
def kyc_status(current_user=Depends(require_role("student"))):
    conn = get_db_connection()
    try:
        row = latest_submission(conn, current_user["id"])
        return {
            "required": kyc_required(),
            "status": row["status"] if row else "not_submitted",
            "submission": _public(row),
        }
    finally:
        conn.close()


@router.post("/submit", status_code=201)
@limiter.limit("10/minute")
async def submit_kyc(
    request: Request,
    full_name: str = Form(..., min_length=2, max_length=100),
    id_number: str | None = Form(default=None, max_length=40),
    id_document: UploadFile = File(...),
    frames: list[UploadFile] = File(...),
    current_user=Depends(require_role("student"))
):
    full_name = full_name.strip()
    id_number = (id_number or "").strip() or None
    if len(full_name) < 2:
        raise HTTPException(400, "Enter your full name as printed on your ID")

    conn = get_db_connection()
    try:
        current = latest_submission(conn, current_user["id"])
        if current and current["status"] in ("pending", "approved"):
            raise HTTPException(409, f"Your verification is already {current['status']}")
    finally:
        conn.close()

    id_bytes = await _read_image(id_document, MAX_ID_IMAGE_BYTES, "The ID card photo")
    id_image = kyc_face.decode_image(id_bytes)
    if id_image is None:
        raise HTTPException(400, "The ID card photo could not be read")
    images = await _read_frames(frames)

    liveness = await _run_engine(kyc_face.check_liveness, images)
    if not liveness["live"]:
        raise HTTPException(422, "Liveness check failed: " + liveness["reason"])

    id_feature, id_faces = await _run_engine(kyc_face.face_feature, id_image, False)
    if id_feature is None:
        raise HTTPException(
            422, "No face was found on the ID card photo. Use a clear, well-lit photo of the card")
    score = await _run_engine(kyc_face.similarity, id_feature, liveness["feature"])

    id_name = _save(id_image)
    selfie_name = _save(images[liveness["best_index"]])

    conn = get_db_connection()
    try:
        current = latest_submission(conn, current_user["id"])
        if current and current["status"] in ("pending", "approved"):
            raise HTTPException(409, f"Your verification is already {current['status']}")
        cursor = conn.execute(
            """
            INSERT INTO kyc_submissions (
                student_id, status, full_name, id_number, id_image,
                selfie_image, selfie_feature, id_match_score
            ) VALUES (?, 'pending', ?, ?, ?, ?, ?, ?)
            """,
            (current_user["id"], full_name, id_number, id_name, selfie_name,
             json.dumps(liveness["feature"]), round(score, 4))
        )
        conn.commit()
        row = conn.execute("SELECT * FROM kyc_submissions WHERE id = ?",
                           (cursor.lastrowid,)).fetchone()
        return {
            "message": "Submitted for review. An admin will verify your identity.",
            "status": "pending",
            "submission": _public(row),
        }
    finally:
        conn.close()


@router.post("/face-check")
@limiter.limit("20/minute")
async def face_check(
    request: Request,
    frames: list[UploadFile] = File(...),
    exam_id: int | None = Form(default=None, gt=0),
    current_user=Depends(require_role("student"))
):
    conn = get_db_connection()
    try:
        row = latest_submission(conn, current_user["id"])
    finally:
        conn.close()
    if row is None or row["status"] != "approved":
        raise HTTPException(403, "Your identity has not been verified yet")

    images = await _read_frames(frames)
    liveness = await _run_engine(kyc_face.check_liveness, images)
    score = None
    if liveness["live"]:
        score = await _run_engine(
            kyc_face.similarity, json.loads(row["selfie_feature"]), liveness["feature"])
    matched = bool(liveness["live"] and score is not None
                   and score >= kyc_face.MATCH_THRESHOLD)
    reason = liveness["reason"] if not liveness["live"] else (
        None if matched else "Your face does not match your verified photo")

    conn = get_db_connection()
    try:
        conn.execute(
            """
            INSERT INTO kyc_face_checks (
                student_id, exam_id, live, score, matched, reason, checked_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (current_user["id"], exam_id, int(liveness["live"]),
             None if score is None else round(score, 4), int(matched), reason,
             _now().isoformat())
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "matched": matched,
        "live": liveness["live"],
        "score": None if score is None else round(score, 4),
        "reason": reason,
        "valid_minutes": FACE_CHECK_VALID_MINUTES if matched else 0,
    }


def require_kyc_clearance(conn, student_id):
    """Raise 403 unless KYC is approved and a face check matched recently."""
    if not kyc_required():
        return
    row = latest_submission(conn, student_id)
    if row is None or row["status"] != "approved":
        raise HTTPException(
            403, "Identity verification (KYC) must be approved before you can take an exam")
    since = (_now() - timedelta(minutes=FACE_CHECK_VALID_MINUTES)).isoformat()
    check = conn.execute(
        """
        SELECT id FROM kyc_face_checks
        WHERE student_id = ? AND matched = 1 AND checked_at >= ?
        ORDER BY id DESC LIMIT 1
        """,
        (student_id, since)
    ).fetchone()
    if check is None:
        raise HTTPException(
            403, "Please complete the identity face check before starting the exam")


# ---------- admin ----------

class ReviewRequest(BaseModel):
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=300)


@router.get("/submissions")
def list_submissions(
    status: Literal["pending", "approved", "rejected", "all"] = Query(default="pending"),
    current_user=Depends(require_role("admin"))
):
    conn = get_db_connection()
    try:
        sql = """
            SELECT k.*, u.username, u.email
            FROM kyc_submissions k
            JOIN users u ON u.id = k.student_id
            WHERE k.id IN (SELECT MAX(id) FROM kyc_submissions GROUP BY student_id)
        """
        params = []
        if status != "all":
            sql += " AND k.status = ?"
            params.append(status)
        sql += " ORDER BY k.submitted_at DESC, k.id DESC"
        rows = conn.execute(sql, params).fetchall()
        return {"submissions": [_public(r, include_student=True) for r in rows]}
    finally:
        conn.close()


@router.get("/submissions/{submission_id}/image/{kind}")
def submission_image(
    submission_id: int,
    kind: Literal["id", "selfie"],
    current_user=Depends(require_role("admin"))
):
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT id_image, selfie_image FROM kyc_submissions WHERE id = ?",
                           (submission_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise HTTPException(404, "Submission not found")
    name = row["id_image"] if kind == "id" else row["selfie_image"]
    return FileResponse(_file_path(name), media_type="image/jpeg",
                        headers={"Cache-Control": "no-store"})


@router.post("/submissions/{submission_id}/review")
def review_submission(
    submission_id: int,
    body: ReviewRequest,
    current_user=Depends(require_role("admin"))
):
    note = (body.note or "").strip() or None
    if body.decision == "reject" and not note:
        raise HTTPException(400, "Give the student a reason for the rejection")
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT status FROM kyc_submissions WHERE id = ?",
                           (submission_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Submission not found")
        if row["status"] != "pending":
            raise HTTPException(409, f"This submission is already {row['status']}")
        status = "approved" if body.decision == "approve" else "rejected"
        conn.execute(
            """
            UPDATE kyc_submissions
            SET status = ?, reviewed_by = ?, reviewed_at = ?, review_note = ?
            WHERE id = ?
            """,
            (status, current_user["id"], _now().isoformat(), note, submission_id)
        )
        conn.commit()
        return {"message": f"Submission {status}", "id": submission_id, "status": status}
    finally:
        conn.close()
