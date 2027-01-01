"""Analytics transformations for ExamGuard session and integrity data."""
from __future__ import annotations

from collections import Counter
from typing import Any

import pandas as pd
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler

RISK_LEVELS = ("Low", "Medium", "High")
SCORE_BINS = [0, 20, 40, 60, 80, 100]
SCORE_LABELS = ["0-20", "21-40", "41-60", "61-80", "81-100"]
TIME_BUCKETS = [f"{hour:02d}:00-{(hour + 4) % 24:02d}:00" for hour in range(0, 24, 4)]
CLUSTER_FEATURES = (
    "warning_count",
    "total_events",
    "unique_event_types",
    "duration_minutes",
    "face_presence_ratio",
)


def score_distribution(scores: list[float] | pd.Series) -> dict[str, Any]:
    values = pd.to_numeric(pd.Series(scores), errors="coerce").dropna()
    values = values[(values >= 0) & (values <= 100)]
    counts = pd.cut(
        values,
        bins=SCORE_BINS,
        labels=SCORE_LABELS,
        include_lowest=True,
        right=True,
    ).value_counts(sort=False)
    return {
        "total_scored_sessions": int(len(values)),
        "bins": [
            {"range": label, "count": int(counts.get(label, 0))}
            for label in SCORE_LABELS
        ],
        "average_score": round(float(values.mean()), 2) if len(values) else None,
    }


def risk_distribution(risks: list[str] | pd.Series) -> dict[str, Any]:
    values = pd.Series(risks, dtype="object").dropna().astype(str).str.title()
    counts = values.value_counts()
    total = int(values.isin(RISK_LEVELS).sum())
    return {
        "total_scored_sessions": total,
        "distribution": [
            {
                "risk_level": risk,
                "count": int(counts.get(risk, 0)),
                "percentage": (
                    round(float(counts.get(risk, 0)) * 100 / total, 2)
                    if total
                    else 0.0
                ),
            }
            for risk in RISK_LEVELS
        ],
    }


