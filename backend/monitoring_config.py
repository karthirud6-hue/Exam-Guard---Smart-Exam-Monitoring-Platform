# Configurable monitoring thresholds for the rule engine (rule_engine.py).
# Change a number here and restart the backend; no code changes needed.

CONSENT_VERSION = "2026-12-v1"

MONITORING_THRESHOLDS = {
    # Face / eye rules (seconds are the length of one continuous interval)
    "face_absent_seconds": 5,          # face missing longer than this -> high alert
    "multiple_faces_seconds": 2,       # 2+ faces longer than this -> high alert
    "looking_away_seconds": 3,         # looking away longer than this counts...
    "looking_away_occurrences": 3,     # ...and on this occurrence -> medium alert

    # Browser activity rules (alert on this occurrence within one session)
    "tab_switch_count": 2,             # alert on the switch AFTER this many (the 3rd)
    "window_blur_count": 3,            # leaving the exam window, 3rd time -> medium alert
    "fullscreen_exit_count": 3,        # leaving full screen, 3rd time -> medium alert
    "clipboard_count": 2,              # copy/cut/paste combined, 2nd time -> medium alert

    # Head tilt (eye-line angle) held longer than this -> medium alert
    "head_tilt_seconds": 3,
}



# Eye / gaze estimation (gaze_detection.py) on the live webcam stream.
GAZE_SETTINGS = {
    # Pupil position across the eye: 0.0 = left edge, 0.5 = centre, 1.0 = right edge.
    # Until calibrated, "centre" is this value.
    "default_center": 0.5,

    # The first N frames with both eyes visible set each student's own centre
    # (they are looking at the exam when it starts). About 5 s at 2 frames/s.
    "calibration_frames": 10,

    # The calibrated centre is kept inside this range, so a student looking
    # away during calibration can't make every later glance look "centred".
    "center_limits": (0.35, 0.65),

    # Pupil further than this from the centre = looking away (Haar fallback).
    "away_threshold": 0.2,

    # Iris landmarks (B2, eye_landmarks.py, MediaPipe Face Landmarker).
    # Used first; the Haar pupil estimate is the fallback when MediaPipe or
    # the model is missing, or the landmarker misses a frame.
    # Turn off with use_landmarks False or env EXAMGUARD_GAZE_LANDMARKS=0.
    "use_landmarks": True,
    "landmark_model": "models/face_landmarker.task",
    # Iris further than this from the student's centre = looking away
    # (B2's 0.35 / 0.65 limits around 0.5).
    "landmark_away_threshold": 0.15,
    # Up / down: iris between upper lid (0) and lower lid (1).
    "landmark_vertical_threshold": 0.15,
    "vertical_center_limits": (0.3, 0.7),

    # Shorter "looking away" / "eyes not visible" intervals (blinks,
    # detection flicker) are not logged.
    "min_interval_seconds": 1.0,

    # Head tilt: angle of the line through both pupils, compared with the
    # student's own calibrated level (people rarely sit perfectly level).
    "tilt_threshold_degrees": 10,
    "tilt_center_limits": (-8, 8),

    # A second face only counts as another person when eyes are found in it
    # and it is at least this big compared with the main face (filters out
    # background shapes that Haar mistakes for faces).
    "second_face_min_size": 0.35,
}


# Warning limit: the server counts warnings per session and ends the exam
# (status "terminated") when the limit is reached.
WARNING_RULES = {
    # Used when the session was started without its own max_warnings.
    # 0 means "only log, never terminate".
    "default_max_warnings": 3,

    # Several events from one action (e.g. Alt+Tab leaves the window and
    # full screen) count as one warning when they are this close together.
    "merge_window_seconds": 2,

    # Each of these events counts as one warning.
    "counted_events": [
        "tab_switch",
        "window_blur",
        "fullscreen_exit",
        "copy",
        "cut",
        "paste",
        "camera_off",
    ],

    # Face events count as a warning only when the interval lasted this long.
    "face_events": ["face_absent", "multiple_faces", "looking_away", "head_tilt"],
    "face_warning_seconds": 4,
}
