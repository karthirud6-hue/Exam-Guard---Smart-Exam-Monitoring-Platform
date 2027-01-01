from analytics_service import (
    build_event_heatmap,
    cluster_sessions,
    cohort_risk_profile,
    kpi_summary,
    risk_distribution,
    score_distribution,
)
from conftest import auth
from database import get_db_connection


def test_score_distribution_includes_all_ranges_and_ignores_invalid_values():
    result = score_distribution([0, 20, 21, 40, 41, 60, 61, 80, 81, 100, -1, 101, "bad"])

    assert result["total_scored_sessions"] == 10
    assert [item["count"] for item in result["bins"]] == [2, 2, 2, 2, 2]
    assert result["average_score"] == 50.4


def test_empty_score_distribution_has_zero_bins_and_no_average():
    result = score_distribution([None, "invalid", -1, 101])

    assert result["total_scored_sessions"] == 0
    assert result["average_score"] is None
    assert [item["count"] for item in result["bins"]] == [0, 0, 0, 0, 0]


def test_risk_distribution_has_all_levels_and_ignores_unknown_values():
    result = risk_distribution(["Low", "low", "Medium", "High", "unknown", None])

    assert result["total_scored_sessions"] == 4
    assert [item["count"] for item in result["distribution"]] == [2, 1, 1]


def test_event_heatmap_groups_events_by_four_hour_utc_bucket():
    result = build_event_heatmap(
        [
            {"event_type": "tab_switch", "occurred_at": "2026-12-10T01:30:00Z"},
            {"event_type": "tab_switch", "occurred_at": "2026-12-10T03:30:00Z"},
            {"event_type": "camera_off", "occurred_at": "2026-12-10T09:00:00Z"},
        ]
    )
    cells = {
        (item["event_type"], item["time_bucket"]): item["count"]
        for item in result["cells"]
    }

    assert cells[("tab_switch", "00:00-04:00")] == 2
    assert cells[("camera_off", "08:00-12:00")] == 1


def test_event_heatmap_ignores_invalid_timestamps():
    result = build_event_heatmap(
        [{"event_type": "copy", "occurred_at": "not-a-timestamp"}]
    )

    assert result["event_types"] == []
    assert result["cells"] == []


def test_kmeans_clusters_sessions_and_does_not_treat_missing_face_data_as_zero():
    result = cluster_sessions(
        [
            {
                "session_id": 1,
                "warning_count": 0,
                "total_events": 0,
                "unique_event_types": 0,
                "duration_minutes": 30,
                "face_presence_ratio": 1,
            },
            {
                "session_id": 2,
                "warning_count": 8,
                "total_events": 10,
                "unique_event_types": 4,
                "duration_minutes": 30,
                "face_presence_ratio": 0.5,
            },
            {
                "session_id": 3,
                "warning_count": 7,
                "total_events": 9,
                "unique_event_types": 4,
                "duration_minutes": 25,
                "face_presence_ratio": None,
            },
        ]
    )

    assert result["algorithm"] == "K-Means"
    assert len(result["sessions"]) == 3
    assert result["sessions"][2]["features"]["face_presence_ratio"] == 0.75
    assert "not integrity risk labels" in result["note"]


def test_kmeans_handles_empty_and_identical_sessions():
    empty = cluster_sessions([])
    identical = cluster_sessions(
        [{"session_id": 1}, {"session_id": 2}]
    )

    assert empty["cluster_count"] == 0
    assert identical["cluster_count"] == 1
    assert [item["cluster_id"] for item in identical["sessions"]] == [0, 0]


def test_cohort_risk_profile_groups_by_exam():
    result = cohort_risk_profile(
        [
            {"exam_id": 1, "exam_name": "Math", "risk_level": "Low"},
            {"exam_id": 1, "exam_name": "Math", "risk_level": "High"},
            {"exam_id": 2, "exam_name": "Science", "risk_level": "Medium"},
        ]
    )

    assert len(result["cohorts"]) == 2
    assert result["cohorts"][0]["total_scored_sessions"] == 2


def test_kpi_summary_calculates_dashboard_metrics():
    sessions = [
        {"status": "completed", "warning_count": 2, "integrity_score": 80, "risk_level": "Low"},
        {"status": "active", "warning_count": 4, "integrity_score": 60, "risk_level": "High"},
        {"status": "completed", "warning_count": 0, "integrity_score": None, "risk_level": None},
    ]
    scored = [sessions[0], sessions[1]]

    result = kpi_summary(sessions, scored)

    assert result["total_sessions"] == 3
    assert result["scored_sessions"] == 2
    assert result["scoring_coverage_percentage"] == 66.67
    assert result["average_integrity_score"] == 70.0
    assert result["high_risk_percentage"] == 50.0
    assert result["average_warning_count"] == 2.0
    assert result["completed_session_percentage"] == 66.67


