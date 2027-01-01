
import os
import sqlite3
from pathlib import Path


# Always use the backend directory unless a custom path is configured.
BASE_DIR = Path(__file__).resolve().parent

configured_db_path = os.getenv("EXAMGUARD_DB_PATH")

if configured_db_path:
    DB_PATH = Path(configured_db_path)
    if not DB_PATH.is_absolute():
        DB_PATH = BASE_DIR / DB_PATH
else:
    DB_PATH = BASE_DIR / "examguard.db"


def get_db_connection():
    """Create and return a SQLite database connection."""
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def create_users_table():
    """Create the users table and safely add missing columns."""
    conn = get_db_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT,
                full_name TEXT,
                email TEXT,
                phone_number TEXT,
                password TEXT NOT NULL,
                role TEXT NOT NULL,
                is_verified INTEGER NOT NULL DEFAULT 0
            )
        """)

        existing_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(users)").fetchall()
        }

        required_columns = {
            "username": "TEXT",
            "full_name": "TEXT",
            "email": "TEXT",
            "phone_number": "TEXT",
            "is_verified": "INTEGER NOT NULL DEFAULT 0"
        }

        for column_name, column_type in required_columns.items():
            if column_name not in existing_columns:
                conn.execute(
                    f"ALTER TABLE users ADD COLUMN {column_name} {column_type}"
                )

        # Unique indexes preserve compatibility with existing table layouts.
        conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email
            ON users(email)
            WHERE email IS NOT NULL
        """)

        conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username
            ON users(username)
            WHERE username IS NOT NULL
        """)

        conn.commit()

    finally:
        conn.close()


def create_email_otps_table():
    """Store hashed email verification OTPs and their expiry information."""
    conn = get_db_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS email_otps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE NOT NULL,
                otp_hash TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                last_sent_at TEXT NOT NULL
            )
        """)

        conn.commit()

    finally:
        conn.close()


def create_login_attempts_table():
    """Track failed login attempts and account lockout information."""
    conn = get_db_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS login_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                identifier TEXT UNIQUE NOT NULL,
                failed_attempts INTEGER NOT NULL DEFAULT 0,
                locked_until TEXT,
                last_attempt TEXT
            )
        """)

        conn.commit()

    finally:
        conn.close()


def create_consent_table():
    """Store student consent for examination monitoring."""
    conn = get_db_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS consent (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                exam_id INTEGER NOT NULL,
                consent_given INTEGER NOT NULL
                    CHECK(consent_given IN (0, 1)),
                consent_version TEXT NOT NULL DEFAULT '2026-11-v1',
                consent_time TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (student_id)
                    REFERENCES users(id)
                    ON DELETE CASCADE,
                UNIQUE(student_id, exam_id)
            )
        """)

        existing_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(consent)").fetchall()
        }
        if "consent_version" not in existing_columns:
            conn.execute(
                "ALTER TABLE consent ADD COLUMN consent_version "
                "TEXT NOT NULL DEFAULT '2026-11-v1'"
            )

        conn.commit()

    finally:
        conn.close()


def create_exam_sessions_table():
    """Store individual student examination sessions."""
    conn = get_db_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS exam_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                exam_id INTEGER NOT NULL,
                started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                ended_at TEXT,
                status TEXT NOT NULL DEFAULT 'active'
                    CHECK(status IN ('active', 'completed', 'terminated')),
                warning_count INTEGER NOT NULL DEFAULT 0,
                max_warnings INTEGER NOT NULL DEFAULT 3,
                last_warning_at TEXT,
                FOREIGN KEY (student_id)
                    REFERENCES users(id)
                    ON DELETE CASCADE
            )
        """)

        # Add the warning-limit columns to databases created before them.
        existing_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(exam_sessions)").fetchall()
        }

        warning_columns = {
            "warning_count": "INTEGER NOT NULL DEFAULT 0",
            "max_warnings": "INTEGER NOT NULL DEFAULT 3",
            "last_warning_at": "TEXT"
        }

        for column_name, column_type in warning_columns.items():
            if column_name not in existing_columns:
                conn.execute(
                    f"ALTER TABLE exam_sessions ADD COLUMN {column_name} {column_type}"
                )

        conn.commit()

    finally:
        conn.close()


def create_events_table():
    """Store monitoring events generated during examination sessions."""
    conn = get_db_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                description TEXT,
                occurred_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                duration_seconds REAL,
                metadata TEXT,
                FOREIGN KEY (session_id)
                    REFERENCES exam_sessions(id)
                    ON DELETE CASCADE
            )
        """)

        conn.commit()

    finally:
        conn.close()


def create_alerts_table():
    """Store alerts generated by the examination monitoring rule engine."""
    conn = get_db_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                event_id INTEGER,
                alert_type TEXT NOT NULL,
                severity TEXT NOT NULL
                    CHECK(severity IN ('low', 'medium', 'high')),
                message TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                status TEXT NOT NULL DEFAULT 'new'
                    CHECK(status IN ('new', 'reviewed', 'dismissed')),
                FOREIGN KEY (session_id)
                    REFERENCES exam_sessions(id)
                    ON DELETE CASCADE,
                FOREIGN KEY (event_id)
                    REFERENCES events(id)
                    ON DELETE SET NULL
            )
        """)

        conn.commit()

    finally:
        conn.close()


def create_exams_table():
    """Store examinations created by examiners."""
    conn = get_db_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS exams (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exam_name TEXT NOT NULL,
                subject TEXT NOT NULL,
                exam_date TEXT NOT NULL,
                start_time TEXT NOT NULL,
                duration INTEGER NOT NULL,
                total_marks INTEGER NOT NULL,
                total_questions INTEGER NOT NULL,
                created_by INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (created_by)
                    REFERENCES users(id) ON DELETE CASCADE
            )
        """)

        conn.commit()

    finally:
        conn.close()


def create_integrity_scores_table():
    """Store calculated integrity scores for each examination session."""
    conn = get_db_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS integrity_scores (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL UNIQUE,
                integrity_score REAL NOT NULL
                    CHECK(integrity_score >= 0 AND integrity_score <= 100),
                total_penalty REAL NOT NULL DEFAULT 0,
                face_present INTEGER NOT NULL DEFAULT 0,
                total_observations INTEGER NOT NULL DEFAULT 0,
                face_presence_ratio REAL NOT NULL DEFAULT 0,
                risk_level TEXT NOT NULL
                    CHECK(risk_level IN ('Low', 'Medium', 'High')),
                calculated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (session_id)
                    REFERENCES exam_sessions(id)
                    ON DELETE CASCADE
            )
        """)
        conn.commit()
    finally:
        conn.close()


def create_face_observations_table():
    """Store face detection observations for integrity scoring."""
    conn = get_db_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS face_observations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                face_count INTEGER NOT NULL DEFAULT 0
                    CHECK(face_count >= 0),
                observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (session_id)
                    REFERENCES exam_sessions(id)
                    ON DELETE CASCADE
            )
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_face_observations_session
            ON face_observations(session_id)
        """)

        conn.commit()
    finally:
        conn.close()



def initialize_database():
    """Initialize all required ExamGuard database tables."""
    create_users_table()
    create_exams_table()
    create_email_otps_table()
    create_login_attempts_table()
    create_consent_table()
    create_exam_sessions_table()
    create_events_table()
    create_alerts_table()
    create_integrity_scores_table()
    create_face_observations_table()

# Initialize the database when this module is imported.
initialize_database()
