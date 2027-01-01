import sqlite3
from pathlib import Path
from datetime import datetime, timezone

DB_PATH = Path(__file__).resolve().parent / "reports.db"


def initialize_report_db():
    with sqlite3.connect(DB_PATH) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS ai_integrity_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                student TEXT,
                integrity_score REAL,
                risk_level TEXT,
                report_text TEXT NOT NULL,
                generated_at TEXT NOT NULL
            )
        """)


def save_report(session_data, report_text):
    initialize_report_db()

    with sqlite3.connect(DB_PATH) as connection:
        connection.execute("""
            INSERT INTO ai_integrity_reports (
                session_id,
                student,
                integrity_score,
                risk_level,
                report_text,
                generated_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            str(session_data.get("session_id")),
            session_data.get("student"),
            session_data.get("integrity_score"),
            session_data.get("risk_level"),
            report_text,
            datetime.now(timezone.utc).isoformat()
        ))


def get_all_reports():
    initialize_report_db()

    with sqlite3.connect(DB_PATH) as connection:
        connection.row_factory = sqlite3.Row

        reports = connection.execute("""
            SELECT * FROM ai_integrity_reports
            ORDER BY id DESC
        """).fetchall()

        return [dict(report) for report in reports]