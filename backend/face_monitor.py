
from face_detection import process_frame_bytes
from face_tracking import FaceAbsenceTracker, GazeTracker, HeadTiltTracker
from gaze_detection import (
    GazeCalibration,
    classify_gaze,
    classify_tilt,
    LOOKING_AWAY,
    EYES_NOT_VISIBLE,
    TILTED,
)
from monitoring_config import GAZE_SETTINGS
from eye_landmarks import create_iris_gaze


class FaceMonitor:
    """
    Per-connection monitor: face presence + eye gaze for one student.
    Each frame can close an interval, returned in "events".

    Gaze comes from B2's iris landmarks (MediaPipe) when available, with the
    Haar pupil estimate as fallback. Each source keeps its own calibration,
    because their "centre" values differ.
    """

    def __init__(self, use_landmarks=True):
        self.tracker = FaceAbsenceTracker()
        self.gaze_tracker = GazeTracker(
            min_seconds=GAZE_SETTINGS["min_interval_seconds"]
        )
        self.tilt_tracker = HeadTiltTracker(
            min_seconds=GAZE_SETTINGS["min_interval_seconds"]
        )
        self.calibrations = {
            "landmarks": GazeCalibration(),
            "haar": GazeCalibration(),
        }
        self.iris = create_iris_gaze() if use_landmarks else None

    @property
    def calibration(self):
        """The calibration of the main gaze source."""
        return self.calibrations["landmarks" if self.iris else "haar"]

    @property
    def gaze_source(self):
        return "landmarks" if self.iris else "haar"

    def close(self):
        if self.iris is not None:
            self.iris.close()
            self.iris = None

    def process_frame(self, frame_bytes):
        detection = process_frame_bytes(frame_bytes, self.iris)
        status = detection["status"]
        gaze = detection.get("gaze")

        events = []

        face_event = self.tracker.update(status)
        if face_event:
            events.append(face_event)

        # Gaze and tilt only mean something when exactly one face is in
        # view; otherwise the face rules above already apply.
        one_face = status == "ONE_FACE" and gaze is not None

        calibration = None
        if one_face:
            calibration = self.calibrations[gaze.get("source", "haar")]
            calibration.add(gaze)

        # Head tilt: angle of the eye line vs this student's own level.
        # Only measurable when both eyes are located.
        tilt_status, tilt_direction, tilt_angle = (None, None, None)
        if one_face:
            tilt_status, tilt_direction, tilt_angle = classify_tilt(
                gaze, calibration.tilt_level
            )

        # Gaze. While the head is tilted the pupils shift inside the upright
        # eye boxes, so the gaze reading is unreliable: report the tilt only,
        # instead of flagging the same moment twice.
        gaze_status = None
        direction = None

        if one_face and tilt_status != TILTED:
            gaze_status, direction = classify_gaze(
                gaze, calibration.center, calibration.v_center
            )

        if gaze_status in (LOOKING_AWAY, EYES_NOT_VISIBLE):
            reason = "eyes_not_visible" if gaze_status == EYES_NOT_VISIBLE else "looked_" + direction
            gaze_event = self.gaze_tracker.update("AWAY", reason)
        else:
            gaze_event = self.gaze_tracker.update(None)

        if gaze_event:
            events.append(gaze_event)

        if tilt_status == TILTED:
            tilt_event = self.tilt_tracker.update(
                "TILTED", "tilted_" + tilt_direction, tilt_angle
            )
        elif (
            tilt_status is None
            and status == "ONE_FACE"
            and self.tilt_tracker.state is not None
        ):
            # Face still there but the tilt can't be measured this frame
            # (e.g. one pupil missed): keep the open interval instead of
            # splitting it. If the face itself is gone, the interval closes
            # and the face rules take over.
            tilt_event = None
        else:
            tilt_event = self.tilt_tracker.update(None)

        if tilt_event:
            events.append(tilt_event)

        return {
            "face_count": detection["face_count"],
            "face_status": status,
            "faces": detection["faces"],
            "gaze_status": gaze_status,
            "gaze_direction": direction,
            "gaze_ratio": gaze.get("ratio") if gaze else None,
            "gaze_vertical_ratio": gaze.get("v_ratio") if gaze else None,
            "gaze_source": gaze.get("source") if gaze else None,
            "gaze_calibrated": (
                calibration.calibrated if calibration else self.calibration.calibrated
            ),
            "tilt_status": tilt_status,
            "tilt_direction": tilt_direction,
            "tilt_angle": tilt_angle,
            # First closed interval (kept for older callers) and all of them
            "event": events[0] if events else None,
            "events": events
        }

    def finish(self):
        """
        Close any unfinished intervals (face and gaze).
        """
        return [
            e for e in (
                self.tracker.finish(),
                self.gaze_tracker.finish(),
                self.tilt_tracker.finish()
            )
            if e
        ]
