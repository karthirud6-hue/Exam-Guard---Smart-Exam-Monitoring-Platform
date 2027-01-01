# ExamGuard
## Smart Examination Monitoring Platform
### Technical Documentation and Implementation Report

**Project Name:** ExamGuard  
**Project Type:** Web-Based Smart Examination Monitoring System  
**Intended Users:** Students, Examiners, and Administrators  
**Document Purpose:** Project presentation, technical review, and submission  
**Version:** Final Implementation Documentation  
**Date:** December 2026

---

## Table of Contents

1. [Executive Summary](#1-executive-summary)
2. [Introduction](#2-introduction)
3. [Problem Statement](#3-problem-statement)
4. [Project Objectives](#4-project-objectives)
5. [Proposed Solution](#5-proposed-solution)
6. [System Users and Roles](#6-system-users-and-roles)
7. [System Architecture](#7-system-architecture)
8. [End-to-End System Workflow](#8-end-to-end-system-workflow)
9. [Functional Modules](#9-functional-modules)
10. [Integrity Scoring and Risk Classification](#10-integrity-scoring-and-risk-classification)
11. [Key Performance Indicators](#11-key-performance-indicators)
12. [Data Science and Analytics](#12-data-science-and-analytics)
13. [Technology Stack](#13-technology-stack)
14. [Security, Privacy, and Evidence Handling](#14-security-privacy-and-evidence-handling)
15. [Testing and Validation](#15-testing-and-validation)
16. [Expected Benefits](#16-expected-benefits)
17. [Scope and Limitations](#17-scope-and-limitations)
18. [Future Enhancements](#18-future-enhancements)
19. [Conclusion](#19-conclusion)

---

## 1. Executive Summary

ExamGuard is a web-based Smart Examination Monitoring Platform designed to support the administration and monitoring of online examinations. It brings examination management, candidate authentication, webcam-based observations, browser activity monitoring, integrity analysis, AI-assisted reporting, and data analytics together in one platform.

During an examination, the system records supported monitoring events such as face-presence changes and browser focus or tab activity. Configured rules can generate warnings and alerts. After a session, the recorded information is used to calculate an integrity score, assign a risk category, prepare an AI-assisted summary, and present session-level, student-level, or examination-level analytics.

Each student has a personal dashboard that shows only the examinations assigned to them and only their own results. Examination data is stored on the server for each user, so the platform works correctly when many students use it, including on a shared computer.

The platform is intended to assist examiners and administrators with structured information for review. An integrity score, alert, or AI-generated summary is an indicator based on recorded system data; it is not independent proof of academic misconduct and should not replace human review.

## 2. Introduction

Online examinations make assessment accessible across locations, but remote supervision creates challenges for institutions. Examiners may not have continuous visibility into candidate activity, and reviewing large numbers of sessions manually can be time-consuming.

ExamGuard addresses these challenges through a centralized application that supports the examination process and organizes monitoring information. It combines web technologies with computer vision, event logging, data analysis, and AI-assisted report generation.

The platform is designed around three broad activities:

- **Examination management:** user access, examination setup, assignment, and submission.
- **Monitoring and integrity review:** webcam observations, browser activity records, alerts, evidence, and integrity scoring.
- **Reporting and analytics:** AI-assisted summaries, dashboard KPIs, visual analysis, and session review.

## 3. Problem Statement

Traditional remote examination workflows can face the following challenges:

- Limited visibility into candidate activity during an online examination.
- Difficulty identifying sessions that may need closer review.
- Manual effort involved in organizing examination records and monitoring incidents.
- Lack of a consolidated view of session activity and integrity indicators.
- Time-consuming examination of individual event records.
- Difficulty identifying broader patterns across multiple examination sessions.

A system is therefore required to organize examination activity, record relevant monitoring signals, and present meaningful information that helps authorized staff review sessions consistently.

## 4. Project Objectives

The main objectives of ExamGuard are to:

1. Provide role-based access for students, examiners, and administrators.
2. Support student registration and verification before examination access.
3. Enable examination creation, assignment, attendance, and submission.
4. Give each student a personal dashboard with only their own examinations and results.
5. Observe candidate face presence and selected head or gaze-related behaviour through webcam-based monitoring.
6. Record supported browser activity and examination monitoring events.
7. Generate warnings and alerts using configured monitoring rules.
8. Calculate session-level integrity scores and risk classifications.
9. Produce AI-assisted integrity summaries from recorded session information.
10. Present examination activity and integrity indicators through analytics, for all students or for one student.
11. Store monitoring evidence for authorized examiner review.

## 5. Proposed Solution

ExamGuard provides a centralized web application that connects examination management with monitoring and post-examination analysis.

The system follows this general process:

1. A user accesses the platform using the appropriate role.
2. A student registers or signs in and completes the configured verification process.
3. An examiner creates an examination, and an administrator assigns it to students.
4. The student sees the assigned examination on their personal dashboard, then starts and completes it.
5. During the session, supported webcam observations and browser activity events are recorded.
6. Configured rules evaluate monitoring events and may generate warnings or alerts.
7. The system uses recorded session information to calculate an integrity score and risk category.
8. AI-assisted reporting and analytics help authorized users review the session, the student, and wider examination activity.

The system supports human decision-making by organizing evidence and indicators. Final decisions about a candidate or examination remain the responsibility of authorized personnel.

## 6. System Users and Roles

| User Role | Main Responsibilities |
|---|---|
| Student | Register or sign in, complete verification, view assigned examinations, attend examinations, submit answers, and view their own results. |
| Examiner | Create examinations and questions, monitor sessions, and review alerts, evidence, scores, reports, and per-student KPIs. |
| Administrator | Manage users, assign examinations to students, and oversee examination and monitoring information. |

Access to platform features is organized according to the user's role. Each dashboard greets the signed-in user by name.

## 7. System Architecture

ExamGuard follows a web-application architecture in which the frontend communicates with a Python FastAPI backend. The backend handles application logic, authentication, examination operations, monitoring data, and analysis-related requests. SQLite is used for persistent application data.

### 7.1 Main Architecture Layers

| Layer | Responsibility |
|---|---|
| Presentation Layer | Provides the web interface for students, examiners, and administrators using HTML, CSS, and JavaScript. |
| API Layer | Exposes backend endpoints through FastAPI and serves the application through Uvicorn. |
| Authentication Layer | Supports role-based access, JWT-based authentication, password hashing, Google OAuth, and email OTP verification. |
| Examination Store | Keeps the examination catalogue and submitted results on the server, and returns to each student only their assigned examinations and their own results. |
| Monitoring Layer | Processes webcam-based observations and browser activity events using the configured monitoring components. |
| Data Layer | Stores application and examination-related information in SQLite. |
| Analytics Layer | Uses data-processing and machine-learning libraries to summarize and analyze session information. |
| AI Reporting Layer | Uses Gemini with LangChain/LangGraph components when configured to prepare integrity summaries. |

### 7.2 High-Level Data Flow

```text
Student / Examiner / Administrator
                 |
                 v
       Web Interface
      (HTML, CSS, JavaScript)
                 |
                 v
          FastAPI Backend
                 |
       +---------+----------+
       |         |          |
       v         v          v
 Authentication Examination Monitoring
       |         |          |
       +---------+----------+
                 |
                 v
           SQLite Database
                 |
       +---------+----------+
       |                    |
       v                    v
 Integrity Analysis    Session Analytics
       |                    |
       v                    v
 AI-Assisted Reports   Dashboard / Charts
       |                    |
       +---------+----------+
                 |
                 v
       Examiner / Admin Review
```

*The diagram presents the logical flow of the platform rather than a deployment diagram.*

## 8. End-to-End System Workflow

### 8.1 Registration and Authentication

- A student creates an account using the registration process.
- Email OTP verification is used as part of account verification.
- Users can authenticate using the supported login methods.
- JWT-based authentication and role-based access are used to control access to protected application functionality.

### 8.2 Examination Setup

- An examiner creates an examination.
- Examination details, questions, marks, and duration are configured.
- An administrator assigns the examination to the intended students.

### 8.3 Examination Attempt

- The student opens an assigned examination from their personal dashboard.
- The student attends the examination through the platform.
- The examination interface supports answer submission, and the result is saved on the server under the student's account.
- The session's monitoring information is recorded by the configured monitoring components.

### 8.4 Monitoring and Event Recording

- Webcam-based components observe face presence and supported head or gaze-related behaviour.
- Browser monitoring records supported activity such as focus loss, tab switching, fullscreen exit, and copy, cut, or paste actions.
- Events are recorded with relevant session information for later review.
- Configured monitoring rules can produce warnings and alerts.

### 8.5 Post-Examination Analysis

- Recorded session events are processed for integrity analysis.
- An integrity score and risk category are produced for sessions with sufficient data.
- AI-assisted reporting can summarize the recorded events and score when configured.
- Analytics present aggregate patterns across the available examination sessions, for all students or for one selected student.

### 8.6 Review

Authorized examiners can use the available session information, evidence, score, risk classification, and reports to decide whether further review is required.

## 9. Functional Modules

### 9.1 User Management and Authentication

This module manages access to the platform.

- Student, examiner, and administrator login access.
- Student registration with email OTP verification.
- Username and password authentication.
- Google Sign-In support.
- Role-based dashboards and access, with a personal "Welcome back" greeting for each user.

### 9.2 Examination Management

This module supports the examination lifecycle.

- Create and manage examinations.
- Add examination questions and marks.
- Configure examination duration.
- Assign examinations to students.
- Allow students to attend and submit examinations.
- Store the examination catalogue and results on the server, so data is the same on any computer.

### 9.3 Per-Student Data Isolation

This module makes sure each student sees only their own information.

- A student's dashboard lists only the examinations assigned to that student.
- Attempts, results, and average score are counted per student.
- Two students using the same computer each see only their own examinations and results.
- Examiners and administrators can see all examinations and results.

### 9.4 Smart Examination Monitoring

This module collects supported monitoring information during an examination.

- Webcam-based face detection and face-presence monitoring.
- Gaze-direction observations.
- Head-position and head-tilt observations.
- Browser activity tracking.
- Warnings and monitoring alerts based on configured rules.

These observations are monitoring signals and may be affected by camera quality, lighting, device conditions, and other environmental factors.

### 9.5 Screenshot Evidence Management

This module supports the storage and review of monitoring evidence.

- Capture screenshots for configured monitoring conditions.
- Store evidence associated with monitoring incidents.
- Make stored evidence available for authorized examiner review.
- Delete evidence automatically after a seven-day retention period.

### 9.6 Integrity Scoring and Risk Classification

This module converts recorded monitoring information into a session-level integrity indicator.

- Processes supported event records.
- Calculates an integrity score for a session.
- Assigns a risk classification.
- Makes the resulting information available for review and reporting.

The score is intended to prioritize review, not to make an automatic disciplinary decision. Section 10 gives the exact formula.

### 9.7 AI-Assisted Integrity Reporting

This module prepares a readable summary of examination-session information.

- Uses recorded monitoring events and integrity information as report context.
- Summarizes notable session activity.
- Presents the integrity score and risk classification in report form.
- Supports Gemini-based AI reporting with LangChain/LangGraph components when configured.

AI-generated content should be checked against the underlying event records before it is used in an official review.

### 9.8 Data Science and Analytics

This module provides an aggregate view of examination monitoring information.

- Integrity score distribution.
- Overall risk distribution.
- Event frequency by time.
- Session clustering using K-Means.
- Risk analysis by examination.
- A student filter: examiners can view every KPI and chart for all students or for one selected student, and filter by examination.

### 9.9 Dashboard and Review Interface

The web interface brings the platform's functions together for the relevant user roles. It provides access to examination workflows and presents monitoring and analytical information, including KPIs and charts, for authorized review. Dashboard counts such as Total Students and Examinations Completed are calculated from live data: the student count grows as new students register, and completed examinations include sessions that were completed or terminated.

### 9.10 Reporting

The reporting functionality presents session-level integrity information and AI-assisted summaries where configured. Reports are viewed in the application; file export (for example CSV) is not part of the current build and is listed as a future enhancement.

## 10. Integrity Scoring and Risk Classification

Integrity scoring is used to summarize the monitoring information recorded during an examination session.

### 10.1 Purpose

The purpose of the scoring process is to:

- Provide a consistent summary of recorded monitoring signals.
- Make sessions easier to compare.
- Help examiners identify sessions that may require closer review.
- Provide structured input for reporting and analytics.

### 10.2 General Processing Flow

```text
Recorded Session Events
          |
          v
Event Processing and Validation
          |
          v
Integrity Score Calculation
          |
          v
Risk Classification
          |
          v
Session Summary and Analytics
          |
          v
Human Review
```

### 10.3 Score Formula

The integrity score ranges from 0 to 100 and combines two parts:

```text
Event Score     = 100 − (sum of event penalties), limited to 0–100
Face Score      = (observations with exactly one face / total observations) × 100

Integrity Score = (0.70 × Event Score) + (0.30 × Face Score)
```

If the webcam recorded no face observations for a session, the integrity score equals the event score.

### 10.4 Event Penalties

| Monitoring Event | Penalty (points) |
|---|---:|
| Multiple faces | 10 |
| Camera off | 10 |
| Face absent | 5 |
| Tab switch | 5 |
| Fullscreen exit | 5 |
| Copy | 4 |
| Cut | 4 |
| Paste | 4 |
| Window blur (focus lost) | 3 |
| Looking away | 2 |
| Head tilt | 2 |

### 10.5 Risk Categories

| Risk Category | Integrity Score | Meaning |
|---|---|---|
| Low | 80 to 100 | Few or minor monitoring events were recorded. |
| Medium | 50 to below 80 | Some monitoring events were recorded; the session may be worth checking. |
| High | Below 50 | Many or serious monitoring events were recorded; the session should be reviewed first. |

These values are set in the platform's scoring configuration (`backend/integrity_config.py`) and can be adjusted by the institution.

A risk category is an indicator for review. It does not establish that a candidate has engaged in misconduct.

## 11. Key Performance Indicators

ExamGuard uses three principal KPIs to summarize examination activity and monitoring outcomes. Examiners can view each KPI for all students or for one selected student, and for all examinations or one examination.

### 11.1 Total Sessions

**Definition:** The total number of examination sessions recorded in the selected dataset.

**Purpose:** Measures the number of examination attempts handled by the platform.

**Importance:** Helps administrators and examiners understand the volume of examination activity being monitored.

### 11.2 Average Integrity Score

**Definition:** The average integrity score across all sessions for which a score has been calculated.

**Purpose:** Provides an overall summary of integrity scores across scored sessions.

**Importance:** Helps examiners understand general score patterns and compare examination results over time.

Scores range from 0 to 100. Sessions without a calculated score are excluded from this average.

### 11.3 High-Risk Percentage

**Definition:** The percentage of scored sessions classified as High risk.

**Formula:**

```text
High-Risk Percentage =
(High-Risk Sessions / Total Scored Sessions) × 100
```

**Purpose:** Identifies the proportion of scored sessions that may require closer examination.

**Importance:** Helps examiners prioritize sessions for further review based on recorded monitoring signals.

If no sessions have a calculated score, the KPI should be shown with a zero-denominator or unavailable-data note. It should not be interpreted as proof that no high-risk sessions exist.

### 11.4 KPI Results

Values shown by the analytics dashboard for the development test data, as of 25 December 2026:

| KPI | Actual Result |
|---|---:|
| Total Sessions | 7 |
| Average Integrity Score | 69.0 / 100 (4 of 7 sessions scored) |
| High-Risk Percentage | 0% |

Risk distribution of the 4 scored sessions: 1 Low, 3 Medium, 0 High. These values come from test sessions run during development and will change as more examinations are taken.

### 11.5 Why These KPIs Were Selected

| KPI | Reason |
|---|---|
| Total Sessions | Shows the number of examination attempts recorded by the platform. |
| Average Integrity Score | Summarizes calculated integrity scores across scored sessions. |
| High-Risk Percentage | Shows the proportion of scored sessions that may need additional examiner attention. |

The KPIs should be interpreted together with scoring coverage, individual session records, and supporting evidence. They are indicators for review, not proof of misconduct.

## 12. Data Science and Analytics

The analytics module processes available examination-session information to identify patterns that may be useful to examiners and administrators.

| Analysis | Description | Purpose |
|---|---|---|
| Integrity Score Distribution | Displays how integrity scores are distributed across sessions. | Understands the overall score pattern. |
| Risk Distribution | Summarizes sessions by Low, Medium, and High risk categories. | Shows the distribution of risk classifications. |
| Event Frequency by Time | Displays monitoring-event frequency over time. | Helps identify periods with higher event activity. |
| K-Means Session Clustering | Groups sessions according to selected behavioural or session features. | Explores similarities between session patterns. |
| Risk Analysis by Examination | Compares risk-related information across examinations. | Supports examination-level review. |
| Per-Student View | Filters every KPI and chart to one selected student. | Supports student-level review. |

Analytics results depend on the quality, completeness, and volume of the available session data. Clustering indicates similarity in the selected data features; it does not independently determine misconduct.

## 13. Technology Stack

| Component | Technology |
|---|---|
| Frontend | HTML, CSS, JavaScript |
| Backend Language | Python |
| Backend Framework | FastAPI |
| API Server | Uvicorn |
| Database | SQLite |
| Authentication | JWT and password hashing (bcrypt) |
| Google Authentication | Google OAuth |
| Email Verification | Email OTP (Gmail SMTP) |
| Webcam Monitoring | OpenCV, MediaPipe |
| Real-Time Communication | WebSocket |
| Data Analysis | pandas |
| Machine Learning | scikit-learn |
| AI Report Generation | Gemini, LangChain, LangGraph |
| Testing | pytest, browser-based end-to-end tests |

### 13.1 Role of the Main Technologies

- **Python:** Implements backend application logic and supports monitoring and analysis workflows.
- **FastAPI:** Provides the backend API endpoints.
- **Uvicorn:** Runs the FastAPI application server.
- **SQLite:** Stores application and examination-related data.
- **HTML, CSS, and JavaScript:** Build the browser-based user interface.
- **OpenCV:** Supports webcam-based computer-vision operations.
- **MediaPipe:** Supports the configured face, gaze, or head-related monitoring components.
- **WebSocket:** Supports real-time communication where used by the application.
- **pandas:** Supports processing and analysis of session data.
- **scikit-learn:** Supports machine-learning analysis such as K-Means clustering.
- **Gemini, LangChain, and LangGraph:** Support AI-assisted integrity report generation when configured.
- **pytest:** Supports automated testing of application components.

## 14. Security, Privacy, and Evidence Handling

ExamGuard handles account information and examination monitoring data. Access and evidence handling should therefore be limited to the requirements of the examination process.

The implementation includes:

- Role-based access for different user categories.
- JWT-based authentication.
- Password hashing with bcrypt.
- Email OTP verification.
- Google OAuth support.
- A limit on repeated login attempts.
- Per-student data isolation: the server returns to a student only their assigned examinations and their own results.
- Authorized access to stored monitoring evidence.
- Automatic deletion of screenshot evidence after seven days.
- Secret keys and passwords kept in a private configuration file (`.env`) that is not shared with the source code.

### Responsible Use

- Monitoring information should be accessed only by authorized users.
- Screenshots and session records should be handled according to institutional policies.
- AI-generated reports should be checked against the original records.
- Alerts and integrity scores should be treated as review indicators rather than final judgments.
- Institutions should communicate monitoring practices and applicable data-retention policies to candidates.

## 15. Testing and Validation

The platform was tested with automated tests and with end-to-end tests in a real browser.

**Automated tests:** 107 pytest tests, all passing (run on 25 December 2026).

**Browser tests:** the student, examiner, and administrator workflows were tested end to end in Microsoft Edge. This included an examiner creating examinations, an administrator assigning them, and two students on the same computer confirming that each sees only their own examinations and results.

| Test Area | Validation Focus | Status |
|---|---|---|
| Authentication | Registration, OTP verification, login, and role-based access. | Tested |
| Examination Management | Examination creation, assignment, attendance, and submission. | Tested |
| Per-Student Data | Each student receives only their assigned examinations and own results. | Tested |
| Monitoring | Correct recording of supported webcam and browser events. | Tested |
| Integrity Scoring | Consistent score calculation and risk classification. | Tested |
| AI Reporting | Report generation and storage from session records. | Tested |
| Analytics | KPI values and charts match the underlying data, overall and per student. | Tested |
| Evidence Handling | Evidence storage, authorized retrieval, and retention behaviour. | Tested |

## 16. Expected Benefits

ExamGuard is designed to provide the following benefits:

- Centralized access to examination workflows.
- Better visibility into supported monitoring events during online examinations.
- Organized recording of session activity.
- Faster identification of sessions that may need additional review.
- Consistent presentation of integrity indicators.
- Readable AI-assisted summaries where configured.
- Aggregate and per-student analytics to understand examination-session patterns.
- Structured information to support examiner review and decision-making.

## 17. Scope and Limitations

### 17.1 Project Scope

The project scope includes:

- User registration and authentication.
- Role-based access.
- Examination creation and assignment.
- Examination attendance and submission.
- Per-student dashboards and data isolation.
- Webcam-based monitoring observations.
- Browser activity monitoring.
- Configured warnings and alerts.
- Screenshot evidence management.
- Integrity scoring and risk classification.
- AI-assisted integrity reports.
- Data science analytics and dashboard KPIs, overall and per student.

### 17.2 Limitations and Considerations

- Face-presence, gaze, and head-position observations can be affected by camera quality, lighting, and candidate positioning.
- Browser monitoring can record only the activity supported by the application and browser environment.
- An event may have an innocent explanation and should be reviewed in context.
- AI-generated summaries may require correction or verification.
- Analytics and clustering depend on the available data and selected features.
- Scores and risk categories are decision-support indicators, not proof of misconduct.
- The current KPI values come from a small set of development test sessions, not from a live deployment.
- SQLite suits a single-server deployment; a larger institution may need a database server.

## 18. Future Enhancements

Potential areas for future improvement include:

1. Expanded testing across different browsers, devices, and network conditions.
2. Improved monitoring robustness under varied lighting and camera conditions.
3. More configurable event thresholds and institutional monitoring policies, editable from the interface.
4. Enhanced audit trails for authorized review activities.
5. Additional analytics filters and examination-level comparisons.
6. Report export (for example CSV or PDF) and archival options.
7. Further evaluation of AI-generated summaries for accuracy, consistency, and explainability.
8. Accessibility and usability improvements for all user roles.

These items are proposed enhancements and are not yet implemented.

## 19. Conclusion

ExamGuard is a Smart Examination Monitoring Platform that combines examination management, user authentication, per-student dashboards, webcam-based observations, browser activity monitoring, integrity scoring, AI-assisted reporting, and data analytics.

By organizing monitoring events and presenting them through session-level information, KPIs, and analytical views, overall and for each student, the platform helps examiners and administrators identify sessions that may require further attention. Its purpose is to support secure, organized, and transparent online examination workflows while keeping final review and decisions with authorized human personnel.

ExamGuard therefore serves as a decision-support platform for online examination monitoring and integrity analysis.
