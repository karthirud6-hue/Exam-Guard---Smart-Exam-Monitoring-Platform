from datetime import datetime, timedelta, timezone
import uuid

from pathlib import Path
from fastapi import (
    APIRouter,
    UploadFile,
    File,
    Form,
    HTTPException,
    Depends
)
from fastapi.responses import FileResponse

from database import get_db_connection
from dependencies import require_role
from monitoring_config import CONSENT_VERSION


router = APIRouter(
    prefix="/evidence",
    tags=["Evidence Management"]
)


# Evidence storage directory
BASE_DIR = Path(__file__).resolve().parent.parent

EVIDENCE_DIR = BASE_DIR / "uploads" / "evidence"

EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)


# Supported image formats
ALLOWED_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp"
}

MAX_FILE_SIZE = 5 * 1024 * 1024
EVIDENCE_RETENTION_DAYS = 7
AUTO_CAPTURE_EVENTS = {"face_absent", "looking_away"}


# Create evidence database table
def create_evidence_table():

    conn = get_db_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS evidence (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                event_id INTEGER,
                event_type TEXT,
                original_filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL UNIQUE,
                file_path TEXT NOT NULL,
                uploaded_at TEXT DEFAULT CURRENT_TIMESTAMP,
                expires_at TEXT,

                FOREIGN KEY (session_id)
                    REFERENCES exam_sessions(id)
                    ON DELETE CASCADE,

                FOREIGN KEY (event_id)
                    REFERENCES events(id)
                    ON DELETE SET NULL
            )
        """)

        existing_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(evidence)").fetchall()
        }
        if "expires_at" not in existing_columns:
            conn.execute("ALTER TABLE evidence ADD COLUMN expires_at TEXT")
        if "event_type" not in existing_columns:
            conn.execute("ALTER TABLE evidence ADD COLUMN event_type TEXT")

        conn.execute(
            """
            UPDATE evidence
            SET expires_at = strftime(
                '%Y-%m-%dT%H:%M:%S+00:00',
                uploaded_at,
                '+7 days'
            )
            WHERE expires_at IS NULL
            """
        )
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_evidence_expiry
            ON evidence(expires_at)
        """)
        conn.commit()

    finally:
        conn.close()


# Initialize evidence table
create_evidence_table()


def purge_expired_evidence():
    now = datetime.now(timezone.utc).isoformat()
    evidence_root = EVIDENCE_DIR.resolve()
    conn = get_db_connection()
    try:
        expired = conn.execute(
            "SELECT id, file_path FROM evidence WHERE expires_at <= ?",
            (now,)
        ).fetchall()
        for item in expired:
            file_path = Path(item["file_path"]).resolve()
            if file_path.parent != evidence_root:
                raise HTTPException(
                    status_code=500,
                    detail="Invalid evidence path"
                )
            file_path.unlink(missing_ok=True)
            conn.execute("DELETE FROM evidence WHERE id = ?", (item["id"],))
        conn.commit()
        return len(expired)
    finally:
        conn.close()


async def read_image_upload(file: UploadFile):
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(
            status_code=400,
            detail="Only JPG, PNG and WEBP images are allowed"
        )

    content = await file.read(MAX_FILE_SIZE + 1)

    if not content:
        raise HTTPException(
            status_code=400,
            detail="Uploaded file is empty"
        )

    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=413,
            detail="Maximum file size is 5 MB"
        )

    valid_image = (
        (
            file.content_type == "image/jpeg"
            and content.startswith(b"\xff\xd8\xff")
        )
        or (
            file.content_type == "image/png"
            and content.startswith(b"\x89PNG\r\n\x1a\n")
        )
        or (
            file.content_type == "image/webp"
            and content.startswith(b"RIFF")
            and content[8:12] == b"WEBP"
        )
    )
    if not valid_image:
        raise HTTPException(
            status_code=400,
            detail="File content does not match its image type"
        )

    return content


