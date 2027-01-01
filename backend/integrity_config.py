# Integrity Scoring Configuration

# Penalty assigned to each suspicious event
EVENT_WEIGHTS = {
    "face_absent": 5,
    "looking_away": 2,
    "tab_switch": 5,
    "window_blur": 3,
    "fullscreen_exit": 5,
    "copy": 4,
    "cut": 4,
    "paste": 4,
    "multiple_faces": 10,
    "camera_off": 10,
    "head_tilt": 2
}

# Weight distribution for final integrity score
EVENT_SCORE_WEIGHT = 0.70
FACE_SCORE_WEIGHT = 0.30

# Risk classification thresholds
RISK_THRESHOLDS = {
    "low": 80,
    "medium": 50
}

# Face detection statuses
FACE_STATUS = {
    "present": "ONE_FACE",
    "absent": "NO_FACE",
    "multiple": "MULTIPLE_FACES"
}

MAX_INTEGRITY_SCORE = 100
MIN_INTEGRITY_SCORE = 0