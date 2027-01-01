
from datetime import datetime, timezone
import time


class IntervalTracker:
    """
    Turns per-frame states into intervals.

    `states` maps each tracked state to the event it produces. When the state
    changes, the interval that just ended is returned as an event with start
    time, end time and duration. Intervals shorter than min_seconds (a single
    flickering frame) are dropped. An optional `reason` given when an interval
    starts is included in its event.
    """

    states = {}

    def __init__(self, min_seconds=1.0):
        self.min_seconds = min_seconds
        self.state = None
        self.reason = None
        self.peak = None
        self.started_at = None
        self.started_monotonic = None

    def update(self, state, reason=None, value=None):
        """
        `value` (optional) is a per-frame measurement such as the tilt angle;
        the largest one seen during the interval is reported as `peak_value`.
        """
        tracked = state if state in self.states else None

        if tracked == self.state:
            if tracked is not None and value is not None:
                if self.peak is None or abs(value) > abs(self.peak):
                    self.peak = value
            return None

        # The state changed: close the previous interval (if any)...
        event = self.finish()

        # ...and start a new one when the new state is tracked.
        if tracked is not None:
            self.state = tracked
            self.reason = reason
            self.peak = value
            self.started_at = datetime.now(timezone.utc).isoformat()
            self.started_monotonic = time.monotonic()

        return event

    def finish(self):
        """
        Close the open interval, e.g. when monitoring ends.
        """
        if self.state is None:
            return None

        current_time = datetime.now(timezone.utc).isoformat()
        duration = time.monotonic() - self.started_monotonic

        event = None

        if duration >= self.min_seconds:
            event = {
                "event": self.states[self.state],
                "start_time": self.started_at,
                "end_time": current_time,
                "duration_seconds": round(duration, 2)
            }
            if self.reason:
                event["reason"] = self.reason
            if self.peak is not None:
                event["peak_value"] = self.peak

        self.state = None
        self.reason = None
        self.peak = None
        self.started_at = None
        self.started_monotonic = None

        return event


class FaceAbsenceTracker(IntervalTracker):
    """
    Tracks "no face" (event: face_absent) and "more than one face"
    (event: multiple_faces).
    """

    states = {
        "NO_FACE": "face_absent",
        "MULTIPLE_FACES": "multiple_faces",
    }

    def __init__(self, min_absence_seconds=1.0):
        super().__init__(min_seconds=min_absence_seconds)


class GazeTracker(IntervalTracker):
    """
    Tracks the student looking away (event: looking_away), whether the eyes
    are turned to one side or not visible at all.
    """

    states = {
        "AWAY": "looking_away",
    }


class HeadTiltTracker(IntervalTracker):
    """
    Tracks the head held tilted sideways (event: head_tilt), measured from
    the angle of the line through both pupils.
    """

    states = {
        "TILTED": "head_tilt",
    }


# Kept for code that imported the old constant
TRACKED_STATES = FaceAbsenceTracker.states
