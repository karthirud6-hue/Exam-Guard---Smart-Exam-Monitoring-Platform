# ExamGuard - Smart Exam Monitoring Platform

ExamGuard is an academic web platform for creating and conducting monitored
online examinations. It provides role-based access for administrators,
examiners, and students; webcam and browser activity monitoring; evidence
capture; integrity scoring; AI-assisted review reports; and post-exam analytics.

> Monitoring outputs are decision-support signals. They must be reviewed by a
> human and must not be treated as definitive proof of misconduct.

## Table of Contents

- [Features](#features)
- [Technology Stack](#technology-stack)
- [Project Structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Quick Start](#quick-start)
- [Environment Configuration](#environment-configuration)
- [Test Accounts](#test-accounts)
- [Application Roles](#application-roles)
- [Monitoring Workflow](#monitoring-workflow)
- [API Overview](#api-overview)
- [Integrity and Analytics](#integrity-and-analytics)
- [Testing](#testing)
- [Security and Privacy](#security-and-privacy)
- [Known Limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)

## Features

### Authentication and Accounts

- Student registration and email OTP verification
- Username/email login and Google sign-in
- JWT authentication
- Role-based authorization
- Password hashing and login attempt lockout
- Google OAuth and Gmail SMTP configuration

### Examination Management

- Admin and examiner dashboards
- Create, assign, and manage examinations
- Configure duration, marks, question count, and warning limit
- Add and manage examination questions
- Exam invitations and student assignment
- Timers, question navigation, and mark-for-review
- Automatic submission when time expires or warnings reach the limit

### Live Monitoring

- Student monitoring consent
- Webcam face-presence and multiple-face detection
- Gaze estimation and head-tilt detection
- Browser tab-switch, window, focus, clipboard, and fullscreen event tracking
- Configurable warning thresholds and automatic exam termination
- Screenshot evidence capture and seven-day retention
- Real-time WebSocket monitoring

### Reporting and Analytics

- P1 integrity score calculation
- Low, Medium, and High risk classification
- K-Means session clustering
- Event heatmaps and score/risk distributions
- AI-generated integrity reports
- Examiner review and report retrieval

## Technology Stack

| Area | Technology |
|---|---|
| Backend | Python, FastAPI, Uvicorn |
| Database | SQLite |
| Authentication | JWT, Passlib, bcrypt, Google OAuth |
| Monitoring | OpenCV, MediaPipe Face Landmarker, WebSocket |
| Browser UI | HTML5, CSS3, JavaScript |
| AI Reports | LangGraph, LangChain Google GenAI, Gemini |
| Analytics | pandas, scikit-learn |
| Testing | pytest |

## Project Structure

```text
exam-guard-milestone4/
├── backend/
│   ├── main.py                 # FastAPI application and router registration
│   ├── auth.py                 # Registration, login, OTP, Google sign-in
│   ├── database.py             # SQLite connection and schema setup
│   ├── exams.py                # Examination management APIs
│   ├── monitoring.py           # Sessions, consent, events, and alerts
│   ├── face_ws.py              # Webcam WebSocket monitoring
│   ├── face_detection.py        # OpenCV face detection
│   ├── eye_landmarks.py         # MediaPipe iris and head-tilt detection
│   ├── gaze_detection.py        # Haar-based gaze fallback
│   ├── rule_engine.py           # Monitoring alert and warning rules
│   ├── integrity_api.py         # Integrity score APIs
│   ├── reports/                 # AI report and evidence storage
│   ├── analytics.py             # Analytics APIs
│   ├── tests/                   # Automated test suite
│   └── requirements*.txt        # Runtime and development dependencies
├── frontend/
│   ├── index.html               # Landing page
│   ├── login.html               # Authentication
│   ├── consent.html             # Monitoring consent
│   ├── exam.html                # Student exam interface
│   ├── Examiner.html            # Examiner dashboard
│   ├── Admin.html               # Admin dashboard
│   ├── monitoring.html          # Monitoring and evidence review
│   ├── ai-integrity-reports.html
│   └── *.js, *.css              # Frontend behavior and styling
├── ExamGuard_Professional_Project_Documentation.md  # Project documentation
└── MONITORING_API.md            # Detailed monitoring and analytics reference
```

## Prerequisites

- Windows development environment
- Python 3.13
- A webcam for live monitoring
- A modern browser with camera and WebSocket support
- Gmail App Password for SMTP email features
- Google OAuth client ID for Google sign-in
- Gemini API key for AI report generation

## Quick Start

Run all commands from `exam-guard-milestone4/backend`.

### 1. Create the backend environment

```powershell
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
```

Fill in the required values in `backend/.env`. Ask the project owner for private
credentials and never commit `.env`.

### 2. Create development accounts

```powershell
venv\Scripts\python create_test_users.py
```

### 3. Start the backend

```powershell
venv\Scripts\python -m uvicorn main:app --port 8000
```

Backend home: `http://127.0.0.1:8000/`

Swagger API documentation: `http://127.0.0.1:8000/docs`

### 4. Start the frontend

Open a second terminal in `exam-guard-milestone4/frontend`:

```powershell
..\backend\venv\Scripts\python serve.py
```

Open `http://127.0.0.1:5500/index.html`.

Using port `5500` is important because this origin is included in the backend
CORS configuration.

## Environment Configuration

Copy `backend/.env.example` to `backend/.env`, then configure:

| Variable | Required | Purpose |
|---|---:|---|
| `SECRET_KEY` | Yes | Signs JWT access tokens |
| `SMTP_EMAIL` | For email OTP | Gmail sender account |
| `SMTP_APP_PASSWORD` | For email OTP | Google App Password |
| `GOOGLE_CLIENT_ID` | For Google login | Must match the frontend client ID |
| `GEMINI_API_KEY` | For AI reports | Enables Gemini report generation |
| `GEMINI_MODEL` | Optional | Defaults or example: `gemini-3.5-flash-lite` |
| `EXAMGUARD_DB_PATH` | Optional | Custom SQLite database path |
| `EXAMGUARD_GAZE_LANDMARKS` | Optional | Set to `0` to disable MediaPipe landmarks |

The default SQLite database is `backend/examguard.db`. A custom relative path is
resolved relative to the `backend` folder.

## Test Accounts

These credentials are for development and testing only.

| Role | Username | Password |
|---|---|---|
| Student | `student` | `Student@123` |
| Examiner | `examiner` | `Examiner@123` |
| Admin | `admin` | `Admin@123` |

## Application Roles

### Administrator

- Access the admin dashboard
- Manage users and roles
- Review system and examination activity

### Examiner

- Create and manage examinations
- Assign examinations and invitations
- View monitoring sessions and alerts
- Review screenshot evidence
- Generate AI integrity reports
- Use monitoring analytics

### Student

- Register and verify an account
- View assigned examinations
- Provide monitoring consent
- Complete examinations
- Review submitted results

## Monitoring Workflow

1. The student opens the consent page and agrees to the current consent version.
2. The backend receives `POST /monitoring/sessions/start`.
3. The exam starts and the browser begins recording supported events.
4. Binary webcam frames are sent over
   `ws://127.0.0.1:8000/ws/face-monitor`.
5. The backend analyzes face count, gaze, and head tilt.
6. Browser and webcam events are passed through the rule engine.
7. Alerts and warnings are stored in SQLite.
8. Evidence is uploaded only after a configured face or gaze interval passes.
9. Submission or warning-limit termination ends the session.
10. An examiner calculates a score and may generate an integrity report.

The backend is the source of truth for warning limits and session termination.
Browser warnings improve immediate feedback but cannot bypass server enforcement.

## API Overview

Interactive documentation is available at `/docs`.

### Authentication

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/auth/register` | Register a student |
| `POST` | `/auth/verify-email` | Verify registration OTP |
| `POST` | `/auth/resend-otp` | Resend verification OTP |
| `POST` | `/auth/login` | Login and receive JWT |
| `POST` | `/auth/google` | Authenticate with Google |

### Monitoring

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/monitoring/health` | Check monitoring API availability |
| `POST` | `/monitoring/consent` | Record or update student consent |
| `POST` | `/monitoring/sessions/start` | Start or resume an exam session |
| `POST` | `/monitoring/sessions/{id}/end` | Complete or terminate a session |
| `POST` | `/monitoring/events` | Submit a monitoring event |
| `GET` | `/monitoring/sessions` | List sessions |
| `GET` | `/monitoring/sessions/{id}/events` | Get session events and alerts |
| `GET` | `/monitoring/alerts` | List alerts |
| `PATCH` | `/monitoring/alerts/{id}/status` | Review or reopen an alert |

### Evidence, Integrity, Reports, and Analytics

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/evidence/auto-capture` | Upload a monitored screenshot |
| `GET` | `/evidence/{session_id}` | List session evidence |
| `GET` | `/evidence/file/{evidence_id}` | Download evidence |
| `POST` | `/integrity/sessions/{session_id}/calculate` | Calculate integrity score |
| `GET` | `/integrity/sessions/{session_id}/score` | Retrieve integrity score |
| `POST` | `/reports/generate-from-session/{session_id}` | Generate and save AI report |
| `GET` | `/reports/` | Retrieve saved reports |
| `GET` | `/analytics/dashboard` | Retrieve dashboard analytics |

For complete monitoring protocol, thresholds, WebSocket messages, and endpoint
details, see [MONITORING_API.md](MONITORING_API.md).

## Integrity and Analytics

The integrity engine combines:

- Recorded monitoring event penalties
- Webcam face-presence observations
- Session monitoring metadata

Scores range from `0` to `100`. Risk bands are categorized as Low, Medium, or
High. Face observations that do not exist are reported as "Not recorded."

Analytics include:

- Score distribution
- Risk distribution
- Event heatmap
- Session clusters
- Cohort risk
- Exam-scoped results

Cluster IDs represent feature similarity; they are not misconduct labels.
AI reports summarize recorded signals and require human review.

## Testing

Install development dependencies and run the backend test suite:

```powershell
cd backend
venv\Scripts\python -m pip install -r requirements-dev.txt
venv\Scripts\python -m pytest
```

The test suite covers authentication and examination behavior, monitoring rules,
warning limits, evidence management, gaze and landmark detection, integrity
scoring, AI report storage, and analytics.

The test configuration redirects database access to a temporary SQLite file,
so the normal `backend/examguard.db` database is not modified by tests.

Additional manual checks:

```powershell
venv\Scripts\python webcam_test.py
venv\Scripts\python ws_webcam_test.py
```

## Security and Privacy

- Store passwords using bcrypt hashes.
- Authenticate protected APIs with JWT bearer tokens.
- Apply role checks to administrator, examiner, and student operations.
- Keep private credentials in `backend/.env`.
- Add `.env`, databases, evidence, virtual environments, and generated caches
  to `.gitignore` where applicable.
- Use HTTPS and a secrets manager before production deployment.
- Request browser camera consent explicitly.
- Retain screenshot evidence for seven days, after which it is purged.
- Restrict evidence access to examiners and administrators.
- Do not present automated monitoring or integrity classification as proof.

## Known Limitations

- SQLite is suitable for development and small deployments, not high-concurrency
  production use.
- Gaze estimation is approximate and can be affected by lighting, camera angle,
  glasses, and head position.
- The fallback Haar method is slower and less detailed than MediaPipe landmarks.
- Browser event detection depends on JavaScript and can be bypassed outside the
  application.
- AI-generated reports depend on Gemini configuration and must be reviewed.
- Development credentials must not be reused in production.

## Troubleshooting

### Frontend cannot call the API

- Confirm the backend is running on port `8000`.
- Confirm the frontend is served on port `5500`.
- Confirm `CORS` includes the exact frontend origin.
- Check the browser network and console for blocked requests.

### Webcam is unavailable

- Allow camera permission in the browser.
- Use `http://127.0.0.1` or HTTPS; browser camera APIs may reject insecure hosts.
- Confirm no other application has locked the webcam.
- Test with `backend\venv\Scripts\python webcam_test.py`.

### AI reports are unavailable

- Confirm `GEMINI_API_KEY` is set in `backend/.env`.
- Confirm the selected model is available to the configured account.
- Restart the backend after changing environment values.
- Calculate the session's P1 integrity score before generating a session report.

### Email OTP is not received

- Configure `SMTP_EMAIL` and `SMTP_APP_PASSWORD`.
- Use a Google App Password rather than the account password.
- Check server logs and the spam folder.

### Database changes are missing

- Confirm `EXAMGUARD_DB_PATH` is not pointing to a different database.
- The default database is `backend/examguard.db`.
- Stop the server before replacing or deleting SQLite databases.