def build_event_heatmap(events: list[dict[str, Any]]) -> dict[str, Any]:
    frame = pd.DataFrame(events)
    if frame.empty or "occurred_at" not in frame:
        return {"time_buckets": TIME_BUCKETS, "event_types": [], "cells": []}

    frame["occurred_at"] = pd.to_datetime(
        frame["occurred_at"], errors="coerce", utc=True
    )
    frame = frame.dropna(subset=["occurred_at"])
    if frame.empty:
        return {"time_buckets": TIME_BUCKETS, "event_types": [], "cells": []}

    if "event_type" not in frame:
        frame["event_type"] = "unknown"
    frame["event_type"] = frame["event_type"].fillna("unknown").astype(str)
    frame["time_bucket"] = frame["occurred_at"].dt.hour.map(
        lambda hour: TIME_BUCKETS[hour // 4]
    )
    grouped = frame.groupby(["event_type", "time_bucket"]).size().to_dict()
    event_types = sorted(frame["event_type"].unique().tolist())
    cells = [
        {
            "event_type": event_type,
            "time_bucket": bucket,
            "count": int(grouped.get((event_type, bucket), 0)),
        }
        for event_type in event_types
        for bucket in TIME_BUCKETS
    ]
    return {"time_buckets": TIME_BUCKETS, "event_types": event_types, "cells": cells}


def cluster_sessions(sessions: list[dict[str, Any]]) -> dict[str, Any]:
    if not sessions:
        return {
            "algorithm": "K-Means",
            "cluster_count": 0,
            "sessions": [],
            "clusters": [],
            "note": (
                "Cluster IDs describe similarity in session features; "
                "they are not integrity risk labels."
            ),
        }

    frame = pd.DataFrame(sessions).copy()
    for column in CLUSTER_FEATURES[:-1]:
        if column not in frame:
            frame[column] = 0
        frame[column] = (
            pd.to_numeric(frame[column], errors="coerce").fillna(0).clip(lower=0)
        )

    if "face_presence_ratio" not in frame:
        frame["face_presence_ratio"] = pd.NA
    frame["face_presence_ratio"] = pd.to_numeric(
        frame["face_presence_ratio"], errors="coerce"
    ).clip(lower=0, upper=1)
    if frame["face_presence_ratio"].notna().any():
        face_ratio_fill = float(frame["face_presence_ratio"].median())
    else:
        face_ratio_fill = 0.0
    frame["face_presence_ratio"] = frame["face_presence_ratio"].fillna(
        face_ratio_fill
    )

    matrix = frame[list(CLUSTER_FEATURES)].astype(float)
    distinct_count = int(matrix.drop_duplicates().shape[0])
    cluster_count = min(3, len(frame), distinct_count)
    if cluster_count < 2:
        labels = [0] * len(frame)
        cluster_count = 1
    else:
        scaled = StandardScaler().fit_transform(matrix)
        labels = KMeans(
            n_clusters=cluster_count,
            random_state=42,
            n_init=10,
        ).fit_predict(scaled).tolist()

    output_sessions = []
    for index, row in frame.iterrows():
        output_sessions.append(
            {
                "session_id": int(row.get("session_id", index)),
                "exam_id": row.get("exam_id"),
                "cluster_id": int(labels[frame.index.get_loc(index)]),
                "features": {
                    name: round(float(row[name]), 3) for name in CLUSTER_FEATURES
                },
            }
        )

    summaries = [
        {
            "cluster_id": int(cluster_id),
            "session_count": sum(
                item["cluster_id"] == cluster_id for item in output_sessions
            ),
        }
        for cluster_id in sorted(set(labels))
    ]
    return {
        "algorithm": "K-Means",
        "cluster_count": cluster_count,
        "sessions": output_sessions,
        "clusters": summaries,
        "note": (
            "Cluster IDs describe similarity in session features; "
            "they are not integrity risk labels. Missing face-presence values "
            "use the cohort median for clustering only."
        ),
    }


def cohort_risk_profile(rows: list[dict[str, Any]]) -> dict[str, Any]:
    frame = pd.DataFrame(rows)
    if frame.empty:
        return {"cohorts": []}

    cohorts = []
    for exam_id, group in frame.groupby("exam_id", dropna=False):
        risks = risk_distribution(group["risk_level"].tolist())["distribution"]
        cohorts.append(
            {
                "exam_id": int(exam_id) if pd.notna(exam_id) else None,
                "exam_name": (
                    str(group["exam_name"].dropna().iloc[0])
                    if "exam_name" in group and group["exam_name"].notna().any()
                    else None
                ),
                "total_scored_sessions": sum(item["count"] for item in risks),
                "risk_distribution": risks,
            }
        )
    return {"cohorts": cohorts}


def kpi_summary(sessions: list[dict[str, Any]], scored: list[dict[str, Any]]) -> dict[str, Any]:
    total_sessions = len(sessions)
    scored_sessions = len(scored)
    scores = [
        float(row["integrity_score"])
        for row in scored
        if row.get("integrity_score") is not None
    ]
    high_risk_sessions = sum(
        str(row.get("risk_level") or "").strip().lower() == "high"
        for row in scored
    )
    warning_counts = [
        max(0, int(row.get("warning_count") or 0))
        for row in sessions
    ]
    completed_sessions = sum(
        str(row.get("status") or "").strip().lower() == "completed"
        for row in sessions
    )

    return {
        "total_sessions": total_sessions,
        "scored_sessions": scored_sessions,
        "scoring_coverage_percentage": (
            round(scored_sessions * 100 / total_sessions, 2)
            if total_sessions
            else 0.0
        ),
        "average_integrity_score": (
            round(sum(scores) / len(scores), 2) if scores else None
        ),
        "high_risk_percentage": (
            round(high_risk_sessions * 100 / scored_sessions, 2)
            if scored_sessions
            else 0.0
        ),
        "average_warning_count": (
            round(sum(warning_counts) / len(warning_counts), 2)
            if warning_counts
            else 0.0
        ),
        "completed_session_percentage": (
            round(completed_sessions * 100 / total_sessions, 2)
            if total_sessions
            else 0.0
        ),
    }


def _duration_minutes(started_at: Any, ended_at: Any) -> float:
    if not started_at or not ended_at:
        return 0.0
    start = pd.to_datetime(started_at, errors="coerce", utc=True)
    end = pd.to_datetime(ended_at, errors="coerce", utc=True)
    if pd.isna(start) or pd.isna(end) or end < start:
        return 0.0
    return round(float((end - start).total_seconds() / 60), 3)


def _has_table(conn, name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone() is not None


def build_dashboard_payload(
    conn,
    exam_id: int | None = None,
    student_id: int | None = None,
) -> dict[str, Any]:
    conditions, params = [], []
    if exam_id is not None:
        conditions.append("es.exam_id = ?")
        params.append(exam_id)
    if student_id is not None:
        conditions.append("es.student_id = ?")
        params.append(student_id)
    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    # Exams created in the examiner pages live in exam_catalog (exam_store.py);
    # use their names when the older exams table has none.
    if _has_table(conn, "exam_catalog"):
        catalog_join = "LEFT JOIN exam_catalog ec ON ec.id = es.exam_id"
        exam_name = "COALESCE(ex.exam_name, json_extract(ec.data, '$.examName'))"
    else:
        catalog_join = ""
        exam_name = "ex.exam_name"

    session_rows = conn.execute(
        f"""
        SELECT es.id AS session_id, es.exam_id, {exam_name} AS exam_name,
               es.student_id,
               COALESCE(u.full_name, u.username, u.email) AS student_name,
               es.started_at, es.ended_at, es.status, es.warning_count,
               s.integrity_score, s.risk_level,
               CASE WHEN s.total_observations > 0
                    THEN s.face_presence_ratio ELSE NULL END AS face_presence_ratio
        FROM exam_sessions es
        LEFT JOIN integrity_scores s ON s.session_id = es.id
        LEFT JOIN exams ex ON ex.id = es.exam_id
        LEFT JOIN users u ON u.id = es.student_id
        {catalog_join}
        {where}
        ORDER BY es.id
        """,
        params,
    ).fetchall()

    # Every student who has taken a monitored exam, for the examiner's picker.
    # Not narrowed by the current filters, so the examiner can always switch.
    student_options = [
        {
            "student_id": row["student_id"],
            "name": row["name"],
            "email": row["email"],
        }
        for row in conn.execute(
            """
            SELECT DISTINCT es.student_id,
                   COALESCE(u.full_name, u.username, u.email,
                            'Student ' || es.student_id) AS name,
                   u.email
            FROM exam_sessions es
            LEFT JOIN users u ON u.id = es.student_id
            ORDER BY name COLLATE NOCASE
            """
        ).fetchall()
    ]
    sessions = [dict(row) for row in session_rows]
    ids = [row["session_id"] for row in sessions]

    events: list[dict[str, Any]] = []
    if ids:
        placeholders = ",".join("?" for _ in ids)
        events = [
            dict(row)
            for row in conn.execute(
                f"""
                SELECT id, session_id, event_type, occurred_at, duration_seconds
                FROM events
                WHERE session_id IN ({placeholders})
                ORDER BY occurred_at, id
                """,
                ids,
            ).fetchall()
        ]

    event_counts = Counter(event["session_id"] for event in events)
    event_types_by_session: dict[int, set[str]] = {}
    for event in events:
        event_types_by_session.setdefault(event["session_id"], set()).add(
            event.get("event_type") or "unknown"
        )
    for row in sessions:
        row["total_events"] = event_counts.get(row["session_id"], 0)
        row["unique_event_types"] = len(
            event_types_by_session.get(row["session_id"], set())
        )
        row["duration_minutes"] = _duration_minutes(
            row.get("started_at"), row.get("ended_at")
        )

    scored = [row for row in sessions if row.get("integrity_score") is not None]
    exam_options = []
    seen_exam_ids = set()
    for row in sessions:
        if row["exam_id"] not in seen_exam_ids:
            seen_exam_ids.add(row["exam_id"])
            exam_options.append(
                {
                    "exam_id": row["exam_id"],
                    "exam_name": row.get("exam_name")
                    or f"Exam {row['exam_id']}",
                }
            )

    return {
        "data_available": bool(sessions),
        "total_sessions": len(sessions),
        "scored_sessions": len(scored),
        "kpis": kpi_summary(sessions, scored),
        "exams": exam_options,
        "students": student_options,
        "score_distribution": score_distribution(
            [row["integrity_score"] for row in scored]
        ),
        "risk_distribution": risk_distribution(
            [row["risk_level"] for row in scored]
        ),
        "event_heatmap": build_event_heatmap(events),
        "clustering": cluster_sessions(sessions),
        "cohort_risk": cohort_risk_profile(scored),
        "session_scores": [
            {
                "session_id": row["session_id"],
                "exam_id": row["exam_id"],
                "exam_name": row.get("exam_name"),
                "student_id": row.get("student_id"),
                "student_name": row.get("student_name"),
                "integrity_score": row.get("integrity_score"),
                "risk_level": row.get("risk_level"),
                "face_presence_ratio": row.get("face_presence_ratio"),
                "warning_count": row.get("warning_count", 0),
            }
            for row in scored
        ],
        "message": (
            None
            if scored
            else "No P1 integrity scores are available yet. "
            "Calculate scores through the P1 integrity API first."
        ),
    }
