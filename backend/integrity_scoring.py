import math

from integrity_config import (
    EVENT_WEIGHTS,
    RISK_THRESHOLDS,
    EVENT_SCORE_WEIGHT,
    FACE_SCORE_WEIGHT,
    MAX_INTEGRITY_SCORE,
    MIN_INTEGRITY_SCORE
)


def calculate_face_presence_ratio(face_present, total_observations):

    if (
        isinstance(face_present, bool)
        or isinstance(total_observations, bool)
        or not isinstance(face_present, int)
        or not isinstance(total_observations, int)
        or total_observations < 0
        or face_present < 0
    ):
        raise ValueError("Invalid face observation counts")

    if face_present > total_observations:
        raise ValueError("Invalid face observation counts")

    if total_observations == 0:
        return 0.0

    return round(face_present / total_observations, 4)


def calculate_weighted_penalty(events):

    if not isinstance(events, (list, tuple)):
        raise ValueError("Events must be a list or tuple")

    total_penalty = 0

    for event in events:

        if not isinstance(event, dict):
            raise ValueError("Each event must be a dictionary")

        event_type = event.get("event_type", "")

        if not isinstance(event_type, str):
            raise ValueError("Event type must be a string")

        event_type = event_type.lower()

        weight = EVENT_WEIGHTS.get(event_type, 0)

        total_penalty += weight

    return total_penalty


def calculate_event_score(events):

    penalty = calculate_weighted_penalty(events)

    score = MAX_INTEGRITY_SCORE - penalty

    return max(
        MIN_INTEGRITY_SCORE,
        min(MAX_INTEGRITY_SCORE, score)
    )


def calculate_integrity_score(events, face_ratio):

    if (
        isinstance(face_ratio, bool)
        or not isinstance(face_ratio, (int, float))
        or not math.isfinite(face_ratio)
        or not 0 <= face_ratio <= 1
    ):
        raise ValueError(
            "Face ratio must be a finite number between 0 and 1"
        )

    event_score = calculate_event_score(events)

    face_score = face_ratio * MAX_INTEGRITY_SCORE

    final_score = (
        event_score * EVENT_SCORE_WEIGHT
        + face_score * FACE_SCORE_WEIGHT
    )

    return round(
        max(
            MIN_INTEGRITY_SCORE,
            min(MAX_INTEGRITY_SCORE, final_score)
        ),
        2
    )


def classify_risk(score):

    if (
        isinstance(score, bool)
        or not isinstance(score, (int, float))
        or not math.isfinite(score)
        or not MIN_INTEGRITY_SCORE <= score <= MAX_INTEGRITY_SCORE
    ):
        raise ValueError(
            "Integrity score must be a finite number between 0 and 100"
        )

    if score >= RISK_THRESHOLDS["low"]:
        return "Low"

    elif score >= RISK_THRESHOLDS["medium"]:
        return "Medium"

    else:
        return "High"


def calculate_session_integrity(
    events,
    face_present,
    total_observations
):

    face_ratio = calculate_face_presence_ratio(
        face_present,
        total_observations
    )

    event_score = calculate_event_score(events)

    if total_observations == 0:
        final_score = event_score

    else:
        final_score = calculate_integrity_score(
            events,
            face_ratio
        )

    risk = classify_risk(final_score)

    return {
        "integrity_score": final_score,
        "total_penalty": calculate_weighted_penalty(events),
        "face_present": face_present,
        "total_observations": total_observations,
        "face_presence_ratio": face_ratio,
        "risk_level": risk,
        "total_events": len(events)
    }