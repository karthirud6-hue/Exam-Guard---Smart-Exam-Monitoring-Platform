from datetime import datetime, timezone

from monitoring_config import MONITORING_THRESHOLDS, WARNING_RULES


CLIPBOARD_EVENTS = ("copy", "cut", "paste")


def _count_events(conn, session_id, event_types, longer_than=None):
    """Count this session's events of the given types (the current one included)."""
    placeholders = ", ".join("?" for _ in event_types)
    sql = f"""
        SELECT COUNT(*) AS total
        FROM events
        WHERE session_id = ?
          AND event_type IN ({placeholders})
    """
    params = [session_id, *event_types]

    if longer_than is not None:
        sql += " AND duration_seconds > ?"
        params.append(longer_than)

    return conn.execute(sql, params).fetchone()["total"]


def _alert(alert_type, severity, message):
    return {
        "alert_type": alert_type,
        "severity": severity,
        "message": message
    }


def check_rules(conn, session_id, event_type, duration_seconds):
    """
    Checks one event against the configured monitoring rules.
    Returns the alerts it triggers (not yet saved).
    """

    t = MONITORING_THRESHOLDS
    alerts = []

    # RULE 1: Face absent for more than 5 seconds
    if (
        event_type == "face_absent"
        and duration_seconds is not None
        and duration_seconds > t["face_absent_seconds"]
    ):
        alerts.append(_alert(
            "face_absent", "high",
            "Face was absent for more than the allowed time."
        ))

    # RULE 2: More than one face in view for more than 2 seconds
    elif (
        event_type == "multiple_faces"
        and duration_seconds is not None
        and duration_seconds > t["multiple_faces_seconds"]
    ):
        alerts.append(_alert(
            "multiple_faces", "high",
            "More than one person was in view of the camera."
        ))

    # RULE 3: Looking away for more than 3 seconds, on the 3rd occasion
    elif (
        event_type == "looking_away"
        and duration_seconds is not None
        and duration_seconds > t["looking_away_seconds"]
    ):
        count = _count_events(
            conn, session_id, ["looking_away"],
            longer_than=t["looking_away_seconds"]
        )

        if count == t["looking_away_occurrences"]:
            alerts.append(_alert(
                "looking_away", "medium",
                "Student looked away more than the allowed limit on three occasions."
            ))

    # RULE 4: More than 2 tab switches (alert on the 3rd)
    elif event_type == "tab_switch":
        count = _count_events(conn, session_id, ["tab_switch"])

        if count == t["tab_switch_count"] + 1:
            alerts.append(_alert(
                "tab_switch", "high",
                "Student switched tabs more than the allowed limit."
            ))

    # RULE 5: Left the exam window repeatedly (3rd time)
    elif event_type == "window_blur":
        count = _count_events(conn, session_id, ["window_blur"])

        if count == t["window_blur_count"]:
            alerts.append(_alert(
                "window_blur", "medium",
                "Student left the exam window repeatedly."
            ))

    # RULE 6: Left full screen repeatedly (3rd time)
    elif event_type == "fullscreen_exit":
        count = _count_events(conn, session_id, ["fullscreen_exit"])

        if count == t["fullscreen_exit_count"]:
            alerts.append(_alert(
                "fullscreen_exit", "medium",
                "Student left full screen repeatedly."
            ))

    # RULE 7: Repeated copy / cut / paste attempts (2nd attempt)
    elif event_type in CLIPBOARD_EVENTS:
        count = _count_events(conn, session_id, list(CLIPBOARD_EVENTS))

        if count == t["clipboard_count"]:
            alerts.append(_alert(
                "clipboard", "medium",
                "Student repeatedly tried to copy or paste."
            ))

    # RULE 8: Camera stopped or was denied during the exam
    elif event_type == "camera_off":
        alerts.append(_alert(
            "camera_off", "high",
            "The student's camera stopped or was unavailable during the exam."
        ))

    # RULE 9: Head held tilted sideways (eye-line angle) for more than 3 seconds
    elif (
        event_type == "head_tilt"
        and duration_seconds is not None
        and duration_seconds > t["head_tilt_seconds"]
    ):
        alerts.append(_alert(
            "head_tilt", "medium",
            "Student kept their head tilted sideways for longer than allowed."
        ))

    return alerts


def _counts_as_warning(event_type, duration_seconds):
    if event_type in WARNING_RULES["counted_events"]:
        return True

    if event_type in WARNING_RULES["face_events"]:
        return (
            duration_seconds is not None
            and duration_seconds >= WARNING_RULES["face_warning_seconds"]
        )

    return False


def _parse_time(value):
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def apply_warning(conn, session_id, event_type, duration_seconds):
    """
    Counts the event toward the session's warning limit.
    Ends the session (status 'terminated') when the limit is reached.
    """

    session = conn.execute(
        """
        SELECT status, warning_count, max_warnings, last_warning_at
        FROM exam_sessions
        WHERE id = ?
        """,
        (session_id,)
    ).fetchone()

    result = {
        "warning_counted": False,
        "warning_count": session["warning_count"] if session else 0,
        "max_warnings": session["max_warnings"] if session else 0,
        "session_terminated": False
    }

    if (
        session is None
        or session["status"] != "active"
        or not _counts_as_warning(event_type, duration_seconds)
    ):
        return result

    now = datetime.now(timezone.utc)
    last = _parse_time(session["last_warning_at"])

    # One action often produces two events; count them once.
    if last and (now - last).total_seconds() < WARNING_RULES["merge_window_seconds"]:
        return result

    count = session["warning_count"] + 1
    limit = session["max_warnings"]
    terminated = limit > 0 and count >= limit

    if terminated:
        conn.execute(
            """
            UPDATE exam_sessions
            SET warning_count = ?,
                last_warning_at = ?,
                status = 'terminated',
                ended_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (count, now.isoformat(), session_id)
        )
    else:
        conn.execute(
            """
            UPDATE exam_sessions
            SET warning_count = ?,
                last_warning_at = ?
            WHERE id = ?
            """,
            (count, now.isoformat(), session_id)
        )

    result.update({
        "warning_counted": True,
        "warning_count": count,
        "session_terminated": terminated
    })

    return result


def process_event(
    conn,
    session_id,
    event_id,
    event_type,
    duration_seconds
):
    """
    Runs the rules and the warning limit for one stored event, saves any
    alerts, and returns:
      {alerts, warning_counted, warning_count, max_warnings, session_terminated}
    The caller commits the transaction.
    """

    alerts = check_rules(conn, session_id, event_type, duration_seconds)
    warning = apply_warning(conn, session_id, event_type, duration_seconds)

    if warning["session_terminated"]:
        alerts.append(_alert(
            "warning_limit", "high",
            f"Warning limit reached ({warning['warning_count']} of "
            f"{warning['max_warnings']}); the exam was ended automatically."
        ))

    for alert in alerts:
        conn.execute(
            """
            INSERT INTO alerts (
                session_id,
                event_id,
                alert_type,
                severity,
                message
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                session_id,
                event_id,
                alert["alert_type"],
                alert["severity"],
                alert["message"]
            )
        )

    return {"alerts": alerts, **warning}


def evaluate_event(
    conn,
    session_id,
    event_id,
    event_type,
    duration_seconds
):
    """
    Checks an event against configured monitoring rules.
    Creates an alert when a threshold is crossed.
    (Kept for compatibility; returns only the alerts.)
    """
    return process_event(
        conn, session_id, event_id, event_type, duration_seconds
    )["alerts"]
