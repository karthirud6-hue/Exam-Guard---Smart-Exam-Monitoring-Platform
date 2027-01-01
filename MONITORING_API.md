# Monitoring and Analytics API (Milestones 2–3)

This is how the frontend (`frontend/monitoring.js`) talks to the backend (`backend/monitoring.py`, `backend/face_ws.py`).
Everything is also stored in the browser's localStorage. When the backend is not running, the app keeps working and the examiner page shows this browser's data.

The frontend detects the backend with `GET /monitoring/health`.
All HTTP calls send `Authorization: Bearer <JWT>` (the login token). Sessions and exams use **integer IDs**.

## Flow for one exam attempt

1. **Consent page.** `POST /monitoring/consent` with `{exam_id, consent_given}`. The page waits for this before continuing.
2. **Start Exam.** `POST /monitoring/sessions/start?exam_id=…` returns `session_id`. It fails with 403 without consent. If the student already has an active session for that exam (for example after a refresh), the same session is returned with `resumed: true`.
3. **During the exam.**
   - Each event goes to `POST /monitoring/events`.
   - Webcam frames go over the WebSocket.
   - After the face warning threshold, the browser saves one still image for `face_absent` or `looking_away` and uploads it to the active session. Evidence is retained for 7 days.
   - Calls are sent one at a time, in order.
4. **Submit.** `POST /monitoring/sessions/{id}/end?terminated=true|false`. The session status becomes `completed`, or `terminated` when the warning limit auto-submitted the exam.

## Endpoints

| Method & path | Who | Notes |
|---|---|---|
| `GET /monitoring/health` | anyone | 200 = monitoring API is live |
| `POST /monitoring/consent` | student | `{exam_id, consent_given, consent_version}`; the current version is required to start sessions and save evidence |
| `POST /monitoring/sessions/start?exam_id=&max_warnings=` | student | needs consent; `max_warnings` is the exam's warning limit (optional, default 3, 0 = log only); resumes an active session together with its warning count |
| `POST /monitoring/sessions/{id}/end?terminated=` | student | own active session only |
| `POST /monitoring/events` | student | `{session_id, event_type, description, duration_seconds, metadata}`; runs the rule engine and returns `alerts_generated`, `warning_counted`, `warning_count`, `max_warnings` and `session_terminated` |
| `POST /evidence/auto-capture` | student | Multipart `session_id`, `event_type` (`face_absent` or `looking_away`), and a still image; only the student's own active, consented session is accepted |
| `GET /evidence/{session_id}` | examiner, admin | Session evidence metadata, including expiry time |
| `GET /evidence/file/{evidence_id}` | examiner, admin | Retrieve an evidence image before it expires |
| `GET /monitoring/sessions` | examiner, admin | every session with `student`, `exam_id`, `status`, `warning_count`, `max_warnings`, `consent_given`, `event_count`, `alert_count` |
| `GET /monitoring/sessions/{id}/events` | examiner, admin | `{events: [...], alerts: [...]}` |
| `GET /monitoring/alerts` | examiner, admin | all alerts, newest first; the Rule alerts inbox on the Monitoring page uses this |
| `PATCH /monitoring/alerts/{id}/status` | examiner, admin | `{status: "reviewed" | "dismissed" | "new"}` (`new` reopens an alert) |
| `GET /monitoring/dashboard/summary` | examiner, admin | `total/active/completed/terminated_sessions`, `total_alerts`, `new_alerts`, `high_severity_alerts` (always numbers) |

## Events the frontend sends

`event_type` uses the frontend names, except that a tab switch is sent as `tab_switch` (the name the rule engine expects).
`duration_seconds` is filled when the event has a length.
`metadata` holds `client_event_id`, `client_timestamp` and the event details.

| event_type | When | duration_seconds |
|---|---|---|
| `tab_switch` | tab hidden or window minimised | — |
| `tab_visible`, `window_focus` | student came back | time away |
| `window_blur`, `fullscreen_exit`, `copy`, `cut`, `paste`, `right_click`, `blocked_shortcut` | browser activity | — |
| `inactive` | no input for 120 s | idle time |
| `face_absent`, `multiple_faces`, `looking_away` | **the server's OpenCV check** while the live stream runs; the browser (face-api.js) sends them only when the stream is not running | how long it lasted |
| `head_tilt` | the server's OpenCV check only (eye-line angle) | how long it lasted |
| `camera_off` | camera stopped or denied | — |
| `exam_started`, `exam_submitted`, `exam_terminated` | exam lifecycle | — |
| `stream_connected`, `stream_lost` | live stream status | — |

Consent is not sent as an event; it has its own endpoint.

## Rule engine (`backend/rule_engine.py`, thresholds in `monitoring_config.py`)

Every event, from the browser or from the live face check, runs through the same rules:

| Rule | Alert (`alert_type`) | Severity |
|---|---|---|
| `face_absent` longer than 5 s | `face_absent` | high |
| `multiple_faces` longer than 2 s | `multiple_faces` | high |
| `looking_away` longer than 3 s, the 3rd time | `looking_away` | medium |
| `tab_switch`, the 3rd time | `tab_switch` | high |
| `window_blur`, the 3rd time | `window_blur` | medium |
| `fullscreen_exit`, the 3rd time | `fullscreen_exit` | medium |
| `copy` / `cut` / `paste` combined, the 2nd time | `clipboard` | medium |
| `camera_off`, any time | `camera_off` | high |
| `head_tilt` longer than 3 s | `head_tilt` | medium |
| warning limit reached | `warning_limit` | high |

To change a threshold, edit the number in `monitoring_config.py` and restart the backend.

## Live webcam stream: `ws://<host>:8000/ws/face-monitor`

1. Client sends `{"token": "<JWT>"}`, then `{"session_id": 12}`.
2. Server replies `{"authenticated": true, ...}`. It refuses with `authenticated: false` if the user isn't a student, the session isn't theirs or active, or there's no consent.
3. Client sends **binary JPEG frames** (320 px wide, quality 0.6, about 2 per second, one in flight at a time).
4. Server replies to each frame with:
   - `face_count`, `face_status` (`NO_FACE` | `ONE_FACE` | `MULTIPLE_FACES`) and `faces`.
   - `gaze_status` (`LOOKING_AT_SCREEN` | `LOOKING_AWAY` | `EYES_NOT_VISIBLE`, only with one face), `gaze_direction` and `gaze_calibrated`.
   - `tilt_status` (`LEVEL` | `TILTED`, when both pupils are found), `tilt_direction` and `tilt_angle` (degrees, relative to the student's level).
   - `event` and `database_result`.

   When an interval of at least 1 s ends, it is saved:
   - no face as `face_absent`;
   - several faces as `multiple_faces`;
   - eyes away or not visible as `looking_away`, with `metadata.reason` `looked_left`, `looked_right` or `eyes_not_visible`;
   - head held tilted as `head_tilt`, with `metadata.reason` `tilted_left` or `tilted_right` and `metadata.peak_angle_degrees`.
   - It then runs through the rules and the warning limit. `database_result` carries the alerts and the warning count.
5. If that interval reaches the warning limit, the server sends `{"type": "terminate", "reason": "warning_limit"}` and closes the connection. It does the same on the next frame when a browser event ended the session.

WebSocket frames are analysed by OpenCV Haar Cascade (`face_detection.py`) and are not stored as a stream. The browser captures a separate still image only after `face_absent` or `looking_away` lasts through the warning threshold. These event stills are stored for examiner review and expire after 7 days.

### Eye gaze, main method: iris landmarks (B2, `eye_landmarks.py`)

B2's method, using **MediaPipe Face Landmarker** (478 face points, including 5 per iris). The model is `backend/models/face_landmarker.task`.
- **Left / right:** where each iris sits between the eye's two corners (0 to 1), averaged over both eyes. More than **0.15** from the student's calibrated centre is `LOOKING_AWAY`.
- **Up / down:** where the iris sits between the upper and lower eyelid. More than **0.15** from the calibrated centre is `LOOKING_AWAY` (`up` / `down`), saved with `metadata.reason` `looked_up` / `looked_down`.
- **Tilt:** angle of the line through the two outer eye corners. It still works at ±15°, where the Haar pupils are lost.
- **Speed:** about 10 ms per frame. Each WebSocket connection has its own landmarker.
- **Fallback:** if MediaPipe or the model file is missing, or the landmarker misses a frame, that frame uses the Haar method below. Each method keeps its own calibration. The `authenticated` reply and every frame reply say which was used (`gaze_source`: `landmarks` | `haar`).
- **Turn it off** with `"use_landmarks": False` in `GAZE_SETTINGS`, or the env variable `EXAMGUARD_GAZE_LANDMARKS=0`.

B2's original file used MediaPipe's old `mp.solutions.face_mesh` API, which no longer exists in the MediaPipe versions for Python 3.13. The same landmarks and ratios are read through the current `tasks` API instead.

### Eye gaze, fallback: OpenCV Haar (`gaze_detection.py`, settings in `GAZE_SETTINGS`)

1. **Find the eyes** in the upper part of the face with Haar eye cascades. The eyeglasses variant is tried when the plain one finds nothing.
2. **Find the pupil** in each eye as the darkest blob, and measure where it sits across the eye: 0 is the left edge, 0.5 the centre, 1 the right edge.
3. **Calibrate.** The first 10 frames with both eyes visible (about 5 s) set the student's own centre, kept within 0.35–0.65. This absorbs camera angle and face shape.
4. **Classify** each frame:
   - more than 0.2 from the centre: `LOOKING_AWAY` (left or right, from the student's view);
   - face found but no eyes (looking down, eyes closed, head turned): `EYES_NOT_VISIBLE`;
   - otherwise: `LOOKING_AT_SCREEN`.

### Head tilt (eye-line angle)

The angle of the line through both pupil centres gives the sideways head tilt.
- **Calibration:** like gaze, the first ~5 s set the student's own level, kept within ±8°.
- **Threshold:** more than **10°** from that level is `TILTED` (left or right, from the student's view).
- **Logging and rules:** a tilt of at least 1 s is logged as `head_tilt` with its peak angle. Held over 3 s it raises a medium alert; from 4 s it counts toward the warning limit.
- **No double flag:** while the head is tilted, the gaze verdict is skipped, because the pupils shift inside the upright eye boxes. One lean gives one flag.
- **Accuracy:** on a real face rotated in steps, the measured angle is within about 1–2° of the true rotation.
- **Range:** Haar finds a face up to about ±20° of tilt. Beyond that the face is lost and the "face absent" rule applies instead.

**False-face filter.** Haar sometimes takes background shapes for faces, and they can be bigger than the real one. So the student is the largest face *with eyes*. Any other face only counts as a second person if eyes are found in it and it is at least 35% of the student's face width.

This is **approximate gaze estimation**: it reliably catches eyes that are clearly turned or not visible, not small glances. Each frame takes about 8 ms, so one CPU core handles about 60 students at 2 frames/s.

**Manual checks** (from `backend/`):
- `venv\Scripts\python webcam_test.py` shows the face status, gaze (left/right/up/down), tilt and gaze source live from your own webcam, without the server.
- `venv\Scripts\python ws_webcam_test.py` is the live end-to-end check (from B2): your webcam → the running server's WebSocket → events and alerts saved in the database. It asks for a student token and an active session_id; get both from Swagger (`/auth/login`, `/monitoring/sessions/start`).

## Warning limit (auto-submit)

Each exam has `maxWarnings`, set on Create Examination. The default is 3, and 0 means warnings are only logged.
The page sends it as `max_warnings` when it starts the session.

**The server enforces the limit** (`apply_warning` in `rule_engine.py`):
- It counts warnings in `exam_sessions.warning_count`.
- When the limit is reached, it sets the session to `terminated` and raises a `warning_limit` alert.
- It replies `session_terminated: true` to the event that crossed the limit, or sends `terminate` on the WebSocket.
- The page then submits the exam.

The exam page counts with the same rules, so it can warn the student instantly:
- **1st warning:** a notice that 2 warnings are left.
- **2nd warning:** a final-warning dialog the student must acknowledge.
- **3rd warning:** the exam is auto-submitted, logged as `exam_terminated`, and the session is ended as `terminated`.

What counts as a warning:
- tab switch
- leaving the window
- leaving full screen
- copy, cut or paste
- camera stopped or denied
- face absent, multiple faces or looking away for 4 s or more

Events less than 2 s apart count as one warning. Rule-engine alerts are shown to the student but **not counted again**, because the behaviour behind them was already counted.

Whichever side reaches the limit first ends the exam. Because the server keeps its own count, a student who edits the page can't avoid termination.

## Integrity analytics (Milestone 3)

The examiner dashboard (`frontend/Examiner.html`) calls `GET
/analytics/dashboard`; all endpoints require an examiner or admin bearer token.
An optional positive `exam_id` query parameter scopes results to one examination.
The response combines stored P1 integrity scores with session and monitoring
event data:

| Method & path | Purpose |
|---|---|
| `GET /analytics/dashboard?exam_id=` | Summary, score/risk distributions, event heatmap, clusters, cohorts, and scored sessions |
| `GET /analytics/overview?exam_id=` | Summary and score/risk distributions |
| `GET /analytics/score-distribution?exam_id=` | Five integrity-score bands and average |
| `GET /analytics/risk-distribution?exam_id=` | Low/Medium/High counts and percentages |
| `GET /analytics/event-heatmap?exam_id=` | Event frequency by type and four-hour UTC bucket |
| `GET /analytics/clusters?exam_id=` | K-Means session clusters using warnings, events, duration, and face presence |
| `GET /analytics/cohort-risk?exam_id=` | Risk distribution grouped by examination |

Only sessions with a stored P1 score are included in score and cohort
distributions. Sessions without face observations are shown as **Not recorded**;
clustering uses the cohort median for a missing face-presence value. Cluster IDs
describe feature similarity and are not risk labels. Integrity scores and
automated classifications are review aids and must not be treated as proof of
misconduct.

The analytics implementation requires `pandas` and `scikit-learn`; both are
installed through `backend/requirements.txt`.

## Tests

From `backend/`, run `venv\Scripts\python -m pip install -r requirements-dev.txt` once, then `venv\Scripts\python -m pytest`.
The suite covers monitoring rules, the warning limit, examiner views, alert
review, examination endpoints, live face/gaze checks, iris landmarks,
integrity scoring and reports, and Milestone 3 analytics. Tests use a temporary
database, so `examguard.db` is never touched.