def store_evidence(
    conn, session_id, event_id, filename, content, content_type,
    event_type=None
):
    stored_filename = f"{uuid.uuid4().hex}{ALLOWED_TYPES[content_type]}"
    file_path = EVIDENCE_DIR / stored_filename
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(content)
    expires_at = (
        datetime.now(timezone.utc)
        + timedelta(days=EVIDENCE_RETENTION_DAYS)
    ).isoformat()

    try:
        cursor = conn.execute(
            """
            INSERT INTO evidence (
                session_id, event_id, event_type, original_filename,
                stored_filename, file_path, expires_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                event_id,
                event_type,
                Path(filename or "evidence").name,
                stored_filename,
                str(file_path),
                expires_at
            )
        )
        conn.commit()
    except Exception:
        file_path.unlink(missing_ok=True)
        raise

    return cursor.lastrowid, stored_filename, expires_at


# Upload screenshot evidence
@router.post("/upload")
async def upload_evidence(
    session_id: int = Form(...),
    event_id: int = Form(None),
    file: UploadFile = File(...),
    current_user=Depends(require_role("examiner", "admin"))
):
    content = await read_image_upload(file)
    purge_expired_evidence()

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

        if event_id is not None:
            event = conn.execute(
                """
                SELECT id FROM events
                WHERE id = ? AND session_id = ?
                """,
                (event_id, session_id)
            ).fetchone()

            if event is None:
                raise HTTPException(
                    status_code=404,
                    detail="Event not found in this session"
                )

        evidence_id, stored_filename, expires_at = store_evidence(
            conn, session_id, event_id, file.filename, content,
            file.content_type
        )

        return {
            "message": "Evidence uploaded successfully",
            "evidence_id": evidence_id,
            "session_id": session_id,
            "event_id": event_id,
            "filename": stored_filename,
            "expires_at": expires_at
        }
    finally:
        conn.close()


@router.post("/auto-capture", status_code=201)
async def upload_automatic_evidence(
    session_id: int = Form(...),
    event_type: str = Form(...),
    file: UploadFile = File(...),
    current_user=Depends(require_role("student"))
):
    if event_type not in AUTO_CAPTURE_EVENTS:
        raise HTTPException(
            status_code=400,
            detail="Unsupported automatic evidence event"
        )

    content = await read_image_upload(file)
    purge_expired_evidence()
    conn = get_db_connection()
    try:
        session = conn.execute(
            """
            SELECT s.id
            FROM exam_sessions s
            JOIN consent c
              ON c.student_id = s.student_id AND c.exam_id = s.exam_id
            WHERE s.id = ? AND s.student_id = ?
              AND s.status = 'active' AND c.consent_given = 1
              AND c.consent_version = ?
            """,
            (session_id, current_user["id"], CONSENT_VERSION)
        ).fetchone()
        if session is None:
            raise HTTPException(
                status_code=403,
                detail="An active, consented session is required"
            )

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        filename = f"{event_type}-{timestamp}{ALLOWED_TYPES[file.content_type]}"
        evidence_id, stored_filename, expires_at = store_evidence(
            conn, session_id, None, filename, content, file.content_type,
            event_type
        )
        return {
            "message": "Event screenshot captured successfully",
            "evidence_id": evidence_id,
            "session_id": session_id,
            "event_type": event_type,
            "filename": stored_filename,
            "expires_at": expires_at
        }
    finally:
        conn.close()


# Retrieve evidence details for a session
@router.get("/{session_id}")
def get_session_evidence(
    session_id: int,
    current_user=Depends(require_role("examiner", "admin"))
):
    purge_expired_evidence()
    conn = get_db_connection()
    try:
        records = conn.execute(
            """
            SELECT id, session_id, event_id, event_type,
                   original_filename, uploaded_at, expires_at
            FROM evidence
            WHERE session_id = ?
            ORDER BY uploaded_at DESC, id DESC
            """,
            (session_id,)
        ).fetchall()

        return {
            "session_id": session_id,
            "evidence": [dict(row) for row in records]
        }

    finally:
        conn.close()


# Retrieve an individual screenshot
@router.get("/file/{evidence_id}")
def retrieve_evidence_file(
    evidence_id: int,
    current_user=Depends(require_role("examiner", "admin"))
):
    purge_expired_evidence()
    conn = get_db_connection()
    try:
        record = conn.execute(
            """
            SELECT file_path, stored_filename
            FROM evidence
            WHERE id = ?
            """,
            (evidence_id,)
        ).fetchone()

        if record is None:
            raise HTTPException(
                status_code=404,
                detail="Evidence not found"
            )

        file_path = Path(record["file_path"]).resolve()

        if file_path.parent != EVIDENCE_DIR.resolve():
            raise HTTPException(
                status_code=400,
                detail="Invalid evidence path"
            )

        if not file_path.is_file():
            raise HTTPException(
                status_code=404,
                detail="Evidence file is missing"
            )

        return FileResponse(
            path=file_path,
            filename=record["stored_filename"]
        )

    finally:
        conn.close()