def test_analytics_dashboard_uses_stored_integrity_scores_and_filters_exam(
    client, tokens, new_session
):
    session_id = new_session()
    conn = get_db_connection()
    try:
        session = conn.execute(
            "SELECT exam_id FROM exam_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        conn.execute(
            """
            INSERT INTO integrity_scores (
                session_id, integrity_score, total_penalty, face_present,
                total_observations, face_presence_ratio, risk_level
            )
            VALUES (?, 87.5, 5, 1, 2, 0.5, 'Low')
            """,
            (session_id,),
        )
        conn.execute(
            """
            INSERT INTO events (session_id, event_type, occurred_at)
            VALUES (?, 'tab_switch', '2026-12-10T01:30:00Z')
            """,
            (session_id,),
        )
        conn.commit()
        exam_id = session["exam_id"]
    finally:
        conn.close()

    headers = auth(tokens["examiner"])
    response = client.get("/analytics/dashboard", headers=headers)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total_sessions"] >= 1
    assert payload["scored_sessions"] >= 1
    assert any(item["session_id"] == session_id for item in payload["session_scores"])
    assert any(item["exam_id"] == exam_id for item in payload["exams"])
    assert any(cell["count"] for cell in payload["event_heatmap"]["cells"])

    filtered = client.get(
        f"/analytics/dashboard?exam_id={exam_id}",
        headers=headers,
    )
    assert filtered.status_code == 200, filtered.text
    assert filtered.json()["total_sessions"] == 1
    assert filtered.json()["scored_sessions"] == 1
    assert filtered.json()["score_distribution"]["average_score"] == 87.5


def test_analytics_marks_missing_face_observations_as_unavailable(
    client, tokens, new_session
):
    session_id = new_session()
    headers = auth(tokens["examiner"])
    calculated = client.post(
        f"/integrity/sessions/{session_id}/calculate",
        headers=headers,
    )

    assert calculated.status_code == 200, calculated.text
    response = client.get(
        f"/analytics/dashboard?exam_id={calculated.json()['exam_id']}",
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["session_scores"][0]["face_presence_ratio"] is None


def test_analytics_is_restricted_to_examiner_and_admin(client, tokens):
    student_response = client.get(
        "/analytics/dashboard",
        headers=auth(tokens["student"]),
    )
    admin_response = client.get(
        "/analytics/overview",
        headers=auth(tokens["admin"]),
    )

    assert student_response.status_code == 403
    assert admin_response.status_code == 200


def test_analytics_filters_kpis_by_student(client, tokens, new_session):
    first = new_session(student="student")
    second = new_session(student="student2")
    conn = get_db_connection()
    try:
        for session_id, score, risk in ((first, 90.0, "Low"), (second, 40.0, "High")):
            conn.execute(
                """
                INSERT INTO integrity_scores (
                    session_id, integrity_score, total_penalty, face_present,
                    total_observations, face_presence_ratio, risk_level
                )
                VALUES (?, ?, 0, 1, 1, 1.0, ?)
                """,
                (session_id, score, risk),
            )
        conn.commit()
        ids = {
            row["username"]: row["id"]
            for row in conn.execute(
                "SELECT id, username FROM users WHERE username IN ('test_student', 'test_student2')"
            )
        }
    finally:
        conn.close()

    headers = auth(tokens["examiner"])
    everyone = client.get("/analytics/dashboard", headers=headers).json()
    listed = {item["student_id"] for item in everyone["students"]}
    assert {ids["test_student"], ids["test_student2"]} <= listed

    for username, session_id, score, high_risk in (
        ("test_student", first, 90.0, 0.0),
        ("test_student2", second, 40.0, 100.0),
    ):
        response = client.get(
            f"/analytics/dashboard?student_id={ids[username]}", headers=headers
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        sessions = {item["session_id"] for item in payload["session_scores"]}
        assert session_id in sessions
        assert all(item["student_id"] == ids[username] for item in payload["session_scores"])
        assert all(item["student_name"] == username for item in payload["session_scores"])
        # Only this student's own sessions count towards the KPIs.
        own_scores = [item["integrity_score"] for item in payload["session_scores"]]
        assert payload["kpis"]["average_integrity_score"] == round(sum(own_scores) / len(own_scores), 2)
        assert score in own_scores
        if own_scores == [score]:
            assert payload["kpis"]["high_risk_percentage"] == high_risk
        # The picker still lists every student while one is selected.
        assert {ids["test_student"], ids["test_student2"]} <= {
            item["student_id"] for item in payload["students"]
        }

    both = client.get(
        f"/analytics/dashboard?student_id={ids['test_student']}&exam_id=999999999",
        headers=headers,
    ).json()
    assert both["total_sessions"] == 0
